"""
main.py - FastAPI backend.

Run:  uvicorn main:app --reload
Docs: http://127.0.0.1:8000/docs  (you can test /extract right there)
"""
import hashlib
import io
import os
import threading
import uuid
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

import classifier
import ocr
import profiles
import timestamps
import verdict

app = FastAPI(title="Am I the A-hole? - API")

# Allow the frontend (running on another port) to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # tighten this later (e.g. your frontend's URL)
    allow_methods=["*"],
    allow_headers=["*"],
)

MAX_FILES = 10
MAX_BYTES = 10 * 1024 * 1024  # 10 MB per image
VERDICT_DIR = Path(os.getenv("VERDICT_DIR", Path(__file__).resolve().parent / "verdicts"))

# OCR is the slow part of /extract. Keep a small in-memory cache keyed by image
# content so the second request (after the user orders screenshots manually)
# does not re-run EasyOCR on the same files.
_OCR_CACHE_MAX = 32
_OCR_CACHE = OrderedDict()
_OCR_CACHE_LOCK = threading.Lock()


def _ocr_cached(data: bytes, app: str) -> dict:
    key = (hashlib.sha256(data).hexdigest(), app)
    with _OCR_CACHE_LOCK:
        cached = _OCR_CACHE.get(key)
        if cached is not None:
            _OCR_CACHE.move_to_end(key)
            return cached

    with Image.open(io.BytesIO(data)) as img:
        img.load()
        res = ocr.extract_image(img, app)

    cached = {
        "messages": res["messages"],
        "stats": res["stats"],
        "timestamps": res.get("timestamps", []),
    }
    with _OCR_CACHE_LOCK:
        _OCR_CACHE[key] = cached
        _OCR_CACHE.move_to_end(key)
        while len(_OCR_CACHE) > _OCR_CACHE_MAX:
            _OCR_CACHE.popitem(last=False)
    return cached


@app.get("/")
def health():
    return {"status": "ok"}


@app.post("/extract")
def extract(
    files: List[UploadFile] = File(..., description="Chat screenshots, in any order"),
    left_name: str = Form("Them"),
    right_name: str = Form("You"),
    chat_app: str = Form("auto", description="auto | whatsapp | instagram | imessage | sms | generic"),
    order_mode: str = Form("auto", description="auto | manual"),
):
    if chat_app != "auto" and chat_app not in profiles.PROFILES:
        raise HTTPException(400, f"chat_app must be 'auto' or one of: {', '.join(profiles.PROFILES)}")
    order_mode = (order_mode or "auto").strip().lower()
    if order_mode not in {"auto", "manual"}:
        raise HTTPException(400, "order_mode must be 'auto' or 'manual'.")

    if not files:
        raise HTTPException(400, "Upload at least one screenshot.")
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"Upload at most {MAX_FILES} screenshots.")

    left_name = left_name.strip() or "Them"
    right_name = right_name.strip() or "You"

    per_image = []
    for i, f in enumerate(files):
        name = f.filename or f"image_{i + 1}"
        data = f.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"{name} is larger than 10 MB.")
        try:
            result = _ocr_cached(data, chat_app)
        except (UnidentifiedImageError, OSError, ValueError):
            raise HTTPException(400, f"{name} is not a valid image.")
        per_image.append({"index": i + 1, "filename": name, "result": result})

    plan = timestamps.plan_order(
        [
            {
                "index": item["index"],
                "filename": item["filename"],
                "timestamps": item["result"].get("timestamps", []),
            }
            for item in per_image
        ],
        mode=order_mode,
    )
    if plan["needs_order"]:
        return {"needs_order": True, "ordering": plan}

    by_index = {item["index"]: item["result"] for item in per_image}
    ordered_results = [by_index[index] for index in plan["order"]]
    result = ocr.stitch_conversation(ordered_results, left_name, right_name)
    if not result["conversation"]:
        raise HTTPException(422, "No text could be extracted from the screenshots.")
    result["metadata"]["ordering"] = {
        "method": plan["method"],
        "reordered": plan["reordered"],
        "order": plan["order"],
        "images": plan["images"],
    }
    return result


# ----------------------------------------------------------------------------- /analyze
class Message(BaseModel):
    id: int
    speaker: str
    text: str


class AnalyzeRequest(BaseModel):
    conversation: List[Message] = Field(..., min_length=1)
    speakers: Optional[List[str]] = None
    uploader: Optional[str] = None   # who is asking "Am I the A-hole?" (defaults to "You")


def format_verdict_text(result: dict, conversation: List[dict], classification: dict) -> str:
    """Plain-text verdict report: verdict, explanation, problematic messages, perspectives."""
    text_by_id = {m["id"]: m["text"] for m in conversation}
    cls_by_id = {m["id"]: m for m in classification["messages"]}

    out = [
        "AM I THE A-HOLE? - VERDICT",
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        f"VERDICT: {result['verdict']}",
        "",
        "EXPLANATION",
        result["explanation"],
        "",
        "PROBLEMATIC MESSAGES",
    ]
    if result["problematic_messages"]:
        for p in result["problematic_messages"]:
            c = cls_by_id.get(p["id"], {})
            out.append(f"#{p['id']} {p['speaker']}: {text_by_id.get(p['id'], '')}")
            out.append(f"    Reason: {p['reason']}")
            out.append(
                f"    Tone/severity: {c.get('tone', 'n/a')}/{c.get('severity', 'n/a')}"
                f" | Flags: {', '.join(c.get('flags', [])) or 'none'}"
            )
            rich_items = [
                t for t in (c.get("tones") or [])
                if isinstance(t, dict) and t.get("label")
            ][:3]
            if rich_items:
                out.append("    Rich tones: " + ", ".join(
                    f"{t.get('label')} ({t.get('score')})" for t in rich_items
                ))
                for t in rich_items[:2]:
                    why = t.get("why") or t.get("description")
                    if why:
                        out.append(f"      - {t.get('label')}: {why}")
            dropped = (c.get("tone_validation") or {}).get("dropped") or []
            if dropped:
                out.append("    Dropped unsupported tones: " + ", ".join(
                    f"{d.get('label')} ({d.get('reason', 'unsupported')})"
                    for d in dropped[:4] if isinstance(d, dict)
                ))
    else:
        out.append("None")
    out += ["", "PERSPECTIVES"]
    for speaker, view in result["perspectives"].items():
        out.append(f"{speaker}: {view}")
    out += ["", "CLASSIFIER SUMMARY", classification["summary"]]
    conv_ctx = classification.get("conversation_context")
    if isinstance(conv_ctx, dict) and conv_ctx.get("summary"):
        out.append(f"Relationship context: {conv_ctx['summary']}")
    network = classification.get("tone_network")
    if isinstance(network, dict) and network.get("summary"):
        out.append(network["summary"])
    mech = classification.get("ahole")
    if isinstance(mech, dict):
        out += [
            "",
            "A-HOLE MECHANISM (behaviour math + emotional context)",
            f"Likely A-hole: {mech.get('likely_ahole')} | Verdict lean: {mech.get('verdict_lean')} | Confidence: {mech.get('confidence')}",
        ]
        if mech.get("formula"):
            out.append(f"Formula: {mech['formula']}")
        if mech.get("math_read"):
            out.append(f"Math: {mech['math_read']}")
        if mech.get("emotional_read"):
            out.append(f"Emotional read: {mech['emotional_read']}")
        for reason in (mech.get("reasons") or [])[:6]:
            out.append(f"- {reason}")
    out.append("")
    return "\n".join(out)


@app.post("/analyze")
def analyze(req: AnalyzeRequest):
    conversation = [m.model_dump() for m in req.conversation]
    if len({m["id"] for m in conversation}) != len(conversation):
        raise HTTPException(400, "Message ids must be unique.")

    classification = classifier.classify(conversation, uploader=req.uploader)

    try:
        result = verdict.generate_verdict(conversation, classification, req.speakers, req.uploader)
    except verdict.VerdictTimeoutError as e:
        raise HTTPException(504, str(e))
    except verdict.VerdictRateLimitError as e:
        raise HTTPException(429, str(e))
    except verdict.VerdictConnectionError as e:
        raise HTTPException(503, str(e))
    except verdict.VerdictError as e:
        raise HTTPException(502, str(e))

    text = format_verdict_text(result, conversation, classification)
    VERDICT_DIR.mkdir(parents=True, exist_ok=True)
    path = VERDICT_DIR / f"verdict_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.txt"
    path.write_text(text, encoding="utf-8")

    return {**result, "classification": classification, "verdict_file": str(path), "verdict_text": text}
