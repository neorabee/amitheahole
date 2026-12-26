# Am I the A-hole?

Upload screenshots of a chat, and this app reconstructs the conversation, flags problematic messages and risky tones, and asks an LLM to rule on who was in the wrong.

It is built for the classic AITA question: **was the person asking the question the a-hole?** The output is a verdict — `NTA` (Not the A-hole), `YTA` (You're the A-hole), `ESH` (Everyone sucks here), or `NAH` (No A-holes here) — with an explanation, cited problematic messages, and both sides' perspectives.

Think of it as a local-first forensic tool for chat screenshots:

1. **Evidence** — drop in screenshots from WhatsApp, Instagram, iMessage, SMS, or generic chat UIs.
2. **Review** — OCR extracts the messages, stitches overlapping screenshots together, orders them by timestamps (or asks you to order them manually), and lets you confirm who is who.
3. **Verdict** — a behaviour classifier produces evidence and tone analysis, then an OpenAI-compatible LLM writes the final ruling.

> This is a toy/experimental project, not a court of law. OCR and classifiers make mistakes, and the LLM can be wrong. Do not use it to harass, dox, or make real-world accusations.

---

## What's in the box

| Part | What it does |
| --- | --- |
| `backend/` | FastAPI API that handles uploads, OCR, screenshot ordering/stitching, classification, and verdict generation. |
| `frontend/` | React + Vite single-page app with the upload, review, and verdict screens. |
| `backend/classifier.py` | Hugging Face models for emotion, toxicity, politeness, and zero-shot behaviour tactics, plus regex rules and conversation context. |
| `backend/tones.py` | Rich tone taxonomy (slang, emoji, context, tone network graphs, escalation/repair arcs). |
| `backend/ahole.py` | Deterministic, inspectable "who is more at fault" scoring used as a hint by the LLM and shown in the UI. |
| `backend/verdict.py` | Strict, Pydantic-validated verdict generation through any OpenAI-compatible `/v1/chat/completions` endpoint. |
| `backend/ocr.py` | EasyOCR pipeline that reads chat screenshots, removes app chrome, assigns left/right speakers, groups bubbles, and stitches overlapping images. |
| `backend/timestamps.py` | Parses chat date/time chips and orders screenshots chronologically. |

No database or account system is required. Verdict reports are saved as plain-text files in `backend/verdicts/` (configurable).

---

## Requirements

### Required

- **Python 3.10+**
- **Node.js 18+** and npm (Vite 5 requires Node 18 or newer)
- **An OpenAI-compatible LLM endpoint.** The default setup is a local [llama.cpp](https://github.com/ggerganov/llama.cpp) `llama-server` running a GGUF model such as OmniCoder-9B. You can instead point the backend at a hosted OpenAI-compatible API (OpenAI, Groq, Together, OpenRouter, etc.) via `.env`.
- **Internet access on first run** so EasyOCR and Hugging Face can download their models.
- Several GB of free disk space for the OCR, classifier, and LLM models.

### Optional

- An **NVIDIA GPU** with CUDA. The backend auto-detects GPU memory and falls back to CPU if there is not enough free VRAM. CPU-only works, just slower.

### Python packages

Installed from `backend/requirements.txt`:

```
fastapi
uvicorn[standard]
python-multipart
pydantic
python-dotenv
easyocr
pillow
numpy
transformers
sentencepiece
protobuf
```

EasyOCR and Transformers also pull in PyTorch and other transitive dependencies.

---

## 1. Install and run the backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

Open `backend/.env` and configure it for your environment. The important settings:

| Variable | Default | Meaning |
| --- | --- | --- |
| `LLM_BASE_URL` | `http://127.0.0.1:8080/v1` | Base URL of the OpenAI-compatible chat completions endpoint. |
| `LLM_MODEL` | `omnicoder-9b` | Model name sent in requests. Must match what your server expects. |
| `LLM_API_KEY` | `local` | API key; `local` skips the `Authorization` header. Set a real key for hosted APIs. |
| `LLM_TIMEOUT` | `240` | Per-request timeout in seconds. |
| `LLM_MAX_TOKENS` | `650` | Max tokens for the verdict response. |
| `LLM_TEMPERATURE` | `0.2` | Sampling temperature for the first attempt. A validation retry runs at `0.0`. |
| `LLM_MAX_RETRIES` | `2` | Retries for rate limits and transient server errors. |
| `LLM_ENABLE_THINKING` | auto | Leave unset to disable thinking for local llama.cpp servers. Set `1` to force it on. |
| `CLASSIFIER_DEVICE` | `auto` | `auto`, `cpu`, or `cuda:N` for the Hugging Face classifier models. |
| `CLASSIFIER_GPU_MIN_FREE_MB` | `2400` | Free VRAM required before `auto` uses CUDA for classifiers. |
| `OCR_GPU` | `auto` | `auto`, `1`, or `0` for EasyOCR. |
| `OCR_GPU_MIN_FREE_MB` | `3000` | Free VRAM required before `auto` uses CUDA for OCR. |
| `VERDICT_DIR` | `./verdicts` | Where verdict `.txt` files are written (relative to `backend/`). |

> The `LLAMA_*` paths in `.env.example` are examples from the author's machine. Change them if you use `run_llama_server.sh`.

### Choose an LLM backend

#### Option A: Local llama.cpp (default)

1. Build or install `llama-server` from [llama.cpp](https://github.com/ggerganov/llama.cpp).
2. Download a compatible GGUF model (the project defaults to an OmniCoder-9B quant, e.g. `omnicoder-9b-q4_k_m.gguf`).
3. In `backend/.env`, set:

   ```dotenv
   LLAMA_SERVER_BIN=/path/to/llama.cpp/build-cuda/bin/llama-server
   LLAMA_MODEL_PATH=/path/to/omnicoder-9b-q4_k_m.gguf
   LLAMA_NGPU_LAYERS=auto
   ```

   `LLAMA_NGPU_LAYERS=auto` estimates how many layers fit in free VRAM while leaving room for the classifier and OCR models. Use `0` for CPU or an integer to force a value.

4. Start the model server from `backend/`:

   ```bash
   ./run_llama_server.sh
   ```

   It listens on `127.0.0.1:8080` by default (`LLAMA_HOST`, `LLAMA_PORT`) and matches the default `LLM_BASE_URL`.

#### Option B: Hosted OpenAI-compatible API

Set the endpoint, model, and key in `backend/.env`, for example:

```dotenv
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
LLM_API_KEY=sk-...
```

or the equivalent base URL and model for Groq, Together, OpenRouter, or any other OpenAI-compatible provider. The backend sends a strict JSON schema when the provider supports `response_format: json_schema`, and automatically downgrades to `json_object` if the provider rejects it.

### Start the API server

With the virtual environment active and the LLM server running:

```bash
cd backend
uvicorn main:app --reload --port 8000
```

- API root: <http://127.0.0.1:8000/>
- Interactive API docs: <http://127.0.0.1:8000/docs>

Expose it on your network with `--host 0.0.0.0` if needed. CORS is currently open to all origins.

On the first upload or analysis, the backend downloads and loads:

- EasyOCR English recognition models
- `unitary/toxic-bert`
- `SamLowe/roberta-base-go_emotions`
- `MoritzLaurer/deberta-v3-base-zeroshot-v2.0`
- Optionally `Horizon-Labs/multilingual-toxicity-small` and `Intel/polite-guard`

The first run will therefore be slower and needs internet access. Subsequent runs use the local Hugging Face/EasyOCR caches.

---

## 2. Install and run the frontend

In a second terminal:

```bash
cd frontend
npm install
cp .env.example .env   # optional
npm run dev
```

By default the frontend calls `http://127.0.0.1:8000`. To change that, set `VITE_API_URL` in `frontend/.env`:

```dotenv
VITE_API_URL=http://127.0.0.1:8000
```

Open the URL Vite prints (usually <http://localhost:5173>). The backend and LLM server must both be running.

### Production build

```bash
cd frontend
npm run build      # outputs static files to frontend/dist/
npm run preview    # serve the build locally
```

Serve `frontend/dist/` with any static web server and set `VITE_API_URL` at build time to the backend's public URL.

---

## How to use it

1. Open the frontend and drop in chat screenshots (up to 10 files, 10 MB per image; all images must be valid images).
2. Enter the names for the person on the left and the person on the right (the right side defaults to "You").
3. Click **Extract conversation**.
   - Screenshots are auto-detected as WhatsApp, Instagram, iMessage, SMS, or generic.
   - If every screenshot has a usable timestamp, they are ordered chronologically.
   - If timestamps are missing or ambiguous, the app asks you to reorder the screenshots manually (oldest first) and extract again.
   - Overlapping messages between screenshots are deduplicated and merged.
4. Review the reconstructed transcript, pick **who you are**, and click **Deliver verdict**.
5. Read the verdict, tally, flagged-message annotations, tone ledger, and both-sides perspectives. You can download the verdict as `verdict.txt` or start over.

What the backend returns for `/analyze`:

- `verdict`, `explanation`, `problematic_messages`, `perspectives`
- `classification`: per-message flags/tones/scores, speaker totals, highlights, conversation relationship context, tone network, and the deterministic A-hole mechanism score
- `verdict_text`: the full plain-text report
- `verdict_file`: path to the saved `.txt` report under `backend/verdicts/`

---

## API quick reference

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Health check: `{"status": "ok"}`. |
| `POST` | `/extract` | Multipart upload of `files` plus optional `left_name`, `right_name`, `chat_app` (`auto`/`whatsapp`/`instagram`/`imessage`/`sms`/`generic`), and `order_mode` (`auto`/`manual`). Returns the reconstructed conversation or `{needs_order: true, ordering: ...}`. |
| `POST` | `/analyze` | JSON body with `conversation` (`[{id, speaker, text}]`), optional `speakers`, and optional `uploader`. Runs classification + verdict generation and saves the report. |

Limits: at most `10` files per `/extract` request and `10 MB` per image. OCR results are cached in memory by image SHA-256 and app profile (up to 32 entries) so retries after manual reordering do not re-run OCR on unchanged screenshots.

---

## Tests and checks

From `backend/` with the virtual environment active:

```bash
pip install pytest
python -m pytest test_units.py -q
```

There are also standalone scripts in `backend/` that exercise the classifier, OCR debug drawing, and full verdict flow (`test_classifier.py`, `test_ocr.py`, `test_verdict.py`). The verdict tests require the LLM server to be running.

---

## Configuration notes and troubleshooting

- **`LLM connection refused` / `Could not connect to LLM server`** — start `run_llama_server.sh` or fix `LLM_BASE_URL`; confirm the model server is reachable at that URL.
- **Verdict returns empty content** — a reasoning model spent its token budget on hidden thinking. Leave `LLM_ENABLE_THINKING` unset (auto-disabled for localhost), set it to `0`, or raise `LLM_MAX_TOKENS`.
- **Provider rejects `json_schema` or `chat_template_kwargs`** — the backend automatically retries with `json_object` / without the extra field. If it still fails, check the provider's OpenAI compatibility.
- **Slow first request / model downloads** — expected on first use. EasyOCR and Hugging Face models are cached locally afterwards.
- **CUDA out of memory or GPU not used** — lower `CLASSIFIER_GPU_MIN_FREE_MB` / `OCR_GPU_MIN_FREE_MB`, set `CLASSIFIER_DEVICE=cpu` or `OCR_GPU=0`, or use a smaller `LLAMA_NGPU_LAYERS`.
- **Screenshots ordered incorrectly** — timestamps could not distinguish them; reorder them manually in the UI and run extraction again.
- **OCR thinks a speaker is on the wrong side** — some lines are marked `uncertain`; check the transcript. Replies are based on alignment first, then bubble colour, neighbours, and edges.
- **Privacy** — uploads are processed by your backend. With the default local llama.cpp setup, OCR, classification, and verdict generation stay on your machine. If you use a hosted LLM endpoint, the conversation transcript and classifier hints are sent to that provider. Avoid uploading sensitive chats you do not want processed.

---

## Project layout

```
amitheahole/
├── backend/
│   ├── main.py                 # FastAPI app: /, /extract, /analyze
│   ├── ocr.py                  # EasyOCR, chrome removal, speaker sides, message grouping, stitching
│   ├── timestamps.py           # Date/time parsing and screenshot ordering
│   ├── profiles.py             # Per-app crop ratios and noise regexes
│   ├── classifier.py           # HF models + rules -> flags, tone, severity, context
│   ├── tones.py                # Rich tone lexicon, context adjustment, validation, tone network
│   ├── ahole.py                # Deterministic fault scoring formula
│   ├── verdict.py              # OpenAI-compatible LLM call + Pydantic validation
│   ├── run_llama_server.sh     # Local llama.cpp launcher
│   ├── requirements.txt
│   ├── .env.example
│   └── test_*.py
├── frontend/
│   ├── src/
│   │   ├── api.js              # Backend API wrapper
│   │   ├── App.jsx             # Stage state machine
│   │   └── components/         # Upload, chat, tones, tally, verdict UI
│   ├── .env.example
│   └── package.json
└── README.md
```

---

## License

No license file is included in this repository yet. If you plan to distribute or reuse the code, add one.
