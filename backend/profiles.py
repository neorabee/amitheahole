"""
profiles.py - per-app settings for chat screenshots.

Each profile says:
  - how much of the top/bottom of the screenshot is app chrome (header, input bar)
  - which short lines are app noise (read receipts, "Seen", "Delivered", ...)

The crop percentages are STARTING POINTS. Phones differ, so check them with
`python test_ocr.py shot.png --debug` (red boxes = ignored text) and adjust.
Text inside a chat bubble is always kept, even inside the crop zone, so screenshots
that were already cropped (no header / input bar) still work.
"""
import re
from dataclasses import dataclass, field
from typing import List


# Delivery receipts that look the same in every app: "Read 7:27 PM", "Delivered", "Seen 2h ago", ...
RECEIPT = re.compile(
    r"(read|delivered|seen|sent)(\s+(just now|today|yesterday|\d{1,2}[:.]\d{2}\s*[ap]?\.?m?\.?|\d+\s*[smhd]( ago)?))?(\s*[✓✔√]{1,3})?"
)


@dataclass
class Profile:
    name: str
    top_crop: float
    bottom_crop: float
    noise: List[str] = field(default_factory=list)   # regexes, matched against the FULL lowercase text of a box

    def is_noise(self, text: str) -> bool:
        t = text.strip().lower()
        return bool(RECEIPT.fullmatch(t)) or any(re.fullmatch(p, t) for p in self.noise)


PROFILES = {
    "generic": Profile("generic", 0.12, 0.09, [
        r"online", r"typing\.*", r"last seen.*",
        r"(today|yesterday)\b.*",
        r"active (now|today|\d+\s*[smhd] ago)",
        r"liked a message",
        r"type a message[.…]*", r"message[.…]*",
        r"aa", r"gif",
    ]),

    "whatsapp": Profile("whatsapp", 0.12, 0.09, [
        r"online", r"typing\.*", r"last seen.*",
        r"(today|yesterday)",
        r"\d{1,2}\s+[a-z]+\s+\d{4}",                 # date chips: "12 December 2026"
        r".*end-to-end encrypted.*", r".*messages and calls.*",
        r"type a message", r"message", r"edited\.*",
    ]),

    "instagram": Profile("instagram", 0.14, 0.10, [
        r"seen", r"delivered", r"sent",
        r"seen (just now|\d+\s*[smhd]( ago)?)",
        r"active (now|today|\d+\s*[smhd] ago)",
        r"liked a message",
        r"message[.…]*", r"send message",
    ]),

    "imessage": Profile("imessage", 0.13, 0.09, [
        r"delivered", r"sent", r"imessage", r"text message",
        r"read( \d{1,2}[:.]\d{2}\s*[ap]?\.?m?\.?)?",
        r"notify anyway", r"(today|yesterday)\b.*",
        r"message", r"edited\.*",
    ]),

    "sms": Profile("sms", 0.12, 0.09, [
        r"delivered", r"sent", r"sending\.*", r"read",
        r"(rcs|sms|text|chat) message", r"failed.*",
        r"(today|yesterday)\b.*", r"message", r"edited\.*",
    ]),
}

# Words in the screenshot that hint at which app it is (each match = +2 points).
APP_KEYWORDS = {
    "whatsapp": [r"end-to-end encrypted", r"whatsapp", r"type a message", r"last seen", r"messages and calls"],
    "instagram": [r"instagram", r"active now", r"active today", r"seen just now", r"liked a message"],
    "imessage": [r"imessage", r"\bdelivered\b", r"\bread \d{1,2}:\d{2}", r"notify anyway"],
    "sms": [r"\brcs\b", r"\bsms\b", r"google messages", r"chat features"],
}


def get_profile(name: str) -> Profile:
    if name not in PROFILES:
        raise ValueError(f"Unknown app '{name}'. Choose from: auto, {', '.join(PROFILES)}")
    return PROFILES[name]
