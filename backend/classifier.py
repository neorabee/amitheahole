"""
classifier.py - multi-signal behaviour classifier that prepares chat text for an
"Am I the asshole" verdict generator.

It does NOT produce a verdict. It produces evidence: per-message signals with scores,
per-speaker totals, an escalation timeline, and highlights the verdict prompt can quote.

Signals
  1. Emotion      (SamLowe/roberta-base-go_emotions)  - playful / caring / angry context
  2. Toxicity     (unitary/toxic-bert + Horizon-Labs/multilingual-toxicity-small) - two models
                  must AGREE (min score) on toxic/insult/obscene; either may raise severe labels
  2b. Politeness  (Intel/polite-guard)                - "impolite" probability; with anger it
                  corroborates a hostility flag so one model's false positive can't flag a message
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
import os
import re
import threading
import unicodedata
from collections import Counter
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import ahole
import tones

TOXIC_MODEL = "unitary/toxic-bert"
EMOTION_MODEL = "SamLowe/roberta-base-go_emotions"
ZEROSHOT_MODEL = "MoritzLaurer/deberta-v3-base-zeroshot-v2.0"
TOXIC_MODEL_2 = "Horizon-Labs/multilingual-toxicity-small"   # second opinion, Detoxify-style labels
POLITE_MODEL = "Intel/polite-guard"                          # polite / somewhat polite / neutral / impolite

# Horizon label -> toxic-bert label
TOX2_LABEL_MAP = {
    "toxicity": "toxic", "severe_toxicity": "severe_toxic", "obscene": "obscene",
    "threat": "threat", "insult": "insult", "identity_attack": "identity_hate",
}
CONSENSUS_LABELS = {"toxic", "insult", "obscene"}  # both toxicity models must agree (min); others: either (max)
# A toxic/insult/obscene flag also needs ONE of these corroborating signals (see _is_corroborated).
IMPOLITE_CORROBORATION = 0.50
ANGER_CORROBORATION = 0.30
ANNOYANCE_CORROBORATION = 0.40
DISGUST_CORROBORATION = 0.30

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
    r"\b(?:you(?:'re|\s+are)?\s+(?:always|never)|(?:ur|u)\s+(?:always|never)|"
    r"all\s+you\s+ever\s+(?:do|say|care)|every\s+(?:single\s+)?(?:time\s+you|day|weekend|week|night|month)|"
    r"you\s+always\s+(?:do|say|need|want|ruin|start|complain|make)|"
    r"you\s+never\s+(?:do|listen|care|help|cancel|answer|reply|try)|"
    r"you(?:'re|\s+are|\s+ur)?\s+(?:so\s+|just\s+)?(?:negative|depressed|toxic|exhausting|needy|clingy|dramatic)\s+all\s+the\s+time)\b",
    re.I,
)
POSITIVE_ALWAYS_RE = re.compile(
    r"\byou(?:'re|\s+are)?\s+always\s+(?:so\s+)?(?:helpful|kind|sweet|funny|there|supportive|great|"
    r"amazing|awesome|nice|right|making me (?:laugh|smile))\b",
    re.I,
)
ALWAYS_STONEWALL_RE = re.compile(
    r"^(?:k+|whatever|idc|idgaf|i\s+don'?t\s+care|don'?t\s+care|not\s+my\s+problem|"
    r"(?:i'?m|we'?re)\s+not\s+doing\s+this(?:\s+(?:rn|right\s+now))?|"
    r"i'?m\s+done\s+(?:with\s+)?(?:this|you)|whatev(?:er)?|meh|cool\s+story)\W*$",
    re.I,
)
HOSTILE_DISMISSAL_RE = re.compile(
    r"^(?:shut\s+up|shut\s+upp+|stfu|grow\s+up|get\s+over\s+it|cry\s+about\s+it|talk\s+to\s+the\s+hand|"
    r"none\s+of\s+your\s+business|who\s+asked|nobody\s+asked|touch\s+grass|stay\s+mad|seethe|cope|"
    r"get\s+a\s+life|kick\s+rocks|get\s+lost|go\s+away|ok\s+boomer|ok\s+buddy|sure\s+jan)\W*$",
    re.I,
)
CONDESCENDING_DISMISSAL_RE = re.compile(
    r"\b(?:womp\s+womp|grow\s+up|act\s+your\s+age|not\s+that\s+deep|it'?s\s+not\s+that\s+deep|"
    r"not\s+my\s+problem|deal\s+with\s+it\s+yourself|"
    r"blowing\s+this\s+(?:way\s+)?out\s+of\s+proportion|"
    r"talk\s+to\s+your\s+therapist|"
    r"(?:done\s+being|stop\s+being)\s+(?:so\s+|too\s+)?(?:dramatic|sensitive|insecure|needy|emotional|crazy|delusional)|"
    r"(?:you(?:'re|\s+are)|ur)\s+(?:just\s+)?(?:so|too)\s+(?:sensitive|dramatic|insecure|needy|emotional|crazy|delusional|pathetic)|"
    r"you(?:'re|\s+are|\s+ur)?\s+(?:being\s+)?(?:cringe|mid|a\s+joke|so\s+mid|doing\s+too\s+much|too\s+much)|"
    r"you\s+need\s+(?:help|therapy)|seek\s+help|get\s+a\s+grip|touch\s+grass|"
    r"cry\s+about\s+it|stay\s+mad|seethe|cope\s+harder|"
    r"you'?re\s+(?:a\s+)?walking\s+red\s+flag|walking\s+red\s+flag|"
    r"nobody\s+asked|who\s+asked|ok\s+boomer|sure\s+jan|bless\s+your\s+heart|"
    r"you\s+sound\s+(?:dumb|stupid|pathetic)|that'?s\s+cute)\b",
    re.I,
)
ULTIMATUM_RE = re.compile(
    r"\b(?:if\s+(?:we(?:'re|\s+are)\s+(?:gonna|going\s+to)|you\s+want\s+to)\s+(?:continue|keep|stay\s+in)\s+(?:this|our)\s+relationship|"
    r"(?:right\s+now|today)\s+or\s+(?:else|we(?:'re|\s+are)\s+done|i(?:'m|\s+am)\s+done)|"
    r"(?:send|share)\s+(?:me\s+)?your\s+(?:live\s+)?location|take\s+a\s+photo\s+(?:of|to\s+prove)|"
    r"show\s+me\s+your\s+(?:phone|messages|texts|dms|location)|"
    r"give\s+me\s+your\s+(?:password|phone|passcode|login)|"
    r"you'?re\s+not\s+(?:allowed|going|wearing|talking)|"
    r"(?:answer|reply\s+to)\s+me\s+(?:right\s+)?now|"
    r"if\s+you\s+don'?t\s+(?:answer|reply|send|show|prove)|"
    r"or\s+i'?ll\s+(?:leave|block|expose|post|tell)|or\s+it'?s\s+over|"
    r"you'?ll\s+regret\s+(?:this|it)|watch\s+what\s+happens)\b",
    re.I,
)
REPORTED_DEMAND_RE = re.compile(
    r"\byou(?:'re|\s+are)?\s+(?:literally\s+|just\s+|actually\s+|already\s+)?"
    r"(?:demanded|asked|told|forced|made|pressured)\b.{0,80}\b"
    r"(?:photo|pic|picture|screenshot|prove|location|password|phone|passcode|track|clean|delete)\b",
    re.I,
)
ACTIVE_DEMAND_RE = re.compile(
    r"^\s*(?:send|share|show|give|delete|block|take|prove|answer|reply|stop|pick|call|text)\b|"
    r"\b(?:right\s+now|or\s+else|or\s+we(?:'re|\s+are)\s+done|if\s+you\s+don'?t)\b",
    re.I,
)
TERSE_STONEWALL_RE = re.compile(r"^(?:fine|ok|okay|sure|cool|whatev(?:er)?|meh|hm+|mm+|right|k)\W*$", re.I)
CHOICE_QUESTION_RE = re.compile(r"\b(?:or|want|wanna|should\s+we|where|when|what\s+time|which)\b", re.I)
BOUNDARY_RE = re.compile(
    r"\b(?:please\s+don'?t\s+(?:talk|speak|yell|text|message)|"
    r"don'?t\s+(?:talk|speak)\s+to\s+me\s+like\s+that|"
    r"i\s+need(?:ed)?\s+(?:some\s+)?space|need\s+some\s+space|take\s+some\s+space|"
    r"leave\s+me\s+alone|"
    r"i'?m\s+not\s+comfortable|not\s+comfortable\s+being|"
    r"stop\s+(?:yelling|shouting|texting|messaging|contacting|tracking|monitoring)\s+(?:at\s+)?me|"
    r"let'?s\s+talk\s+(?:about\s+this\s+)?(?:tomorrow|later)|"
    r"i\s+need\s+a\s+(?:minute|moment|break)\s+to\s+calm\s+down|"
    r"different\s+ideas\s+of\s+respect|setting\s+a\s+boundary|"
    r"stop\s+it|we\s+can\s+talk\s+when|"
    r"i\s+need\s+you\s+to\s+stop|do\s+not\s+contact\s+me|please\s+respect|"
    r"i\s+said\s+no|no\s+means\s+no|that'?s\s+not\s+okay|that'?s\s+unacceptable|"
    r"that'?s\s+a\s+boundary|my\s+boundary|respect\s+my\s+boundar(?:y|ies))\b",
    re.I,
)
GUILT_CONDITIONAL_RE = re.compile(
    r"\b(?:if\s+you\s+(?:really\s+|actually\s+)?(?:loved|cared)|"
    r"if\s+you\s+love\s+me|if\s+you\s+cared|"
    r"after\s+(?:all\s+)?i(?:'ve|\s+have)?\s+done|"
    r"after\s+everything\s+i(?:'ve|\s+have)?\s+done|"
    r"look\s+what\s+you\s+made\s+me\s+do|you'?re\s+making\s+me|"
    r"i\s+guess\s+i'?m\s+just\s+(?:the\s+worst|a\s+bad|selfish|terrible)|"
    r"you\s+owe\s+me|you'?ll\s+be\s+sorry\s+if|"
    r"you\s+should\s+feel\s+(?:bad|guilty|ashamed)|shame\s+on\s+you)\b",
    re.I,
)
PLAYFUL_EMOJI_RE = re.compile(r"[😂🤣😭😜😝🤭😆😅😹😸💀🫠]")
# Laughter / internet-playful cues that are safe to treat as banter without
# needing a strongly amused emotion score.
PLAYFUL_CUE_RE = re.compile(
    r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|jk|just\s+kidding|kidding|stoppp+|"
    r"brooo+|bruhh+|dudeee+|no\s+cap|fr\s+fr|ong|slay|periodt|not\s+me|i\s+can'?t\s+even)\b|"
    r"[😂🤣😆😅😹😸🤭]",
    re.I,
)
# Friendly / celebratory banter ("HAPPY BDAY YOU FREAKING BOSS", "my boyyyy", "lol").
AFFECTION_RE = re.compile(
    r"\b(?:happy\s+(?:b-?day|birthday)|congrats|congratulations|love\s+you|miss\s+you|"
    r"my\s+(?:boy+|guy|man|dude|girl)|legend|bestie)\b|[❤🎂🎉😂🤣]",
    re.I,
)
# Explicit warmth/bond cues used to detect a close, affectionate relationship
# across the whole conversation (not just a single message).
BOND_CUE_RE = re.compile(
    r"\b(?:bestie\w*|bff|best\s+friend\w*|"
    r"love\s+(?:you+|u+|ya|yuh)|luv\s+(?:you+|u+|ya)|"
    r"miss\s+(?:you+|u+|ya|yuh)|"
    r"thank(?:s| you| u)\b|tysm|appreciate\s+(?:you|u|ya|it|that)\b|"
    r"happy\s+(?:belated\s+)?(?:b-?day|birthday)|"
    r"proud\s+of\s+(?:you|u)|care\s+about\s+(?:you|u)|here\s+for\s+(?:you|u)|"
    r"my\s+(?:boy+|guy|man|girl)|xoxo|muah|hugs?|sending\s+love)\b|"
    r"[❤💕💖💗💙💜🤗🥰😘]",
    re.I,
)
# Copypasta / chain-message / holiday shock-joke formats. "send this to 0 ..."
# is a joke template, not a controlling demand. Require a numeric/chain marker
# so a real request ("send this to your boss") is not misread as a chain joke.
SHOCK_HUMOR_RE = re.compile(
    r"\b(?:send\s+(?:this|it)\s+to\s+(?:\d+|zero|one|two|three|four|five|ten|all)\b|"
    r"forward\s+(?:this|it)\s+to|copy\s*(?:and\s*)?(?:paste|pasta)|copy.?pasta|"
    r"pass\s+(?:this|it)\s+on|share\s+(?:this|it)\s+with\s+\d+|"
    r"tag\s+\d+\s+(?:friends|people)|chain\s*(?:letter|message|mail)|"
    r"gobble\s+gobble|turkey\s+lurkey|hoevember|"
    r"if\s+you\s+don'?t\s+(?:send|share|forward)\s+this|"
    r"nobody\s+(?:send|sends)\s+this)\b",
    re.I,
)
SHOCK_ABSURD_RE = re.compile(
    r"\b(?:gobble|turkey\s+lurkey|pilgrim|hoevember|dick|cock|pussy|cum|"
    r"suck\s+my|eat\s+my|orgy|threesome|horny|sexy\s+pilgrim)\b",
    re.I,
)
# Real conflict / coercion cues that must disable the friendly-banter discount.
STRONG_CONFLICT_RE = re.compile(
    r"\b(?:i\s+hate\s+you|fuck\s+(?:you|u)|screw\s+(?:you|u)|kill\s+yourself|kys|"
    r"hope\s+you\s+die|go\s+die|drop\s+dead|"
    r"i'?ll\s+(?:hurt|kill|find|expose|ruin|destroy|end)\s+you|"
    r"you'?ll\s+(?:regret|be\s+sorry)|watch\s+your\s+back|watch\s+what\s+happens|"
    r"you'?re\s+(?:dead|worthless|garbage|trash|a\s+waste\s+of\s+space|disgusting|pathetic)|"
    r"you\s+are\s+(?:dead|worthless|garbage|trash|a\s+waste\s+of\s+space|disgusting|pathetic)|"
    r"you\s+should\s+(?:die|kill\s+yourself)|nobody\s+(?:loves|cares\s+about)\s+you)\b",
    re.I,
)
DIRECT_INSULT_RE = re.compile(
    r"\byou(?:'re|\s+are|\s+ur)?\s+(?:such\s+|so\s+|a\s+|an\s+|just\s+|literally\s+)*"
    r"(?:idiot|moron|loser|pathetic|worthless|useless|trash|garbage|disgusting|stupid|dumb|"
    r"bitch|whore|slut|asshole|dick|cunt|retard\w*)\b",
    re.I,
)
CHALLENGED_JOKE_RE = re.compile(
    r'"[^"]+"|\b(?:tell\s+me\s+how|explain\s+how|what\'?s\s+the\s+joke|not\s+a\s+joke|not\s+funny)\b',
    re.I,
)
MILD_IDIOM_RE = re.compile(r"\b(?:hell|pissed|damn|crap|sucks)\b", re.I)
# Self-directed put-downs / apologies ("I'm an asshole", "I'm an idiot", "my bad") are not insults to the other person.
SELF_DEPRECATION_RE = re.compile(
    r"\b(?:i'?m|i\s+am|i\s+was)\s+(?:such\s+)?(?:an?\s+|the\s+)?(?:\w+\s+)?"
    r"(?:asshole|idiot|jerk|dick|moron|loser|fool|mess|problem)\b|"
    r"\bi\s+(?:fucked?|screwed)\s+up\b|"
    r"(?:^|[.!?]\s*)(?:totally\s+)?(?:fucked|screwed)\s+(?:that|this|it)\s+up\b|"
    r"\b(?:my\s+bad|my\s+fault|that'?s\s+on\s+me|i\s+messed\s+up|i\s+was\s+wrong)\b",
    re.I,
)
# Cues that keep a calm-sounding message from skipping the (slow) tactics model.
NLI_CUE_RE = re.compile(
    r"\b(?:or\s+(?:else|we(?:'re|\s+are)\s+done|i(?:'m|\s+am)\s+done)|"
    r"give\s+me|send\s+me|send\s+a\s+(?:photo|pic|picture|screenshot)|show\s+me|delete|block|"
    r"not\s+my\s+problem|deal\s+with\s+it|prove\s+(?:it|where)|share\s+(?:your|ur)\s+location|"
    r"overreact(?:ing)?|imagining|your\s+fault|blame|shut\s+up|"
    r"that\s+never\s+happened|i\s+never\s+said|you(?:'re|\s+are|\s+ur)\s+(?:crazy|insane|dramatic|too\s+sensitive|being\s+dramatic|delusional|pathetic)|"
    r"you\s+made\s+(?:that|it)\s+up|only\s+(?:asking|saying|doing\s+this)\s+because\s+i\s+care|"
    r"after\s+all\s+i(?:'ve)?\s+done|i\s+was\s+(?:just\s+)?joking|can'?t\s+you\s+take\s+a\s+joke|"
    r"why\s+aren'?t\s+you\s+answer|are\s+you\s+ignoring|pick\s+up\s+the\s+phone|answer\s+me|"
    r"you'?re\s+(?:cooked|done|dead)|you\s+are\s+(?:cooked|done|dead)|"
    r"i'?ll\s+(?:expose|post|tell|ruin)|you'?ll\s+regret|watch\s+what\s+happens|"
    r"if\s+you\s+(?:really\s+|actually\s+)?(?:loved|cared)|you\s+owe\s+me|"
    r"touch\s+grass|cry\s+about\s+it|stay\s+mad|cope|seethe|who\s+asked|nobody\s+asked)\b",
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
_toxic2_pipe = None      # optional second opinion; the classifier degrades to one model if it can't load
_polite_pipe = None      # optional; without it corroboration relies on emotions only
_emotion_pipe = None
_zeroshot_pipe = None
_load_lock = threading.Lock()
# In auto mode require enough free VRAM for all FP16 pipelines plus headroom.
# Explicit CLASSIFIER_DEVICE=cuda[...] bypasses this check.
CLASSIFIER_GPU_MIN_FREE_MB = float(os.getenv("CLASSIFIER_GPU_MIN_FREE_MB", "2400"))


def _resolve_classifier_device():
    """Return (pipeline_device, label, dtype) from CLASSIFIER_DEVICE.

    auto -> CUDA when available, otherwise CPU. Accepts cpu, cuda, cuda:N, or -1.
    CUDA runs in float16 to fit the small-model set comfortably in 6 GB VRAM.
    """
    pref = os.getenv("CLASSIFIER_DEVICE", "auto").strip().lower() or "auto"
    if pref in {"cpu", "-1"}:
        return -1, "cpu", None

    try:
        import torch
    except Exception as exc:  # noqa: BLE001 - torch is required to load pipelines anyway
        if pref == "auto":
            return -1, "cpu", None
        raise RuntimeError(f"CLASSIFIER_DEVICE={pref!r} requires torch: {exc}") from exc

    if not torch.cuda.is_available():
        if pref == "auto" or pref == "cuda":
            print("[classifier] CUDA not available; using CPU.")
            return -1, "cpu", None
        if pref.startswith("cuda:"):
            raise RuntimeError(f"CLASSIFIER_DEVICE={pref!r} requested but CUDA is not available.")
        print(f"[classifier] Unknown CLASSIFIER_DEVICE={pref!r}; falling back to CPU.")
        return -1, "cpu", None

    index = 0
    if pref.startswith("cuda:"):
        try:
            index = int(pref.split(":", 1)[1])
        except ValueError as exc:
            raise RuntimeError(f"Invalid CLASSIFIER_DEVICE={pref!r}; expected cuda:N.") from exc
    elif pref not in {"auto", "cuda", "gpu"}:
        print(f"[classifier] Unknown CLASSIFIER_DEVICE={pref!r}; falling back to CPU.")
        return -1, "cpu", None

    if index < 0 or index >= torch.cuda.device_count():
        if pref == "auto":
            print(f"[classifier] CUDA device {index} does not exist; using CPU.")
            return -1, "cpu", None
        raise RuntimeError(f"CLASSIFIER_DEVICE={pref!r} but only {torch.cuda.device_count()} CUDA device(s) found.")

    if pref == "auto":
        try:
            free_bytes, _ = torch.cuda.mem_get_info(index)
            free_mb = free_bytes / (1024 * 1024)
            if free_mb < CLASSIFIER_GPU_MIN_FREE_MB:
                print(
                    f"[classifier] Only {free_mb:.0f} MiB VRAM free "
                    f"(< {CLASSIFIER_GPU_MIN_FREE_MB:.0f}); using CPU."
                )
                return -1, "cpu", None
        except Exception as exc:  # noqa: BLE001 - stay safe if memory query fails
            print(f"[classifier] Could not query free VRAM ({exc}); using CPU.")
            return -1, "cpu", None

    return torch.device(f"cuda:{index}"), f"cuda:{index}", torch.float16


def _load_pipeline(pipeline, task: str, model_name: str, device, label: str, dtype, **kwargs):
    """Load one pipeline, falling back to CPU if the CUDA load/run setup fails."""
    load_kwargs = {"model": model_name, **kwargs}
    if dtype is not None:
        load_kwargs["dtype"] = dtype
    try:
        pipe = pipeline(task, device=device, **load_kwargs)
        print(f"[classifier] loaded {model_name} on {label}" + (f" ({dtype})" if dtype else ""))
        return pipe
    except Exception as exc:  # noqa: BLE001 - fall back to CPU on CUDA-specific failures
        if "-1" == str(device) or device == -1:
            raise
        print(f"[classifier] GPU load failed for {model_name} ({exc}); retrying on CPU.")
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass
        load_kwargs.pop("dtype", None)
        return pipeline(task, device=-1, **load_kwargs)


def load_models() -> None:
    """Load the Hugging Face pipelines once (thread-safe). The two optional ones may be skipped."""
    global _toxic_pipe, _toxic2_pipe, _polite_pipe, _emotion_pipe, _zeroshot_pipe
    if _toxic_pipe is not None and _emotion_pipe is not None and _zeroshot_pipe is not None:
        return
    with _load_lock:
        from transformers import pipeline

        device, label, dtype = _resolve_classifier_device()
        if _emotion_pipe is None:
            _emotion_pipe = _load_pipeline(
                pipeline, "text-classification", EMOTION_MODEL, device, label, dtype, top_k=None
            )
        if _toxic_pipe is None:
            _toxic_pipe = _load_pipeline(
                pipeline, "text-classification", TOXIC_MODEL, device, label, dtype, top_k=None
            )
        if _zeroshot_pipe is None:
            _zeroshot_pipe = _load_pipeline(
                pipeline, "zero-shot-classification", ZEROSHOT_MODEL, device, label, dtype
            )
        if _toxic2_pipe is None:
            try:
                _toxic2_pipe = _load_pipeline(
                    pipeline, "text-classification", TOXIC_MODEL_2, device, label, dtype, top_k=None
                )
            except Exception as exc:  # noqa: BLE001 - optional model
                print(f"[classifier] {TOXIC_MODEL_2} unavailable ({exc}); using toxic-bert only.")
        if _polite_pipe is None:
            try:
                _polite_pipe = _load_pipeline(
                    pipeline, "text-classification", POLITE_MODEL, device, label, dtype, top_k=None
                )
            except Exception as exc:  # noqa: BLE001 - optional model
                print(f"[classifier] {POLITE_MODEL} unavailable ({exc}); corroboration uses emotions only.")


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


def _model_text(text: str) -> str:
    """Text as the models should see it: stretched letters collapsed, SHOUTING lowercased.
    Case and elongation ("MY BOYYYY") skew the cased emotion model and inflate toxicity scores; the
    ALL CAPS *rule* still looks at the original text."""
    t = re.sub(r"(\w)\1{2,}", r"\1\1", text)
    return t.lower() if _is_all_caps(text) else t


# ----------------------------------------------------------------------------- scoring
def _score_pipe(pipe, texts: List[str], idxs: List[int], function_to_apply: str = "sigmoid") -> List[Dict[str, float]]:
    """Run a multi-label text-classification pipe on texts[idxs]; others get {}."""
    out: List[Dict[str, float]] = [{} for _ in texts]
    if not idxs:
        return out
    raw = pipe(
        [texts[i][:MAX_CHARS] for i in idxs],
        truncation=True,
        max_length=256,
        function_to_apply=function_to_apply,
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
    """toxic-bert, merged with a second toxicity model when available.
    toxic/insult/obscene take the LOWER of the two scores (both must agree, which removes single-model
    false positives); threat/severe_toxic/identity_hate take the HIGHER (safety bias)."""
    idxs = list(range(len(texts))) if idxs is None else idxs
    first = _score_pipe(_toxic_pipe, texts, idxs)
    if _toxic2_pipe is None:
        return first
    second_raw = _score_pipe(_toxic2_pipe, texts, idxs)
    merged: List[Dict[str, float]] = []
    for a, b_raw in zip(first, second_raw):
        if not a:
            merged.append({})
            continue
        b = {TOX2_LABEL_MAP[k]: v for k, v in b_raw.items() if k in TOX2_LABEL_MAP}
        out: Dict[str, float] = {}
        for lbl in set(a) | set(b):
            x, y = a.get(lbl), b.get(lbl)
            if x is None or y is None:
                out[lbl] = x if y is None else y
            else:
                out[lbl] = round(min(x, y) if lbl in CONSENSUS_LABELS else max(x, y), 4)
        merged.append(out)
    return merged


def _score_impolite(texts: List[str], idxs: Optional[List[int]] = None) -> List[Optional[float]]:
    """P(impolite) from Intel/polite-guard (softmax over 4 classes). None when the model isn't loaded."""
    if _polite_pipe is None:
        return [None] * len(texts)
    idxs = list(range(len(texts))) if idxs is None else idxs
    raw = _score_pipe(_polite_pipe, texts, idxs, function_to_apply="softmax")
    return [
        next((v for k, v in d.items() if k.lower() == "impolite"), 0.0) if d else None
        for d in raw
    ]


def _is_corroborated(emo: Dict[str, float], impolite: Optional[float]) -> bool:
    """A toxic/insult/obscene flag needs a second kind of evidence: politeness model or negative affect."""
    return bool(
        (impolite is not None and impolite >= IMPOLITE_CORROBORATION)
        or emo.get("anger", 0.0) >= ANGER_CORROBORATION
        or emo.get("annoyance", 0.0) >= ANNOYANCE_CORROBORATION
        or emo.get("disgust", 0.0) >= DISGUST_CORROBORATION
    )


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
    corroborated: bool = True,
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
        if lbl in CONSENSUS_LABELS and not corroborated:
            continue  # one signal alone isn't enough: no impolite / angry / annoyed corroboration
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


POSITIVE_CUE_RE = re.compile(
    r"\b(?:thank(?:s| you| u)|thx|tysm|appreciate|grateful|thankful|aww+|yay|love\s+(?:you+|u+|ya|yuh)|"
    r"miss\s+(?:you+|u+|ya)|bestie\w*|best\s+friend\w*|happy\s+(?:belated\s+)?(?:b-?day|birthday)|"
    r"congrats|congratulations|so\s+glad|you'?re\s+the\s+best|proud\s+of\s+(?:you|u)|"
    r"you'?re\s+so\s+(?:thoughtful|kind|sweet))\b|[:;]-?\)|❤|😊|🥰|😍",
    re.I,
)
CONFRONTATION_JOKE_RE = re.compile(
    r"\b(?:read that again|tell me how|what'?s funny|explain(?:ing)? (?:the|that) joke|"
    r"are jokes|was(?:n'?t)? a joke|not funny|so funny)\b",
    re.I,
)


def _classify_tone_context(text: str, emo: Dict[str, float], tox: Dict[str, float]) -> Tuple[bool, bool, bool]:
    """Return (is_playful, is_positive, is_boundary)."""
    anger = emo.get("anger", 0.0)
    annoyance = emo.get("annoyment", 0.0) or emo.get("annoyance", 0.0)
    disgust = emo.get("disgust", 0.0)
    amusement = emo.get("amusement", 0.0)
    positive_score = max(
        emo.get(k, 0.0)
        for k in ("caring", "gratitude", "joy", "admiration", "love", "excitement", "optimism")
    )
    if POSITIVE_CUE_RE.search(text) or BOND_CUE_RE.search(text) or AFFECTION_RE.search(text):
        positive_score = max(positive_score, 0.6)
    guilt = bool(GUILT_CONDITIONAL_RE.search(text))
    challenged_joke = bool(CHALLENGED_JOKE_RE.search(text))

    is_severe = bool(set(_toxicity_flags(tox)) & {"threat", "severe_toxic", "identity_hate"})
    teasing_emoji = (
        bool(PLAYFUL_EMOJI_RE.search(text))
        and not YOU_RE.search(text)
        and annoyance < 0.20
        and tox.get("toxic", 0.0) < 0.20
    )
    playful_cue = bool(PLAYFUL_CUE_RE.search(text)) and tox.get("toxic", 0.0) < 0.35
    is_playful = (
        (amusement >= 0.55 or teasing_emoji or playful_cue)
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


def _message_is_warm(text: str, emo: Dict[str, float]) -> bool:
    """Warm/affectionate/celebratory message signal used for relationship context."""
    if BOND_CUE_RE.search(text) or AFFECTION_RE.search(text):
        return True
    pos = max(
        emo.get("caring", 0.0), emo.get("love", 0.0), emo.get("gratitude", 0.0),
        emo.get("joy", 0.0), emo.get("optimism", 0.0), emo.get("amusement", 0.0),
    )
    neg = max(
        emo.get("anger", 0.0), emo.get("disgust", 0.0),
        emo.get("disapproval", 0.0), emo.get("annoyance", 0.0),
    )
    return pos >= 0.55 and neg < 0.30 and not STRONG_CONFLICT_RE.search(text or "")


def _message_has_conflict(text: str, emo: Dict[str, float], tox: Dict[str, float]) -> bool:
    """Serious conflict/coercion cues that should suspend the banter discount."""
    if not text:
        return False
    tox = tox or {}
    emo = emo or {}
    if STRONG_CONFLICT_RE.search(text):
        return True
    # Chain/shock jokes contain imperative "send this" text but are not coercion.
    if not SHOCK_HUMOR_RE.search(text):
        if BOUNDARY_RE.search(text) or GUILT_CONDITIONAL_RE.search(text):
            return True
        if ULTIMATUM_RE.search(text) or REPORTED_DEMAND_RE.search(text):
            return True
        if HOSTILE_DISMISSAL_RE.match(text.strip()):
            return True
        if CONDESCENDING_DISMISSAL_RE.search(text) and max(
            emo.get("anger", 0.0), emo.get("disgust", 0.0), emo.get("disapproval", 0.0)
        ) >= 0.35:
            return True
    if max(tox.get("threat", 0.0), tox.get("identity_hate", 0.0)) >= 0.70:
        return True
    return False


def _analyze_conversation_context(
    texts: List[str],
    emo_list: List[Dict[str, float]],
    tox_list: List[Dict[str, float]],
    speakers: List[str],
) -> dict:
    """Detect a close/warm relationship and whether conflict cues are present."""
    n = len(texts)
    warm_idxs: List[int] = []
    playful_idxs: List[int] = []
    conflict_idxs: List[int] = []
    warm_speakers = set()
    bond_count = 0
    for i in range(n):
        text = texts[i] or ""
        emo = emo_list[i] if i < len(emo_list) else {}
        tox = tox_list[i] if i < len(tox_list) else {}
        sp = speakers[i] if i < len(speakers) else "Unknown"
        if _message_is_warm(text, emo):
            warm_idxs.append(i)
            warm_speakers.add(sp)
            if BOND_CUE_RE.search(text):
                bond_count += 1
        if (PLAYFUL_CUE_RE.search(text) or emo.get("amusement", 0.0) >= 0.55) and not _message_has_conflict(text, emo, tox):
            playful_idxs.append(i)
        if _message_has_conflict(text, emo, tox):
            conflict_idxs.append(i)

    warm_total = len(warm_idxs)
    mutual_warmth = len(warm_speakers) >= 2 and warm_total >= 2
    # Single-speaker screenshots can still establish warmth via >=2 bond cues.
    close_friendly = (
        warm_total >= 2
        and bond_count >= 1
        and (mutual_warmth or bond_count >= 2)
        and not conflict_idxs
    )
    friendly_banter = close_friendly or (
        not conflict_idxs and warm_total >= 1 and len(playful_idxs) >= 2
    )
    if conflict_idxs:
        relationship = "conflict"
    elif close_friendly:
        relationship = "close_friendly"
    elif friendly_banter:
        relationship = "friendly_banter"
    else:
        relationship = "neutral"

    evidence: List[str] = []
    if warm_total:
        evidence.append(f"{warm_total} warm/affectionate message(s)")
    if bond_count:
        evidence.append(f"{bond_count} explicit bond/bestie/love cue(s)")
    if mutual_warmth:
        evidence.append("warmth from both speakers")
    if playful_idxs:
        evidence.append(f"{len(playful_idxs)} playful/laughter cue(s)")
    if conflict_idxs:
        evidence.append(f"{len(conflict_idxs)} conflict/boundary cue(s)")

    if relationship == "close_friendly":
        summary = (
            "Close, mutually warm relationship/banter context detected "
            f"({'; '.join(evidence)}). Crude jokes, profanity, shock-humour or copypasta "
            "between them read as playful unless someone sets a boundary, expresses hurt, "
            "or makes a real threat/controlling demand."
        )
    elif relationship == "friendly_banter":
        summary = (
            "Friendly/playful banter context detected without conflict cues "
            f"({'; '.join(evidence) or 'laughter/positive cues'})."
        )
    elif relationship == "conflict":
        summary = (
            "Conflict/boundary cues detected "
            f"({'; '.join(evidence)}); crude language is not discounted as friendly banter."
        )
    else:
        summary = "No established close/warm relationship context detected; judge messages individually."
    return {
        "relationship": relationship,
        "close_friendly": close_friendly,
        "friendly_banter": friendly_banter,
        "mutual_warmth": mutual_warmth,
        "warm_messages": warm_total,
        "playful_messages": len(playful_idxs),
        "conflict_messages": len(conflict_idxs),
        "evidence": evidence,
        "summary": summary,
    }


def _is_friendly_shock_humor(
    idx: int,
    texts: List[str],
    emo_list: List[Dict[str, float]],
    tox_list: List[Dict[str, float]],
    context: dict,
) -> bool:
    """Whether message idx is crude shock-humour/copypasta inside warm banter."""
    if not context.get("close_friendly") or not (0 <= idx < len(texts)):
        return False
    text = texts[idx] or ""
    if not text:
        return False
    emo = emo_list[idx] if idx < len(emo_list) else {}
    tox = tox_list[idx] if idx < len(tox_list) else {}
    if _message_has_conflict(text, emo, tox):
        return False
    if max(
        emo.get("anger", 0.0), emo.get("disgust", 0.0),
        emo.get("annoyance", 0.0), emo.get("disapproval", 0.0),
    ) >= 0.45:
        return False
    raw_profane = max(
        tox.get("toxic", 0.0), tox.get("obscene", 0.0), tox.get("insult", 0.0),
        tox.get("severe_toxic", 0.0), tox.get("identity_hate", 0.0),
    )
    if raw_profane < 0.55:
        return False
    # Must be embedded in warmth, not the only message in the conversation.
    has_warm_neighbor = False
    for j in range(max(0, idx - 2), min(len(texts), idx + 2)):
        if j == idx:
            continue
        emo_j = emo_list[j] if j < len(emo_list) else {}
        if _message_is_warm(texts[j] or "", emo_j):
            has_warm_neighbor = True
            break
    if not has_warm_neighbor:
        return False
    if DIRECT_INSULT_RE.search(text):
        return False
    if (
        NLI_CUE_RE.search(text) or GUILT_CONDITIONAL_RE.search(text)
        or ULTIMATUM_RE.search(text) or REPORTED_DEMAND_RE.search(text)
    ):
        return False
    if SHOCK_HUMOR_RE.search(text):
        return True
    # A real coercive demand outside a chain/shock format is not banter.
    if ACTIVE_DEMAND_RE.search(text):
        return False
    if SHOCK_ABSURD_RE.search(text):
        return True
    words = len(re.findall(r"[A-Za-z]+", text))
    return words >= 6 and raw_profane >= 0.70


def _filter_friendly_nli_flags(
    flags: List[str], text: str, emo: Dict[str, float], tox: Dict[str, float]
) -> List[str]:
    """Drop context-blind NLI false positives in an established friendly chat.

    Questions such as "Where are you even staying? At your mom's?" can trip the
    zero-shot manipulation model. In a warm relationship require a concrete
    textual conflict/control cue or strong negative affect to keep NLI flags.
    """
    if not flags:
        return flags
    if (
        NLI_CUE_RE.search(text) or GUILT_CONDITIONAL_RE.search(text)
        or ULTIMATUM_RE.search(text) or REPORTED_DEMAND_RE.search(text)
        or ACTIVE_DEMAND_RE.search(text)
        or HOSTILE_DISMISSAL_RE.match(text.strip()) or CONDESCENDING_DISMISSAL_RE.search(text)
        or YOU_ALWAYS_NEVER_RE.search(text)
        or max(tox.get("threat", 0.0), tox.get("identity_hate", 0.0)) >= 0.70
    ):
        return flags
    neg = max(
        emo.get("anger", 0.0), emo.get("annoyance", 0.0),
        emo.get("disgust", 0.0), emo.get("disapproval", 0.0),
    )
    return flags if neg >= 0.50 else []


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
    if _is_all_caps(text) and not calm and (emo.get("anger", 0.0) >= 0.35 or emo.get("annoyance", 0.0) >= 0.45):
        flags.append("all_caps")  # shouting alone is enthusiasm too ("MY BOYYYY"): needs negative affect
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
    flags: List[str],
    emo: Dict[str, float],
    is_playful: bool,
    is_positive: bool,
    is_boundary: bool,
    tone_scores: Optional[Dict[str, float]] = None,
    conflict_context: bool = False,
    text: str = "",
) -> Tuple[str, str]:
    """Resolve the canonical tone and severity from flags + rich tone scores.

    `flags` contains hard AND soft flags. `tone_scores` (from tones.py) lets the
    canonical label see nuanced/contextual tone evidence without changing the
    flag taxonomy.
    """
    ts = tone_scores or {}
    if not flags:
        soft_neg = max(
            ts.get("hurt", 0.0), ts.get("vulnerable", 0.0), ts.get("defensive", 0.0),
            ts.get("anxious", 0.0), ts.get("disappointed", 0.0),
        )
        warm_ok = not (conflict_context and soft_neg >= 0.4)
        friction_max = max((ts.get(t, 0.0) for t in tones.FRICTION_TONES), default=0.0)
        warm_max = max((ts.get(t, 0.0) for t in tones.WARM_TONES), default=0.0)
        playful_max = max(ts.get("playful", 0.0), ts.get("teasing", 0.0), ts.get("flirty", 0.0))
        # Playful only wins when friction is not competing with it. In an active
        # conflict, "amusement" is often sarcasm/defensiveness, not banter.
        challenging_joke = bool(CONFRONTATION_JOKE_RE.search(text))
        playful_ok = (
            friction_max < 0.48
            and not (conflict_context and (friction_max >= 0.42 or challenging_joke))
        )
        if is_playful and (not ts or playful_max >= 0.3) and playful_ok:
            return "playful", "none"
        if is_boundary:
            return "boundary", "none"
        # Clear apology / accountability ("I'm sorry, my bad", "I fucked that up")
        # should not be overridden by a noisy anger/annoyance emotion score.
        if max(ts.get("apologetic", 0.0), ts.get("accountable", 0.0)) >= 0.5:
            return "neutral", "none"
        if is_positive and warm_ok:
            return "positive", "none"

        if warm_max >= 0.55 and warm_ok and friction_max < 0.45 and not conflict_context:
            return "positive", "none"
        if ts.get("boundary", 0.0) >= 0.55 and friction_max < 0.6:
            return "boundary", "none"
        if playful_max >= 0.55 and playful_ok and conf_safe(ts):
            return "playful", "none"
        for label, val in sorted(ts.items(), key=lambda kv: kv[1], reverse=True):
            if val < 0.42:
                break
            if label == "critical" and val < 0.58:
                continue  # mild disapproval alone isn't criticism
            canon = tones.TONE_META.get(label, ("neutral",))[0]
            if canon in ("frustrated", "critical", "dismissive", "manipulative", "hostile", "pressuring"):
                # critical/dismissive shouldn't steal clearly warm/playful turns
                if label in ("critical",) and (is_playful or is_positive or warm_max >= 0.55):
                    continue
                return canon, "none"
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

    hostile_rich = max(ts.get("hostile", 0.0), ts.get("contemptuous", 0.0), ts.get("threatening", 0.0))
    hostile_trigger = (
        emo.get("anger", 0.0) >= 0.3
        or emo.get("disgust", 0.0) >= 0.35
        or _is_all_caps(text)
        or (ts.get("contemptuous", 0.0) >= 0.55 and ts.get("condescending", 0.0) >= 0.55)
        or bool(fs & {"aggressive", "all_caps", "toxic", "insult", "obscene", "severe_toxic", "threat", "identity_hate"})
        or bool(hard & {"aggressive", "all_caps"})
    )
    if hostile_rich >= 0.5 and hostile_trigger and "hostility" not in families:
        # Gen Z contempt ("you're cooked", "whining like a child") can carry a
        # manipulation/dismissal flag while the tone is unmistakably hostile.
        tone = "hostile"
    elif "hostility" in families:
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


def conf_safe(ts: Dict[str, float]) -> bool:
    """Playful rich tone shouldn't win when strong friction/hurt is present."""
    return max(
        ts.get("hostile", 0.0), ts.get("contemptuous", 0.0), ts.get("hurt", 0.0),
        ts.get("manipulative", 0.0), ts.get("threatening", 0.0),
    ) < 0.5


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
def classify(conversation: List[dict], uploader: Optional[str] = None) -> dict:
    """
    Analyze a reconstructed conversation for toxic, manipulative, aggressive, or problematic patterns.

    Args:
        conversation: list of {"speaker": str, "text": str} with optional "id" and
                      optional "timestamp" (epoch seconds or ISO string).
        uploader: optional name of the person asking "Am I the A-hole?" (used by
                  the A-hole mechanism; defaults to "You" or the last speaker).

    Returns:
        {
          "messages": [ {id, speaker, text, evaluated, nli_evaluated, flagged, flags, soft_signals,
                         flag_scores, tone, severity, reactive, reply_to, toxicity, behavior,
                         emotions, rule_flags, warnings, tones, tone_scores, tone_intensity,
                         tone_context, tone_validation} ... ],
          "speaker_totals": {speaker: {...counts, first_flagged_message_id...}},
          "escalation": {"first_flagged_speaker", "first_flagged_message_id"} | None,
          "bursts": [...], "highlights": [...], "warnings": [...], "summary": str,
          "tone_network": {...}, "ahole": {...},
        }
    """
    if not conversation:
        return {
            "messages": [], "speaker_totals": {}, "escalation": None, "bursts": [],
            "highlights": [], "warnings": [], "summary": "No messages to analyze.",
            "conversation_context": {
                "relationship": "neutral", "close_friendly": False, "friendly_banter": False,
                "mutual_warmth": False, "warm_messages": 0, "playful_messages": 0,
                "conflict_messages": 0, "evidence": [],
                "summary": "No messages to analyze.",
            },
            "tone_network": {"nodes": [], "edges": [], "speaker_profiles": {}, "transitions": [],
                             "relation_counts": {}, "escalation_chains": [], "repair_arcs": [],
                             "dynamic": "neutral_exchange", "summary": "No messages to analyze."},
            "ahole": ahole.build_ahole_analysis([], None, uploader, None),
        }

    load_models()
    n = len(conversation)

    texts = [_clean_text(m.get("text")) for m in conversation]
    model_texts = [_model_text(t) for t in texts]   # what the models see; rules and output keep `texts`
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

    emo_list = _score_emotions(model_texts, model_idx)
    tox_list = _score_toxicity(model_texts, model_idx)
    impolite_list = _score_impolite(model_texts, model_idx)
    conversation_context = _analyze_conversation_context(texts, emo_list, tox_list, speakers)
    shock_humor = [
        _is_friendly_shock_humor(i, texts, emo_list, tox_list, conversation_context)
        for i in range(n)
    ]
    friendly_context = bool(
        conversation_context.get("close_friendly") or conversation_context.get("friendly_banter")
    )

    # ---- decide who goes through the slow tactics model
    ctx: List[Tuple[bool, bool, bool]] = []
    premises: Dict[int, str] = {}
    for i in range(n):
        if i not in set(model_idx):
            ctx.append((False, False, False))
            continue
        emo, tox, text = emo_list[i], tox_list[i], texts[i]
        is_playful, is_positive, is_boundary = _classify_tone_context(model_texts[i], emo, tox)
        if shock_humor[i]:
            is_playful = True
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
            premises[i] = _build_premise(model_texts[i], model_texts[r] if r is not None else None)
    beh_list = _score_behavior(premises, n)

    # ---- pass 1: per-message flags
    base_flags: List[List[str]] = []       # hard, model + rule
    rule_flags_list: List[List[str]] = []  # rule-derived, hard + soft
    scores_list: List[Dict[str, float]] = []
    directed_insult: List[bool] = []

    for i in range(n):
        text, emo, tox, beh = texts[i], emo_list[i], tox_list[i], beh_list[i]
        is_playful, is_positive, is_boundary = ctx[i]

        tox_flags = (
            _toxicity_flags(tox, is_playful, text, emo, _is_corroborated(emo, impolite_list[i]))
            if i in model_idx else []
        )
        beh_flags = _behavior_flags(beh, is_playful)
        if friendly_context and not shock_humor[i] and beh_flags:
            beh_flags = _filter_friendly_nli_flags(beh_flags, text, emo, tox)
        if SELF_DEPRECATION_RE.search(text):  # "I'm an asshole" is accountability, not an insult to the other person
            tox_flags = [f for f in tox_flags if f not in ("toxic", "insult", "obscene")]
            beh_flags = [f for f in beh_flags if f != "aggressive"]
        # Accusing someone of a past demand ("You literally demanded a photo to
        # prove where I am") is a complaint, not the speaker issuing a demand.
        reported_demand = bool(REPORTED_DEMAND_RE.search(text)) and not ACTIVE_DEMAND_RE.search(text)
        if reported_demand:
            beh_flags = [f for f in beh_flags if f != "unreasonable demand"]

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
        if reported_demand:
            rule_flags = [f for f in rule_flags if f != "unreasonable demand"]

        # Shouting that already passed the negative-affect gate (see _detect_message_rules) and shows real
        # anger is aggressive, even when no toxicity model fires (lowercased model input lowers anger scores).
        if "all_caps" in rule_flags and "aggressive" not in beh_flags and emo.get("anger", 0.0) >= 0.40:
            beh_flags.append("aggressive")

        scores: Dict[str, float] = {}
        if shock_humor[i]:
            # Friendly shock-humour / copypasta is banter, not abuse or coercion.
            # Keep only explicit safety labels (real threats/identity hate).
            keep = {"threat", "identity_hate"}
            tox_flags = [f for f in tox_flags if f in keep]
            beh_flags = []
            rule_flags = [f for f in rule_flags if f in keep]
            scores = {f: tox.get(f, 0.0) for f in tox_flags}
        else:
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

    # ---- pass 3: finalise in order (so `reactive` can look at the reply target
    # and rich tone context can look at earlier turns)
    analyzed: List[dict] = []
    tone_history: List[dict] = []
    for i in range(n):
        hard = base_flags[i]
        soft = [f for f in rule_flags_list[i] if f in SOFT_FLAGS]
        is_playful, is_positive, is_boundary = ctx[i]
        emo = emo_list[i]
        # Conflict context: was a recent turn flagged or emotionally heated?
        conflict_context = any(
            m.get("flagged") or m.get("tone") in ("hostile", "manipulative", "dismissive", "critical", "frustrated")
            for m in tone_history[-3:]
        )
        base_ts = tones.base_tone_scores(
            texts[i], emo, tox_list[i], beh_list[i], hard, soft, impolite_list[i],
            is_playful, is_positive, is_boundary,
        )
        adj_ts, tone_notes, tone_ctx = tones.apply_context(base_ts, texts[i], tone_history, emo, speakers[i])
        if shock_humor[i]:
            # Crude copypasta/shock-humour inside an established warm bond reads
            # as playful teasing: boost the warm read and damp friction/noise.
            adj_ts["playful"] = max(adj_ts.get("playful", 0.0), 0.85)
            adj_ts["teasing"] = max(adj_ts.get("teasing", 0.0), 0.55)
            for lbl in tones.FRICTION_TONES:
                if lbl in adj_ts:
                    adj_ts[lbl] = round(adj_ts[lbl] * 0.2, 4)
            for lbl in ("neutral", "matter_of_fact"):
                if lbl in adj_ts:
                    adj_ts[lbl] = round(adj_ts[lbl] * 0.35, 4)
            tone_notes.append("friendly_shock_humor_banter")
        # Post-flagging validation: drop tones that have no support in the text,
        # flags, context or matching emotion before tone assignment/output/network.
        validated_ts, tone_validation = tones.validate_tone_scores(
            adj_ts, texts[i], emo, hard, soft, tone_notes,
            is_playful=is_playful, is_positive=is_positive, is_boundary=is_boundary,
        )
        tone, severity = _determine_tone_and_severity(
            hard + soft, emo, is_playful, is_positive, is_boundary, validated_ts, conflict_context, texts[i]
        )
        validated_tone, tone_adjustment = tones.validate_canonical_tone(
            tone, validated_ts, hard, soft, emo,
            is_playful=is_playful, is_positive=is_positive, is_boundary=is_boundary,
        )
        if tone_adjustment:
            tone = validated_tone
            tone_validation["canonical_adjustment"] = tone_adjustment
        validation_out = {k: v for k, v in tone_validation.items() if k != "details"}
        intensity = tones.tone_intensity(validated_ts or adj_ts, texts[i], emo)
        top = tones.top_tones(
            validated_ts, k=6, minimum=0.12, details=tone_validation.get("details"),
        )

        r = reply_idx[i]
        target_strong = r is not None and analyzed[r]["flagged"] and (
            analyzed[r]["severity"] == "high"
            or max(analyzed[r]["flag_scores"].values(), default=0.0) >= REACTIVE_MIN_SCORE
        )
        reactive = bool(hard) and target_strong
        warnings = []
        if non_latin[i]:
            warnings.append("non_latin_script_not_scored")
        item = {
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
            "tone_intensity": intensity,
            "tones": top,
            "tone_scores": {k: round(v, 3) for k, v in sorted(validated_ts.items(), key=lambda kv: kv[1], reverse=True) if v >= 0.05},
            "tone_validation": validation_out,
            "tone_context": {
                "prev_message_id": tone_ctx.get("prev_message_id"),
                "prev_other_id": tone_ctx.get("prev_other_id"),
                "prev_other_tone": tone_ctx.get("prev_other_tone"),
                "notes": tone_notes,
            },
            "severity": severity,
            "reactive": reactive,
            "reply_to": ids[r] if r is not None else None,
            "toxicity": tox_list[i],
            "impolite": impolite_list[i],
            "behavior": beh_list[i],
            "emotions": {k: v for k, v in sorted(emo.items(), key=lambda kv: kv[1], reverse=True)[:3] if v >= 0.15},
            "rule_flags": rule_flags_list[i],
            "warnings": warnings,
        }
        analyzed.append(item)
        tone_history.append({
            "id": ids[i], "speaker": speakers[i], "text": texts[i], "tone": tone,
            "tones": validated_ts, "flagged": bool(hard), "intensity": intensity,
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

    tone_network = tones.build_tone_network(analyzed)
    speaker_order = list(dict.fromkeys(speakers))
    ahole_result = ahole.build_ahole_analysis(analyzed, speaker_order, uploader, tone_network)

    return {
        "messages": analyzed,
        "speaker_totals": totals,
        "escalation": escalation,
        "bursts": burst_info,
        "highlights": highlights,
        "warnings": warnings,
        "summary": "; ".join(parts) + ".",
        "conversation_context": conversation_context,
        "tone_network": tone_network,
        "ahole": ahole_result,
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
