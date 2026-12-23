"""
timestamps.py - find chat timestamps in OCR output and order screenshots by them.

Screenshots are sorted by the earliest timestamp visible in each one. If every
image has a usable timestamp, the order is automatic. If even one image has no
timestamp, the caller must ask the user for the order instead of guessing.
"""
from datetime import date
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple


# ---------- date / time vocabulary ----------

RELATIVE_DAYS = {
    "today": 0,
    "yesterday": -1,
}

WEEKDAYS = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tues": 1, "tue": 1,
    "wednesday": 2, "weds": 2, "wed": 2,
    "thursday": 3, "thurs": 3, "thur": 3, "thu": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}

MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

_MONTH_TOKEN = (
    r"(?<![a-z])(january|jan|february|feb|march|mar|april|apr|may|june|jun|"
    r"july|jul|august|aug|september|sept|sep|october|oct|november|nov|december|dec)"
    r"\.?(?![a-z])"
)
_WEEKDAY_TOKEN = (
    r"(?<![a-z])(?:monday|mon|tuesday|tues|tue|wednesday|weds|wed|thursday|thurs|thur|thu|"
    r"friday|fri|saturday|sat|sunday|sun)\.?(?![a-z])"
)
_RELATIVE_TOKEN = r"(?<![a-z])(?:today|yesterday)(?![a-z])"

_ISO_DATE = re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
_DMY_NAME = re.compile(
    r"(?<![\d])(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH_TOKEN +
    r"(?:,?\s*(\d{4}|\d{2}))?(?!\d)",
    re.I,
)
_MDY_NAME = re.compile(
    _MONTH_TOKEN + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?!\d)(?:,?\s*(\d{4}|\d{2}))?", re.I
)
_NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})(?!\d)")
_WEEKDAY_SEARCH = re.compile(_WEEKDAY_TOKEN, re.I)
_RELATIVE_SEARCH = re.compile(_RELATIVE_TOKEN, re.I)

# 12-hour time with AM/PM: 10:42 PM, 10.42 p.m., 9:05am
_TIME12 = re.compile(
    r"(?<![\d:])(1[0-2]|0?[1-9])\s*[:.]\s*([0-5]\d)\s*([ap])\.?\s*m\.?(?![a-z])",
    re.I,
)
# 24-hour (or bare) clock time: 22:42, 09:05
_TIME24 = re.compile(
    r"(?<![\d:])(2[0-3]|[01]?\d)\s*:\s*([0-5]\d)(?!\d|\s*[ap]\.?\s*m\b)",
    re.I,
)

# Lines that are receipts or UI states, not conversation timestamps.
_RECEIPT_LIKE = re.compile(
    r"^(?:read|seen|delivered|sent|edited|sending|failed|typing|online|last seen)\b",
    re.I,
)

_TRAIL_CLEAN = re.compile(r"[\s.,;:!|/\\\-–—()\[\]{}✓✔√vV]+$")
_CONNECTOR_WORDS = {"at", "on", "of", "the", "around", "by"} | set(WEEKDAYS)


# ---------- helpers ----------

def _as_lower(text: str) -> str:
    return (text or "").lower()


def _prepare_text(text: str) -> str:
    """Normalize OCR whitespace and trim decorative punctuation/ticks."""
    s = unicodedata.normalize("NFKC", text or "")
    s = s.replace("—", "-").replace("–", "-").replace("’", "'")
    s = " ".join(s.split())
    s = re.sub(r"^[\s|•·,;:\-\[\](){}<>]+", "", s)
    s = re.sub(r"[\s|•·,;:\-\[\](){}<>]+$", "", s)
    s = re.sub(r"\s*(?:[✓✔√]+|[vV]{2,3})\s*$", "", s).strip()
    return s


def _year_value(raw: Optional[str]) -> Optional[int]:
    if not raw:
        return None
    y = int(raw)
    if len(raw) == 2:
        return 2000 + y if y <= 69 else 1900 + y
    return y


def _day_ordinal(year: Optional[int], month: int, day: int) -> Optional[int]:
    """Days relative to local today (Today = 0, Yesterday = -1)."""
    today = date.today()
    if year is None:
        # A yearless date is assumed to be the most recent occurrence.
        if (month, day) > (today.month, today.day):
            year = today.year - 1
        else:
            year = today.year
    try:
        return date(year, month, day).toordinal() - today.toordinal()
    except ValueError:
        return None


def _weekday_day(word: str) -> Optional[int]:
    today = date.today()
    wd = WEEKDAYS.get(word.lower().rstrip("."))
    if wd is None:
        return None
    back = (today.weekday() - wd) % 7
    return -back


def _month_number(word: str) -> Optional[int]:
    return MONTHS.get(word.lower().rstrip("."))


def _find_date(text: str) -> Optional[Tuple[int, int, int]]:
    """Return (relative_day, start, end) for the first date expression in text."""
    # ISO date first: 2026-12-12
    m = _ISO_DATE.search(text)
    if m:
        day = _day_ordinal(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if day is not None:
            return day, m.start(), m.end()

    # 12 December 2026 / 12 Dec
    for m in _DMY_NAME.finditer(text):
        mon = _month_number(m.group(2))
        if mon is None:
            continue
        day = _day_ordinal(_year_value(m.group(3)), mon, int(m.group(1)))
        if day is not None:
            return day, m.start(), m.end()

    # December 12, 2026 / Dec 12
    for m in _MDY_NAME.finditer(text):
        mon = _month_number(m.group(1))
        if mon is None:
            continue
        day = _day_ordinal(_year_value(m.group(3)), mon, int(m.group(2)))
        if day is not None:
            return day, m.start(), m.end()

    # Numeric date: 12/12/2026. Resolve ambiguous dates as month/day (US),
    # unless one component is clearly a day (> 12).
    m = _NUMERIC_DATE.search(text)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), _year_value(m.group(3))
        if a > 12 and b <= 12:
            mon, d = b, a
        elif b > 12 and a <= 12:
            mon, d = a, b
        else:
            mon, d = a, b
        day = _day_ordinal(y, mon, d)
        if day is not None:
            return day, m.start(), m.end()

    # Today / Yesterday
    m = _RELATIVE_SEARCH.search(text)
    if m:
        return RELATIVE_DAYS[m.group(0).lower()], m.start(), m.end()

    # Weekday names
    m = _WEEKDAY_SEARCH.search(text)
    if m:
        day = _weekday_day(m.group(0))
        if day is not None:
            return day, m.start(), m.end()

    return None


def _time_from_match(m: re.Match) -> Tuple[int, int, bool]:
    """Return (minute_of_day, end_index, has_ampm) for a time regex match."""
    hour = int(m.group(1))
    minute = int(m.group(2))
    has_ampm = len(m.groups()) >= 3 and bool(m.group(3))
    if has_ampm:
        ampm = m.group(3).lower()
        hour = hour % 12 + (12 if ampm == "p" else 0)
    return hour * 60 + minute, m.end(), has_ampm


def _find_time(text: str) -> Optional[Tuple[int, int, int]]:
    """Return (minute_of_day, start, end) for the first clock time in text."""
    m = _TIME12.search(text)
    if m:
        minute, end, _ = _time_from_match(m)
        return minute, m.start(), end
    m = _TIME24.search(text)
    if m:
        minute, end, _ = _time_from_match(m)
        return minute, m.start(), end
    return None


def _tail_is_empty(tail: str) -> bool:
    return tail.strip(" \t\r\n.,;:!|/\\-–—()[]{}✓✔√vV") == ""


# ---------- public extraction ----------

def extract_timestamps(boxes: List[Any], width: int, height: int) -> List[Dict[str, Any]]:
    """Collect timestamp observations from raw OCR boxes before chrome is dropped.

    Dates in the status bar (top 6% of the image) are ignored. Pure timestamp
    labels ("Today 10:42 PM", "Yesterday", "12 December 2026", "10:42 PM") are
    strong evidence. A clock time at the end of a message ("... see you at 9:30 PM")
    is kept as a weak fallback used only when no strong timed label exists.
    """
    if not boxes:
        return []

    # Group raw OCR boxes into visual rows the same way build_lines does.
    ordered = sorted(
        [b for b in boxes if getattr(b, "text", None)],
        key=lambda b: (b.cy, b.x0),
    )
    rows: List[Dict[str, Any]] = []
    for b in ordered:
        b_h = getattr(b, "h", 0) or 1
        if rows and abs(b.cy - rows[-1]["cy"]) < 0.5 * max(b_h, rows[-1]["h"]):
            row = rows[-1]
            row["boxes"].append(b)
            # Keep the running row centre simple and stable.
            row["cy"] = sum(x.cy for x in row["boxes"]) / len(row["boxes"])
            row["h"] = max(row["h"], b_h)
        else:
            rows.append({"boxes": [b], "cy": b.cy, "h": b_h})

    observations: List[Dict[str, Any]] = []
    seen = set()

    def add(obs: Dict[str, Any], pos: int) -> None:
        key = (obs["text"].lower(), obs.get("day"), obs.get("minute"), obs["kind"], obs["strong"])
        if key in seen:
            return
        seen.add(key)
        obs["_pos"] = pos
        observations.append(obs)

    for pos, row in enumerate(rows):
        # Phone status bar / input bar are not chat timestamps.
        if row["cy"] < 0.06 * height or row["cy"] > 0.95 * height:
            continue
        text = " ".join(b.text for b in sorted(row["boxes"], key=lambda b: b.x0))
        text = " ".join(text.split()).strip()
        if not text:
            continue
        candidate = _prepare_text(text)
        if not candidate or _RECEIPT_LIKE.match(candidate):
            continue

        # 1) Whole row is a timestamp/date label.
        pure = _parse_pure_timestamp(candidate)
        if pure:
            add(pure, pos)
            continue

        # 2) Weak fallback: time at the end of a message row (common in bubbles).
        if len(candidate) > 3:
            trailing = _trailing_time(candidate)
            if trailing:
                add(trailing, pos)

    return observations


def _parse_pure_timestamp(candidate: str) -> Optional[Dict[str, Any]]:
    if len(candidate) > 80:
        return None
    date_info = _find_date(candidate)
    time_info = _find_time(candidate)
    if not date_info and not time_info:
        return None

    # Everything except the date/time tokens must be a harmless connector.
    spans = []
    if date_info:
        spans.append((date_info[1], date_info[2]))
    if time_info:
        spans.append((time_info[1], time_info[2]))
    spans.sort()
    if len(spans) == 2 and spans[1][0] < spans[0][1]:
        return None
    chars = list(candidate)
    for start, end in spans:
        for i in range(start, min(end, len(chars))):
            chars[i] = " "
    residual = re.sub(r"[^a-z0-9]+", " ", "".join(chars).lower()).split()
    if any(tok not in _CONNECTOR_WORDS for tok in residual):
        return None

    day = date_info[0] if date_info else None
    minute = time_info[0] if time_info else None
    if day is not None and minute is not None:
        kind = "datetime"
    elif day is not None:
        kind = "date"
    else:
        kind = "time"
    return {
        "text": candidate,
        "day": day,
        "minute": minute,
        "kind": kind,
        "strong": True,
    }


def _trailing_time(candidate: str) -> Optional[Dict[str, Any]]:
    # Prefer an AM/PM match that ends the row.
    matches = list(_TIME12.finditer(candidate))
    if matches:
        m = matches[-1]
        if _tail_is_empty(candidate[m.end():]):
            minute, _, _ = _time_from_match(m)
            return {
                "text": candidate[m.start():m.end()].strip(),
                "day": None,
                "minute": minute,
                "kind": "time",
                "strong": False,
            }

    matches = list(_TIME24.finditer(candidate))
    if matches:
        m = matches[-1]
        if _tail_is_empty(candidate[m.end():]):
            minute, _, _ = _time_from_match(m)
            return {
                "text": candidate[m.start():m.end()].strip(),
                "day": None,
                "minute": minute,
                "kind": "time",
                "strong": False,
            }
    return None


# ---------- summarising + ordering ----------

def _effective_items(timestamps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Resolve weak fallback times and attach each time-only item to its date chip."""
    items = [
        dict(t) for t in (timestamps or [])
        if isinstance(t, dict) and (t.get("day") is not None or t.get("minute") is not None)
    ]
    if not items:
        return []

    # If any strong timed label exists, weak trailing sentence-times are ignored.
    has_strong_time = any(t.get("strong", True) and t.get("minute") is not None for t in items)
    if has_strong_time:
        items = [t for t in items if t.get("strong", True)]

    items.sort(key=lambda t: (t.get("_pos", 10**6), t.get("text", "")))

    first_date = next((t.get("day") for t in items if t.get("day") is not None), None)
    current_day: Optional[int] = first_date
    for t in items:
        if t.get("day") is not None:
            current_day = t["day"]
        else:
            t["day"] = current_day if current_day is not None else 0
    return items


def summarize_timestamps(timestamps: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Return display labels plus the earliest/latest ordering keys for one image."""
    items = _effective_items(timestamps)
    if not items:
        return {
            "detected": False,
            "labels": [],
            "start": None,
            "end": None,
            "start_key": None,
            "end_key": None,
        }

    def key(t: Dict[str, Any]) -> int:
        return int(t.get("day") or 0) * 1440 + int(t.get("minute") or 0)

    keyed = [(key(t), idx, t) for idx, t in enumerate(items)]
    start_key, _, start_obs = min(keyed, key=lambda x: (x[0], x[1]))
    timed = [x for x in keyed if x[2].get("minute") is not None]
    if timed:
        end_key, _, end_obs = max(timed, key=lambda x: (x[0], x[1]))
    else:
        end_key, _, end_obs = max(keyed, key=lambda x: (x[0], x[1]))

    labels = []
    for t in items:
        label = t.get("text")
        if label and label not in labels:
            labels.append(label)

    return {
        "detected": True,
        "labels": labels[:8],
        "start": start_obs.get("text"),
        "end": end_obs.get("text"),
        "start_key": start_key,
        "end_key": end_key,
    }


def plan_order(images: List[Dict[str, Any]], mode: str = "auto") -> Dict[str, Any]:
    """Plan the screenshot order.

    images: [{"index": 1-based upload index, "filename": str, "timestamps": [...]}]
    mode:   "auto" sorts by timestamps when every image has one; "manual" trusts
            the current upload order.

    Returns {"method", "needs_order", "order", "images", "reordered"}.
    `order` is a list of the original 1-based image indices, or None when the
    caller must ask the user.
    """
    if mode not in {"auto", "manual"}:
        raise ValueError("mode must be 'auto' or 'manual'")

    infos = []
    for i, item in enumerate(images):
        summary = summarize_timestamps(item.get("timestamps") or [])
        infos.append({
            "index": int(item.get("index", i + 1)),
            "filename": item.get("filename") or f"image_{i + 1}",
            "has_timestamp": summary["detected"],
            "timestamps": summary["labels"],
            "start": summary["start"],
            "end": summary["end"],
            "_start_key": summary["start_key"],
            "_end_key": summary["end_key"],
        })

    public_infos = [
        {k: v for k, v in info.items() if not k.startswith("_")}
        for info in infos
    ]

    def result(method: str, needs_order: bool, order: Optional[List[int]]) -> Dict[str, Any]:
        return {
            "method": method,
            "needs_order": needs_order,
            "order": order,
            "reordered": bool(order is not None and order != [x["index"] for x in infos]),
            "images": public_infos,
        }

    if len(infos) <= 1:
        order = [infos[0]["index"]] if infos else []
        return result("manual", False, order) if mode == "manual" else result("single", False, order)

    if mode == "manual":
        return result("manual", False, [info["index"] for info in infos])

    if all(info["has_timestamp"] for info in infos):
        keys = [(info["_start_key"], info["_end_key"]) for info in infos]
        # Ties mean the timestamps do not distinguish those screenshots, so do
        # not guess based on upload order; ask the user instead.
        if len(set(keys)) == len(keys):
            ordered = sorted(
                infos,
                key=lambda info: (info["_start_key"], info["_end_key"], info["index"]),
            )
            return result("timestamps", False, [info["index"] for info in ordered])

    return result("manual_required", True, None)
