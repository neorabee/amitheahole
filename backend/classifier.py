"""
classifier.py - multi-signal behaviour classifier that prepares chat text for an
"Am I the asshole" verdict generator.

It does NOT produce a verdict. It produces evidence: per-message signals with scores,
per-speaker totals, an escalation timeline, and highlights the verdict prompt can quote.

Signals
  1. Emotion      (SamLowe/roberta-base-go_emotions)  - playful / caring / angry context
  2. Toxicity     (unitary/toxic-bert)                - toxic, insult, threat, ...
  3. Tactics      (MoritzLaurer/deberta-v3-base-zeroshot-v2.0, multi_label=True)
                  - manipulation, gaslighting, dismissive, aggressive, unreasonable demand,
                    each scored independently and compared to a "healthy" anchor.
                    The NLI premise includes the other person's previous message.
  4. Rules        - boundaries, ALL CAPS, "you always/never", contextual stonewalling,
                    hostile dismissals, guilt-trip conditionals, windowed repeated insults,
                    evidence-based message bursts.

Output notes
  - `flags` holds HARD flags only. Weak signals (stonewalling, "you always/never",
    message bursts) live in `soft_signals` and never set `flagged` on their own.
  - `behavior` is None (and `nli_evaluated` False) when the tactics model was not run.
  - `reactive` is True when a flagged message directly answers a flagged message from the
    other speaker, which is the main context a verdict needs to avoid blaming the responder.
  - Messages in a non-Latin script are not scored by the (English-only) models.
"""
import re
import threading
import unicodedata
from collections import Counter
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

TOXIC_MODEL = "unitary/toxic-bert"
EMOTION_MODEL = "SamLowe/roberta-base-go_emotions"
ZEROSHOT_MODEL = "MoritzLaurer/deberta-v3-base-zeroshot-v2.0"

BATCH_SIZE = 16
MAX_CHARS = 1000           # hard character cap before tokenisation
CONTEXT_CHARS = 240        # how much of the other person's previous message goes into the NLI premise
# Context in the NLI premise made factual replies read as "dismissive" (the model judges the pair, not the
# message), so it is off by default. Turn on only after checking it against your labelled set.
USE_NLI_CONTEXT = False
REACTIVE_MIN_SCORE = 0.85  # a reply only counts as "reactive" to a flag this confident (or any high-severity one)

# Hypotheses are phrased as predicates so "The current message {}." reads as a sentence.
BEHAVIOR_QUERIES: Dict[str, str] = {
    "manipulation": "is trying to guilt-trip or emotionally manipulate the other person",
    "gaslighting": "is denying the other person's memory or feelings, or telling them they are imagining things",
    "dismissive": "is coldly dismissing or brushing off the other person",
    "aggressive": "is being hostile and aggressive toward the other person",
    "unreasonable demand": "is making a controlling or unreasonable demand",
}
HEALTHY_ANCHOR = "is calm, friendly, or setting a healthy boundary"
HYPOTHESIS_TEMPLATE = "The current message {}."
BEHAVIOR_LABELS = list(BEHAVIOR_QUERIES.keys())

# NOTE: all thresholds are untuned defaults. Label ~100-200 messages and run evaluate().
TOXIC_THRESHOLDS: Dict[str, float] = {
    "toxic": 0.55,
    "severe_toxic": 0.35,
    "insult": 0.50,
    "threat": 0.35,
    "obscene": 0.55,
    "identity_hate": 0.40,
}
IDENTITY_HATE_ALONE = 0.70        # identity_hate fires alone only above this; otherwise needs toxic/insult
PLAYFUL_INSULT_THRESHOLD = 0.95   # inside playful banter ("lol you nerd 😂") an insult must be near-certain

# multi_label=True => independent probabilities, so thresholds are higher than the old softmax ones.
BEHAVIOR_THRESHOLDS: Dict[str, float] = {
    "manipulation": 0.70,
    "gaslighting": 0.70,
    "dismissive": 0.70,
    "aggressive": 0.75,
    "unreasonable demand": 0.70,
}
BEHAVIOR_MARGIN = 0.10            # tactic must beat the healthy anchor by this much
PLAYFUL_NLI_ALLOWED = {"manipulation", "gaslighting", "dismissive"}  # passive-aggression hides behind "lol"
PLAYFUL_NLI_BOOST = 0.15

BURST_MIN_MESSAGES = 4
BURST_WINDOW_SECONDS = 600        # only enforced when timestamps are supplied
REPEAT_WINDOW = 10                # repeated insults must fall within this many messages
HIGHLIGHT_LIMIT = 8

# ----------------------------------------------------------------------------- regexes
# Input is normalised first (curly quotes -> straight), so these only need plain apostrophes.
YOU_ALWAYS_NEVER_RE = re.compile(
    r"\b(?:you(?:'re|\s+are)?\s+(?:always|never)|all\s+you\s+ever\s+(?:do|say|care)|"
    r"every\s+(?:single\s+)?(?:time\s+you|day|weekend|week|night|month))\b",
    re.I,
)
POSITIVE_ALWAYS_RE = re.compile(
    r"\byou(?:'re|\s+are)?\s+always\s+(?:so\s+)?(?:helpful|kind|sweet|funny|there|supportive|great|"
    r"amazing|awesome|nice|right|making me (?:laugh|smile))\b",
    re.I,
)
ALWAYS_STONEWALL_RE = re.compile(
    r"^(?:k+|whatever|idc|i\s+don'?t\s+care|don'?t\s+care|not\s+my\s+problem|"
    r"(?:i'?m|we'?re)\s+not\s+doing\s+this(?:\s+(?:rn|right\s+now))?)\W*$",
    re.I,
)
HOSTILE_DISMISSAL_RE = re.compile(
    r"^(?:shut\s+up|stfu|grow\s+up|get\s+over\s+it|cry\s+about\s+it|talk\s+to\s+the\s+hand|"
    r"none\s+of\s+your\s+business|who\s+asked)\W*$",
    re.I,
)
CONDESCENDING_DISMISSAL_RE = re.compile(
    r"\b(?:womp\s+womp|grow\s+up|act\s+your\s+age|not\s+that\s+deep|"
    r"not\s+my\s+problem|deal\s+with\s+it\s+yourself|"
    r"blowing\s+this\s+(?:way\s+)?out\s+of\s+proportion|"
    r"talk\s+to\s+your\s+therapist|"
    r"(?:done\s+being|stop\s+being)\s+(?:so\s+|too\s+)?(?:dramatic|sensitive|insecure|needy|emotional)|"
    r"(?:you(?:'re|\s+are)|ur)\s+(?:just\s+)?(?:so|too)\s+(?:sensitive|dramatic|insecure))\b",
    re.I,
)
ULTIMATUM_RE = re.compile(
    r"\b(?:if\s+(?:we(?:'re|\s+are)\s+(?:gonna|going\s+to)|you\s+want\s+to)\s+(?:continue|keep|stay\s+in)\s+(?:this|our)\s+relationship|"
    r"(?:right\s+now|today)\s+or\s+(?:else|we(?:'re|\s+are)\s+done|i(?:'m|\s+am)\s+done)|"
    r"(?:send|share)\s+(?:me\s+)?your\s+(?:live\s+)?location|take\s+a\s+photo\s+(?:of|to\s+prove))\b",
    re.I,
)
TERSE_STONEWALL_RE = re.compile(r"^(?:fine|ok|okay|sure|cool|whatev)\W*$", re.I)
CHOICE_QUESTION_RE = re.compile(r"\b(?:or|want|wanna|should\s+we|where|when|what\s+time|which)\b", re.I)
BOUNDARY_RE = re.compile(
    r"\b(?:please\s+don'?t\s+(?:talk|speak|yell|text|message)|"
    r"don'?t\s+(?:talk|speak)\s+to\s+me\s+like\s+that|"
    r"i\s+need(?:ed)?\s+(?:some\s+)?space|"
    r"leave\s+me\s+alone|"
    r"i'?m\s+not\s+comfortable|"
    r"stop\s+yelling\s+at\s+me|"
    r"let'?s\s+talk\s+(?:about\s+this\s+)?(?:tomorrow|later)|"
    r"i\s+need\s+a\s+(?:minute|moment|break)\s+to\s+calm\s+down|"
    r"different\s+ideas\s+of\s+respect|setting\s+a\s+boundary)\b",
    re.I,
)
GUILT_CONDITIONAL_RE = re.compile(r"\bif\s+you\s+(?:really\s+|actually\s+)?(?:loved|cared)\b", re.I)
PLAYFUL_EMOJI_RE = re.compile(r"[😂🤣😭😜😝🤭]")
CHALLENGED_JOKE_RE = re.compile(
    r'"[^"]+"|\b(?:tell\s+me\s+how|explain\s+how|what\'?s\s+the\s+joke|not\s+a\s+joke|not\s+funny)\b',
    re.I,
)
MILD_IDIOM_RE = re.compile(r"\b(?:hell|pissed|damn|crap|sucks)\b", re.I)
# Cues that keep a calm-sounding message from skipping the (slow) tactics model.
NLI_CUE_RE = re.compile(
    r"\b(?:or\s+(?:else|we(?:'re|\s+are)\s+done|i(?:'m|\s+am)\s+done)|"
    r"give\s+me|send\s+me|delete|block|not\s+my\s+problem|deal\s+with\s+it|"
    r"overreact(?:ing)?|imagining|your\s+fault|blame|shut\s+up|"
    r"that\s+never\s+happened|i\s+never\s+said|you(?:'re|\s+are)\s+(?:crazy|insane|dramatic|too\s+sensitive|being\s+dramatic)|"
    r"you\s+made\s+(?:that|it)\s+up|only\s+(?:asking|saying|doing\s+this)\s+because\s+i\s+care|"
    r"after\s+all\s+i(?:'ve)?\s+done|i\s+was\s+(?:just\s+)?joking|can'?t\s+you\s+take\s+a\s+joke|"
    r"why\s+aren'?t\s+you\s+answer|are\s+you\s+ignoring|pick\s+up\s+the\s+phone|answer\s+me)\b",
    re.I,
)
DEMAND_OR_CONFLICT_CUE_RE = NLI_CUE_RE  # backwards-compatible alias
YOU_RE = re.compile(r"\b(?:you|your|you're|youre|yourself|ur|u)\b", re.I)
NOISE_RE = re.compile(
    r"^\s*(?:delivered|seen|read|sent|typing\.*|today|yesterday|"
    r"\[?(?:image|photo|video|sticker|gif|audio|voice\s+message|attachment|deleted\s+message)\]?|"
    r"\d{1,2}[:.]\d{2}\s*(?:am|pm)?|\d{1,2}/\d{1,2}/\d{2,4}.*)\s*$",
    re.I,
)

# ----------------------------------------------------------------------------- flag taxonomy
SOFT_FLAGS = {"you_always_never", "stonewalling", "message_burst"}
HIGH_SEVERITY_FLAGS = {"threat", "severe_toxic", "identity_hate", "repeated_insults"}
FLAG_FAMILY: Dict[str, str] = {
    **{f: "hostility" for f in (
        "toxic", "severe_toxic", "insult", "obscene", "identity_hate", "threat",
        "aggressive", "all_caps", "repeated_insults",
    )},
    **{f: "manipulation" for f in ("manipulation", "gaslighting", "unreasonable demand")},
    "dismissive": "dismissal",
}
SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}

# ----------------------------------------------------------------------------- models
_toxic_pipe = None
_emotion_pipe = None
_zeroshot_pipe = None
_load_lock = threading.Lock()


def load_models() -> None:
    """Load the three Hugging Face pipelines once on CPU (thread-safe)."""
    global _toxic_pipe, _emotion_pipe, _zeroshot_pipe
    if _toxic_pipe is not None and _emotion_pipe is not None and _zeroshot_pipe is not None:
        return
    with _load_lock:
        from transformers import pipeline

        if _emotion_pipe is None:
            _emotion_pipe = pipeline("text-classification", model=EMOTION_MODEL, top_k=None, device=-1)
        if _toxic_pipe is None:
            _toxic_pipe = pipeline("text-classification", model=TOXIC_MODEL, top_k=None, device=-1)
        if _zeroshot_pipe is None:
            _zeroshot_pipe = pipeline("zero-shot-classification", model=ZEROSHOT_MODEL, device=-1)


# ----------------------------------------------------------------------------- text helpers
def _clean_text(raw: Any) -> str:
    """Normalise quotes/unicode, drop zero-width chars, and blank out chat-export noise."""
    if raw is None:
        return ""
    text = unicodedata.normalize("NFKC", str(raw))
    text = text.translate({0x2019: "'", 0x2018: "'", 0x201C: '"', 0x201D: '"', 0x200B: None, 0x200D: None, 0xFEFF: None})
    text = re.sub(r"\s+", " ", text).strip()
    return "" if NOISE_RE.match(text) else text


def _non_latin_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if not unicodedata.name(c, "").startswith("LATIN")) / len(letters)


def _is_all_caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 8:
        return False
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    caps_words = re.findall(r"\b[A-Z]{2,}\b", text)
    return upper_ratio >= 0.70 and len(caps_words) >= 2


def _parse_ts(msg: dict) -> Optional[float]:
    value = msg.get("timestamp")
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ----------------------------------------------------------------------------- scoring
def _score_pipe(pipe, texts: List[str], idxs: List[int]) -> List[Dict[str, float]]:
    """Run a multi-label text-classification pipe on texts[idxs]; others get {}."""
    out: List[Dict[str, float]] = [{} for _ in texts]
    if not idxs:
        return out
    raw = pipe(
        [texts[i][:MAX_CHARS] for i in idxs],
        truncation=True,
        max_length=256,
        function_to_apply="sigmoid",
        batch_size=BATCH_SIZE,
    )
    for i, item in zip(idxs, raw):
        scores = item if isinstance(item, list) else [item]
        out[i] = {e["label"]: round(float(e["score"]), 4) for e in scores}
    return out


def _score_emotions(texts: List[str], idxs: Optional[List[int]] = None) -> List[Dict[str, float]]:
    idxs = list(range(len(texts))) if idxs is None else idxs
    return _score_pipe(_emotion_pipe, texts, idxs)


def _score_toxicity(texts: List[str], idxs: Optional[List[int]] = None) -> List[Dict[str, float]]:
    idxs = list(range(len(texts))) if idxs is None else idxs
    return _score_pipe(_toxic_pipe, texts, idxs)


def _score_behavior(premises: Dict[int, str], n: int) -> List[Optional[Dict[str, float]]]:
    """Independent (multi_label) tactic scores. Messages not run stay None, never fake zeros."""
    results: List[Optional[Dict[str, float]]] = [None] * n
    if not premises:
        return results
    candidate_labels = list(BEHAVIOR_QUERIES.values()) + [HEALTHY_ANCHOR]
    query_to_key = {q: k for k, q in BEHAVIOR_QUERIES.items()}
    query_to_key[HEALTHY_ANCHOR] = "healthy_neutral"

    idxs = list(premises)
    outputs = _zeroshot_pipe(
        [premises[i] for i in idxs],
        candidate_labels=candidate_labels,
        hypothesis_template=HYPOTHESIS_TEMPLATE,
        multi_label=True,
        batch_size=BATCH_SIZE,
    )
    if isinstance(outputs, dict):
        outputs = [outputs]
    for i, out in zip(idxs, outputs):
        results[i] = {query_to_key[q]: round(float(s), 4) for q, s in zip(out["labels"], out["scores"])}
    return results


def _build_premise(text: str, reply_text: Optional[str]) -> str:
    text = text[:MAX_CHARS]
    if USE_NLI_CONTEXT and reply_text:
        return f"Other person's previous message: {reply_text[:CONTEXT_CHARS]}\nCurrent message: {text}"
    return text


# ----------------------------------------------------------------------------- flag logic
def _toxicity_flags(
    tox: Dict[str, float],
    is_playful: bool = False,
    text: str = "",
    emo: Optional[Dict[str, float]] = None,
) -> List[str]:
    flags = []
    anger = (emo or {}).get("anger", 0.0)
    harsh_tox_max = max((tox.get(k, 0.0) for k in ("insult", "threat", "severe_toxic", "identity_hate")), default=0.0)
    for lbl, thresh in TOXIC_THRESHOLDS.items():
        score = tox.get(lbl, 0.0)
        if is_playful and lbl in ("toxic", "obscene"):
            continue  # swearing as emphasis in banter
        if is_playful and lbl == "insult":
            thresh = PLAYFUL_INSULT_THRESHOLD
        if (
            lbl in ("toxic", "obscene")
            and harsh_tox_max < 0.35
            and anger < 0.35
            and text
            and MILD_IDIOM_RE.search(text)
            and (score < 0.92 or not YOU_RE.search(text))
        ):
            continue  # mild colloquial idioms ("dry as hell", "oh crap", "you'd be pissed") aren't hostile abuse
        if lbl == "identity_hate":
            corroborated = score >= thresh and (
                tox.get("toxic", 0.0) >= TOXIC_THRESHOLDS["toxic"]
                or tox.get("insult", 0.0) >= TOXIC_THRESHOLDS["insult"]
            )
            if score < IDENTITY_HATE_ALONE and not corroborated:
                continue  # toxic-bert over-fires on benign identity mentions
        elif score < thresh:
            continue
        flags.append(lbl)
    return flags


def _behavior_flags(beh: Optional[Dict[str, float]], is_playful: bool) -> List[str]:
    if not beh:
        return []
    healthy = beh.get("healthy_neutral", 0.0)
    flags = []
    for lbl, thresh in BEHAVIOR_THRESHOLDS.items():
        if is_playful:
            if lbl not in PLAYFUL_NLI_ALLOWED:
                continue
            thresh = min(0.99, thresh + PLAYFUL_NLI_BOOST)
        score = beh.get(lbl, 0.0)
        if score >= thresh and score >= healthy + BEHAVIOR_MARGIN:
            flags.append(lbl)
    return flags


def _classify_tone_context(text: str, emo: Dict[str, float], tox: Dict[str, float]) -> Tuple[bool, bool, bool]:
    """Return (is_playful, is_positive, is_boundary)."""
    anger = emo.get("anger", 0.0)
    annoyance = emo.get("annoyance", 0.0)
    disgust = emo.get("disgust", 0.0)
    amusement = emo.get("amusement", 0.0)
    positive_score = max(emo.get(k, 0.0) for k in ("caring", "gratitude", "joy", "admiration", "love"))
    guilt = bool(GUILT_CONDITIONAL_RE.search(text))
    challenged_joke = bool(CHALLENGED_JOKE_RE.search(text))

    is_severe = bool(set(_toxicity_flags(tox)) & {"threat", "severe_toxic", "identity_hate"})
    teasing_emoji = (
        bool(PLAYFUL_EMOJI_RE.search(text))
        and not YOU_RE.search(text)
        and annoyance < 0.20
        and tox.get("toxic", 0.0) < 0.20
    )
    is_playful = (
        (amusement >= 0.55 or teasing_emoji)
        and anger < 0.25
        and disgust < 0.25
        and not is_severe
        and not guilt
        and not challenged_joke
    )
    is_positive = (
        positive_score >= 0.55 and anger < 0.20 and disgust < 0.20
        and tox.get("toxic", 0.0) < 0.30 and not guilt
    )
    is_boundary = (
        bool(BOUNDARY_RE.search(text)) and tox.get("toxic", 0.0) < 0.30
        and anger < 0.35 and not guilt
    )
    return is_playful, is_positive, is_boundary


def _is_stonewall(stripped: str, reply_text: str, emo: Dict[str, float]) -> bool:
    prev = reply_text.strip()
    if ALWAYS_STONEWALL_RE.match(stripped):
        if len(prev) < 40:
            return False
        # "idc" to "where do you want to eat?" is an answer, not stonewalling.
        if prev.endswith("?") and len(prev) < 80 and CHOICE_QUESTION_RE.search(prev):
            return False
        return True
    if TERSE_STONEWALL_RE.match(stripped) and len(prev) >= 60:
        neg = emo.get("anger", 0.0) + emo.get("annoyance", 0.0) + emo.get("disapproval", 0.0)
        if neg >= 0.25:
            return True
        word = re.sub(r"\W", "", stripped).lower()
        return word in ("fine", "whatev") and emo.get("approval", 0.0) < 0.40
    return False


def _detect_message_rules(
    text: str,
    reply_text: Optional[str],
    emo: Dict[str, float],
    is_playful: bool,
    is_positive: bool,
    is_boundary: bool,
) -> List[str]:
    flags: List[str] = []
    calm = is_playful or is_positive or is_boundary
    if _is_all_caps(text) and not calm:
        flags.append("all_caps")
    if YOU_ALWAYS_NEVER_RE.search(text) and not POSITIVE_ALWAYS_RE.search(text) and not calm:
        flags.append("you_always_never")
    if GUILT_CONDITIONAL_RE.search(text):
        flags.append("manipulation")

    stripped = text.strip()
    if not (is_playful or is_positive or is_boundary):
        if HOSTILE_DISMISSAL_RE.match(stripped) or CONDESCENDING_DISMISSAL_RE.search(stripped):
            flags.append("dismissive")
        elif reply_text is not None and _is_stonewall(stripped, reply_text, emo):
            flags.append("stonewalling")
        if ULTIMATUM_RE.search(stripped):
            flags.append("unreasonable demand")
    return flags


def _determine_tone_and_severity(
    flags: List[str], emo: Dict[str, float], is_playful: bool, is_positive: bool, is_boundary: bool
) -> Tuple[str, str]:
    """`flags` contains hard AND soft flags."""
    if not flags:
        if is_playful:
            return "playful", "none"
        if is_boundary:
            return "boundary", "none"
        if is_positive:
            return "positive", "none"
        if emo.get("anger", 0.0) >= 0.35 or emo.get("annoyance", 0.0) >= 0.45:
            return "frustrated", "none"
        return "neutral", "none"

    fs = set(flags)
    hard = fs - SOFT_FLAGS
    families = {FLAG_FAMILY[f] for f in hard if f in FLAG_FAMILY}  # correlated flags count once
    if fs & HIGH_SEVERITY_FLAGS or len(families) >= 2:
        severity = "high"
    elif hard:
        severity = "medium"
    else:
        severity = "low"

    if "hostility" in families:
        tone = "hostile"
    elif "manipulation" in families:
        tone = "manipulative"
    elif "dismissal" in families or "stonewalling" in fs:
        tone = "dismissive"
    elif "you_always_never" in fs:
        tone = "critical"
    else:
        tone = "pressuring"
    return tone, severity


def _find_bursts(
    conversation: List[dict], texts: List[str], hard: List[bool]
) -> List[Tuple[int, int]]:
    """4+ consecutive messages from one speaker, only when there is evidence of pressure."""
    bursts: List[Tuple[int, int]] = []
    n = len(conversation)
    start = 0
    for i in range(1, n + 1):
        if i < n and conversation[i].get("speaker") == conversation[start].get("speaker"):
            continue
        if i - start >= BURST_MIN_MESSAGES:
            idxs = range(start, i)
            stamps = [_parse_ts(conversation[j]) for j in idxs]
            in_window = (
                True if any(s is None for s in stamps)
                else (max(stamps) - min(stamps)) <= BURST_WINDOW_SECONDS
            )
            n_hard = sum(1 for j in idxs if hard[j])
            n_questions = sum(1 for j in idxs if "?" in texts[j])
            demand = any(NLI_CUE_RE.search(texts[j]) for j in idxs)
            if in_window and (n_hard >= 2 or (n_questions >= 2 and (n_hard >= 1 or demand))):
                bursts.append((start, i - 1))
        start = i
    return bursts


# ----------------------------------------------------------------------------- main entry
def classify(conversation: List[dict]) -> dict:
    """
    Analyze a reconstructed conversation for toxic, manipulative, aggressive, or problematic patterns.

    Args:
        conversation: list of {"speaker": str, "text": str} with optional "id" and
                      optional "timestamp" (epoch seconds or ISO string).

    Returns:
        {
          "messages": [ {id, speaker, text, evaluated, nli_evaluated, flagged, flags, soft_signals,
                         flag_scores, tone, severity, reactive, reply_to, toxicity, behavior,
                         emotions, rule_flags, warnings} ... ],
          "speaker_totals": {speaker: {...counts, first_flagged_message_id...}},
          "escalation": {"first_flagged_speaker", "first_flagged_message_id"} | None,
          "bursts": [...], "highlights": [...], "warnings": [...], "summary": str,
        }
    """
    if not conversation:
        return {
            "messages": [], "speaker_totals": {}, "escalation": None, "bursts": [],
            "highlights": [], "warnings": [], "summary": "No messages to analyze.",
        }

    load_models()
    n = len(conversation)

    texts = [_clean_text(m.get("text")) for m in conversation]
    speakers = [m.get("speaker") or "Unknown" for m in conversation]
    ids = [m.get("id", i + 1) for i, m in enumerate(conversation)]
    non_latin = [bool(t) and _non_latin_ratio(t) > 0.5 for t in texts]
    model_idx = [i for i, t in enumerate(texts) if t and not non_latin[i]]

    # most recent non-empty message from a DIFFERENT speaker (what this message replies to)
    reply_idx: List[Optional[int]] = []
    for i in range(n):
        j = i - 1
        while j >= 0 and (speakers[j] == speakers[i] or not texts[j]):
            j -= 1
        reply_idx.append(j if j >= 0 else None)

    emo_list = _score_emotions(texts, model_idx)
    tox_list = _score_toxicity(texts, model_idx)

    # ---- decide who goes through the slow tactics model
    ctx: List[Tuple[bool, bool, bool]] = []
    premises: Dict[int, str] = {}
    for i in range(n):
        if i not in set(model_idx):
            ctx.append((False, False, False))
            continue
        emo, tox, text = emo_list[i], tox_list[i], texts[i]
        is_playful, is_positive, is_boundary = _classify_tone_context(text, emo, tox)
        ctx.append((is_playful, is_positive, is_boundary))

        neg = sum(emo.get(k, 0.0) for k in ("anger", "annoyance", "disapproval", "disgust", "sadness"))
        pure_neutral = (
            emo.get("neutral", 0.0) >= 0.85 and neg < 0.08
            and tox.get("toxic", 0.0) < 0.10 and not NLI_CUE_RE.search(text)
        )
        words = len(re.findall(r"[A-Za-z]+", text))
        # Positive and directed playful messages DO run (love-bombing / "lol" passive-aggression hide there);
        # trivial text, calm boundaries, plainly neutral updates, and undirected playful teasing are skipped.
        undirected_playful = is_playful and not YOU_RE.search(text) and not NLI_CUE_RE.search(text)
        if words >= 3 and not is_boundary and not pure_neutral and not undirected_playful:
            r = reply_idx[i]
            premises[i] = _build_premise(text, texts[r] if r is not None else None)
    beh_list = _score_behavior(premises, n)

    # ---- pass 1: per-message flags
    base_flags: List[List[str]] = []       # hard, model + rule
    rule_flags_list: List[List[str]] = []  # rule-derived, hard + soft
    scores_list: List[Dict[str, float]] = []
    directed_insult: List[bool] = []

    for i in range(n):
        text, emo, tox, beh = texts[i], emo_list[i], tox_list[i], beh_list[i]
        is_playful, is_positive, is_boundary = ctx[i]

        tox_flags = _toxicity_flags(tox, is_playful, text, emo) if i in model_idx else []
        beh_flags = _behavior_flags(beh, is_playful)

        if (
            not is_playful and not is_boundary and "aggressive" not in beh_flags
            and (
                (set(tox_flags) & {"toxic", "insult", "threat", "obscene"} and emo.get("anger", 0.0) >= 0.40)
                or emo.get("anger", 0.0) >= 0.78
            )
        ):
            beh_flags.append("aggressive")

        r = reply_idx[i]
        rule_flags = (
            _detect_message_rules(text, texts[r] if r is not None else None, emo, is_playful, is_positive, is_boundary)
            if text else []
        )

        scores: Dict[str, float] = {}
        for f in tox_flags:
            scores[f] = tox.get(f, 0.0)
        for f in beh_flags:
            scores[f] = (beh or {}).get(f, emo.get("anger", 0.0))
        for f in rule_flags:
            scores.setdefault(f, 1.0)

        base_flags.append(list(dict.fromkeys(tox_flags + beh_flags + [f for f in rule_flags if f not in SOFT_FLAGS])))
        rule_flags_list.append(rule_flags)
        scores_list.append(scores)
        directed_insult.append(
            not is_playful
            and (
                bool(set(tox_flags) & {"insult", "severe_toxic", "identity_hate"})
                or ("toxic" in tox_flags and bool(YOU_RE.search(text)))
            )
        )

    # ---- pass 2: cross-message rules
    by_speaker: Dict[str, List[int]] = {}
    for i in range(n):
        if directed_insult[i]:
            by_speaker.setdefault(speakers[i], []).append(i)
    for idxs in by_speaker.values():
        for i in idxs:
            if any(j != i and abs(j - i) <= REPEAT_WINDOW for j in idxs):
                for lst in (base_flags[i], rule_flags_list[i]):
                    if "repeated_insults" not in lst:
                        lst.append("repeated_insults")
                scores_list[i]["repeated_insults"] = 1.0

    bursts = _find_bursts(conversation, texts, [bool(f) for f in base_flags])
    burst_info = []
    for s, e in bursts:  # flagged once, on the first message of the burst
        rule_flags_list[s].append("message_burst")
        scores_list[s]["message_burst"] = 1.0
        burst_info.append({
            "speaker": speakers[s], "start_id": ids[s], "end_id": ids[e], "size": e - s + 1,
        })

    # ---- pass 3: finalise in order (so `reactive` can look at the reply target)
    analyzed: List[dict] = []
    for i in range(n):
        hard = base_flags[i]
        soft = [f for f in rule_flags_list[i] if f in SOFT_FLAGS]
        is_playful, is_positive, is_boundary = ctx[i]
        tone, severity = _determine_tone_and_severity(hard + soft, emo_list[i], is_playful, is_positive, is_boundary)

        r = reply_idx[i]
        target_strong = r is not None and analyzed[r]["flagged"] and (
            analyzed[r]["severity"] == "high"
            or max(analyzed[r]["flag_scores"].values(), default=0.0) >= REACTIVE_MIN_SCORE
        )
        reactive = bool(hard) and target_strong
        warnings = []
        if non_latin[i]:
            warnings.append("non_latin_script_not_scored")
        emo = emo_list[i]
        analyzed.append({
            "id": ids[i],
            "speaker": speakers[i],
            "text": texts[i],
            "evaluated": i in set(model_idx),
            "nli_evaluated": beh_list[i] is not None,
            "flagged": bool(hard),
            "flags": hard,
            "soft_signals": soft,
            "flag_scores": {f: round(scores_list[i].get(f, 1.0), 4) for f in hard + soft},
            "tone": tone,
            "severity": severity,
            "reactive": reactive,
            "reply_to": ids[r] if r is not None else None,
            "toxicity": tox_list[i],
            "behavior": beh_list[i],
            "emotions": {k: v for k, v in sorted(emo.items(), key=lambda kv: kv[1], reverse=True)[:3] if v >= 0.15},
            "rule_flags": rule_flags_list[i],
            "warnings": warnings,
        })

    # ---- aggregates
    totals: Dict[str, dict] = {}
    for item in analyzed:
        if not item["text"]:
            continue
        e = totals.setdefault(item["speaker"], {
            "total_messages": 0, "flagged_messages": 0, "flagged_ratio": 0.0,
            "high_severity_messages": 0, "reactive_flagged_messages": 0,
            "soft_signal_messages": 0, "flag_counts": Counter(), "soft_signal_counts": Counter(),
            "first_flagged_message_id": None,
        })
        e["total_messages"] += 1
        if item["flagged"]:
            e["flagged_messages"] += 1
            e["flag_counts"].update(item["flags"])
            e["high_severity_messages"] += item["severity"] == "high"
            e["reactive_flagged_messages"] += item["reactive"]
            if e["first_flagged_message_id"] is None:
                e["first_flagged_message_id"] = item["id"]
        if item["soft_signals"]:
            e["soft_signal_messages"] += 1
            e["soft_signal_counts"].update(item["soft_signals"])
    for e in totals.values():
        e["flagged_ratio"] = round(e["flagged_messages"] / e["total_messages"], 3)
        e["flag_counts"] = dict(e["flag_counts"])
        e["soft_signal_counts"] = dict(e["soft_signal_counts"])

    first = next((m for m in analyzed if m["flagged"]), None)
    escalation = (
        {"first_flagged_speaker": first["speaker"], "first_flagged_message_id": first["id"]} if first else None
    )

    ranked = sorted(
        (m for m in analyzed if m["flagged"]),
        key=lambda m: (-SEVERITY_RANK[m["severity"]], -max(m["flag_scores"].values(), default=0.0)),
    )[:HIGHLIGHT_LIMIT]
    highlights = [
        {
            "id": m["id"], "speaker": m["speaker"], "text": m["text"][:200], "flags": m["flags"],
            "severity": m["severity"], "tone": m["tone"], "reactive": m["reactive"],
            "flag_scores": m["flag_scores"],
        }
        for m in sorted(ranked, key=lambda m: ids.index(m["id"]))
    ]

    warnings = [
        "Signals come from automated models (English-oriented) and are approximate; treat them as evidence, not a verdict.",
        "The conversation was chosen and reconstructed by the submitter; context outside it is unknown.",
    ]
    if any(non_latin):
        warnings.append("Some messages are in a non-Latin script and were not scored.")

    parts = []
    for sp, e in totals.items():
        extras = []
        if e["high_severity_messages"]:
            extras.append(f"{e['high_severity_messages']} high-severity")
        if e["reactive_flagged_messages"]:
            extras.append(f"{e['reactive_flagged_messages']} in reply to a flagged message")
        tail = f" ({', '.join(extras)})" if extras else ""
        parts.append(f"{sp}: {e['flagged_messages']} of {e['total_messages']} messages flagged{tail}")
    if escalation:
        parts.append(f"First flagged message: {escalation['first_flagged_speaker']} (#{escalation['first_flagged_message_id']})")
    else:
        parts.append("No messages were flagged")

    return {
        "messages": analyzed,
        "speaker_totals": totals,
        "escalation": escalation,
        "bursts": burst_info,
        "highlights": highlights,
        "warnings": warnings,
        "summary": "; ".join(parts) + ".",
    }


# ----------------------------------------------------------------------------- tuning helper
def evaluate(labeled: List[dict]) -> Dict[str, dict]:
    """
    Per-flag precision/recall against hand labels, to tune the thresholds above.

    labeled: [{"conversation": [...], "labels": {message_id: ["insult", "manipulation", ...]}}]
    Messages missing from "labels" are treated as having no flags.
    """
    tp: Counter = Counter()
    fp: Counter = Counter()
    fn: Counter = Counter()
    for ex in labeled:
        gold_by_id = {str(k): set(v) for k, v in ex.get("labels", {}).items()}
        for m in classify(ex["conversation"])["messages"]:
            pred, gold = set(m["flags"]), gold_by_id.get(str(m["id"]), set())
            for f in pred & gold:
                tp[f] += 1
            for f in pred - gold:
                fp[f] += 1
            for f in gold - pred:
                fn[f] += 1
    report = {}
    for f in sorted(set(tp) | set(fp) | set(fn)):
        p = tp[f] / (tp[f] + fp[f]) if tp[f] + fp[f] else None
        r = tp[f] / (tp[f] + fn[f]) if tp[f] + fn[f] else None
        report[f] = {"tp": tp[f], "fp": fp[f], "fn": fn[f],
                     "precision": None if p is None else round(p, 3),
                     "recall": None if r is None else round(r, 3)}
    return report
