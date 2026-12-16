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
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from statistics import median
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageOps

import profiles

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

_reader = None


def get_reader():
    """Load EasyOCR once (the first call downloads the model, ~100 MB)."""
    global _reader
    if _reader is None:
        import easyocr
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
        return tuple(np.median([b.color for b in self.boxes], axis=0))


# ---------- small helpers ----------
def color_dist(a, b) -> float:
    return float(np.linalg.norm(np.array(a, dtype=float) - np.array(b, dtype=float)))


def bg_color(arr: np.ndarray, x0, y0, x1, y1):
    """Background colour behind a text box = the most common colour in it (text is the minority)."""
    h, w, _ = arr.shape
    x0, x1 = max(0, int(x0)), min(w, int(x1))
    y0, y1 = max(0, int(y0)), min(h, int(y1))
    if x1 <= x0 or y1 <= y0:
        return (128.0, 128.0, 128.0)
    px = arr[y0:y1, x0:x1].reshape(-1, 3).astype(int)
    q = px // 16
    keys = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    vals, counts = np.unique(keys, return_counts=True)
    mask = keys == vals[counts.argmax()]
    return tuple(float(v) for v in px[mask].mean(axis=0))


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
STRAY_SYMBOLS = re.compile(r"[\ufffd©®™°¬¦§¶•◦■□▪▫▲▼◆◇★☆✓✔✕✖✗✘]+")


def clean_text(text: str) -> str:
    """Remove stray symbol artifacts left behind when OCR misreads emojis or UI icons."""
    text = STRAY_SYMBOLS.sub(" ", text)
    text = re.sub(r"(?:^\s*[|\\]+\s*|\s*[|\\]+\s*$)", " ", text)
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
    """Pixel probe: is there a bubble gap (page background) between line a and the line below it?"""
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
    for y in range(y_lo, y_hi):
        if color_dist(np.median(arr[y, xl:xr], axis=0), ref) > BOUNDARY_DIFF:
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
            if (
                prev.side == l.side
                and color_dist(prev.color, l.color) < COLOR_SAME
                and (l.y0 - prev.y1) < LINE_GAP_RATIO * med_h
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

    kept, dropped = [], []
    for b in boxes:
        in_chrome_zone = b.cy < height * prof.top_crop or b.cy > height * (1 - prof.bottom_crop)
        # the crop zone only removes text that is NOT inside a bubble (screenshots may have no header at all)
        outside = in_chrome_zone and not in_bubble(arr, b)
        cleaned = clean_text(b.text)
        if (
            outside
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
    return {"messages": messages, "stats": stats, "lines": lines, "dropped": dropped}


def _norm_overlap_text(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def _same_overlap_msg(a: dict, b: dict) -> bool:
    if a["speaker"] != b["speaker"]:
        return False
    ta, tb = _norm_overlap_text(a["text"]), _norm_overlap_text(b["text"])
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    if min(len(ta), len(tb)) >= 8:
        return SequenceMatcher(None, ta, tb).ratio() >= 0.85
    return False


def _overlap(prev, new):
    """Largest k such that the last k messages of prev match the first k of new (overlapping screenshots)."""
    for k in range(min(len(prev), len(new)), 0, -1):
        if all(_same_overlap_msg(a, b) for a, b in zip(prev[-k:], new[:k])):
            return k
    return 0


def build_conversation(images: List[Image.Image], left_name="Them", right_name="You", app="auto"):
    """Process several screenshots (in chronological order) into one conversation."""
    conversation, per_image = [], []
    for idx, img in enumerate(images):
        res = extract_image(img, app)
        new = [
            {"speaker": right_name if m["side"] == "right" else left_name,
             "text": m["text"], "uncertain": m["uncertain"], "image_index": idx}
            for m in res["messages"]
        ]
        new = new[_overlap(conversation, new):]
        conversation.extend(new)
        per_image.append(res["stats"])

    for i, m in enumerate(conversation, start=1):
        m["id"] = i

    speakers = list(dict.fromkeys(m["speaker"] for m in conversation))
    confs = [s["avg_confidence"] for s in per_image if s["boxes_found"]]
    avg_conf = round(sum(confs) / len(confs), 3) if confs else 0.0
    metadata = {
        "num_images": len(images),
        "num_messages": len(conversation),
        "uncertain_messages": sum(m["uncertain"] for m in conversation),
        "avg_ocr_confidence": avg_conf,
        "low_confidence": avg_conf < 0.6,
        "per_image": per_image,
    }
    return {"conversation": conversation, "speakers": speakers, "metadata": metadata}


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
