"""
main.py - FastAPI backend.

Run:  uvicorn main:app --reload
Docs: http://127.0.0.1:8000/docs  (you can test /extract right there)
"""
from typing import List

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, UnidentifiedImageError

import ocr
import profiles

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


@app.get("/")
def health():
    return {"status": "ok"}


@app.post("/extract")
def extract(
    files: List[UploadFile] = File(..., description="Chat screenshots, in chronological order"),
    left_name: str = Form("Them"),
    right_name: str = Form("You"),
    chat_app: str = Form("auto", description="auto | whatsapp | instagram | imessage | sms | generic"),
):
    if chat_app != "auto" and chat_app not in profiles.PROFILES:
        raise HTTPException(400, f"chat_app must be 'auto' or one of: {', '.join(profiles.PROFILES)}")

    if not files:
        raise HTTPException(400, "Upload at least one screenshot.")
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"Upload at most {MAX_FILES} screenshots.")

    left_name = left_name.strip() or "Them"
    right_name = right_name.strip() or "You"

    images = []
    for f in files:
        data = f.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"{f.filename} is larger than 10 MB.")
        try:
            f.file.seek(0)
            img = Image.open(f.file)
            img.load()
        except (UnidentifiedImageError, OSError):
            raise HTTPException(400, f"{f.filename} is not a valid image.")
        images.append(img)

    result = ocr.build_conversation(images, left_name, right_name, chat_app)
    if not result["conversation"]:
        raise HTTPException(422, "No text could be extracted from the screenshots.")
    return result
