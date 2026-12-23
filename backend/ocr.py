"""
ocr.py (v2) - turn chat screenshots into a structured conversation.

Pipeline for one screenshot:
  1. EasyOCR finds text boxes; we sample the background colour behind each box.
  2. The chat app (WhatsApp / Instagram / iMessage / SMS) is detected, or you pass it in.
  3. App chrome is removed (header, input bar, receipts, centered timestamps).
  4. Boxes on the same row become lines.
  5. Speaker is decided in this order of trust:
        a) ALIGNMENT   - bubble hugs the left or right edge   (works even if both sides share a colour)
        b) COLOUR      - only for ambiguous full-width lines, and only if the two sides really differ in colour
        c) NEIGHBOUR   - the line just above/below is a confident one from the same bubble
        d) EDGE        - which bubble edge the line lines up with
     Anything decided by b-d is flagged "uncertain" so the UI can ask the user to check it.
  6. Lines are merged into messages using side, colour, line gap and a pixel probe between lines
     that checks whether a bubble gap exists.
"""
import colorsys
import functools
import os
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from statistics import median
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageOps

import profiles
import timestamps

# ---------- tunable settings ----------
MIN_CONF = 0.25           # ignore OCR boxes below this confidence
SIDE_TOLERANCE = 0.12     # margin imbalance (x image width) needed to call a side by alignment
LINE_GAP_RATIO = 0.8      # gap between lines (x line height) above which a new message starts
COLOR_SAME = 30           # RGB distance under which two colours count as "the same"
BOUNDARY_DIFF = 18        # pixel-probe RGB difference that indicates a gap between bubbles
COLOR_SEPARATION = 45     # left/right bubble colours must differ this much before colour is trusted
CENTER_BALANCE = 0.06     # lines with nearly equal margins ...
CENTER_MAX_WIDTH = 0.70   # ... and narrower than this (x width) are centered chrome (timestamps, banners)
UPSCALE_BELOW = 900       # upscale small screenshots 2x before OCR (helps accuracy)
# --------------------------------------
# Auto GPU mode needs this much free VRAM before EasyOCR inference (which can
# use ~2 GB with cuDNN workspaces). Explicit OCR_GPU=1 bypasses this check.
OCR_GPU_MIN_FREE_MB = float(os.getenv("OCR_GPU_MIN_FREE_MB", "3000"))

_reader = None


def _use_gpu() -> bool:
    """Whether EasyOCR should use CUDA, from OCR_GPU (auto|1|0)."""
    pref = os.getenv("OCR_GPU", "auto").strip().lower() or "auto"
    if pref in {"0", "false", "no", "off", "cpu"}:
        return False
    if pref in {"1", "true", "yes", "on", "gpu", "cuda"}:
        return True
    if pref != "auto":
        print(f"[ocr] Unknown OCR_GPU={pref!r}; falling back to auto.")
    try:
        import torch
        if not torch.cuda.is_available():
            return False
        free_bytes, _ = torch.cuda.mem_get_info()
        free_mb = free_bytes / (1024 * 1024)
        if free_mb < OCR_GPU_MIN_FREE_MB:
            print(
                f"[ocr] Only {free_mb:.0f} MiB VRAM free "
                f"(< {OCR_GPU_MIN_FREE_MB:.0f}); using CPU for EasyOCR."
            )
            return False
        return True
    except Exception:
        return False


def get_reader():
    """Load EasyOCR once (the first call downloads the model, ~100 MB)."""
    global _reader
    if _reader is None:
        import easyocr
        want_gpu = _use_gpu()
        try:
            _reader = easyocr.Reader(["en"], gpu=want_gpu)
            print(f"[ocr] EasyOCR loaded on {'GPU' if want_gpu else 'CPU'}")
        except Exception as exc:  # noqa: BLE001 - fall back to CPU if CUDA init fails
            if not want_gpu:
                raise
            print(f"[ocr] EasyOCR GPU init failed ({exc}); falling back to CPU.")
            _reader = easyocr.Reader(["en"], gpu=False)
    return _reader


@dataclass
class Box:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    conf: float
    color: Tuple[float, float, float] = (128, 128, 128)

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2


@dataclass
class Line:
    boxes: List[Box]
    side: str = "unknown"
    source: str = ""          # alignment | color | neighbor | edge | default

    @property
    def text(self):
        return " ".join(b.text for b in sorted(self.boxes, key=lambda b: b.x0))

    @property
    def x0(self):
        return min(b.x0 for b in self.boxes)

    @property
    def x1(self):
        return max(b.x1 for b in self.boxes)

    @property
    def y0(self):
        return min(b.y0 for b in self.boxes)

    @property
    def y1(self):
        return max(b.y1 for b in self.boxes)

    @property
    def cy(self):
        return sum(b.cy for b in self.boxes) / len(self.boxes)

    @property
    def h(self):
        return median(b.h for b in self.boxes)

    @property
    def color(self):
        # Boxes on a line can sit on a white annotation/scribble patch (Sis) while
        # the rest of the line is on the bubble; a plain median would average the
        # two when there are an even number of boxes. Pick the dominant colour
        # cluster weighted by box area so narrow annotation boxes cannot flip it.
        groups = {}
        for b in self.boxes:
            key = tuple(int(c) // 32 for c in b.color)
            acc = groups.setdefault(key, [0.0, 0.0, 0.0, 0.0])
            weight = max(1.0, (b.x1 - b.x0) * max(b.h, 1.0))
            acc[0] += b.color[0] * weight
            acc[1] += b.color[1] * weight
            acc[2] += b.color[2] * weight
            acc[3] += weight
        best = max(groups.values(), key=lambda a: a[3])
        return (best[0] / best[3], best[1] / best[3], best[2] / best[3])


# ---------- small helpers ----------
def color_dist(a, b) -> float:
    return float(np.linalg.norm(np.array(a, dtype=float) - np.array(b, dtype=float)))


def _mode_color(px: np.ndarray) -> Tuple[float, float, float]:
    """Most common colour (16-level quantised) in an (N, 3) array of pixels."""
    px = px.astype(int)
    q = px // 16
    keys = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    vals, counts = np.unique(keys, return_counts=True)
    mask = keys == vals[counts.argmax()]
    return tuple(float(v) for v in px[mask].mean(axis=0))


def bg_color(arr: np.ndarray, x0, y0, x1, y1):
    """Colour surrounding a text box (bubble background / screen background).

    Samples strips just outside the box's left/right edges instead of inside it:
    tight OCR boxes around bright text (status bar, input placeholder) can be
    dominated by the glyph colour rather than the background behind them.
    """
    h, w, _ = arr.shape
    x0, x1 = int(round(x0)), int(round(x1))
    y0, y1 = int(round(y0)), int(round(y1))
    bh = max(1, y1 - y0)
    ym0, ym1 = max(0, y0 + bh // 5), min(h, y1 - bh // 5)
    if ym1 <= ym0:
        ym0, ym1 = max(0, y0), min(h, y0 + 1)
    strip = max(2, min(6, bh // 3))
    samples = []
    if x0 - strip >= 0:
        samples.append(arr[ym0:ym1, x0 - strip:x0].reshape(-1, 3))
    if x1 + strip <= w:
        samples.append(arr[ym0:ym1, x1:x1 + strip].reshape(-1, 3))
    if samples:
        px = np.concatenate(samples)
        if px.size:
            return _mode_color(px)
    # Fallback (box spans almost the full width): sample inside the box.
    x0, x1 = max(0, x0), min(w, x1)
    y0, y1 = max(0, y0), min(h, y1)
    if x1 <= x0 or y1 <= y0:
        return (128.0, 128.0, 128.0)
    return _mode_color(arr[y0:y1, x0:x1].reshape(-1, 3))


def in_bubble(arr: np.ndarray, b: "Box") -> bool:
    """Is this text inside a chat bubble? A bubble's colour differs from the screen edges on BOTH sides
    of its row, whereas header bars, status bars and plain text match the edge colour."""
    h, w, _ = arr.shape
    y0, y1 = max(0, int(b.y0)), min(h, int(b.y1))
    if y1 <= y0 or w < 8:
        return False
    left = np.median(arr[y0:y1, :3].reshape(-1, 3), axis=0)
    right = np.median(arr[y0:y1, w - 3:].reshape(-1, 3), axis=0)
    return color_dist(b.color, left) > COLOR_SAME and color_dist(b.color, right) > COLOR_SAME


def _is_saturated(color) -> bool:
    """Bright, colourful bubble background (blue/green/purple) vs grey/black UI chrome."""
    r, g, b_ = (float(c) / 255.0 for c in color[:3])
    _, s, v = colorsys.rgb_to_hsv(r, g, b_)
    return s > 0.30 and v > 0.30


def _luma_stats(arr: np.ndarray, b: "Box") -> Tuple[float, float, float]:
    """Return (p5, p95, bright_fraction) of luminance inside a text box."""
    h, w, _ = arr.shape
    x0, y0 = max(0, int(b.x0)), max(0, int(b.y0))
    x1, y1 = min(w, int(np.ceil(b.x1))), min(h, int(np.ceil(b.y1)))
    if x1 <= x0 or y1 <= y0:
        return 0.0, 255.0, 0.0
    reg = arr[y0:y1, x0:x1].reshape(-1, 3).astype(float)
    lum = reg @ np.array([0.299, 0.587, 0.114])
    p5, p95 = np.percentile(lum, [5, 95])
    return float(p5), float(p95), float((lum > 200).mean())


def is_faded_text(arr: np.ndarray, b: "Box") -> bool:
    """Low-contrast text: translucent header bleed-through, input-bar placeholder overlay,
    or other faded chrome. Normal message text is high-contrast; saturated bubbles
    (blue/green) keep a lower luminance delta but are real messages."""
    if _is_saturated(b.color):
        return False
    p5, p95, bright = _luma_stats(arr, b)
    contrast = p95 - p5
    return contrast < 185 or (p95 < 235 and bright < 0.10)


# OCR-garbled or merged input-bar placeholders ("iMessage", "JiMessage ...",
# "type a message") that can pick up nearby bubble text. Only applied near the
# bottom of the screen.
PLACEHOLDER_HINT = re.compile(
    r"(?:i\s*message|type\s+(?:a\s+|to\s+)?(?:message|text)|send\s+(?:a\s+)?message|text\s+message)",
    re.I,
)


def has_status_bar(boxes: List[Box], width: int, height: int) -> bool:
    """Detect a phone status bar (clock top-left, battery digits top-right)."""
    for b in boxes:
        if b.cy >= 0.06 * height:
            continue
        t = b.text.strip()
        if TIME_ONLY.match(t):
            return True
        if b.x0 > 0.70 * width and re.fullmatch(r"\d{1,3}\s*%?", t):
            return True
    return False


TIME_ONLY = re.compile(
    r"^\W*(?:\d{1,2}\s*:\s*\d{2}\s*(?:[ap]\.?m\.?)?|\d{1,2}\s*\.\s*\d{2}\s*[ap]\.?m\.?)(?:\s*[vV√✓✔/\\|]{1,3})?\W*$",
    re.I,
)
# trailing "10:42 PM" plus the OCR garbage WhatsApp's double tick turns into ("vv", "√", ...)
TRAILING_TIME = re.compile(
    r"\s*(?:\d{1,2}\s*:\s*\d{2}\s*(?:[ap]\.?m\.?)?|\d{1,2}\s*\.\s*\d{2}\s*[ap]\.?m\.?)(?:\s*[vV√✓✔/\\|]{1,3})?\s*$",
    re.I,
)
TICK_ONLY = re.compile(r"^(?:[✓✔√]{1,3}|[vV]{2})$")
# Only true OCR/UI artifacts are discarded here. Emoji, hearts, punctuation and
# other meaningful symbols are kept: the tone classifier uses them as signals.
STRAY_SYMBOLS = re.compile(r"[\ufffd©®™°¬¦§¶•◦■□▪▫▲▼◆◇★☆✓✔√✕✖✗✘]+")
EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"   # emoticons, pictographs, transport, flags, supplemental
    "\u2600-\u27BF"           # misc symbols + dingbats (❤, ✨, ☀, ...)
    "\u2B00-\u2BFF"           # stars / arrows used as emoji
    "\u2300-\u23FF"           # watch, hourglass, ...
    "\u2190-\u21FF"           # arrows that appear in emoji sequences
    "\u203C\u2049\u2122\u2139\u24C2\u3030\u303D\u3297\u3299"
    "\uFE0F\u200D\u20E3"      # variation selector, ZWJ, keycap
    "]+"
)


def has_emoji(text: str) -> bool:
    return bool(EMOJI_RE.search(text or ""))


_PRONOUN_I_VERB = (
    r"(?:am|was|were|is|are|have|has|had|do|does|did|don'?t|didn'?t|doesn'?t|"
    r"can'?t|won'?t|wouldn'?t|shouldn'?t|couldn'?t|ain'?t|wasn'?t|haven'?t|hadn'?t|"
    r"can|could|will|would|should|may|might|must|think|thought|know|knew|feel|felt|"
    r"want|wanted|need|needed|love|loved|hate|hated|like|liked|said|say|tell|told|"
    r"guess|mean|meant|just|really|literally|honestly|actually|never|always|already|"
    r"still|also|believe|hope|wish|tried|try|went|got|get|miss|remember|forgot|"
    r"understand|agree|promise|swear|keep|kept|appreciate|apologize|apologise|"
    r"screwed|fucked|messed)\b"
)
_PRONOUN_I_CONTRACTION = r"'(?:m|ve|ll|d)\b"
_PRONOUN_I_PRE = r"(?:^|[\s(\[{,;:.!?\"'])"
_MARKER = r"[/\[\]|]"


def _bracket_is_literal(text: str, start: int, end: int) -> bool:
    """Avoid rewriting genuine bracket pairs such as '[like]' or '[like this]'."""
    marker = text[start:end]
    if marker == "[":
        return "]" in text[end:]
    if marker == "]":
        before = text[:start]
        last_open = before.rfind("[")
        last_close = before.rfind("]")
        return last_open > last_close
    return False


def normalize_pronoun_i(text: str) -> str:
    """Recover capital 'I' that OCR misread as '/', ']', '[' (or '|').

    Only converts a marker when it is in an unmistakable pronoun position:
      * immediately before a contraction ('/m', "]ll") -> I'm / I'll
      * immediately before a common pronoun-I verb (standalone or glued)
      * at the end of a clause after a conjunction ("and /" -> "and I")
    Literal slashes/URLs, '/s', fractions, emoji, and real bracket pairs are
    left untouched.
    """
    if not re.search(r"[/\[\]|]", text):
        return text

    def contraction_repl(m: re.Match) -> str:
        return f"{m.group('pre')}I{m.group('ap')}"

    def standalone_repl(m: re.Match) -> str:
        start, end = m.span("marker")
        if _bracket_is_literal(text, start, end):
            return m.group(0)
        return f"{m.group('pre')}I"

    def glued_repl(m: re.Match) -> str:
        start, end = m.span("marker")
        if _bracket_is_literal(text, start, end):
            return m.group(0)
        return f"{m.group('pre')}I "

    def conjunction_repl(m: re.Match) -> str:
        return f"{m.group('pre')}{m.group('conj')}{m.group('space')}I"

    # '/m, ]ll, [d ...' -> I'm, I'll, I'd
    text = re.sub(
        rf"(?P<pre>{_PRONOUN_I_PRE})(?P<marker>{_MARKER})(?P<ap>{_PRONOUN_I_CONTRACTION})",
        contraction_repl, text, flags=re.I,
    )
    # OCR may also drop the apostrophe: "]ll", "/ve", "[d", "]/m"
    text = re.sub(
        rf"(?P<pre>{_PRONOUN_I_PRE})(?P<marker>{_MARKER})(?P<ap>ll|ve|d|m)\b",
        lambda m: f"{m.group('pre')}I'{m.group('ap')}",
        text, flags=re.I,
    )
    # standalone marker before a pronoun-I verb: "/ think", "and ] don't"
    text = re.sub(
        rf"(?P<pre>{_PRONOUN_I_PRE})(?P<marker>{_MARKER})(?=\s+{_PRONOUN_I_VERB})",
        standalone_repl, text, flags=re.I,
    )
    # glued marker before a verb: "[think", "/don't", "|said"
    text = re.sub(
        rf"(?P<pre>{_PRONOUN_I_PRE})(?P<marker>{_MARKER})(?={_PRONOUN_I_VERB})",
        glued_repl, text, flags=re.I,
    )
    # pronoun I at the end of a clause after a conjunction: "and /" -> "and I"
    text = re.sub(
        r"(?P<pre>^|\s+)(?P<conj>and|but|so|because|then|that|than|as|if|when|while|until|since)"
        r"(?P<space>\s+)[/\[\]](?=\s*(?:$|[.,!?;:]))",
        conjunction_repl, text, flags=re.I,
    )
    return text


def clean_text(text: str) -> str:
    """Remove OCR/UI artifacts while preserving emoji and meaningful symbols."""
    text = STRAY_SYMBOLS.sub(" ", text)
    text = re.sub(r"(?:^\s*[|\\]+\s*|\s*[|\\]+\s*$)", " ", text)
    text = normalize_pronoun_i(text)
    # EasyOCR frequently glues the pronoun "I" to the next word ("Ithink",
    # "Idon't"). Only split before common verbs/contractions so proper nouns
    # like "Instagram" are left alone.
    text = re.sub(
        r"\bI(?=(?:don'?t|feel|think|know|could|would|should|really|want|"
        r"said|told|hate|love|mean|guess|just|need|have|am|can|will|did|do)\b)",
        "I ",
        text,
    )
    return " ".join(text.split())


# ---------- OCR ----------
def run_ocr(img: Image.Image) -> List[Box]:
    img = img.convert("RGB")
    scale = 2 if img.width < UPSCALE_BELOW else 1
    work = img.resize((img.width * scale, img.height * scale), Image.LANCZOS) if scale > 1 else img
    arr = np.array(img)

    boxes = []
    for points, text, conf in get_reader().readtext(np.array(work)):
        text = text.strip()
        if not text or conf < MIN_CONF:
            continue
        xs = [p[0] / scale for p in points]
        ys = [p[1] / scale for p in points]
        b = Box(float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)), text, float(conf))
        b.color = bg_color(arr, b.x0, b.y0, b.x1, b.y1)
        boxes.append(b)
    return boxes


# ---------- side / app detection ----------
def classify_side(obj, width: int) -> str:
    """By alignment: far from the left edge = right-aligned bubble, and vice versa."""
    diff = obj.x0 - (width - obj.x1)
    tol = SIDE_TOLERANCE * width
    if diff > tol:
        return "right"
    if diff < -tol:
        return "left"
    return "unknown"


def detect_app(boxes: List[Box], width: int, height: int) -> str:
    """Guess the app from keywords on screen and the colour of the sent bubbles."""
    text = " ".join(b.text.lower() for b in boxes)
    scores = {app: 0 for app in profiles.APP_KEYWORDS}
    for app, patterns in profiles.APP_KEYWORDS.items():
        for p in patterns:
            if re.search(p, text):
                scores[app] += 2

    cols = [b.color for b in boxes
            if 0.10 * height < b.cy < 0.92 * height and classify_side(b, width) == "right"]
    if cols:
        r, g, b_ = (np.median(cols, axis=0) / 255.0)
        h, s, v = colorsys.rgb_to_hsv(r, g, b_)
        hue = h * 360
        if s > 0.25 and v > 0.25:
            if 95 <= hue <= 175:
                scores["whatsapp"] += 3          # green bubbles
            elif 195 <= hue <= 232:
                scores["imessage"] += 3          # blue bubbles (SMS apps are blue too, keywords decide)
                scores["sms"] += 1
            elif 233 <= hue <= 310:
                scores["instagram"] += 3         # purple / violet bubbles

    best = max(scores, key=scores.get)
    return best if scores[best] >= 2 else "generic"


# ---------- layout analysis ----------
def build_lines(boxes: List[Box]) -> List[Line]:
    """Merge boxes that sit on the same row into one line."""
    lines: List[Line] = []
    for b in sorted(boxes, key=lambda b: b.cy):
        if lines and abs(b.cy - lines[-1].cy) < 0.5 * max(b.h, lines[-1].h):
            lines[-1].boxes.append(b)
        else:
            lines.append(Line([b]))
    return lines


def _bubble_span(arr: np.ndarray, line: Line) -> Tuple[float, float]:
    """Return horizontal bounds of the enclosing bubble (if any), falling back to text bounds.
    Prevents inline stripped timestamps or trailing emojis from making a bubble look centered."""
    h, w, _ = arr.shape
    cy = max(0, min(h - 1, int(line.cy)))
    if not any(in_bubble(arr, b) for b in line.boxes):
        return line.x0, line.x1
    ref = line.color
    bx0, bx1 = int(line.x0), int(line.x1)
    while bx0 > 0 and color_dist(arr[cy, bx0 - 1], ref) <= COLOR_SAME:
        bx0 -= 1
    while bx1 < w - 1 and color_dist(arr[cy, bx1 + 1], ref) <= COLOR_SAME:
        bx1 += 1
    return float(bx0), float(bx1)


def is_centered(line: Line, width: int, arr: Optional[np.ndarray] = None) -> bool:
    x0, x1 = _bubble_span(arr, line) if arr is not None else (line.x0, line.x1)
    imbalance = abs(x0 - (width - x1))
    return imbalance < CENTER_BALANCE * width and (x1 - x0) < CENTER_MAX_WIDTH * width


def assign_sides(lines: List[Line], width: int, arr: Optional[np.ndarray] = None) -> dict:
    """Decide left/right for every line. Returns info about whether colour could be used."""
    n = len(lines)
    for l in lines:
        # Classify using the whole bubble span when possible: a wrapped short line
        # (or one partly covered by a scribble) can look left-aligned even though
        # its right-side bubble hugs the right edge.
        if arr is not None:
            x0, x1 = _bubble_span(arr, l)
            span = type("Span", (), {"x0": x0, "x1": x1})()
            l.side = classify_side(span, width)
        else:
            l.side = classify_side(l, width)
        l.source = "alignment" if l.side != "unknown" else ""

    # A short wrapped line inside a multi-line bubble can look centered on its own;
    # check alignment at the whole-bubble level so those lines stay "alignment"-confident.
    if arr is not None and lines:
        for cluster in _cluster_bubbles(lines, arr, width):
            if len(cluster) > 1:
                span = type("Span", (), {
                    "x0": min(l.x0 for l in cluster),
                    "x1": max(l.x1 for l in cluster),
                })()
                bubble_side = classify_side(span, width)
                if bubble_side != "unknown":
                    for l in cluster:
                        l.side = bubble_side
                        l.source = "alignment"

    confident = [l.side for l in lines]          # what alignment decided

    lefts = [l for l in lines if l.side == "left"]
    rights = [l for l in lines if l.side == "right"]

    # Is colour informative? Only if the two sides really have different colours.
    use_color, lc, rc = False, None, None
    if lefts and rights:
        lc = np.median([l.color for l in lefts], axis=0)
        rc = np.median([l.color for l in rights], axis=0)
        use_color = color_dist(lc, rc) >= COLOR_SEPARATION

    left_ref = median(l.x0 for l in lefts) if lefts else None     # typical left bubble edge
    right_ref = median(l.x1 for l in rights) if rights else None  # typical right bubble edge

    for i, l in enumerate(lines):
        if confident[i] != "unknown":
            continue

        # b) colour (only when the sides actually differ in colour)
        if use_color:
            dl, dr = color_dist(l.color, lc), color_dist(l.color, rc)
            if min(dl, dr) < COLOR_SAME * 1.5 and abs(dl - dr) > 15:
                l.side, l.source = ("left" if dl < dr else "right"), "color"
                continue

        # c) a confident neighbouring line of the same bubble
        votes = []
        for j in (i - 1, i + 1):
            if 0 <= j < n and confident[j] != "unknown":
                gap = (l.y0 - lines[j].y1) if j < i else (lines[j].y0 - l.y1)
                if gap < LINE_GAP_RATIO * l.h:
                    votes.append(confident[j])
        if votes and len(set(votes)) == 1:
            l.side, l.source = votes[0], "neighbor"
            continue

        # d) which bubble edge does it line up with?
        if left_ref is not None and right_ref is not None:
            l.side = "left" if abs(l.x0 - left_ref) <= abs(l.x1 - right_ref) else "right"
            l.source = "edge"
        else:
            l.side, l.source = "left", "default"

    return {"color_used": use_color}


def boundary_between(arr: np.ndarray, a: Line, b: Line) -> bool:
    """Pixel probe: is there a bubble gap (screen background) between line a and the line below it?

    Compare the probe row with the screen edge colour rather than only with the
    bubble colour: a translucent input bar or overlay sitting between two lines
    of the same bubble is NOT a bubble gap.
    """
    gap = b.y0 - a.y1
    if gap < 6:
        return False
    xl, xr = int(max(a.x0, b.x0)), int(min(a.x1, b.x1))
    if xr - xl < 10:
        xl, xr = int(min(a.x0, b.x0)), int(max(a.x1, b.x1))
    mid = int((a.y1 + b.y0) / 2)
    H, W, _ = arr.shape
    xl, xr = max(0, xl), min(W, xr)
    if xr <= xl:
        return False
    y_lo = max(0, int(a.y1) + 1, mid - 3)
    y_hi = min(H, int(b.y0), mid + 4)
    if y_hi <= y_lo:
        y_lo, y_hi = max(0, mid - 2), min(H, mid + 3)
    ref = a.color
    ref_b = b.color
    for y in range(y_lo, y_hi):
        row = np.median(arr[y, xl:xr], axis=0)
        edge = np.median(np.concatenate([arr[y, :3], arr[y, max(0, W - 3):]]), axis=0)
        # Screen background is close to the screen edge colour and clearly
        # different from both bubbles. If the row is an overlay (input bar,
        # header blur) it differs from the edge too, so this stays False.
        edge_gap = color_dist(edge, ref)
        tol = max(BOUNDARY_DIFF, 0.45 * edge_gap)
        if (
            color_dist(row, ref) > BOUNDARY_DIFF
            and color_dist(row, ref_b) > BOUNDARY_DIFF
            and color_dist(row, edge) <= tol
            and color_dist(row, ref) > color_dist(row, edge)
        ):
            return True
    return False


def _same_bubble(arr: np.ndarray, a: Line, b: Line, med_h: float, width: int) -> bool:
    """True when two consecutive lines sit inside the same physical chat bubble."""
    if color_dist(a.color, b.color) >= COLOR_SAME:
        return False
    if (b.y0 - a.y1) >= LINE_GAP_RATIO * med_h:
        return False
    if boundary_between(arr, a, b):
        return False
    if min(a.x1, b.x1) <= max(a.x0, b.x0):
        return False
    return abs(a.x0 - b.x0) < 0.08 * width or abs(a.x1 - b.x1) < 0.08 * width


def _cluster_bubbles(lines: List[Line], arr: np.ndarray, width: int) -> List[List[Line]]:
    if not lines:
        return []
    med_h = median(l.h for l in lines)
    clusters: List[List[Line]] = []
    for l in lines:
        if clusters and _same_bubble(arr, clusters[-1][-1], l, med_h, width):
            clusters[-1].append(l)
        else:
            clusters.append([l])
    return clusters


def group_messages(lines: List[Line], arr: np.ndarray) -> List[List[Line]]:
    if not lines:
        return []
    med_h = median(l.h for l in lines)
    groups: List[List[Line]] = []
    for l in lines:
        if groups:
            prev = groups[-1][-1]
            gap = l.y0 - prev.y1
            # Same side + same bubble colour. The gap between lines of one
            # bubble can be up to ~2 line-heights when a translucent input bar
            # overlaps the bubble; boundary_between suppresses that false split
            # because the overlay isn't screen background.
            if (
                prev.side == l.side
                and color_dist(prev.color, l.color) < COLOR_SAME
                and gap < LINE_GAP_RATIO * 2 * med_h
                and not boundary_between(arr, prev, l)
            ):
                groups[-1].append(l)
                continue
        groups.append([l])
    return groups


# ---------- public functions ----------
def extract_image(img: Image.Image, app: str = "auto", boxes: Optional[List[Box]] = None):
    """Process one screenshot. Returns messages, stats and debug info."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    arr = np.array(img)
    height, width = arr.shape[:2]

    if boxes is None:
        boxes = run_ocr(img)
    app_used = detect_app(boxes, width, height) if app == "auto" else app
    prof = profiles.get_profile(app_used)
    time_marks = timestamps.extract_timestamps(boxes, width, height)

    status_bar = has_status_bar(boxes, width, height)
    header_hard = 0.10 * height if status_bar else 0.0
    # Placeholder/input-bar overlay boxes (faded or matching the placeholder
    # keyword) sit in the bottom zone. Drop them, and drop other boxes whose
    # vertical centre falls inside their band (bubble fragments behind the bar).
    input_boxes = [
        b for b in boxes
        if b.cy > 0.82 * height and (
            is_faded_text(arr, b)
            or PLACEHOLDER_HINT.search(b.text)
        )
    ]
    input_ids = {id(b) for b in input_boxes}

    kept, dropped = [], []
    for b in boxes:
        in_chrome_zone = b.cy < height * prof.top_crop or b.cy > height * (1 - prof.bottom_crop)
        faded = is_faded_text(arr, b)
        is_input_box = id(b) in input_ids
        hidden_by_input = b.cy > 0.80 * height and any(
            f.y0 - 2 <= b.cy <= f.y1 + 2 for f in input_boxes
        )
        # The crop zone only removes chrome-looking text; real bubbles inside it
        # (bright text in a coloured/solid bubble) are preserved.
        outside = in_chrome_zone and not in_bubble(arr, b) and not _is_saturated(b.color)
        cleaned = clean_text(b.text)
        if (
            b.cy < header_hard
            or is_input_box
            or hidden_by_input
            or (b.cy < 0.20 * height and faded)
            or (b.cy > 0.86 * height and faded)
            or outside
            or TIME_ONLY.match(b.text)
            or TICK_ONLY.match(b.text.strip())
            or prof.is_noise(b.text)
            or prof.is_noise(cleaned)
            or not cleaned
        ):
            dropped.append(b)
        else:
            b.text = cleaned
            kept.append(b)

    lines = build_lines(kept)
    # Only drop centered chrome when the entire bubble cluster is centered,
    # so a short wrapped last line inside a multi-line right bubble is preserved.
    kept_lines, chrome = [], []
    for cluster in _cluster_bubbles(lines, arr, width):
        if all(is_centered(l, width, arr) for l in cluster):
            chrome.extend(cluster)
        else:
            kept_lines.extend(cluster)
    lines = kept_lines
    dropped.extend(b for l in chrome for b in l.boxes)

    info = assign_sides(lines, width, arr)

    messages = []
    for g in group_messages(lines, arr):
        text = clean_text(TRAILING_TIME.sub("", " ".join(l.text for l in g)))
        if text:
            messages.append({
                "side": g[0].side,
                "text": text,
                "uncertain": any(l.source != "alignment" for l in g),
            })

    stats = {
        "app": app_used,
        "boxes_found": len(boxes),
        "boxes_used": len(kept),
        "color_used_for_sides": info["color_used"],
        "avg_confidence": round(sum(b.conf for b in boxes) / len(boxes), 3) if boxes else 0.0,
    }
    return {
        "messages": messages,
        "stats": stats,
        "lines": lines,
        "dropped": dropped,
        "timestamps": time_marks,
    }


def _norm_overlap_text(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


STITCH_WINDOW = 30              # how many trailing/first messages may overlap
STITCH_MIN_SIMILARITY = 0.62    # fuzzy match threshold (tolerates OCR drift between shots)
STITCH_SINGLE_ANCHOR_CHARS = 12 # a lone overlap message must be this long to be trusted
STITCH_SINGLE_SIMILARITY = 0.68 # ... and at least this similar
STITCH_FRAGMENT_SIMILARITY = 0.58  # boundary fragments that belong to an overlapping bubble


@functools.lru_cache(maxsize=8192)
def _partial_similarity(short: str, long: str) -> float:
    """Best fuzzy similarity of `short` against any same-length window of `long`.

    A message at the edge of one screenshot is often cut off (or starts partway
    through the bubble) in the next screenshot. Full-string SequenceMatcher
    ratio collapses for a 60-char prefix inside a 300-char bubble, so align the
    shorter text to candidate windows suggested by the longest matching blocks.
    """
    if not short or not long:
        return 0.0
    if short == long:
        return 1.0
    sm = SequenceMatcher(None, short, long, autojunk=False)
    blocks = [bl for bl in sm.get_matching_blocks() if bl.size]
    if not blocks:
        return 0.0
    matched = sum(bl.size for bl in blocks)
    full = 2.0 * matched / (len(short) + len(long))
    # A window ratio cannot beat the fraction of the shorter text that matched;
    # skip expensive re-alignments for obviously unrelated pairs.
    if matched < 0.52 * len(short):
        return full
    max_start = max(0, len(long) - len(short))
    starts = {0, max_start}
    for bl in sorted(blocks, key=lambda x: x.size, reverse=True)[:4]:
        st = max(0, min(max_start, bl.b - bl.a))
        starts.add(st)
        for delta in (-3, 3):
            starts.add(max(0, min(max_start, st + delta)))
    best = full
    for st in starts:
        window = long[st:st + len(short)]
        if window:
            best = max(best, SequenceMatcher(None, short, window, autojunk=False).ratio())
    return best


def _overlap_similarity(a: dict, b: dict) -> float:
    if a["speaker"] != b["speaker"]:
        return 0.0
    ta, tb = _norm_overlap_text(a["text"]), _norm_overlap_text(b["text"])
    if not ta or not tb:
        return 0.0
    if ta == tb:
        return 1.0
    if ta in tb or tb in ta:
        # Exact containment after normalisation (even a fragment inside a much
        # longer bubble) is a strong match.
        return 1.0
    short, long = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    full = SequenceMatcher(None, ta, tb, autojunk=False).ratio()
    return max(full, _partial_similarity(short, long))


def _same_overlap_msg(a: dict, b: dict) -> bool:
    if a["speaker"] != b["speaker"]:
        return False
    ta, tb = _norm_overlap_text(a["text"]), _norm_overlap_text(b["text"])
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    if min(len(ta), len(tb)) >= 8:
        return _overlap_similarity(a, b) >= 0.78
    return False


def _match_score(a: dict, b: dict, sim: Optional[float] = None) -> float:
    """Substitution score for the stitch alignment; <=0 means the pair should not match."""
    if sim is None:
        sim = _overlap_similarity(a, b)
    if sim < STITCH_MIN_SIMILARITY:
        return -1.2
    ta, tb = _norm_overlap_text(a["text"]), _norm_overlap_text(b["text"])
    anchor = min(len(ta), len(tb))
    score = 2.0 + sim
    if anchor >= STITCH_SINGLE_ANCHOR_CHARS:
        score += 1.5
    elif anchor >= 6:
        score += 0.5
    else:
        score -= 0.75   # "ok"/"k" alone is weak evidence of overlap
    return score


def _align_overlap(prev: List[dict], new: List[dict]) -> List[Tuple[int, int, float]]:
    """Fuzzy semi-local alignment of the tail of `prev` against the head of `new`.

    Returns matched (prev_index, new_index, similarity) pairs. Unlike a strict
    suffix/prefix check this survives an OCR-misread message between two anchors
    and lets a new screenshot start partway through the previous one.
    """
    if not prev or not new:
        return []
    p_off = max(0, len(prev) - STITCH_WINDOW)
    prev_tail = prev[p_off:]
    new_head = new[:STITCH_WINDOW]
    n, m = len(prev_tail), len(new_head)
    sims = [[_overlap_similarity(prev_tail[i], new_head[j]) for j in range(m)] for i in range(n)]
    gap = 1.0
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    choice = [[0] * (m + 1) for _ in range(n + 1)]  # 0 stop, 1 match, 2 del(prev), 3 ins(new)
    best, best_ij = 0.0, (0, 0)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            sim = sims[i - 1][j - 1]
            s = _match_score(prev_tail[i - 1], new_head[j - 1], sim)
            match = dp[i - 1][j - 1] + s
            delete = dp[i - 1][j] - gap
            insert = dp[i][j - 1] - gap
            val = max(0.0, match, delete, insert)
            dp[i][j] = val
            if val <= 0.0:
                choice[i][j] = 0
            elif val == match:
                choice[i][j] = 1
            elif val == delete:
                choice[i][j] = 2
            else:
                choice[i][j] = 3
            if val > best:
                best, best_ij = val, (i, j)

    i, j = best_ij
    pairs: List[Tuple[int, int, float]] = []
    while i > 0 and j > 0 and dp[i][j] > 0:
        c = choice[i][j]
        if c == 1:
            sim = sims[i - 1][j - 1]
            if sim >= STITCH_MIN_SIMILARITY and _match_score(prev_tail[i - 1], new_head[j - 1], sim) > 0:
                pairs.append((p_off + i - 1, j - 1, sim))
            i, j = i - 1, j - 1
        elif c == 2:
            i -= 1
        elif c == 3:
            j -= 1
        else:
            break
    pairs.reverse()
    return pairs


def _find_overlap(prev: List[dict], new: List[dict]) -> dict:
    """Work out how much of `new` overlaps the end of `prev`.

    Returns consumed (number of leading new messages already in prev),
    matched_pairs, and whether there is a gap (no reliable overlap).
    """
    if not prev or not new:
        return {"consumed": 0, "matched_pairs": [], "gap": bool(prev and new)}
    pairs = _align_overlap(prev, new)
    if not pairs:
        return {"consumed": 0, "matched_pairs": [], "gap": True}
    if len(pairs) == 1:
        p_idx, n_idx, sim = pairs[0]
        ta = _norm_overlap_text(prev[p_idx]["text"])
        tb = _norm_overlap_text(new[n_idx]["text"])
        anchor = min(len(ta), len(tb))
        if (
            anchor < STITCH_SINGLE_ANCHOR_CHARS
            or sim < STITCH_SINGLE_SIMILARITY
            or (sim < 0.78 and anchor < 24)
        ):
            return {"consumed": 0, "matched_pairs": [], "gap": True}
    # Everything up to the last matched new message belongs to the overlap
    # (any unmatched message inside it is OCR drift, not a new message).
    consumed = max(n_idx for _, n_idx, _ in pairs) + 1
    return {"consumed": consumed, "matched_pairs": pairs, "gap": False}


def _overlap(prev, new):
    """Number of leading messages of `new` that overlap the end of `prev`."""
    return _find_overlap(prev, new)["consumed"]


_WORD_RE = re.compile(r"\S+")


def _word_tokens(text: str):
    """Non-empty lowercase alphanumeric tokens with their raw character spans."""
    tokens, spans = [], []
    for m in _WORD_RE.finditer(text):
        raw = m.group(0)
        tok = re.sub(r"[\W_]+", "", raw.lower())
        if tok:
            tokens.append(tok)
            spans.append((m.start(), m.end()))
    return tokens, spans


def _merge_overlap_text(old_text: str, new_text: str) -> str:
    """Combine two OCR readings of the same bubble, keeping the fuller text.

    OCR often truncates a bubble at the screen edge in one screenshot and shows
    the rest in the next. Word-level alignment can append the new tail (or
    prepend an old prefix) instead of throwing that text away.
    """
    old_text = " ".join(old_text.split())
    new_text = " ".join(new_text.split())
    na, nb = _norm_overlap_text(old_text), _norm_overlap_text(new_text)
    if not na:
        return new_text
    if not nb:
        return old_text
    if na == nb:
        return old_text if len(old_text) >= len(new_text) else new_text
    if na in nb:
        return new_text
    if nb in na:
        return old_text
    ta, sa = _word_tokens(old_text)
    tb, sb = _word_tokens(new_text)
    if not ta or not tb:
        return old_text if len(old_text) >= len(new_text) else new_text
    base_text, base_tokens, base_spans = old_text, ta, sa
    other_text, other_tokens, other_spans = new_text, tb, sb
    if len(tb) > len(ta):
        base_text, base_tokens, base_spans = new_text, tb, sb
        other_text, other_tokens, other_spans = old_text, ta, sa
    blocks = [bl for bl in SequenceMatcher(
        None, base_tokens, other_tokens, autojunk=False
    ).get_matching_blocks() if bl.size]
    if not blocks:
        return base_text if len(base_text) >= len(other_text) else other_text
    matched = sum(bl.size for bl in blocks)
    if matched < 0.5 * min(len(base_tokens), len(other_tokens)):
        return old_text if len(old_text) >= len(new_text) else new_text
    first, last = blocks[0], blocks[-1]
    # get_matching_blocks(): `a` indexes base_tokens, `b` indexes other_tokens.
    prefix_extra = ""
    suffix_extra = ""
    if first.a <= 1 and first.b > 0:
        prefix_extra = other_text[:other_spans[first.b - 1][1]].strip()
    if last.a + last.size >= len(base_tokens) - 1 and last.b + last.size < len(other_tokens):
        idx = last.b + last.size
        suffix_extra = other_text[other_spans[idx][0]:].strip()
    result = base_text
    if prefix_extra and not result.startswith(prefix_extra):
        result = prefix_extra + " " + result
    if suffix_extra and not result.endswith(suffix_extra):
        result = result + " " + suffix_extra
    return " ".join(result.split())


def _resolve_overlap(prev: List[dict], new: List[dict], overlap: dict):
    """Turn alignment pairs into text updates/removals for `prev`.

    Boundary bubbles are sometimes split into two OCR fragments in one
    screenshot and kept whole in the next (or vice versa). Group all adjacent
    fragments that refer to the same overlapping bubble, keep one slot in the
    conversation, and merge the fuller reading into it.
    """
    pairs = overlap.get("matched_pairs") or []
    if not pairs or overlap.get("gap"):
        return 0, {}, set(), []
    edges = {(p, n): sim for p, n, sim in pairs}
    matched_prev = {p for p, _ in edges}
    matched_new = {n for _, n in edges}
    # Expand fragments around directly matched pairs (up to 2 neighbours).
    for p_idx, n_idx, _sim in list(pairs):
        for cand in range(max(0, p_idx - 2), min(len(prev), p_idx + 3)):
            if cand in matched_prev:
                continue
            if prev[cand]["speaker"] != new[n_idx]["speaker"]:
                continue
            sim = _overlap_similarity(prev[cand], new[n_idx])
            if sim >= STITCH_FRAGMENT_SIMILARITY:
                edges[(cand, n_idx)] = sim
                matched_prev.add(cand)
        for cand in range(max(0, n_idx - 2), min(len(new), n_idx + 3)):
            if cand in matched_new:
                continue
            if prev[p_idx]["speaker"] != new[cand]["speaker"]:
                continue
            sim = _overlap_similarity(prev[p_idx], new[cand])
            if sim >= STITCH_FRAGMENT_SIMILARITY:
                edges[(p_idx, cand)] = sim
                matched_new.add(cand)

    # Connected components in the bipartite fragment graph.
    adjacency = {}
    for (p_idx, n_idx) in edges:
        adjacency.setdefault(("p", p_idx), set()).add(("n", n_idx))
        adjacency.setdefault(("n", n_idx), set()).add(("p", p_idx))
    seen = set()
    updates = {}
    removals = set()
    consumed = max(n for _, n in edges) + 1
    for node in list(adjacency):
        if node in seen:
            continue
        stack = [node]
        seen.add(node)
        comp_prev, comp_new = [], []
        while stack:
            cur = stack.pop()
            if cur[0] == "p":
                comp_prev.append(cur[1])
            else:
                comp_new.append(cur[1])
            for nxt in adjacency[cur]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        if not comp_prev or not comp_new:
            continue
        comp_prev.sort()
        comp_new.sort()
        primary_prev = comp_prev[0]
        # Merge all readings of this message; start with the cleanest/fullest
        # new screenshot text then fold in the old screenshot's reading.
        new_text = new[comp_new[0]]["text"]
        for n_idx in comp_new[1:]:
            new_text = _merge_overlap_text(new_text, new[n_idx]["text"])
        merged = _merge_overlap_text(prev[primary_prev]["text"], new_text)
        old = prev[primary_prev]
        if merged != old["text"]:
            updates[primary_prev] = {
                "text": merged,
                "uncertain": bool(old.get("uncertain") or any(
                    new[n_idx].get("uncertain") for n_idx in comp_new
                )),
            }
        for p_idx in comp_prev:
            if p_idx != primary_prev:
                removals.add(p_idx)
    return consumed, updates, removals, pairs


def stitch_conversation(results: List[dict], left_name="Them", right_name="You"):
    """Stitch per-image extraction results (already in chronological order)."""
    conversation, per_image, stitch_notes = [], [], []
    for idx, res in enumerate(results):
        new = [
            {"speaker": right_name if m["side"] == "right" else left_name,
             "text": m["text"], "uncertain": m["uncertain"], "image_index": idx}
            for m in res["messages"]
        ]
        overlap = _find_overlap(conversation, new)
        consumed, updates, removals, pairs = _resolve_overlap(conversation, new, overlap)
        if not overlap.get("matched_pairs"):
            consumed = overlap["consumed"]
        gap = overlap["gap"]
        # Update overlapping messages in place with the fuller OCR reading.
        if updates:
            for p_idx, upd in updates.items():
                if p_idx in removals:
                    continue
                conversation[p_idx].update(upd)
        if removals:
            conversation = [
                m for i, m in enumerate(conversation) if i not in removals
            ]
        appended = new[consumed:]
        if gap and appended:
            appended[0] = {**appended[0], "gap_before": True}
            stitch_notes.append(
                f"Image {idx + 1} does not clearly overlap the previous screenshot; "
                "messages may be missing or duplicated there."
            )
        conversation.extend(appended)
        stats = dict(res["stats"])
        stats["stitch"] = {
            "overlap_messages": consumed,
            "matched_messages": len(pairs),
            "appended_messages": len(appended),
            "merged_messages": len(updates),
            "gap_before": bool(gap and appended),
        }
        per_image.append(stats)

    for i, m in enumerate(conversation, start=1):
        m["id"] = i

    speakers = list(dict.fromkeys(m["speaker"] for m in conversation))
    confs = [s["avg_confidence"] for s in per_image if s["boxes_found"]]
    avg_conf = round(sum(confs) / len(confs), 3) if confs else 0.0
    metadata = {
        "num_images": len(results),
        "num_messages": len(conversation),
        "uncertain_messages": sum(m["uncertain"] for m in conversation),
        "avg_ocr_confidence": avg_conf,
        "low_confidence": avg_conf < 0.6,
        "per_image": per_image,
        "stitch_warnings": stitch_notes,
    }
    return {"conversation": conversation, "speakers": speakers, "metadata": metadata}


def build_conversation(images: List[Image.Image], left_name="Them", right_name="You", app="auto"):
    """Process several screenshots (given in chronological order) into one conversation."""
    results = [extract_image(img, app) for img in images]
    return stitch_conversation(results, left_name, right_name)


def draw_debug(img: Image.Image, lines: List[Line], dropped: List[Box] = (), label: str = "") -> Image.Image:
    """blue = left speaker, green = right speaker, orange = side was a guess, red = ignored text."""
    out = img.convert("RGB").copy()
    d = ImageDraw.Draw(out)
    for b in dropped:
        d.rectangle([b.x0, b.y0, b.x1, b.y1], outline=(220, 0, 0), width=2)
    for l in lines:
        if l.source != "alignment":
            color = (255, 140, 0)
        else:
            color = (0, 120, 255) if l.side == "left" else (0, 180, 60)
        d.rectangle([l.x0, l.y0, l.x1, l.y1], outline=color, width=3)
    if label:
        d.text((10, 10), label, fill=(255, 0, 0))
    return out
