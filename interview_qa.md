# 100 Interview Questions on the `amitheahole` Codebase

Each item has the question, an answer grounded in the source, a syntax note, and a 50-line line-numbered code window centered on the exact target line (marked `>>`). File paths and line ranges are given above each excerpt.

**Coverage:** backend/main.py (10), profiles.py (4), verdict.py (12), ahole.py (10), classifier.py (16), ocr.py (16), tones.py (14), timestamps.py (8), frontend (10).

---

## Q1. `backend/main.py` — line 40

**Question (backend/main.py:40):** How does main.py decide where verdict text files are written, and how is the environment override handled?

**Answer:** VERDICT_DIR is built at import time with Path(os.getenv(...)). os.getenv returns the VERDICT_DIR env var if set, otherwise the default expression Path(__file__).resolve().parent / 'verdicts' is evaluated eagerly and passed as the default. __file__ is this module's path, .resolve() makes it absolute, .parent is the backend/ directory, and / creates the verdicts subdirectory path. Later /analyze calls VERDICT_DIR.mkdir(parents=True, exist_ok=True).

**Syntax / language note:** Path / str uses overloaded `/` to join path segments; os.getenv(key, default) never raises and returns the default when the variable is absent.

**Code excerpt — `backend/main.py` lines 15–64 (target line 40 marked `>>`):**

```python
     15: from typing import List, Optional
     16: 
     17: from fastapi import FastAPI, File, Form, HTTPException, UploadFile
     18: from fastapi.middleware.cors import CORSMiddleware
     19: from PIL import Image, UnidentifiedImageError
     20: from pydantic import BaseModel, Field
     21: 
     22: import classifier
     23: import ocr
     24: import profiles
     25: import timestamps
     26: import verdict
     27: 
     28: app = FastAPI(title="Am I the A-hole? - API")
     29: 
     30: # Allow the frontend (running on another port) to call this API.
     31: app.add_middleware(
     32:     CORSMiddleware,
     33:     allow_origins=["*"],   # tighten this later (e.g. your frontend's URL)
     34:     allow_methods=["*"],
     35:     allow_headers=["*"],
     36: )
     37: 
     38: MAX_FILES = 10
     39: MAX_BYTES = 10 * 1024 * 1024  # 10 MB per image
>>   40: VERDICT_DIR = Path(os.getenv("VERDICT_DIR", Path(__file__).resolve().parent / "verdicts"))
     41: 
     42: # OCR is the slow part of /extract. Keep a small in-memory cache keyed by image
     43: # content so the second request (after the user orders screenshots manually)
     44: # does not re-run EasyOCR on the same files.
     45: _OCR_CACHE_MAX = 32
     46: _OCR_CACHE = OrderedDict()
     47: _OCR_CACHE_LOCK = threading.Lock()
     48: 
     49: 
     50: def _ocr_cached(data: bytes, app: str) -> dict:
     51:     key = (hashlib.sha256(data).hexdigest(), app)
     52:     with _OCR_CACHE_LOCK:
     53:         cached = _OCR_CACHE.get(key)
     54:         if cached is not None:
     55:             _OCR_CACHE.move_to_end(key)
     56:             return cached
     57: 
     58:     with Image.open(io.BytesIO(data)) as img:
     59:         img.load()
     60:         res = ocr.extract_image(img, app)
     61: 
     62:     cached = {
     63:         "messages": res["messages"],
     64:         "stats": res["stats"],
```

## Q2. `backend/main.py` — line 46

**Question (backend/main.py:46):** What data structure caches OCR results and what are its eviction semantics?

**Answer:** _OCR_CACHE is an OrderedDict used as a bounded LRU cache of at most _OCR_CACHE_MAX (32) entries. OrderedDict preserves insertion order; _ocr_cached calls move_to_end(key) on hits and popitem(last=False) to evict the least-recently-used item when the size exceeds the limit. A separate threading.Lock protects it because FastAPI may run synchronous endpoints in a threadpool.

**Syntax / language note:** OrderedDict from collections supports O(1) move_to_end and popitem(last=False). Access to shared state is wrapped in a `with lock:` context manager.

**Code excerpt — `backend/main.py` lines 21–70 (target line 46 marked `>>`):**

```python
     21: 
     22: import classifier
     23: import ocr
     24: import profiles
     25: import timestamps
     26: import verdict
     27: 
     28: app = FastAPI(title="Am I the A-hole? - API")
     29: 
     30: # Allow the frontend (running on another port) to call this API.
     31: app.add_middleware(
     32:     CORSMiddleware,
     33:     allow_origins=["*"],   # tighten this later (e.g. your frontend's URL)
     34:     allow_methods=["*"],
     35:     allow_headers=["*"],
     36: )
     37: 
     38: MAX_FILES = 10
     39: MAX_BYTES = 10 * 1024 * 1024  # 10 MB per image
     40: VERDICT_DIR = Path(os.getenv("VERDICT_DIR", Path(__file__).resolve().parent / "verdicts"))
     41: 
     42: # OCR is the slow part of /extract. Keep a small in-memory cache keyed by image
     43: # content so the second request (after the user orders screenshots manually)
     44: # does not re-run EasyOCR on the same files.
     45: _OCR_CACHE_MAX = 32
>>   46: _OCR_CACHE = OrderedDict()
     47: _OCR_CACHE_LOCK = threading.Lock()
     48: 
     49: 
     50: def _ocr_cached(data: bytes, app: str) -> dict:
     51:     key = (hashlib.sha256(data).hexdigest(), app)
     52:     with _OCR_CACHE_LOCK:
     53:         cached = _OCR_CACHE.get(key)
     54:         if cached is not None:
     55:             _OCR_CACHE.move_to_end(key)
     56:             return cached
     57: 
     58:     with Image.open(io.BytesIO(data)) as img:
     59:         img.load()
     60:         res = ocr.extract_image(img, app)
     61: 
     62:     cached = {
     63:         "messages": res["messages"],
     64:         "stats": res["stats"],
     65:         "timestamps": res.get("timestamps", []),
     66:     }
     67:     with _OCR_CACHE_LOCK:
     68:         _OCR_CACHE[key] = cached
     69:         _OCR_CACHE.move_to_end(key)
     70:         while len(_OCR_CACHE) > _OCR_CACHE_MAX:
```

## Q3. `backend/main.py` — line 50

**Question (backend/main.py:50):** Explain the cache key and flow of _ocr_cached.

**Answer:** _ocr_cached takes raw image bytes and the selected app profile. The key is a tuple of SHA-256 hex digest of the bytes and app name, so identical image content under different app settings is cached separately. Under the lock it checks for a hit and moves it to the end. On a miss it decodes the image with PIL and calls ocr.extract_image outside the lock so OCR work does not serialize all requests, then stores a trimmed dict with messages, stats and timestamps.

**Syntax / language note:** Type annotations like `data: bytes` and `-> dict` are hints only. hashlib.sha256(data).hexdigest() returns a stable content hash; tuple keys are hashable.

**Code excerpt — `backend/main.py` lines 25–74 (target line 50 marked `>>`):**

```python
     25: import timestamps
     26: import verdict
     27: 
     28: app = FastAPI(title="Am I the A-hole? - API")
     29: 
     30: # Allow the frontend (running on another port) to call this API.
     31: app.add_middleware(
     32:     CORSMiddleware,
     33:     allow_origins=["*"],   # tighten this later (e.g. your frontend's URL)
     34:     allow_methods=["*"],
     35:     allow_headers=["*"],
     36: )
     37: 
     38: MAX_FILES = 10
     39: MAX_BYTES = 10 * 1024 * 1024  # 10 MB per image
     40: VERDICT_DIR = Path(os.getenv("VERDICT_DIR", Path(__file__).resolve().parent / "verdicts"))
     41: 
     42: # OCR is the slow part of /extract. Keep a small in-memory cache keyed by image
     43: # content so the second request (after the user orders screenshots manually)
     44: # does not re-run EasyOCR on the same files.
     45: _OCR_CACHE_MAX = 32
     46: _OCR_CACHE = OrderedDict()
     47: _OCR_CACHE_LOCK = threading.Lock()
     48: 
     49: 
>>   50: def _ocr_cached(data: bytes, app: str) -> dict:
     51:     key = (hashlib.sha256(data).hexdigest(), app)
     52:     with _OCR_CACHE_LOCK:
     53:         cached = _OCR_CACHE.get(key)
     54:         if cached is not None:
     55:             _OCR_CACHE.move_to_end(key)
     56:             return cached
     57: 
     58:     with Image.open(io.BytesIO(data)) as img:
     59:         img.load()
     60:         res = ocr.extract_image(img, app)
     61: 
     62:     cached = {
     63:         "messages": res["messages"],
     64:         "stats": res["stats"],
     65:         "timestamps": res.get("timestamps", []),
     66:     }
     67:     with _OCR_CACHE_LOCK:
     68:         _OCR_CACHE[key] = cached
     69:         _OCR_CACHE.move_to_end(key)
     70:         while len(_OCR_CACHE) > _OCR_CACHE_MAX:
     71:             _OCR_CACHE.popitem(last=False)
     72:     return cached
     73: 
     74: 
```

## Q4. `backend/main.py` — line 58

**Question (backend/main.py:58):** Why does _ocr_cached open the image with a context manager and call img.load()?

**Answer:** PIL's Image.open is lazy: it reads headers and decodes pixels when needed. Using `with Image.open(io.BytesIO(data)) as img:` ensures the file object is closed deterministically. Calling img.load() forces full decoding inside the with-block so any truncated/corrupt image error is raised there and caught by the caller's (UnidentifiedImageError, OSError, ValueError) handler. io.BytesIO wraps the uploaded bytes as an in-memory binary stream.

**Syntax / language note:** `with` calls __enter__/__exit__; Image.open accepts a file-like object, and BytesIO provides one over immutable bytes without touching disk.

**Code excerpt — `backend/main.py` lines 33–82 (target line 58 marked `>>`):**

```python
     33:     allow_origins=["*"],   # tighten this later (e.g. your frontend's URL)
     34:     allow_methods=["*"],
     35:     allow_headers=["*"],
     36: )
     37: 
     38: MAX_FILES = 10
     39: MAX_BYTES = 10 * 1024 * 1024  # 10 MB per image
     40: VERDICT_DIR = Path(os.getenv("VERDICT_DIR", Path(__file__).resolve().parent / "verdicts"))
     41: 
     42: # OCR is the slow part of /extract. Keep a small in-memory cache keyed by image
     43: # content so the second request (after the user orders screenshots manually)
     44: # does not re-run EasyOCR on the same files.
     45: _OCR_CACHE_MAX = 32
     46: _OCR_CACHE = OrderedDict()
     47: _OCR_CACHE_LOCK = threading.Lock()
     48: 
     49: 
     50: def _ocr_cached(data: bytes, app: str) -> dict:
     51:     key = (hashlib.sha256(data).hexdigest(), app)
     52:     with _OCR_CACHE_LOCK:
     53:         cached = _OCR_CACHE.get(key)
     54:         if cached is not None:
     55:             _OCR_CACHE.move_to_end(key)
     56:             return cached
     57: 
>>   58:     with Image.open(io.BytesIO(data)) as img:
     59:         img.load()
     60:         res = ocr.extract_image(img, app)
     61: 
     62:     cached = {
     63:         "messages": res["messages"],
     64:         "stats": res["stats"],
     65:         "timestamps": res.get("timestamps", []),
     66:     }
     67:     with _OCR_CACHE_LOCK:
     68:         _OCR_CACHE[key] = cached
     69:         _OCR_CACHE.move_to_end(key)
     70:         while len(_OCR_CACHE) > _OCR_CACHE_MAX:
     71:             _OCR_CACHE.popitem(last=False)
     72:     return cached
     73: 
     74: 
     75: @app.get("/")
     76: def health():
     77:     return {"status": "ok"}
     78: 
     79: 
     80: @app.post("/extract")
     81: def extract(
     82:     files: List[UploadFile] = File(..., description="Chat screenshots, in any order"),
```

## Q5. `backend/main.py` — line 70

**Question (backend/main.py:70):** What does the eviction loop at lines 69-71 do and why is `last=False` important?

**Answer:** After inserting a new cache entry, the while loop pops items while the cache exceeds _OCR_CACHE_MAX. popitem(last=False) removes the oldest item in OrderedDict order, which is the LRU item because every hit and insert calls move_to_end. Without `last=False`, popitem would remove the newest/most-recently-used entry instead. The loop is inside the lock to avoid races with concurrent readers.

**Syntax / language note:** while condition executes until false; OrderedDict.popitem(last=False) is FIFO/LRU eviction; last=True (default) is LIFO.

**Code excerpt — `backend/main.py` lines 45–94 (target line 70 marked `>>`):**

```python
     45: _OCR_CACHE_MAX = 32
     46: _OCR_CACHE = OrderedDict()
     47: _OCR_CACHE_LOCK = threading.Lock()
     48: 
     49: 
     50: def _ocr_cached(data: bytes, app: str) -> dict:
     51:     key = (hashlib.sha256(data).hexdigest(), app)
     52:     with _OCR_CACHE_LOCK:
     53:         cached = _OCR_CACHE.get(key)
     54:         if cached is not None:
     55:             _OCR_CACHE.move_to_end(key)
     56:             return cached
     57: 
     58:     with Image.open(io.BytesIO(data)) as img:
     59:         img.load()
     60:         res = ocr.extract_image(img, app)
     61: 
     62:     cached = {
     63:         "messages": res["messages"],
     64:         "stats": res["stats"],
     65:         "timestamps": res.get("timestamps", []),
     66:     }
     67:     with _OCR_CACHE_LOCK:
     68:         _OCR_CACHE[key] = cached
     69:         _OCR_CACHE.move_to_end(key)
>>   70:         while len(_OCR_CACHE) > _OCR_CACHE_MAX:
     71:             _OCR_CACHE.popitem(last=False)
     72:     return cached
     73: 
     74: 
     75: @app.get("/")
     76: def health():
     77:     return {"status": "ok"}
     78: 
     79: 
     80: @app.post("/extract")
     81: def extract(
     82:     files: List[UploadFile] = File(..., description="Chat screenshots, in any order"),
     83:     left_name: str = Form("Them"),
     84:     right_name: str = Form("You"),
     85:     chat_app: str = Form("auto", description="auto | whatsapp | instagram | imessage | sms | generic"),
     86:     order_mode: str = Form("auto", description="auto | manual"),
     87: ):
     88:     if chat_app != "auto" and chat_app not in profiles.PROFILES:
     89:         raise HTTPException(400, f"chat_app must be 'auto' or one of: {', '.join(profiles.PROFILES)}")
     90:     order_mode = (order_mode or "auto").strip().lower()
     91:     if order_mode not in {"auto", "manual"}:
     92:         raise HTTPException(400, "order_mode must be 'auto' or 'manual'.")
     93: 
     94:     if not files:
```

## Q6. `backend/main.py` — line 88

**Question (backend/main.py:88):** How does the /extract endpoint validate the chat_app form field?

**Answer:** If chat_app is not 'auto' it must be a key in profiles.PROFILES. The condition uses short-circuit `and`, so profiles.PROFILES is only inspected when chat_app != 'auto'. On failure HTTPException(400, ...) is raised and FastAPI returns a JSON error with status 400. This happens before any OCR work; order_mode is similarly normalized and validated against {'auto','manual'} on the next lines.

**Syntax / language note:** `not in` tests dictionary membership over keys; raise HTTPException(status_code, detail) is FastAPI's way to abort a request with a controlled response.

**Code excerpt — `backend/main.py` lines 63–112 (target line 88 marked `>>`):**

```python
     63:         "messages": res["messages"],
     64:         "stats": res["stats"],
     65:         "timestamps": res.get("timestamps", []),
     66:     }
     67:     with _OCR_CACHE_LOCK:
     68:         _OCR_CACHE[key] = cached
     69:         _OCR_CACHE.move_to_end(key)
     70:         while len(_OCR_CACHE) > _OCR_CACHE_MAX:
     71:             _OCR_CACHE.popitem(last=False)
     72:     return cached
     73: 
     74: 
     75: @app.get("/")
     76: def health():
     77:     return {"status": "ok"}
     78: 
     79: 
     80: @app.post("/extract")
     81: def extract(
     82:     files: List[UploadFile] = File(..., description="Chat screenshots, in any order"),
     83:     left_name: str = Form("Them"),
     84:     right_name: str = Form("You"),
     85:     chat_app: str = Form("auto", description="auto | whatsapp | instagram | imessage | sms | generic"),
     86:     order_mode: str = Form("auto", description="auto | manual"),
     87: ):
>>   88:     if chat_app != "auto" and chat_app not in profiles.PROFILES:
     89:         raise HTTPException(400, f"chat_app must be 'auto' or one of: {', '.join(profiles.PROFILES)}")
     90:     order_mode = (order_mode or "auto").strip().lower()
     91:     if order_mode not in {"auto", "manual"}:
     92:         raise HTTPException(400, "order_mode must be 'auto' or 'manual'.")
     93: 
     94:     if not files:
     95:         raise HTTPException(400, "Upload at least one screenshot.")
     96:     if len(files) > MAX_FILES:
     97:         raise HTTPException(400, f"Upload at most {MAX_FILES} screenshots.")
     98: 
     99:     left_name = left_name.strip() or "Them"
    100:     right_name = right_name.strip() or "You"
    101: 
    102:     per_image = []
    103:     for i, f in enumerate(files):
    104:         name = f.filename or f"image_{i + 1}"
    105:         data = f.file.read(MAX_BYTES + 1)
    106:         if len(data) > MAX_BYTES:
    107:             raise HTTPException(413, f"{name} is larger than 10 MB.")
    108:         try:
    109:             result = _ocr_cached(data, chat_app)
    110:         except (UnidentifiedImageError, OSError, ValueError):
    111:             raise HTTPException(400, f"{name} is not a valid image.")
    112:         per_image.append({"index": i + 1, "filename": name, "result": result})
```

## Q7. `backend/main.py` — line 105

**Question (backend/main.py:105):** How does the upload loop enforce the 10 MB per-image limit, and why read MAX_BYTES + 1?

**Answer:** MAX_BYTES is 10 * 1024 * 1024 bytes. The endpoint reads MAX_BYTES + 1 bytes from the UploadFile stream. If len(data) > MAX_BYTES, it raises HTTPException(413, ...). Reading one extra byte distinguishes 'exactly at the limit' (allowed) from 'over the limit' without buffering an unbounded file into memory. Each upload is validated individually and appended to per_image with its 1-based index and filename.

**Syntax / language note:** `f.file` is a SpooledTemporaryFile; `.read(n)` reads at most n bytes. 413 is the HTTP 'Payload Too Large' status.

**Code excerpt — `backend/main.py` lines 80–129 (target line 105 marked `>>`):**

```python
     80: @app.post("/extract")
     81: def extract(
     82:     files: List[UploadFile] = File(..., description="Chat screenshots, in any order"),
     83:     left_name: str = Form("Them"),
     84:     right_name: str = Form("You"),
     85:     chat_app: str = Form("auto", description="auto | whatsapp | instagram | imessage | sms | generic"),
     86:     order_mode: str = Form("auto", description="auto | manual"),
     87: ):
     88:     if chat_app != "auto" and chat_app not in profiles.PROFILES:
     89:         raise HTTPException(400, f"chat_app must be 'auto' or one of: {', '.join(profiles.PROFILES)}")
     90:     order_mode = (order_mode or "auto").strip().lower()
     91:     if order_mode not in {"auto", "manual"}:
     92:         raise HTTPException(400, "order_mode must be 'auto' or 'manual'.")
     93: 
     94:     if not files:
     95:         raise HTTPException(400, "Upload at least one screenshot.")
     96:     if len(files) > MAX_FILES:
     97:         raise HTTPException(400, f"Upload at most {MAX_FILES} screenshots.")
     98: 
     99:     left_name = left_name.strip() or "Them"
    100:     right_name = right_name.strip() or "You"
    101: 
    102:     per_image = []
    103:     for i, f in enumerate(files):
    104:         name = f.filename or f"image_{i + 1}"
>>  105:         data = f.file.read(MAX_BYTES + 1)
    106:         if len(data) > MAX_BYTES:
    107:             raise HTTPException(413, f"{name} is larger than 10 MB.")
    108:         try:
    109:             result = _ocr_cached(data, chat_app)
    110:         except (UnidentifiedImageError, OSError, ValueError):
    111:             raise HTTPException(400, f"{name} is not a valid image.")
    112:         per_image.append({"index": i + 1, "filename": name, "result": result})
    113: 
    114:     plan = timestamps.plan_order(
    115:         [
    116:             {
    117:                 "index": item["index"],
    118:                 "filename": item["filename"],
    119:                 "timestamps": item["result"].get("timestamps", []),
    120:             }
    121:             for item in per_image
    122:         ],
    123:         mode=order_mode,
    124:     )
    125:     if plan["needs_order"]:
    126:         return {"needs_order": True, "ordering": plan}
    127: 
    128:     by_index = {item["index"]: item["result"] for item in per_image}
    129:     ordered_results = [by_index[index] for index in plan["order"]]
```

## Q8. `backend/main.py` — line 114

**Question (backend/main.py:114):** How does /extract decide whether screenshots need to be manually ordered?

**Answer:** It builds a lightweight list containing each image's index, filename and extracted timestamps, then calls timestamps.plan_order(..., mode=order_mode). plan_order sorts by timestamps only when every image has a usable timestamp and keys are distinct; otherwise it returns needs_order=True. If plan['needs_order'] is true the endpoint returns HTTP 200 with {needs_order: True, ordering: plan} so the frontend can prompt the user to reorder instead of guessing.

**Syntax / language note:** List/dict comprehensions build the argument; keyword argument `mode=order_mode`; the function returns plain dicts that are JSON-serializable.

**Code excerpt — `backend/main.py` lines 89–138 (target line 114 marked `>>`):**

```python
     89:         raise HTTPException(400, f"chat_app must be 'auto' or one of: {', '.join(profiles.PROFILES)}")
     90:     order_mode = (order_mode or "auto").strip().lower()
     91:     if order_mode not in {"auto", "manual"}:
     92:         raise HTTPException(400, "order_mode must be 'auto' or 'manual'.")
     93: 
     94:     if not files:
     95:         raise HTTPException(400, "Upload at least one screenshot.")
     96:     if len(files) > MAX_FILES:
     97:         raise HTTPException(400, f"Upload at most {MAX_FILES} screenshots.")
     98: 
     99:     left_name = left_name.strip() or "Them"
    100:     right_name = right_name.strip() or "You"
    101: 
    102:     per_image = []
    103:     for i, f in enumerate(files):
    104:         name = f.filename or f"image_{i + 1}"
    105:         data = f.file.read(MAX_BYTES + 1)
    106:         if len(data) > MAX_BYTES:
    107:             raise HTTPException(413, f"{name} is larger than 10 MB.")
    108:         try:
    109:             result = _ocr_cached(data, chat_app)
    110:         except (UnidentifiedImageError, OSError, ValueError):
    111:             raise HTTPException(400, f"{name} is not a valid image.")
    112:         per_image.append({"index": i + 1, "filename": name, "result": result})
    113: 
>>  114:     plan = timestamps.plan_order(
    115:         [
    116:             {
    117:                 "index": item["index"],
    118:                 "filename": item["filename"],
    119:                 "timestamps": item["result"].get("timestamps", []),
    120:             }
    121:             for item in per_image
    122:         ],
    123:         mode=order_mode,
    124:     )
    125:     if plan["needs_order"]:
    126:         return {"needs_order": True, "ordering": plan}
    127: 
    128:     by_index = {item["index"]: item["result"] for item in per_image}
    129:     ordered_results = [by_index[index] for index in plan["order"]]
    130:     result = ocr.stitch_conversation(ordered_results, left_name, right_name)
    131:     if not result["conversation"]:
    132:         raise HTTPException(422, "No text could be extracted from the screenshots.")
    133:     result["metadata"]["ordering"] = {
    134:         "method": plan["method"],
    135:         "reordered": plan["reordered"],
    136:         "order": plan["order"],
    137:         "images": plan["images"],
    138:     }
```

## Q9. `backend/main.py` — line 129

**Question (backend/main.py:129):** What do these two lines do to turn the ordering plan into stitched conversation input?

**Answer:** by_index maps the original 1-based upload index to its extraction result. plan['order'] is a list of those original indices in chronological order. The list comprehension iterates that order and looks each result up in the dict, producing ordered_results for ocr.stitch_conversation. This is how timestamp-derived ordering is applied without mutating the original upload list in the backend.

**Syntax / language note:** Dictionary comprehension inversion pattern; list comprehension preserving the order of plan['order'].

**Code excerpt — `backend/main.py` lines 104–153 (target line 129 marked `>>`):**

```python
    104:         name = f.filename or f"image_{i + 1}"
    105:         data = f.file.read(MAX_BYTES + 1)
    106:         if len(data) > MAX_BYTES:
    107:             raise HTTPException(413, f"{name} is larger than 10 MB.")
    108:         try:
    109:             result = _ocr_cached(data, chat_app)
    110:         except (UnidentifiedImageError, OSError, ValueError):
    111:             raise HTTPException(400, f"{name} is not a valid image.")
    112:         per_image.append({"index": i + 1, "filename": name, "result": result})
    113: 
    114:     plan = timestamps.plan_order(
    115:         [
    116:             {
    117:                 "index": item["index"],
    118:                 "filename": item["filename"],
    119:                 "timestamps": item["result"].get("timestamps", []),
    120:             }
    121:             for item in per_image
    122:         ],
    123:         mode=order_mode,
    124:     )
    125:     if plan["needs_order"]:
    126:         return {"needs_order": True, "ordering": plan}
    127: 
    128:     by_index = {item["index"]: item["result"] for item in per_image}
>>  129:     ordered_results = [by_index[index] for index in plan["order"]]
    130:     result = ocr.stitch_conversation(ordered_results, left_name, right_name)
    131:     if not result["conversation"]:
    132:         raise HTTPException(422, "No text could be extracted from the screenshots.")
    133:     result["metadata"]["ordering"] = {
    134:         "method": plan["method"],
    135:         "reordered": plan["reordered"],
    136:         "order": plan["order"],
    137:         "images": plan["images"],
    138:     }
    139:     return result
    140: 
    141: 
    142: # ----------------------------------------------------------------------------- /analyze
    143: class Message(BaseModel):
    144:     id: int
    145:     speaker: str
    146:     text: str
    147: 
    148: 
    149: class AnalyzeRequest(BaseModel):
    150:     conversation: List[Message] = Field(..., min_length=1)
    151:     speakers: Optional[List[str]] = None
    152:     uploader: Optional[str] = None   # who is asking "Am I the A-hole?" (defaults to "You")
    153: 
```

## Q10. `backend/main.py` — line 239

**Question (backend/main.py:239):** How are verdict.py exceptions translated into HTTP responses?

**Answer:** generate_verdict can raise typed VerdictError subclasses. The try/except chain maps VerdictTimeoutError -> 504 Gateway Timeout, VerdictRateLimitError -> 429 Too Many Requests, VerdictConnectionError -> 503 Service Unavailable, and the base VerdictError -> 502 Bad Gateway. Each raises HTTPException with the exception message as detail. The ordering matters: subclasses must be caught before the base class.

**Syntax / language note:** `except Specific as e:` binds the exception; class inheritance means the base catch would shadow later clauses if placed first; HTTPException(status, detail).

**Code excerpt — `backend/main.py` lines 204–253 (target line 239 marked `>>`):**

```python
    204:     conv_ctx = classification.get("conversation_context")
    205:     if isinstance(conv_ctx, dict) and conv_ctx.get("summary"):
    206:         out.append(f"Relationship context: {conv_ctx['summary']}")
    207:     network = classification.get("tone_network")
    208:     if isinstance(network, dict) and network.get("summary"):
    209:         out.append(network["summary"])
    210:     mech = classification.get("ahole")
    211:     if isinstance(mech, dict):
    212:         out += [
    213:             "",
    214:             "A-HOLE MECHANISM (behaviour math + emotional context)",
    215:             f"Likely A-hole: {mech.get('likely_ahole')} | Verdict lean: {mech.get('verdict_lean')} | Confidence: {mech.get('confidence')}",
    216:         ]
    217:         if mech.get("formula"):
    218:             out.append(f"Formula: {mech['formula']}")
    219:         if mech.get("math_read"):
    220:             out.append(f"Math: {mech['math_read']}")
    221:         if mech.get("emotional_read"):
    222:             out.append(f"Emotional read: {mech['emotional_read']}")
    223:         for reason in (mech.get("reasons") or [])[:6]:
    224:             out.append(f"- {reason}")
    225:     out.append("")
    226:     return "\n".join(out)
    227: 
    228: 
    229: @app.post("/analyze")
    230: def analyze(req: AnalyzeRequest):
    231:     conversation = [m.model_dump() for m in req.conversation]
    232:     if len({m["id"] for m in conversation}) != len(conversation):
    233:         raise HTTPException(400, "Message ids must be unique.")
    234: 
    235:     classification = classifier.classify(conversation, uploader=req.uploader)
    236: 
    237:     try:
    238:         result = verdict.generate_verdict(conversation, classification, req.speakers, req.uploader)
>>  239:     except verdict.VerdictTimeoutError as e:
    240:         raise HTTPException(504, str(e))
    241:     except verdict.VerdictRateLimitError as e:
    242:         raise HTTPException(429, str(e))
    243:     except verdict.VerdictConnectionError as e:
    244:         raise HTTPException(503, str(e))
    245:     except verdict.VerdictError as e:
    246:         raise HTTPException(502, str(e))
    247: 
    248:     text = format_verdict_text(result, conversation, classification)
    249:     VERDICT_DIR.mkdir(parents=True, exist_ok=True)
    250:     path = VERDICT_DIR / f"verdict_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.txt"
    251:     path.write_text(text, encoding="utf-8")
    252: 
    253:     return {**result, "classification": classification, "verdict_file": str(path), "verdict_text": text}
```

## Q11. `backend/profiles.py` — line 19

**Question (backend/profiles.py:19):** What does the RECEIPT regular expression recognize, and why is it compiled once at module level?

**Answer:** RECEIPT matches delivery/read receipts common to every chat app: an optional time or relative phrase after read/delivered/seen/sent, plus optional Unicode check marks. It is compiled with re.compile once at module import for speed and reused by Profile.is_noise via fullmatch. The pattern uses non-capturing groups (?:...) and optional groups (...)? and a character class for ✓✔√.

**Syntax / language note:** re.compile(pattern) returns a Pattern object; fullmatch requires the entire string to match; `{1,3}` quantifier bounds repetition; `(?:...)` groups without capturing.

**Code excerpt — `backend/profiles.py` lines 1–50 (target line 19 marked `>>`):**

```python
      1: """
      2: profiles.py - per-app settings for chat screenshots.
      3: 
      4: Each profile says:
      5:   - how much of the top/bottom of the screenshot is app chrome (header, input bar)
      6:   - which short lines are app noise (read receipts, "Seen", "Delivered", ...)
      7: 
      8: The crop percentages are STARTING POINTS. Phones differ, so check them with
      9: `python test_ocr.py shot.png --debug` (red boxes = ignored text) and adjust.
     10: Text inside a chat bubble is always kept, even inside the crop zone, so screenshots
     11: that were already cropped (no header / input bar) still work.
     12: """
     13: import re
     14: from dataclasses import dataclass, field
     15: from typing import List
     16: 
     17: 
     18: # Delivery receipts that look the same in every app: "Read 7:27 PM", "Delivered", "Seen 2h ago", ...
>>   19: RECEIPT = re.compile(
     20:     r"(read|delivered|seen|sent)(\s+(just now|today|yesterday|\d{1,2}[:.]\d{2}\s*[ap]?\.?m?\.?|\d+\s*[smhd]( ago)?))?(\s*[✓✔√]{1,3})?"
     21: )
     22: 
     23: 
     24: @dataclass
     25: class Profile:
     26:     name: str
     27:     top_crop: float
     28:     bottom_crop: float
     29:     noise: List[str] = field(default_factory=list)   # regexes, matched against the FULL lowercase text of a box
     30: 
     31:     def is_noise(self, text: str) -> bool:
     32:         t = text.strip().lower()
     33:         return bool(RECEIPT.fullmatch(t)) or any(re.fullmatch(p, t) for p in self.noise)
     34: 
     35: 
     36: PROFILES = {
     37:     "generic": Profile("generic", 0.12, 0.09, [
     38:         r"online", r"typing\.*", r"last seen.*",
     39:         r"(today|yesterday)\b.*",
     40:         r"active (now|today|\d+\s*[smhd] ago)",
     41:         r"liked a message",
     42:         r"type a message[.…]*", r"message[.…]*",
     43:         r"aa", r"gif",
     44:     ]),
     45: 
     46:     "whatsapp": Profile("whatsapp", 0.12, 0.09, [
     47:         r"online", r"typing\.*", r"last seen.*",
     48:         r"(today|yesterday)",
     49:         r"\d{1,2}\s+[a-z]+\s+\d{4}",                 # date chips: "12 December 2026"
     50:         r".*end-to-end encrypted.*", r".*messages and calls.*",
```

## Q12. `backend/profiles.py` — line 29

**Question (backend/profiles.py:29):** Why does Profile use `field(default_factory=list)` instead of `= []`?

**Answer:** Profile is a @dataclass with a mutable list field `noise`. In dataclasses, assigning a mutable default directly would be shared by every instance; Python rejects unhashable defaults like list. field(default_factory=list) calls list() per instance, giving each Profile its own list of regex strings. The comment says these regexes are matched against the full lowercase text of a box.

**Syntax / language note:** @dataclass generates __init__/__repr__ from annotations. field(default_factory=callable) creates a fresh value on each construction; List[str] is a typing annotation.

**Code excerpt — `backend/profiles.py` lines 4–53 (target line 29 marked `>>`):**

```python
      4: Each profile says:
      5:   - how much of the top/bottom of the screenshot is app chrome (header, input bar)
      6:   - which short lines are app noise (read receipts, "Seen", "Delivered", ...)
      7: 
      8: The crop percentages are STARTING POINTS. Phones differ, so check them with
      9: `python test_ocr.py shot.png --debug` (red boxes = ignored text) and adjust.
     10: Text inside a chat bubble is always kept, even inside the crop zone, so screenshots
     11: that were already cropped (no header / input bar) still work.
     12: """
     13: import re
     14: from dataclasses import dataclass, field
     15: from typing import List
     16: 
     17: 
     18: # Delivery receipts that look the same in every app: "Read 7:27 PM", "Delivered", "Seen 2h ago", ...
     19: RECEIPT = re.compile(
     20:     r"(read|delivered|seen|sent)(\s+(just now|today|yesterday|\d{1,2}[:.]\d{2}\s*[ap]?\.?m?\.?|\d+\s*[smhd]( ago)?))?(\s*[✓✔√]{1,3})?"
     21: )
     22: 
     23: 
     24: @dataclass
     25: class Profile:
     26:     name: str
     27:     top_crop: float
     28:     bottom_crop: float
>>   29:     noise: List[str] = field(default_factory=list)   # regexes, matched against the FULL lowercase text of a box
     30: 
     31:     def is_noise(self, text: str) -> bool:
     32:         t = text.strip().lower()
     33:         return bool(RECEIPT.fullmatch(t)) or any(re.fullmatch(p, t) for p in self.noise)
     34: 
     35: 
     36: PROFILES = {
     37:     "generic": Profile("generic", 0.12, 0.09, [
     38:         r"online", r"typing\.*", r"last seen.*",
     39:         r"(today|yesterday)\b.*",
     40:         r"active (now|today|\d+\s*[smhd] ago)",
     41:         r"liked a message",
     42:         r"type a message[.…]*", r"message[.…]*",
     43:         r"aa", r"gif",
     44:     ]),
     45: 
     46:     "whatsapp": Profile("whatsapp", 0.12, 0.09, [
     47:         r"online", r"typing\.*", r"last seen.*",
     48:         r"(today|yesterday)",
     49:         r"\d{1,2}\s+[a-z]+\s+\d{4}",                 # date chips: "12 December 2026"
     50:         r".*end-to-end encrypted.*", r".*messages and calls.*",
     51:         r"type a message", r"message", r"edited\.*",
     52:     ]),
     53: 
```

## Q13. `backend/profiles.py` — line 33

**Question (backend/profiles.py:33):** Explain Profile.is_noise and the use of `fullmatch` for app noise.

**Answer:** is_noise strips and lowercases the input, then returns True if RECEIPT.fullmatch matches the whole string OR any profile-specific regex fullmatches. fullmatch (rather than search) is deliberate: a message like 'I saw you online' must not be dropped just because it contains a noise keyword, while a row that is exactly 'online' is dropped. `any(generator)` short-circuits on the first matching pattern.

**Syntax / language note:** `bool(...) or any(...)` yields a bool; generator expression `(re.fullmatch(p, t) for p in self.noise)` avoids building a list.

**Code excerpt — `backend/profiles.py` lines 8–57 (target line 33 marked `>>`):**

```python
      8: The crop percentages are STARTING POINTS. Phones differ, so check them with
      9: `python test_ocr.py shot.png --debug` (red boxes = ignored text) and adjust.
     10: Text inside a chat bubble is always kept, even inside the crop zone, so screenshots
     11: that were already cropped (no header / input bar) still work.
     12: """
     13: import re
     14: from dataclasses import dataclass, field
     15: from typing import List
     16: 
     17: 
     18: # Delivery receipts that look the same in every app: "Read 7:27 PM", "Delivered", "Seen 2h ago", ...
     19: RECEIPT = re.compile(
     20:     r"(read|delivered|seen|sent)(\s+(just now|today|yesterday|\d{1,2}[:.]\d{2}\s*[ap]?\.?m?\.?|\d+\s*[smhd]( ago)?))?(\s*[✓✔√]{1,3})?"
     21: )
     22: 
     23: 
     24: @dataclass
     25: class Profile:
     26:     name: str
     27:     top_crop: float
     28:     bottom_crop: float
     29:     noise: List[str] = field(default_factory=list)   # regexes, matched against the FULL lowercase text of a box
     30: 
     31:     def is_noise(self, text: str) -> bool:
     32:         t = text.strip().lower()
>>   33:         return bool(RECEIPT.fullmatch(t)) or any(re.fullmatch(p, t) for p in self.noise)
     34: 
     35: 
     36: PROFILES = {
     37:     "generic": Profile("generic", 0.12, 0.09, [
     38:         r"online", r"typing\.*", r"last seen.*",
     39:         r"(today|yesterday)\b.*",
     40:         r"active (now|today|\d+\s*[smhd] ago)",
     41:         r"liked a message",
     42:         r"type a message[.…]*", r"message[.…]*",
     43:         r"aa", r"gif",
     44:     ]),
     45: 
     46:     "whatsapp": Profile("whatsapp", 0.12, 0.09, [
     47:         r"online", r"typing\.*", r"last seen.*",
     48:         r"(today|yesterday)",
     49:         r"\d{1,2}\s+[a-z]+\s+\d{4}",                 # date chips: "12 December 2026"
     50:         r".*end-to-end encrypted.*", r".*messages and calls.*",
     51:         r"type a message", r"message", r"edited\.*",
     52:     ]),
     53: 
     54:     "instagram": Profile("instagram", 0.14, 0.10, [
     55:         r"seen", r"delivered", r"sent",
     56:         r"seen (just now|\d+\s*[smhd]( ago)?)",
     57:         r"active (now|today|\d+\s*[smhd] ago)",
```

## Q14. `backend/profiles.py` — line 54

**Question (backend/profiles.py:54):** What do the numbers in the Instagram profile mean, and where are they used?

**Answer:** Profile('instagram', 0.14, 0.10, [...]) sets top_crop=0.14 and bottom_crop=0.10 as fractions of screenshot height, plus Instagram-specific noise regexes such as seen/delivered/sent, active now, liked a message and placeholder text. ocr.extract_image computes in_chrome_zone = b.cy < height*prof.top_crop or b.cy > height*(1-prof.bottom_crop), and only drops such text if it is not inside a real bubble/saturated color. These are tuning starting points per the module docstring.

**Syntax / language note:** Positional dataclass constructor arguments map to field order; floats like 0.14 are fractions multiplied by image height; regex list items are raw strings r'...'.

**Code excerpt — `backend/profiles.py` lines 29–78 (target line 54 marked `>>`):**

```python
     29:     noise: List[str] = field(default_factory=list)   # regexes, matched against the FULL lowercase text of a box
     30: 
     31:     def is_noise(self, text: str) -> bool:
     32:         t = text.strip().lower()
     33:         return bool(RECEIPT.fullmatch(t)) or any(re.fullmatch(p, t) for p in self.noise)
     34: 
     35: 
     36: PROFILES = {
     37:     "generic": Profile("generic", 0.12, 0.09, [
     38:         r"online", r"typing\.*", r"last seen.*",
     39:         r"(today|yesterday)\b.*",
     40:         r"active (now|today|\d+\s*[smhd] ago)",
     41:         r"liked a message",
     42:         r"type a message[.…]*", r"message[.…]*",
     43:         r"aa", r"gif",
     44:     ]),
     45: 
     46:     "whatsapp": Profile("whatsapp", 0.12, 0.09, [
     47:         r"online", r"typing\.*", r"last seen.*",
     48:         r"(today|yesterday)",
     49:         r"\d{1,2}\s+[a-z]+\s+\d{4}",                 # date chips: "12 December 2026"
     50:         r".*end-to-end encrypted.*", r".*messages and calls.*",
     51:         r"type a message", r"message", r"edited\.*",
     52:     ]),
     53: 
>>   54:     "instagram": Profile("instagram", 0.14, 0.10, [
     55:         r"seen", r"delivered", r"sent",
     56:         r"seen (just now|\d+\s*[smhd]( ago)?)",
     57:         r"active (now|today|\d+\s*[smhd] ago)",
     58:         r"liked a message",
     59:         r"message[.…]*", r"send message",
     60:     ]),
     61: 
     62:     "imessage": Profile("imessage", 0.13, 0.09, [
     63:         r"delivered", r"sent", r"imessage", r"text message",
     64:         r"read( \d{1,2}[:.]\d{2}\s*[ap]?\.?m?\.?)?",
     65:         r"notify anyway", r"(today|yesterday)\b.*",
     66:         r"message", r"edited\.*",
     67:     ]),
     68: 
     69:     "sms": Profile("sms", 0.12, 0.09, [
     70:         r"delivered", r"sent", r"sending\.*", r"read",
     71:         r"(rcs|sms|text|chat) message", r"failed.*",
     72:         r"(today|yesterday)\b.*", r"message", r"edited\.*",
     73:     ]),
     74: }
     75: 
     76: # Words in the screenshot that hint at which app it is (each match = +2 points).
     77: APP_KEYWORDS = {
     78:     "whatsapp": [r"end-to-end encrypted", r"whatsapp", r"type a message", r"last seen", r"messages and calls"],
```

## Q15. `backend/verdict.py` — line 28

**Question (backend/verdict.py:28):** How is the backend .env file loaded, and why is Path(__file__).resolve().parent used?

**Answer:** load_dotenv receives an explicit path to backend/.env so configuration loads regardless of the current working directory when uvicorn is started. Path(__file__) is verdict.py's path, .resolve() normalizes symlinks/relative segments, .parent is the backend directory, and / '.env' appends the filename. python-dotenv populates os.environ without overriding already-set environment variables by default.

**Syntax / language note:** Path / str joins paths; load_dotenv(dotenv_path) from python-dotenv; __file__ is the module file path at runtime.

**Code excerpt — `backend/verdict.py` lines 3–52 (target line 28 marked `>>`):**

```python
      3: 
      4: Talks to any OpenAI-compatible `/v1/chat/completions` endpoint configured via `.env`
      5: (defaults to local llama.cpp server running Tesslate OmniCoder-9B at 127.0.0.1:8080).
      6: 
      7: Produces strict Pydantic-validated JSON:
      8:   {
      9:     "verdict": "NTA" | "YTA" | "ESH" | "NAH",
     10:     "explanation": str,
     11:     "problematic_messages": [{"id": int, "speaker": str, "reason": str}, ...],
     12:     "perspectives": {speaker_name: str, ...}
     13:   }
     14: """
     15: import json
     16: import os
     17: import re
     18: import socket
     19: import time
     20: import urllib.error
     21: import urllib.request
     22: from pathlib import Path
     23: from typing import Any, Dict, List, Literal, Optional, Sequence
     24: 
     25: from dotenv import load_dotenv
     26: from pydantic import BaseModel, Field, ValidationError, ValidationInfo, field_validator
     27: 
>>   28: load_dotenv(Path(__file__).resolve().parent / ".env")
     29: 
     30: ALLOWED_VERDICTS = ("NTA", "YTA", "ESH", "NAH")
     31: 
     32: SYSTEM_PROMPT = """You are a rigorous, impartial conflict analyst judging an "Am I the A-hole?" (AITA) submission built from chat screenshots. Your job is to work out who actually behaved badly, not who sounds angrier, who is more polite, or who submitted the screenshots.
     33: 
     34: VERDICTS
     35: - "NTA": The other party is primarily wrong. The uploader acted reasonably, set a fair boundary, or pushed back in proportion to what was done to them.
     36: - "YTA": The uploader is primarily wrong. This includes calm wrongdoing: breaking a promise or flaking last-minute after someone relied on them, leaking private information, snooping, controlling demands, guilt-tripping, gaslighting, minimizing harm they caused, or refusing accountability.
     37: - "ESH": BOTH sides did something genuinely unacceptable (insults, contempt, threats to expose or harm, manipulation, crossing serious boundaries). If both sides trade insults or threats, choose ESH even if one side started it or the other reacted. Calm self-defense, hurt, or firm pushback WITHOUT insults or threats is NOT ESH.
     38: - "NAH": Neither side is meaningfully wrong: an honest misunderstanding, playful teasing, or a disagreement handled respectfully by both.
     39: 
     40: HOW TO JUDGE (work through these silently before writing the JSON)
     41: 1. Timeline: identify the underlying issue, who acted first, and what each person could reasonably expect (a promise, a plan, an agreement, a request for privacy).
     42: 2. Behaviors: for each speaker, list the concrete things they did, based on the actual message text. Judge actions and their impact, not vibes or formatting (ALL CAPS, emojis, short replies).
     43: 3. Proportionality: compare each reaction to what provoked it. A harsh reply to a real wrong is less serious than an unprovoked attack, but insults and threats are still wrong.
     44: 4. Accountability: note who acknowledged their impact, who deflected, minimized, blamed the other person, or walked away from a problem they caused.
     45: 5. Role-swap test: imagine the same messages with the two speakers' names swapped. If your verdict would change, you are biased toward one side. Fix it.
     46: 6. Pick the verdict from the evidence, then check that the nearest alternative verdict is clearly worse.
     47: 
     48: SEVERITY GUIDE
     49: - Serious: threats, doxxing or exposing someone, slurs, controlling or coercive demands, gaslighting, betraying a confidence, breaking a commitment someone relied on, sustained contempt.
     50: - Moderate: name-calling, sarcasm meant to demean, guilt-tripping, dismissiveness, stonewalling, blaming the victim, refusing accountability.
     51: - Not wrongdoing: venting, bluntness, stating facts or reminding someone of a promise, a firm boundary, justified frustration, swearing at a situation ("oh crap", "damn"), playful teasing, asking for space calmly.
     52: 
```

## Q16. `backend/verdict.py` — line 86

**Question (backend/verdict.py:86):** What does the ProblematicMessage Pydantic model enforce?

**Answer:** ProblematicMessage(BaseModel) declares id: int, speaker: str = '' and reason: str = Field(..., min_length=3). Pydantic v2 validates and coerces types on model_validate, treats `...` as a required field, enforces the minimum length constraint, and then runs the field_validator that strips whitespace and re-checks length. The model is nested inside VerdictResult and serialized with model_dump.

**Syntax / language note:** Pydantic BaseModel uses annotated attributes as schema; Field(..., min_length=3) means required with minimum length; default '' for speaker makes it optional.

**Code excerpt — `backend/verdict.py` lines 61–110 (target line 86 marked `>>`):**

```python
     61: 8. The `explanation` is 2-4 sentences. Cite message IDs like #4, name the specific behaviors that decided the verdict, and say why the verdict is not the nearest alternative. No advice, no moralizing, no hedging filler.
     62: 9. `perspectives` has exactly one entry per speaker, keyed by the speaker names exactly as given. Each is 1-2 sentences in the third person using the speaker's name (never "you" or "they"), stating what that person wanted or felt and, where relevant, where they went wrong. Treat both speakers with equal fairness and detail.
     63: 10. Output valid JSON ONLY: no markdown fences, no text before or after, no extra keys."""
     64: 
     65: 
     66: class VerdictError(RuntimeError):
     67:     """Base error for verdict generation failures."""
     68: 
     69: 
     70: class VerdictConnectionError(VerdictError):
     71:     """Raised when the LLM endpoint cannot be reached."""
     72: 
     73: 
     74: class VerdictTimeoutError(VerdictError):
     75:     """Raised when the LLM request times out."""
     76: 
     77: 
     78: class VerdictRateLimitError(VerdictError):
     79:     """Raised when the LLM provider rate-limits after retries."""
     80: 
     81: 
     82: class VerdictGenerationError(VerdictError):
     83:     """Raised when the LLM returns invalid JSON/schema after retry."""
     84: 
     85: 
>>   86: class ProblematicMessage(BaseModel):
     87:     id: int
     88:     speaker: str = ""
     89:     reason: str = Field(..., min_length=3)
     90: 
     91:     @field_validator("reason")
     92:     @classmethod
     93:     def _clean_reason(cls, v: str) -> str:
     94:         v = v.strip()
     95:         if len(v) < 3:
     96:             raise ValueError("reason must not be empty")
     97:         return v
     98: 
     99: 
    100: class VerdictResult(BaseModel):
    101:     verdict: Literal["NTA", "YTA", "ESH", "NAH"]
    102:     explanation: str = Field(..., min_length=20)
    103:     problematic_messages: List[ProblematicMessage] = Field(default_factory=list)
    104:     perspectives: Dict[str, str]
    105: 
    106:     @field_validator("explanation")
    107:     @classmethod
    108:     def _clean_explanation(cls, v: str) -> str:
    109:         v = v.strip()
    110:         if len(v) < 20:
```

## Q17. `backend/verdict.py` — line 100

**Question (backend/verdict.py:100):** How does VerdictResult constrain the LLM output schema?

**Answer:** VerdictResult requires verdict to be a Literal['NTA','YTA','ESH','NAH'], explanation with min_length=20, problematic_messages as a list defaulting to an empty list, and perspectives as Dict[str,str]. Validators clean explanation and validate message IDs and perspective keys using a ValidationInfo context passed by generate_verdict. Because it is Pydantic, malformed LLM JSON either raises ValidationError or is normalized into this exact shape.

**Syntax / language note:** typing.Literal restricts allowed string values; Dict[str,str] validates mapping values; Field(default_factory=list) gives each instance a new list.

**Code excerpt — `backend/verdict.py` lines 75–124 (target line 100 marked `>>`):**

```python
     75:     """Raised when the LLM request times out."""
     76: 
     77: 
     78: class VerdictRateLimitError(VerdictError):
     79:     """Raised when the LLM provider rate-limits after retries."""
     80: 
     81: 
     82: class VerdictGenerationError(VerdictError):
     83:     """Raised when the LLM returns invalid JSON/schema after retry."""
     84: 
     85: 
     86: class ProblematicMessage(BaseModel):
     87:     id: int
     88:     speaker: str = ""
     89:     reason: str = Field(..., min_length=3)
     90: 
     91:     @field_validator("reason")
     92:     @classmethod
     93:     def _clean_reason(cls, v: str) -> str:
     94:         v = v.strip()
     95:         if len(v) < 3:
     96:             raise ValueError("reason must not be empty")
     97:         return v
     98: 
     99: 
>>  100: class VerdictResult(BaseModel):
    101:     verdict: Literal["NTA", "YTA", "ESH", "NAH"]
    102:     explanation: str = Field(..., min_length=20)
    103:     problematic_messages: List[ProblematicMessage] = Field(default_factory=list)
    104:     perspectives: Dict[str, str]
    105: 
    106:     @field_validator("explanation")
    107:     @classmethod
    108:     def _clean_explanation(cls, v: str) -> str:
    109:         v = v.strip()
    110:         if len(v) < 20:
    111:             raise ValueError("explanation must be at least 20 characters")
    112:         return v
    113: 
    114:     @field_validator("problematic_messages")
    115:     @classmethod
    116:     def _validate_message_ids(
    117:         cls, items: List[ProblematicMessage], info: ValidationInfo
    118:     ) -> List[ProblematicMessage]:
    119:         ctx = info.context or {}
    120:         id_to_speaker: Dict[int, str] = ctx.get("id_to_speaker") or {}
    121:         if not id_to_speaker:
    122:             return items
    123: 
    124:         seen = set()
```

## Q18. `backend/verdict.py` — line 114

**Question (backend/verdict.py:114):** How does the problematic_messages validator use the validation context to prevent hallucinated IDs?

**Answer:** The @field_validator('problematic_messages') classmethod receives (cls, items, info: ValidationInfo). info.context is the dict passed to model_validate(context={...}); it contains id_to_speaker mapping real message IDs to speaker names. Unknown IDs raise ValueError; duplicates are dropped; the speaker field is overwritten with the real speaker for that id. This stops the LLM from inventing message numbers or blaming the wrong speaker.

**Syntax / language note:** @field_validator('field') registers a classmethod hook; ValidationInfo.context carries out-of-band data; raising ValueError turns into a Pydantic ValidationError.

**Code excerpt — `backend/verdict.py` lines 89–138 (target line 114 marked `>>`):**

```python
     89:     reason: str = Field(..., min_length=3)
     90: 
     91:     @field_validator("reason")
     92:     @classmethod
     93:     def _clean_reason(cls, v: str) -> str:
     94:         v = v.strip()
     95:         if len(v) < 3:
     96:             raise ValueError("reason must not be empty")
     97:         return v
     98: 
     99: 
    100: class VerdictResult(BaseModel):
    101:     verdict: Literal["NTA", "YTA", "ESH", "NAH"]
    102:     explanation: str = Field(..., min_length=20)
    103:     problematic_messages: List[ProblematicMessage] = Field(default_factory=list)
    104:     perspectives: Dict[str, str]
    105: 
    106:     @field_validator("explanation")
    107:     @classmethod
    108:     def _clean_explanation(cls, v: str) -> str:
    109:         v = v.strip()
    110:         if len(v) < 20:
    111:             raise ValueError("explanation must be at least 20 characters")
    112:         return v
    113: 
>>  114:     @field_validator("problematic_messages")
    115:     @classmethod
    116:     def _validate_message_ids(
    117:         cls, items: List[ProblematicMessage], info: ValidationInfo
    118:     ) -> List[ProblematicMessage]:
    119:         ctx = info.context or {}
    120:         id_to_speaker: Dict[int, str] = ctx.get("id_to_speaker") or {}
    121:         if not id_to_speaker:
    122:             return items
    123: 
    124:         seen = set()
    125:         validated: List[ProblematicMessage] = []
    126:         for item in items:
    127:             if item.id not in id_to_speaker:
    128:                 raise ValueError(f"problematic_messages references unknown message id {item.id}")
    129:             if item.id in seen:
    130:                 continue
    131:             seen.add(item.id)
    132:             item.speaker = id_to_speaker[item.id]
    133:             validated.append(item)
    134:         return validated
    135: 
    136:     @field_validator("perspectives")
    137:     @classmethod
    138:     def _validate_perspectives(
```

## Q19. `backend/verdict.py` — line 136

**Question (backend/verdict.py:136):** What does the perspectives validator guarantee about speaker keys?

**Answer:** It normalizes keys by stripping whitespace and dropping empty values, builds a lowercase lookup map, then ensures every speaker in context['speakers'] has an entry of at least 5 characters, matching case-insensitively and normalizing the key to the exact speaker name. Missing/too-short entries raise ValueError. If no speaker list is supplied it only requires at least one non-empty perspective.

**Syntax / language note:** Dict comprehension `{k.strip(): ...}`; lower_map from k.lower(); `or` fallback chain; string `.join(missing)` in error messages.

**Code excerpt — `backend/verdict.py` lines 111–160 (target line 136 marked `>>`):**

```python
    111:             raise ValueError("explanation must be at least 20 characters")
    112:         return v
    113: 
    114:     @field_validator("problematic_messages")
    115:     @classmethod
    116:     def _validate_message_ids(
    117:         cls, items: List[ProblematicMessage], info: ValidationInfo
    118:     ) -> List[ProblematicMessage]:
    119:         ctx = info.context or {}
    120:         id_to_speaker: Dict[int, str] = ctx.get("id_to_speaker") or {}
    121:         if not id_to_speaker:
    122:             return items
    123: 
    124:         seen = set()
    125:         validated: List[ProblematicMessage] = []
    126:         for item in items:
    127:             if item.id not in id_to_speaker:
    128:                 raise ValueError(f"problematic_messages references unknown message id {item.id}")
    129:             if item.id in seen:
    130:                 continue
    131:             seen.add(item.id)
    132:             item.speaker = id_to_speaker[item.id]
    133:             validated.append(item)
    134:         return validated
    135: 
>>  136:     @field_validator("perspectives")
    137:     @classmethod
    138:     def _validate_perspectives(
    139:         cls, value: Dict[str, str], info: ValidationInfo
    140:     ) -> Dict[str, str]:
    141:         ctx = info.context or {}
    142:         speakers: List[str] = ctx.get("speakers") or []
    143:         cleaned = {k.strip(): str(v).strip() for k, v in value.items() if str(v).strip()}
    144:         if not speakers:
    145:             if not cleaned:
    146:                 raise ValueError("perspectives must not be empty")
    147:             return cleaned
    148: 
    149:         lower_map = {k.lower(): v for k, v in cleaned.items()}
    150:         normalized: Dict[str, str] = {}
    151:         missing: List[str] = []
    152:         for sp in speakers:
    153:             text = cleaned.get(sp) or lower_map.get(sp.lower(), "")
    154:             if len(text) < 5:
    155:                 missing.append(sp)
    156:             else:
    157:                 normalized[sp] = text
    158:         if missing:
    159:             raise ValueError(f"perspectives missing valid entries for: {', '.join(missing)}")
    160:         return normalized
```

## Q20. `backend/verdict.py` — line 163

**Question (backend/verdict.py:163):** How is LLM configuration resolved per call?

**Answer:** _get_config reads environment variables each time generate_verdict is called: LLM_BASE_URL default http://127.0.0.1:8080/v1 with trailing slash stripped, model omnicoder-9b, api_key 'local', timeout 240s, max_tokens 650, temperature 0.2, max_retries 2, and enable_thinking (empty by default). Values are cast with float/int and base_url.rstrip('/'). Reading env at call time makes tests able to monkeypatch os.environ without reloading modules.

**Syntax / language note:** os.getenv(key, default) returns str; float()/int() convert; `.rstrip('/')` removes all trailing slashes; function returns a dict literal.

**Code excerpt — `backend/verdict.py` lines 138–187 (target line 163 marked `>>`):**

```python
    138:     def _validate_perspectives(
    139:         cls, value: Dict[str, str], info: ValidationInfo
    140:     ) -> Dict[str, str]:
    141:         ctx = info.context or {}
    142:         speakers: List[str] = ctx.get("speakers") or []
    143:         cleaned = {k.strip(): str(v).strip() for k, v in value.items() if str(v).strip()}
    144:         if not speakers:
    145:             if not cleaned:
    146:                 raise ValueError("perspectives must not be empty")
    147:             return cleaned
    148: 
    149:         lower_map = {k.lower(): v for k, v in cleaned.items()}
    150:         normalized: Dict[str, str] = {}
    151:         missing: List[str] = []
    152:         for sp in speakers:
    153:             text = cleaned.get(sp) or lower_map.get(sp.lower(), "")
    154:             if len(text) < 5:
    155:                 missing.append(sp)
    156:             else:
    157:                 normalized[sp] = text
    158:         if missing:
    159:             raise ValueError(f"perspectives missing valid entries for: {', '.join(missing)}")
    160:         return normalized
    161: 
    162: 
>>  163: def _get_config() -> dict:
    164:     return {
    165:         "base_url": os.getenv("LLM_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/"),
    166:         "model": os.getenv("LLM_MODEL", "omnicoder-9b"),
    167:         "api_key": os.getenv("LLM_API_KEY", "local"),
    168:         "timeout": float(os.getenv("LLM_TIMEOUT", "240")),
    169:         "max_tokens": int(os.getenv("LLM_MAX_TOKENS", "650")),
    170:         "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2")),
    171:         "max_retries": int(os.getenv("LLM_MAX_RETRIES", "2")),
    172:         # Local llama.cpp reasoning models (e.g. OmniCoder-9B) spend the whole
    173:         # max_tokens budget on hidden reasoning unless thinking is turned off,
    174:         # returning empty content and taking minutes. Default: disable for local
    175:         # llama-server; set LLM_ENABLE_THINKING=1 to opt back in.
    176:         "enable_thinking": os.getenv("LLM_ENABLE_THINKING", "").strip().lower(),
    177:     }
    178: 
    179: 
    180: def _disable_thinking(cfg: dict) -> bool:
    181:     """Whether to pass chat_template_kwargs={"enable_thinking": False}."""
    182:     pref = cfg.get("enable_thinking", "")
    183:     if pref in ("1", "true", "yes", "on"):
    184:         return False
    185:     if pref in ("0", "false", "no", "off"):
    186:         return True
    187:     # auto: only for a local/self-hosted server (hosted APIs may reject extra fields)
```

## Q21. `backend/verdict.py` — line 180

**Question (backend/verdict.py:180):** Explain the auto-detection logic in _disable_thinking.

**Answer:** The function decides whether to send chat_template_kwargs={'enable_thinking': False}. An explicit truthy string ('1','true','yes','on') returns False (do not disable thinking), while falsy strings return True. In auto (empty/unknown) mode it returns True only when the configured base_url contains 127.0.0.1, localhost or [::1], because hosted APIs may reject the extra llama.cpp-specific field. Otherwise thinking is left untouched.

**Syntax / language note:** `pref in (...)` tuple membership; chained `or`; substring `in host`; bool return used by _call_chat_completion.

**Code excerpt — `backend/verdict.py` lines 155–204 (target line 180 marked `>>`):**

```python
    155:                 missing.append(sp)
    156:             else:
    157:                 normalized[sp] = text
    158:         if missing:
    159:             raise ValueError(f"perspectives missing valid entries for: {', '.join(missing)}")
    160:         return normalized
    161: 
    162: 
    163: def _get_config() -> dict:
    164:     return {
    165:         "base_url": os.getenv("LLM_BASE_URL", "http://127.0.0.1:8080/v1").rstrip("/"),
    166:         "model": os.getenv("LLM_MODEL", "omnicoder-9b"),
    167:         "api_key": os.getenv("LLM_API_KEY", "local"),
    168:         "timeout": float(os.getenv("LLM_TIMEOUT", "240")),
    169:         "max_tokens": int(os.getenv("LLM_MAX_TOKENS", "650")),
    170:         "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2")),
    171:         "max_retries": int(os.getenv("LLM_MAX_RETRIES", "2")),
    172:         # Local llama.cpp reasoning models (e.g. OmniCoder-9B) spend the whole
    173:         # max_tokens budget on hidden reasoning unless thinking is turned off,
    174:         # returning empty content and taking minutes. Default: disable for local
    175:         # llama-server; set LLM_ENABLE_THINKING=1 to opt back in.
    176:         "enable_thinking": os.getenv("LLM_ENABLE_THINKING", "").strip().lower(),
    177:     }
    178: 
    179: 
>>  180: def _disable_thinking(cfg: dict) -> bool:
    181:     """Whether to pass chat_template_kwargs={"enable_thinking": False}."""
    182:     pref = cfg.get("enable_thinking", "")
    183:     if pref in ("1", "true", "yes", "on"):
    184:         return False
    185:     if pref in ("0", "false", "no", "off"):
    186:         return True
    187:     # auto: only for a local/self-hosted server (hosted APIs may reject extra fields)
    188:     host = cfg.get("base_url", "")
    189:     return "127.0.0.1" in host or "localhost" in host or "[::1]" in host
    190: 
    191: 
    192: def _resolve_speakers(
    193:     conversation: Sequence[dict],
    194:     speakers: Optional[Sequence[str]],
    195:     uploader: Optional[str],
    196: ) -> tuple[List[str], str]:
    197:     derived = list(dict.fromkeys(m.get("speaker", "Unknown") for m in conversation if m.get("speaker")))
    198:     speaker_list = list(dict.fromkeys(speakers or derived))
    199:     if not speaker_list:
    200:         speaker_list = ["Them", "You"]
    201: 
    202:     if uploader and uploader in speaker_list:
    203:         asker = uploader
    204:     elif "You" in speaker_list:
```

## Q22. `backend/verdict.py` — line 197

**Question (backend/verdict.py:197):** How does _resolve_speakers derive speakers and the asker from the conversation?

**Answer:** It collects non-empty speaker names in encounter order using dict.fromkeys, which preserves first-seen order while deduplicating. If explicit speakers are supplied they take precedence (also deduplicated). If still empty it defaults to ['Them','You']. The asker is chosen as uploader when present in the list, else 'You' if present, else the last speaker (assuming right-side/uploader convention), else the first. Returns (speaker_list, asker).

**Syntax / language note:** `list(dict.fromkeys(generator))` is an order-preserving unique idiom; generator has an `if m.get('speaker')` filter; conditional expression precedence inside list construction.

**Code excerpt — `backend/verdict.py` lines 172–221 (target line 197 marked `>>`):**

```python
    172:         # Local llama.cpp reasoning models (e.g. OmniCoder-9B) spend the whole
    173:         # max_tokens budget on hidden reasoning unless thinking is turned off,
    174:         # returning empty content and taking minutes. Default: disable for local
    175:         # llama-server; set LLM_ENABLE_THINKING=1 to opt back in.
    176:         "enable_thinking": os.getenv("LLM_ENABLE_THINKING", "").strip().lower(),
    177:     }
    178: 
    179: 
    180: def _disable_thinking(cfg: dict) -> bool:
    181:     """Whether to pass chat_template_kwargs={"enable_thinking": False}."""
    182:     pref = cfg.get("enable_thinking", "")
    183:     if pref in ("1", "true", "yes", "on"):
    184:         return False
    185:     if pref in ("0", "false", "no", "off"):
    186:         return True
    187:     # auto: only for a local/self-hosted server (hosted APIs may reject extra fields)
    188:     host = cfg.get("base_url", "")
    189:     return "127.0.0.1" in host or "localhost" in host or "[::1]" in host
    190: 
    191: 
    192: def _resolve_speakers(
    193:     conversation: Sequence[dict],
    194:     speakers: Optional[Sequence[str]],
    195:     uploader: Optional[str],
    196: ) -> tuple[List[str], str]:
>>  197:     derived = list(dict.fromkeys(m.get("speaker", "Unknown") for m in conversation if m.get("speaker")))
    198:     speaker_list = list(dict.fromkeys(speakers or derived))
    199:     if not speaker_list:
    200:         speaker_list = ["Them", "You"]
    201: 
    202:     if uploader and uploader in speaker_list:
    203:         asker = uploader
    204:     elif "You" in speaker_list:
    205:         asker = "You"
    206:     elif len(speaker_list) >= 2:
    207:         asker = speaker_list[-1]
    208:     else:
    209:         asker = speaker_list[0]
    210:     return speaker_list, asker
    211: 
    212: 
    213: def _build_json_schema(speakers: Sequence[str]) -> dict:
    214:     perspective_props = {sp: {"type": "string"} for sp in speakers}
    215:     return {
    216:         "type": "object",
    217:         "properties": {
    218:             "verdict": {"type": "string", "enum": list(ALLOWED_VERDICTS)},
    219:             "explanation": {"type": "string"},
    220:             "problematic_messages": {
    221:                 "type": "array",
```

## Q23. `backend/verdict.py` — line 354

**Question (backend/verdict.py:354):** How does _strip_json_wrappers clean the LLM's raw text before json.loads?

**Answer:** It first removes <think>...</think> blocks with re.sub using DOTALL (flags=re.S), strips whitespace. Then it matches a full markdown fence ```json ... ``` case-insensitively and unwraps the inner content. If the remaining text does not start with '{', it slices from the first '{' to the last '}' so prose before/after JSON is discarded. This makes parsing robust to reasoning models and formatting drift.

**Syntax / language note:** `re.sub(pattern, repl, raw, flags=re.S)`; raw string regex; `^```(?:json)?\s*(.*?)\s*```$` uses non-greedy capture; `.find`/`.rfind` slicing.

**Code excerpt — `backend/verdict.py` lines 329–378 (target line 354 marked `>>`):**

```python
    329:             f"relationship={conv_ctx.get('relationship', 'neutral')}; {conv_ctx.get('summary')}"
    330:         )
    331:     if network_summary or relation_text:
    332:         parts.append(f"Tone network hint (context/slang/emoji-aware; verify against text): {network_summary}{relation_text}")
    333:     mech = classification.get("ahole")
    334:     if isinstance(mech, dict) and mech.get("verdict_lean"):
    335:         scores = mech.get("scores") or {}
    336:         score_bits = ", ".join(
    337:             f"{sp}={sc.get('total')}" for sp, sc in scores.items() if isinstance(sc, dict)
    338:         )
    339:         mech_text = (
    340:             f"likely={mech.get('likely_ahole')} lean={mech.get('verdict_lean')} "
    341:             f"confidence={mech.get('confidence')}"
    342:         )
    343:         if score_bits:
    344:             mech_text += f"; totals: {score_bits}"
    345:         if mech.get("emotional_read"):
    346:             mech_text += f"; emotional: {mech['emotional_read']}"
    347:         if mech.get("reasons"):
    348:             mech_text += "; " + " ".join(str(r) for r in mech["reasons"][:3])
    349:         parts.append(f"A-hole mechanism hint (behaviour math + emotional context; verify against text): {mech_text}")
    350:     parts.append(f"Return JSON with verdict, explanation, problematic_messages, and perspectives ({speaker_keys}).")
    351:     return "\n".join(parts)
    352: 
    353: 
>>  354: def _strip_json_wrappers(raw: str) -> str:
    355:     text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    356:     fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.S | re.I)
    357:     if fence:
    358:         text = fence.group(1).strip()
    359:     if not text.startswith("{"):
    360:         start, end = text.find("{"), text.rfind("}")
    361:         if start != -1 and end > start:
    362:             text = text[start : end + 1]
    363:     return text
    364: 
    365: 
    366: def _call_chat_completion(
    367:     messages: List[dict],
    368:     schema: dict,
    369:     cfg: dict,
    370:     temperature: Optional[float] = None,
    371: ) -> str:
    372:     url = f"{cfg['base_url']}/chat/completions"
    373:     headers = {"Content-Type": "application/json"}
    374:     if cfg["api_key"] and cfg["api_key"] != "local":
    375:         headers["Authorization"] = f"Bearer {cfg['api_key']}"
    376: 
    377:     response_format: Optional[dict] = {
    378:         "type": "json_schema",
```

## Q24. `backend/verdict.py` — line 418

**Question (backend/verdict.py:418):** Describe the HTTPError fallback and retry logic in _call_chat_completion.

**Answer:** On urllib.error.HTTPError it reads up to 400 chars of the body. If the server rejects chat_template_kwargs (400/422) and thinking was disabled, it turns disable_thinking off and `continue`s to retry without that field. If response_format/json_schema is rejected, it downgrades strict json_schema to {'type':'json_object'} and retries. For 429/502/503/504 it sleeps with exponential backoff (or Retry-After up to 10s) while attempts remain; after retries 429 raises VerdictRateLimitError and other codes raise VerdictConnectionError.

**Syntax / language note:** `except urllib.error.HTTPError as exc:`; `exc.read().decode('utf-8', errors='replace')`; `continue` restarts the for loop; `2 ** attempt` exponential backoff; `raise ... from exc` preserves cause.

**Code excerpt — `backend/verdict.py` lines 393–442 (target line 418 marked `>>`):**

```python
    393:             "max_tokens": cfg["max_tokens"],
    394:         }
    395:         if response_format is not None:
    396:             payload["response_format"] = response_format
    397:         if disable_thinking:
    398:             payload["chat_template_kwargs"] = {"enable_thinking": False}
    399:         body = json.dumps(payload).encode("utf-8")
    400:         req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    401:         try:
    402:             with urllib.request.urlopen(req, timeout=cfg["timeout"]) as resp:
    403:                 data = json.loads(resp.read().decode("utf-8"))
    404:             choices = data.get("choices") or []
    405:             if not choices:
    406:                 raise VerdictGenerationError(f"LLM returned no choices: {data}")
    407:             content = choices[0].get("message", {}).get("content", "")
    408:             if not content:
    409:                 reasoning = choices[0].get("message", {}).get("reasoning_content") or ""
    410:                 if reasoning:
    411:                     raise VerdictGenerationError(
    412:                         "LLM returned only hidden reasoning and no message content "
    413:                         "(thinking mode likely consumed max_tokens). "
    414:                         "Set LLM_ENABLE_THINKING=0 or increase LLM_MAX_TOKENS."
    415:                     )
    416:                 raise VerdictGenerationError("LLM returned empty message content.")
    417:             return content
>>  418:         except urllib.error.HTTPError as exc:
    419:             err_body = exc.read().decode("utf-8", errors="replace")[:400]
    420:             # Some servers reject chat_template_kwargs; retry without it.
    421:             if exc.code in (400, 422) and "chat_template_kwargs" in err_body and disable_thinking:
    422:                 disable_thinking = False
    423:                 continue
    424:             # Some hosted OpenAI-compatible providers reject strict json_schema; fall back to json_object.
    425:             if exc.code in (400, 422) and response_format is not None and (
    426:                 "response_format" in err_body or "json_schema" in err_body
    427:             ):
    428:                 response_format = (
    429:                     {"type": "json_object"}
    430:                     if response_format.get("type") == "json_schema"
    431:                     else None
    432:                 )
    433:                 continue
    434:             retryable = exc.code in (429, 502, 503, 504)
    435:             if retryable and attempt < max_attempts - 1:
    436:                 retry_after = exc.headers.get("Retry-After") if exc.headers else None
    437:                 delay = min(10.0, float(retry_after)) if retry_after and retry_after.isdigit() else min(8.0, 1.5 * (2 ** attempt))
    438:                 time.sleep(delay)
    439:                 continue
    440:             if exc.code == 429:
    441:                 raise VerdictRateLimitError(f"LLM rate limit exceeded (429): {err_body}") from exc
    442:             raise VerdictConnectionError(f"LLM HTTP {exc.code}: {err_body}") from exc
```

## Q25. `backend/verdict.py` — line 455

**Question (backend/verdict.py:455):** Walk through the high-level flow of generate_verdict.

**Answer:** It rejects empty conversations, loads config, normalizes each message to {id, speaker, text} with int conversion, builds id_to_speaker and the speaker/asker resolution, builds a per-speaker JSON schema and a user prompt containing messages, classifier hints, relationship context, tone network and A-hole mechanism. It calls the LLM through _call_chat_completion with system+user messages, strips JSON wrappers, parses JSON and validates with VerdictResult.model_validate(..., context=...). If parsing or validation fails it retries once at temperature 0 with an error-feedback user message; after that it raises VerdictGenerationError.

**Syntax / language note:** Function signature with optional typed args; list comprehensions; model_validate(parsed, context=...) in Pydantic v2; json.loads returns Python dicts.

**Code excerpt — `backend/verdict.py` lines 430–479 (target line 455 marked `>>`):**

```python
    430:                     if response_format.get("type") == "json_schema"
    431:                     else None
    432:                 )
    433:                 continue
    434:             retryable = exc.code in (429, 502, 503, 504)
    435:             if retryable and attempt < max_attempts - 1:
    436:                 retry_after = exc.headers.get("Retry-After") if exc.headers else None
    437:                 delay = min(10.0, float(retry_after)) if retry_after and retry_after.isdigit() else min(8.0, 1.5 * (2 ** attempt))
    438:                 time.sleep(delay)
    439:                 continue
    440:             if exc.code == 429:
    441:                 raise VerdictRateLimitError(f"LLM rate limit exceeded (429): {err_body}") from exc
    442:             raise VerdictConnectionError(f"LLM HTTP {exc.code}: {err_body}") from exc
    443:         except (TimeoutError, socket.timeout) as exc:
    444:             raise VerdictTimeoutError(f"LLM request timed out after {cfg['timeout']}s.") from exc
    445:         except urllib.error.URLError as exc:
    446:             if isinstance(exc.reason, (TimeoutError, socket.timeout)):
    447:                 raise VerdictTimeoutError(f"LLM request timed out after {cfg['timeout']}s.") from exc
    448:             raise VerdictConnectionError(
    449:                 f"Could not connect to LLM server at {url}: {exc.reason}"
    450:             ) from exc
    451: 
    452:     raise VerdictRateLimitError("LLM request failed after retries.")
    453: 
    454: 
>>  455: def generate_verdict(
    456:     conversation: List[dict],
    457:     classification: dict,
    458:     speakers: Optional[List[str]] = None,
    459:     uploader: Optional[str] = None,
    460: ) -> dict:
    461:     """
    462:     Generate and Pydantic-validate an AITA verdict for a conversation and its classifier output.
    463: 
    464:     Retries once if JSON parsing or Pydantic validation (e.g. invalid message IDs) fails.
    465:     """
    466:     if not conversation:
    467:         raise ValueError("Conversation must contain at least one message.")
    468: 
    469:     cfg = _get_config()
    470:     normalized_conv = [
    471:         {
    472:             "id": int(m.get("id", idx + 1)),
    473:             "speaker": str(m.get("speaker") or "Unknown"),
    474:             "text": str(m.get("text") or ""),
    475:         }
    476:         for idx, m in enumerate(conversation)
    477:     ]
    478:     id_to_speaker = {m["id"]: m["speaker"] for m in normalized_conv}
    479:     speaker_list, asker = _resolve_speakers(normalized_conv, speakers, uploader)
```

## Q26. `backend/verdict.py` — line 489

**Question (backend/verdict.py:489):** Why does the validation retry loop use two attempts and change temperature on the second?

**Answer:** The loop runs parse_attempt 0 and 1. Attempt 0 uses the configured temperature (default 0.2); attempt 1 forces temperature=0.0 for deterministic output. On first failure it appends the invalid assistant text and a corrective user message listing valid message IDs and required speaker keys, so the model can repair its JSON. Each attempt validates with the same context. If both fail, last_error is included in VerdictGenerationError. Returning validated.model_dump() converts the Pydantic model to a plain dict.

**Syntax / language note:** `for parse_attempt in range(2)`; conditional expression `cfg['temperature'] if parse_attempt == 0 else 0.0`; catching `(json.JSONDecodeError, ValidationError, ValueError)`; messages list append pattern for conversation repair.

**Code excerpt — `backend/verdict.py` lines 464–513 (target line 489 marked `>>`):**

```python
    464:     Retries once if JSON parsing or Pydantic validation (e.g. invalid message IDs) fails.
    465:     """
    466:     if not conversation:
    467:         raise ValueError("Conversation must contain at least one message.")
    468: 
    469:     cfg = _get_config()
    470:     normalized_conv = [
    471:         {
    472:             "id": int(m.get("id", idx + 1)),
    473:             "speaker": str(m.get("speaker") or "Unknown"),
    474:             "text": str(m.get("text") or ""),
    475:         }
    476:         for idx, m in enumerate(conversation)
    477:     ]
    478:     id_to_speaker = {m["id"]: m["speaker"] for m in normalized_conv}
    479:     speaker_list, asker = _resolve_speakers(normalized_conv, speakers, uploader)
    480:     schema = _build_json_schema(speaker_list)
    481: 
    482:     user_prompt = _format_user_prompt(normalized_conv, classification, speaker_list, asker)
    483:     messages: List[dict] = [
    484:         {"role": "system", "content": SYSTEM_PROMPT},
    485:         {"role": "user", "content": user_prompt},
    486:     ]
    487: 
    488:     last_error: Optional[Exception] = None
>>  489:     for parse_attempt in range(2):
    490:         temp = cfg["temperature"] if parse_attempt == 0 else 0.0
    491:         raw_content = _call_chat_completion(messages, schema, cfg, temperature=temp)
    492:         cleaned = _strip_json_wrappers(raw_content)
    493:         try:
    494:             parsed = json.loads(cleaned)
    495:             validated = VerdictResult.model_validate(
    496:                 parsed,
    497:                 context={"id_to_speaker": id_to_speaker, "speakers": speaker_list},
    498:             )
    499:             return validated.model_dump()
    500:         except (json.JSONDecodeError, ValidationError, ValueError) as exc:
    501:             last_error = exc
    502:             if parse_attempt == 0:
    503:                 valid_ids = ", ".join(str(i) for i in id_to_speaker)
    504:                 messages.append({"role": "assistant", "content": raw_content})
    505:                 messages.append({
    506:                     "role": "user",
    507:                     "content": (
    508:                         f"Your JSON failed validation: {exc}. "
    509:                         f"Return ONLY valid JSON. verdict must be one of NTA, YTA, ESH, NAH; "
    510:                         f"every problematic_messages id must be one of [{valid_ids}]; "
    511:                         f"and perspectives must include keys {list(speaker_list)}."
    512:                     ),
    513:                 })
```

## Q27. `backend/ahole.py` — line 29

**Question (backend/ahole.py:29):** What do the nested weights in FLAG_WEIGHTS represent?

**Answer:** FLAG_WEIGHTS is a two-level mapping of family -> flag -> weight. Hostility flags include threat 4.2, severe_toxic 3.8, identity_hate 4.0, insult 2.4, aggressive 1.8, etc.; manipulation includes gaslighting 3.2, manipulation 2.6, unreasonable demand 2.4; dismissal has dismissive 1.6. Family grouping matters in _flag_behavior: within each family only the strongest flag counts fully and extras at 25%, so correlated toxicity labels do not stack linearly.

**Syntax / language note:** Nested dict and type annotation Dict[str, Dict[str, float]]; integer/float literals; dictionary iteration `for weights in FLAG_WEIGHTS.values()`.

**Code excerpt — `backend/ahole.py` lines 4–53 (target line 29 marked `>>`):**

```python
      4: 
      5: The verdict LLM still writes the final judgment, but this module gives it (and
      6: the UI) a transparent, inspectable lean:
      7: 
      8:   behaviour  = weighted flags + soft signals + validated friction tones
      9:   harm       = emotional impact when aggression targets vulnerability
     10:   repair     = accountability / de-escalation credit (capped)
     11:   initiation = who started the flagged exchange
     12:   burden     = emotional hurt/vulnerability carried (context, not blame)
     13: 
     14: final total = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation
     15: misconduct  = max(0, behaviour - min(2.0, 0.5 * repair))
     16: 
     17: Pure Python and model-free so it can be unit-tested directly.
     18: """
     19: from __future__ import annotations
     20: 
     21: from typing import Any, Dict, Iterable, List, Optional, Sequence
     22: 
     23: import tones
     24: 
     25: BLAME_THRESHOLD = 1.35
     26: ESH_MIN = 1.35
     27: ESH_RATIO = 0.45
     28: 
>>   29: FLAG_WEIGHTS: Dict[str, Dict[str, float]] = {
     30:     "hostility": {
     31:         "threat": 4.2,
     32:         "severe_toxic": 3.8,
     33:         "identity_hate": 4.0,
     34:         "insult": 2.4,
     35:         "toxic": 1.8,
     36:         "obscene": 1.0,
     37:         "aggressive": 1.8,
     38:         "all_caps": 0.7,
     39:         "repeated_insults": 1.4,
     40:     },
     41:     "manipulation": {
     42:         "gaslighting": 3.2,
     43:         "manipulation": 2.6,
     44:         "unreasonable demand": 2.4,
     45:     },
     46:     "dismissal": {
     47:         "dismissive": 1.6,
     48:     },
     49: }
     50: SOFT_WEIGHTS = {"you_always_never": 0.35, "stonewalling": 0.7, "message_burst": 0.5}
     51: SEVERITY_MULT = {"high": 1.15, "medium": 1.0, "low": 0.8, "none": 1.0}
     52: REACTIVE_DISCOUNT = 0.55
     53: 
```

## Q28. `backend/ahole.py` — line 54

**Question (backend/ahole.py:54):** How are rich tone labels turned into a behavior score?

**Answer:** RICH_FRICTION_WEIGHTS assigns weights to nuanced friction tones (threatening 1.8, contemptuous 1.6, gaslighting 1.5, hostile 1.4, manipulative/controlling 1.3 down to disappointed 0.15). _rich_behavior multiplies each tone score from the message by its weight, sums them, scales by 0.6 and caps at 2.2. Only scores that actually exist are read via scores.get(t, 0.0).

**Syntax / language note:** dict[str, float] mapping; generator expression sum(scores.get(t,0.0)*w for t,w in ...); `min(2.2, raw*0.6)` cap.

**Code excerpt — `backend/ahole.py` lines 29–78 (target line 54 marked `>>`):**

```python
     29: FLAG_WEIGHTS: Dict[str, Dict[str, float]] = {
     30:     "hostility": {
     31:         "threat": 4.2,
     32:         "severe_toxic": 3.8,
     33:         "identity_hate": 4.0,
     34:         "insult": 2.4,
     35:         "toxic": 1.8,
     36:         "obscene": 1.0,
     37:         "aggressive": 1.8,
     38:         "all_caps": 0.7,
     39:         "repeated_insults": 1.4,
     40:     },
     41:     "manipulation": {
     42:         "gaslighting": 3.2,
     43:         "manipulation": 2.6,
     44:         "unreasonable demand": 2.4,
     45:     },
     46:     "dismissal": {
     47:         "dismissive": 1.6,
     48:     },
     49: }
     50: SOFT_WEIGHTS = {"you_always_never": 0.35, "stonewalling": 0.7, "message_burst": 0.5}
     51: SEVERITY_MULT = {"high": 1.15, "medium": 1.0, "low": 0.8, "none": 1.0}
     52: REACTIVE_DISCOUNT = 0.55
     53: 
>>   54: RICH_FRICTION_WEIGHTS: Dict[str, float] = {
     55:     "threatening": 1.8,
     56:     "contemptuous": 1.6,
     57:     "gaslighting": 1.5,
     58:     "hostile": 1.4,
     59:     "manipulative": 1.3,
     60:     "controlling": 1.3,
     61:     "guilt_tripping": 1.2,
     62:     "condescending": 0.9,
     63:     "pressuring": 0.9,
     64:     "dismissive": 0.8,
     65:     "stonewalling": 0.7,
     66:     "passive_aggressive": 0.6,
     67:     "critical": 0.6,
     68:     "sarcastic": 0.5,
     69:     "frustrated": 0.35,
     70:     "annoyed": 0.25,
     71:     "defensive": 0.15,
     72:     "disappointed": 0.15,
     73: }
     74: 
     75: HARM_TONES = {"hostile", "contemptuous", "threatening", "manipulative", "gaslighting",
     76:               "controlling", "guilt_tripping", "condescending", "critical"}
     77: SOFT_TONES = {"hurt", "vulnerable", "anxious", "disappointed"}
     78: 
```

## Q29. `backend/ahole.py` — line 79

**Question (backend/ahole.py:79):** What is EDGE_EFFECTS and how are these tuples consumed?

**Answer:** EDGE_EFFECTS maps tone-network relation names to a (kind, amount) tuple. 'harm' relations add amount*strength to the source speaker's harm (e.g. attack_on_vulnerability 1.2, guilt_shift 0.8, boundary_pushback 0.6), while 'repair' relations add to repair (repair_attempt 0.9, deescalation 0.45, supportive_response 0.3). In build_ahole_analysis each edge is looked up and its kind determines which stat bucket receives the weighted value; EDGE_BEHAVIOR separately adds behavior points.

**Syntax / language note:** Dict values are tuples unpacked with `kind, amount = effect`; `effect = EDGE_EFFECTS.get(rel)` may be None and is checked before unpacking; strength defaults with `_num(...) or 0.5`.

**Code excerpt — `backend/ahole.py` lines 54–103 (target line 79 marked `>>`):**

```python
     54: RICH_FRICTION_WEIGHTS: Dict[str, float] = {
     55:     "threatening": 1.8,
     56:     "contemptuous": 1.6,
     57:     "gaslighting": 1.5,
     58:     "hostile": 1.4,
     59:     "manipulative": 1.3,
     60:     "controlling": 1.3,
     61:     "guilt_tripping": 1.2,
     62:     "condescending": 0.9,
     63:     "pressuring": 0.9,
     64:     "dismissive": 0.8,
     65:     "stonewalling": 0.7,
     66:     "passive_aggressive": 0.6,
     67:     "critical": 0.6,
     68:     "sarcastic": 0.5,
     69:     "frustrated": 0.35,
     70:     "annoyed": 0.25,
     71:     "defensive": 0.15,
     72:     "disappointed": 0.15,
     73: }
     74: 
     75: HARM_TONES = {"hostile", "contemptuous", "threatening", "manipulative", "gaslighting",
     76:               "controlling", "guilt_tripping", "condescending", "critical"}
     77: SOFT_TONES = {"hurt", "vulnerable", "anxious", "disappointed"}
     78: 
>>   79: EDGE_EFFECTS = {
     80:     "attack_on_vulnerability": ("harm", 1.2),
     81:     "provocation": ("harm", 0.5),
     82:     "boundary_pushback": ("harm", 0.6),
     83:     "guilt_shift": ("harm", 0.8),
     84:     "stonewalling": ("harm", 0.5),
     85:     "escalation": ("harm", 0.2),
     86:     "affection_after_conflict": ("harm", 0.15),
     87:     "repair_attempt": ("repair", 0.9),
     88:     "deescalation": ("repair", 0.45),
     89:     "supportive_response": ("repair", 0.3),
     90: }
     91: EDGE_BEHAVIOR = {
     92:     "boundary_pushback": 0.5,
     93:     "guilt_shift": 0.6,
     94:     "stonewalling": 0.6,
     95:     "provocation": 0.25,
     96: }
     97: 
     98: 
     99: def _num(v: Any) -> float:
    100:     try:
    101:         return float(v or 0.0)
    102:     except (TypeError, ValueError):
    103:         return 0.0
```

## Q30. `backend/ahole.py` — line 142

**Question (backend/ahole.py:142):** Explain _flag_behavior's family-aware weighting and severity/reactive modifiers.

**Answer:** It converts msg['flags'] to a set, loops over each family's weight dict, finds matching flags, adds the largest weight plus 0.25 times the sum of the remaining weights. This rewards multiple independent signals within a family but discounts correlated ones. Then if msg['reactive'] is true the total is multiplied by REACTIVE_DISCOUNT 0.55, and finally by SEVERITY_MULT (high 1.15, low 0.8, medium/none 1.0).

**Syntax / language note:** Set membership for O(1) lookups; list comprehension with condition `if f in weights`; `max(vals)` and `sum(vals)-fullest`; `*= 0.55` augmented assignment.

**Code excerpt — `backend/ahole.py` lines 117–166 (target line 142 marked `>>`):**

```python
    117:     return {}
    118: 
    119: 
    120: def _speaker_order(messages: Sequence[dict], speakers: Optional[Sequence[str]]) -> List[str]:
    121:     order: List[str] = []
    122:     for sp in speakers or []:
    123:         if sp and sp not in order:
    124:             order.append(str(sp))
    125:     for m in messages:
    126:         sp = str(m.get("speaker") or "Unknown")
    127:         if sp not in order:
    128:             order.append(sp)
    129:     if not order:
    130:         order = ["Them", "You"]
    131:     return order
    132: 
    133: 
    134: def _resolve_asker(speakers: Sequence[str], asker: Optional[str]) -> str:
    135:     if asker and asker in speakers:
    136:         return asker
    137:     if "You" in speakers:
    138:         return "You"
    139:     return speakers[-1] if speakers else "You"
    140: 
    141: 
>>  142: def _flag_behavior(msg: dict) -> float:
    143:     flags = set(msg.get("flags") or [])
    144:     total = 0.0
    145:     for weights in FLAG_WEIGHTS.values():
    146:         vals = [weights[f] for f in flags if f in weights]
    147:         if not vals:
    148:             continue
    149:         fullest = max(vals)
    150:         extra = sum(vals) - fullest
    151:         total += fullest + 0.25 * extra
    152:     if msg.get("reactive"):
    153:         total *= REACTIVE_DISCOUNT
    154:     total *= SEVERITY_MULT.get(str(msg.get("severity") or "none"), 1.0)
    155:     return total
    156: 
    157: 
    158: def _soft_behavior(msg: dict) -> float:
    159:     return sum(SOFT_WEIGHTS.get(f, 0.0) for f in set(msg.get("soft_signals") or []))
    160: 
    161: 
    162: def _rich_behavior(scores: Dict[str, float]) -> float:
    163:     raw = sum(scores.get(t, 0.0) * w for t, w in RICH_FRICTION_WEIGHTS.items())
    164:     return min(2.2, raw * 0.6)
    165: 
    166: 
```

## Q31. `backend/ahole.py` — line 162

**Question (backend/ahole.py:162):** What are the two components of _rich_behavior and why cap it?

**Answer:** This function sums weighted rich tone scores (only keys present in RICH_FRICTION_WEIGHTS) and applies `min(2.2, raw * 0.6)`. The 0.6 scaling keeps rich-tone evidence comparable to the flag weights, and the 2.2 cap prevents many mild tone labels (like annoyed/defensive) from overwhelming explicit hard flags such as threats. It is called once per message in _message_breakdown alongside flag and soft behavior.

**Syntax / language note:** `sum(scores.get(t,0.0) * w for t,w in RICH_FRICTION_WEIGHTS.items())`; built-in min cap; dictionary `.get` default.

**Code excerpt — `backend/ahole.py` lines 137–186 (target line 162 marked `>>`):**

```python
    137:     if "You" in speakers:
    138:         return "You"
    139:     return speakers[-1] if speakers else "You"
    140: 
    141: 
    142: def _flag_behavior(msg: dict) -> float:
    143:     flags = set(msg.get("flags") or [])
    144:     total = 0.0
    145:     for weights in FLAG_WEIGHTS.values():
    146:         vals = [weights[f] for f in flags if f in weights]
    147:         if not vals:
    148:             continue
    149:         fullest = max(vals)
    150:         extra = sum(vals) - fullest
    151:         total += fullest + 0.25 * extra
    152:     if msg.get("reactive"):
    153:         total *= REACTIVE_DISCOUNT
    154:     total *= SEVERITY_MULT.get(str(msg.get("severity") or "none"), 1.0)
    155:     return total
    156: 
    157: 
    158: def _soft_behavior(msg: dict) -> float:
    159:     return sum(SOFT_WEIGHTS.get(f, 0.0) for f in set(msg.get("soft_signals") or []))
    160: 
    161: 
>>  162: def _rich_behavior(scores: Dict[str, float]) -> float:
    163:     raw = sum(scores.get(t, 0.0) * w for t, w in RICH_FRICTION_WEIGHTS.items())
    164:     return min(2.2, raw * 0.6)
    165: 
    166: 
    167: def _message_breakdown(msg: dict) -> dict:
    168:     scores = _scores_of(msg)
    169:     flag_b = _flag_behavior(msg)
    170:     soft_b = _soft_behavior(msg)
    171:     rich_b = _rich_behavior(scores)
    172:     return {
    173:         "behavior": round(flag_b + soft_b + rich_b, 3),
    174:         "flag_behavior": round(flag_b, 3),
    175:         "soft_behavior": round(soft_b, 3),
    176:         "rich_behavior": round(rich_b, 3),
    177:         "aggression": round(max((scores.get(t, 0.0) for t in HARM_TONES), default=0.0), 3),
    178:         "vulnerability": round(max((scores.get(t, 0.0) for t in SOFT_TONES), default=0.0), 3),
    179:         "accountability": round(max(scores.get("apologetic", 0.0), scores.get("accountable", 0.0) * 0.9), 3),
    180:     }
    181: 
    182: 
    183: def build_ahole_analysis(
    184:     messages: Sequence[dict],
    185:     speakers: Optional[Sequence[str]] = None,
    186:     asker: Optional[str] = None,
```

## Q32. `backend/ahole.py` — line 259

**Question (backend/ahole.py:259):** How is emotional harm computed for a message?

**Answer:** harm combines the message's aggression (max score among HARM_TONES) weighted by the next message's vulnerability: aggression * (0.4 + 0.8 * min(1, target_vuln)), plus 12% of flag_behavior. target is only set when the next message exists and is from a different speaker, so harm accounts for who received the aggression. This makes hostility aimed at someone showing hurt/vulnerability count more than generic anger.

**Syntax / language note:** Target selection with `idx + 1 < len(messages)` and speaker inequality; nested min/max; arithmetic weighting; list index access into `breaks`.

**Code excerpt — `backend/ahole.py` lines 234–283 (target line 259 marked `>>`):**

```python
    234:         })
    235:         b = _message_breakdown(msg)
    236:         breaks.append(b)
    237:         st["messages"] += 1
    238:         st["flagged_messages"] += bool(msg.get("flagged"))
    239:         st["high_severity_messages"] += str(msg.get("severity")) == "high"
    240:         st["reactive_flagged_messages"] += bool(msg.get("reactive") and msg.get("flagged"))
    241:         st["soft_signal_messages"] += bool(msg.get("soft_signals"))
    242:         st["behavior"] += b["behavior"]
    243:         st["behavior_flagged"] += b["behavior"] if msg.get("flagged") else 0.0
    244:         st["emotional_burden"] += b["vulnerability"]
    245: 
    246:         # Accountability / repair (bare "sorry" earns very little credit).
    247:         repair = b["accountability"] * 1.3
    248:         notes = ((msg.get("tone_context") or {}).get("notes")) or []
    249:         if "bare_sorry_not_accountable" in notes:
    250:             repair *= 0.15
    251:         st["repair"] += repair
    252: 
    253:         # Harm: aggression weighted by how vulnerable the person on the receiving
    254:         # end of the next reply is (plus direct flag weight).
    255:         target = None
    256:         if idx + 1 < len(messages) and messages[idx + 1].get("speaker") != sp:
    257:             target = breaks[idx + 1] if idx + 1 < len(breaks) else None
    258:         target_vuln = target["vulnerability"] if target else 0.0
>>  259:         harm = b["aggression"] * (0.4 + 0.8 * min(1.0, target_vuln)) + b["flag_behavior"] * 0.12
    260:         st["harm"] += harm
    261: 
    262:         for t in (msg.get("tones") or []):
    263:             if isinstance(t, dict) and t.get("label"):
    264:                 st["tone_counts"][t["label"]] = st["tone_counts"].get(t["label"], 0) + 1
    265: 
    266:         if b["behavior"] > 0.5:
    267:             st["contributions"].append({
    268:                 "id": msg.get("id"),
    269:                 "behavior": b["behavior"],
    270:                 "flagged": bool(msg.get("flagged")),
    271:                 "severity": msg.get("severity", "none"),
    272:                 "tone": msg.get("tone", "neutral"),
    273:                 "reactive": bool(msg.get("reactive")),
    274:             })
    275: 
    276:     # Initiation: first flagged turn and first high-severity turn.
    277:     first_flagged = next((m for m in messages if m.get("flagged")), None)
    278:     if first_flagged:
    279:         sp = str(first_flagged.get("speaker") or "Unknown")
    280:         stats.setdefault(sp, {}).setdefault("initiation", 0.0)
    281:         stats[sp]["initiation"] += 0.6
    282:     first_high = next((m for m in messages if m.get("flagged") and m.get("severity") == "high"), None)
    283:     if first_high:
```

## Q33. `backend/ahole.py` — line 340

**Question (backend/ahole.py:340):** Why are repair and repair_credit computed with caps?

**Answer:** A speaker's accumulated repair/accountability signal is capped at 3.0 (`min(3.0, st['repair'])`), and the credit subtracted from behavior is min(2.0, 0.5 * repair). This prevents repeated apologies from erasing serious misconduct while still rewarding genuine accountability. The resulting credit is subtracted in `misconduct = max(0.0, st['behavior'] - repair_credit)` so misconduct cannot go negative.

**Syntax / language note:** Inner min and outer min; numeric caps; subsequent `max(0.0, ...)` clamp.

**Code excerpt — `backend/ahole.py` lines 315–364 (target line 340 marked `>>`):**

```python
    315:                 stats[from_sp]["repair_from_edges"] += val
    316:             if rel == "attack_on_vulnerability":
    317:                 attack_edges.append(e)
    318:             if kind == "repair":
    319:                 repair_edges.append(e)
    320:         if rel in EDGE_BEHAVIOR:
    321:             stats[from_sp]["behavior"] += EDGE_BEHAVIOR[rel] * strength
    322: 
    323:     # Escalation chains: blame whoever authored the first flagged message in
    324:     # each chain, if any, not the person who was attacked first.
    325:     id_to_msg = {m.get("id"): m for m in messages}
    326:     for chain in network.get("escalation_chains") or []:
    327:         ids = chain.get("message_ids") or []
    328:         first_flag = next((id_to_msg[i] for i in ids if i in id_to_msg and id_to_msg[i].get("flagged")), None)
    329:         if first_flag:
    330:             sp = str(first_flag.get("speaker") or "Unknown")
    331:             if sp in stats:
    332:                 stats[sp]["initiation"] += 0.3
    333: 
    334:     # Final combination.
    335:     out_scores: Dict[str, dict] = {}
    336:     for sp in speaker_list:
    337:         st = stats.get(sp)
    338:         if not st:
    339:             continue
>>  340:         repair = min(3.0, st["repair"])
    341:         repair_credit = min(2.0, 0.5 * repair)
    342:         misconduct = max(0.0, st["behavior"] - repair_credit)
    343:         harm = max(0.0, st["harm"])
    344:         initiation = max(0.0, st["initiation"])
    345:         total = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation
    346:         top_tones = sorted(st["tone_counts"].items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    347:         out_scores[sp] = {
    348:             "total": round(total, 3),
    349:             "misconduct": round(misconduct, 3),
    350:             "behavior": round(st["behavior"], 3),
    351:             "harm": round(harm, 3),
    352:             "repair": round(repair, 3),
    353:             "repair_credit": round(repair_credit, 3),
    354:             "initiation": round(initiation, 3),
    355:             "emotional_burden": round(st["emotional_burden"], 3),
    356:             "messages": st["messages"],
    357:             "flagged_messages": st["flagged_messages"],
    358:             "high_severity_messages": st["high_severity_messages"],
    359:             "reactive_flagged_messages": st["reactive_flagged_messages"],
    360:             "soft_signal_messages": st["soft_signal_messages"],
    361:             "dominant_tones": [t for t, _ in top_tones],
    362:             "contributions": st["contributions"][:6],
    363:         }
    364: 
```

## Q34. `backend/ahole.py` — line 345

**Question (backend/ahole.py:345):** State the final score formula and how its components are produced.

**Answer:** total = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation. misconduct is behavior minus capped repair credit (clamped at 0); harm includes aggression times next-speaker vulnerability plus tone-network harm-edge effects; initiation is +0.6 for authoring the first flagged message, +0.25 for first high-severity, +0.3 for authoring the first flagged message in an escalation chain. Scores are rounded to 3 decimals into out_scores.

**Syntax / language note:** Weighted linear combination; `max(0.0, ...)`; `round(value, 3)`; values stored in nested dict then sorted by total descending.

**Code excerpt — `backend/ahole.py` lines 320–369 (target line 345 marked `>>`):**

```python
    320:         if rel in EDGE_BEHAVIOR:
    321:             stats[from_sp]["behavior"] += EDGE_BEHAVIOR[rel] * strength
    322: 
    323:     # Escalation chains: blame whoever authored the first flagged message in
    324:     # each chain, if any, not the person who was attacked first.
    325:     id_to_msg = {m.get("id"): m for m in messages}
    326:     for chain in network.get("escalation_chains") or []:
    327:         ids = chain.get("message_ids") or []
    328:         first_flag = next((id_to_msg[i] for i in ids if i in id_to_msg and id_to_msg[i].get("flagged")), None)
    329:         if first_flag:
    330:             sp = str(first_flag.get("speaker") or "Unknown")
    331:             if sp in stats:
    332:                 stats[sp]["initiation"] += 0.3
    333: 
    334:     # Final combination.
    335:     out_scores: Dict[str, dict] = {}
    336:     for sp in speaker_list:
    337:         st = stats.get(sp)
    338:         if not st:
    339:             continue
    340:         repair = min(3.0, st["repair"])
    341:         repair_credit = min(2.0, 0.5 * repair)
    342:         misconduct = max(0.0, st["behavior"] - repair_credit)
    343:         harm = max(0.0, st["harm"])
    344:         initiation = max(0.0, st["initiation"])
>>  345:         total = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation
    346:         top_tones = sorted(st["tone_counts"].items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    347:         out_scores[sp] = {
    348:             "total": round(total, 3),
    349:             "misconduct": round(misconduct, 3),
    350:             "behavior": round(st["behavior"], 3),
    351:             "harm": round(harm, 3),
    352:             "repair": round(repair, 3),
    353:             "repair_credit": round(repair_credit, 3),
    354:             "initiation": round(initiation, 3),
    355:             "emotional_burden": round(st["emotional_burden"], 3),
    356:             "messages": st["messages"],
    357:             "flagged_messages": st["flagged_messages"],
    358:             "high_severity_messages": st["high_severity_messages"],
    359:             "reactive_flagged_messages": st["reactive_flagged_messages"],
    360:             "soft_signal_messages": st["soft_signal_messages"],
    361:             "dominant_tones": [t for t, _ in top_tones],
    362:             "contributions": st["contributions"][:6],
    363:         }
    364: 
    365:     ordered = sorted(out_scores.items(), key=lambda kv: kv[1]["total"], reverse=True)
    366:     if not ordered:
    367:         top_sp, top_sc = speaker_list[0], {"total": 0.0, "misconduct": 0.0, "harm": 0.0, "initiation": 0.0, "repair": 0.0, "emotional_burden": 0.0}
    368:         second_sp, second_sc = speaker_list[-1], top_sc
    369:     else:
```

## Q35. `backend/ahole.py` — line 376

**Question (backend/ahole.py:376):** How does the module choose among NAH, ESH, YTA and NTA?

**Answer:** If the top total is below BLAME_THRESHOLD 1.35, verdict_lean is NAH and likely is 'Neither', with confidence scaled 0.55-0.9. Otherwise it checks both_meaningfully_bad: two distinct speakers, second total >= 1.35, ratio >= 0.45, and either both have flagged messages or the second total is >= 1.35*1.35. If so it returns ESH/Both; otherwise it blames top_sp and returns YTA when top_sp == asker, else NTA, with confidence based on the score margin.

**Syntax / language note:** if/else branching with `and/or` boolean expressions; tuple unpacking `top_sp, top_sc = ordered[0]`; ternary expression for verdict_lean; chained comparison `>=`.

**Code excerpt — `backend/ahole.py` lines 351–400 (target line 376 marked `>>`):**

```python
    351:             "harm": round(harm, 3),
    352:             "repair": round(repair, 3),
    353:             "repair_credit": round(repair_credit, 3),
    354:             "initiation": round(initiation, 3),
    355:             "emotional_burden": round(st["emotional_burden"], 3),
    356:             "messages": st["messages"],
    357:             "flagged_messages": st["flagged_messages"],
    358:             "high_severity_messages": st["high_severity_messages"],
    359:             "reactive_flagged_messages": st["reactive_flagged_messages"],
    360:             "soft_signal_messages": st["soft_signal_messages"],
    361:             "dominant_tones": [t for t, _ in top_tones],
    362:             "contributions": st["contributions"][:6],
    363:         }
    364: 
    365:     ordered = sorted(out_scores.items(), key=lambda kv: kv[1]["total"], reverse=True)
    366:     if not ordered:
    367:         top_sp, top_sc = speaker_list[0], {"total": 0.0, "misconduct": 0.0, "harm": 0.0, "initiation": 0.0, "repair": 0.0, "emotional_burden": 0.0}
    368:         second_sp, second_sc = speaker_list[-1], top_sc
    369:     else:
    370:         top_sp, top_sc = ordered[0]
    371:         second_sp, second_sc = ordered[1] if len(ordered) > 1 else (ordered[0][0], {"total": 0.0, "misconduct": 0.0, "harm": 0.0, "initiation": 0.0, "repair": 0.0, "emotional_burden": 0.0})
    372:     top_total = _num(top_sc.get("total"))
    373:     second_total = _num(second_sc.get("total"))
    374:     ratio = second_total / top_total if top_total > 0 else 0.0
    375: 
>>  376:     if top_total < BLAME_THRESHOLD:
    377:         verdict_lean = "NAH"
    378:         likely = "Neither"
    379:         confidence = min(0.9, max(0.55, 0.62 + 0.12 * (1.0 - top_total / max(BLAME_THRESHOLD, 0.01))))
    380:     else:
    381:         both_meaningfully_bad = (
    382:             len(ordered) > 1
    383:             and top_sp != second_sp
    384:             and second_total >= ESH_MIN
    385:             and ratio >= ESH_RATIO
    386:             and (
    387:                 (top_sc.get("flagged_messages", 0) and second_sc.get("flagged_messages", 0))
    388:                 or second_total >= ESH_MIN * 1.35
    389:             )
    390:         )
    391:         if both_meaningfully_bad:
    392:             verdict_lean = "ESH"
    393:             likely = "Both"
    394:             confidence = min(0.88, max(0.55, 0.55 + 0.30 * min(1.0, ratio)))
    395:         else:
    396:             likely = top_sp
    397:             verdict_lean = "YTA" if top_sp == asker else "NTA"
    398:             margin = (top_total - second_total) / max(top_total, 0.01)
    399:             confidence = min(0.96, max(0.52, 0.55 + 0.42 * margin))
    400: 
```

## Q36. `backend/ahole.py` — line 415

**Question (backend/ahole.py:415):** What diagnostic strings does build_ahole_analysis return besides scores, and how do they explain the math?

**Answer:** It returns a formula string restating the weighted equation, math_read from _math_read showing each speaker's total = 0.68×misconduct + 0.24×harm + 0.08×initiation with repair credit and final lean, and emotional_read from _emotional_read describing attacks on vulnerability, who caused more harm, whether a repair move happened, and who carried the most hurt (weighted as impact not misconduct). reasons adds bullet explanations per speaker and for notable signals.

**Syntax / language note:** Dict literal with nested quotes escaped; f-string formatting with `:.2f`; helper functions return strings; returned dict is serialized to the frontend and included in the LLM prompt.

**Code excerpt — `backend/ahole.py` lines 390–439 (target line 415 marked `>>`):**

```python
    390:         )
    391:         if both_meaningfully_bad:
    392:             verdict_lean = "ESH"
    393:             likely = "Both"
    394:             confidence = min(0.88, max(0.55, 0.55 + 0.30 * min(1.0, ratio)))
    395:         else:
    396:             likely = top_sp
    397:             verdict_lean = "YTA" if top_sp == asker else "NTA"
    398:             margin = (top_total - second_total) / max(top_total, 0.01)
    399:             confidence = min(0.96, max(0.52, 0.55 + 0.42 * margin))
    400: 
    401:     reasons = _build_reasons(
    402:         messages, speaker_list, asker, stats, out_scores, likely, verdict_lean,
    403:         attack_edges, repair_edges, top_sp, second_sp, ratio,
    404:     )
    405:     math_read = _math_read(speaker_list, out_scores, likely, verdict_lean)
    406:     emotional_read = _emotional_read(speaker_list, out_scores, attack_edges, repair_edges)
    407: 
    408:     return {
    409:         "asker": asker,
    410:         "likely_ahole": likely,
    411:         "verdict_lean": verdict_lean,
    412:         "confidence": round(float(confidence), 3),
    413:         "scores": out_scores,
    414:         "reasons": reasons,
>>  415:         "formula": "final = 0.68 * misconduct + 0.24 * harm + 0.08 * initiation; misconduct = max(0, behavior - min(2.0, 0.5 * repair))",
    416:         "math_read": math_read,
    417:         "emotional_read": emotional_read,
    418:     }
    419: 
    420: 
    421: def _build_reasons(
    422:     messages: Sequence[dict],
    423:     speakers: Sequence[str],
    424:     asker: str,
    425:     stats: Dict[str, dict],
    426:     scores: Dict[str, dict],
    427:     likely: str,
    428:     verdict_lean: str,
    429:     attack_edges: Sequence[dict],
    430:     repair_edges: Sequence[dict],
    431:     top_sp: str,
    432:     second_sp: str,
    433:     ratio: float,
    434: ) -> List[str]:
    435:     reasons: List[str] = []
    436:     for sp in speakers:
    437:         sc = scores.get(sp) or {}
    438:         st = stats.get(sp) or {}
    439:         if not sc:
```

## Q37. `backend/classifier.py` — line 41

**Question (backend/classifier.py:41):** List the Hugging Face models this classifier loads and each model's role.

**Answer:** TOXIC_MODEL='unitary/toxic-bert' is the primary toxicity classifier; EMOTION_MODEL='SamLowe/roberta-base-go_emotions' gives emotion context (anger, annoyance, remorse, etc.); ZEROSHOT_MODEL='MoritzLaurer/deberta-v3-base-zeroshot-v2.0' scores manipulation/gaslighting/etc. tactics in multi_label mode; TOXIC_MODEL_2='Horizon-Labs/multilingual-toxicity-small' is a second toxin opinion mapped onto toxic-bert labels; POLITE_MODEL='Intel/polite-guard' yields P(impolite) as corroboration. All are loaded lazily in load_models().

**Syntax / language note:** Module-level uppercase string constants; comments use `#`; model IDs are Hugging Face repo names passed to transformers.pipeline.

**Code excerpt — `backend/classifier.py` lines 16–65 (target line 41 marked `>>`):**

```python
     16:                     each scored independently and compared to a "healthy" anchor.
     17:                     The NLI premise includes the other person's previous message.
     18:   4. Rules        - boundaries, ALL CAPS, "you always/never", contextual stonewalling,
     19:                     hostile dismissals, guilt-trip conditionals, windowed repeated insults,
     20:                     evidence-based message bursts.
     21: 
     22: Output notes
     23:   - `flags` holds HARD flags only. Weak signals (stonewalling, "you always/never",
     24:     message bursts) live in `soft_signals` and never set `flagged` on their own.
     25:   - `behavior` is None (and `nli_evaluated` False) when the tactics model was not run.
     26:   - `reactive` is True when a flagged message directly answers a flagged message from the
     27:     other speaker, which is the main context a verdict needs to avoid blaming the responder.
     28:   - Messages in a non-Latin script are not scored by the (English-only) models.
     29: """
     30: import os
     31: import re
     32: import threading
     33: import unicodedata
     34: from collections import Counter
     35: from datetime import datetime
     36: from typing import Any, Dict, List, Optional, Tuple
     37: 
     38: import ahole
     39: import tones
     40: 
>>   41: TOXIC_MODEL = "unitary/toxic-bert"
     42: EMOTION_MODEL = "SamLowe/roberta-base-go_emotions"
     43: ZEROSHOT_MODEL = "MoritzLaurer/deberta-v3-base-zeroshot-v2.0"
     44: TOXIC_MODEL_2 = "Horizon-Labs/multilingual-toxicity-small"   # second opinion, Detoxify-style labels
     45: POLITE_MODEL = "Intel/polite-guard"                          # polite / somewhat polite / neutral / impolite
     46: 
     47: # Horizon label -> toxic-bert label
     48: TOX2_LABEL_MAP = {
     49:     "toxicity": "toxic", "severe_toxicity": "severe_toxic", "obscene": "obscene",
     50:     "threat": "threat", "insult": "insult", "identity_attack": "identity_hate",
     51: }
     52: CONSENSUS_LABELS = {"toxic", "insult", "obscene"}  # both toxicity models must agree (min); others: either (max)
     53: # A toxic/insult/obscene flag also needs ONE of these corroborating signals (see _is_corroborated).
     54: IMPOLITE_CORROBORATION = 0.50
     55: ANGER_CORROBORATION = 0.30
     56: ANNOYANCE_CORROBORATION = 0.40
     57: DISGUST_CORROBORATION = 0.30
     58: 
     59: BATCH_SIZE = 16
     60: MAX_CHARS = 1000           # hard character cap before tokenisation
     61: CONTEXT_CHARS = 240        # how much of the other person's previous message goes into the NLI premise
     62: # Context in the NLI premise made factual replies read as "dismissive" (the model judges the pair, not the
     63: # message), so it is off by default. Turn on only after checking it against your labelled set.
     64: USE_NLI_CONTEXT = False
     65: REACTIVE_MIN_SCORE = 0.85  # a reply only counts as "reactive" to a flag this confident (or any high-severity one)
```

## Q38. `backend/classifier.py` — line 52

**Question (backend/classifier.py:52):** What is the consensus rule for the two toxicity models?

**Answer:** CONSENSUS_LABELS = {'toxic','insult','obscene'} means those three labels require both models' agreement: _score_toxicity merges with min(x, y) for consensus labels, while all other labels use max(x, y). TOX2_LABEL_MAP converts Horizon labels like toxicity/severe_toxicity/identity_attack to toxic-bert names before merging. This reduces single-model false positives on the common labels while letting either model raise a severe threat/hate signal.

**Syntax / language note:** Set literal with strings; dictionary mapping in TOX2_LABEL_MAP; min/max conditional expression in the score merge.

**Code excerpt — `backend/classifier.py` lines 27–76 (target line 52 marked `>>`):**

```python
     27:     other speaker, which is the main context a verdict needs to avoid blaming the responder.
     28:   - Messages in a non-Latin script are not scored by the (English-only) models.
     29: """
     30: import os
     31: import re
     32: import threading
     33: import unicodedata
     34: from collections import Counter
     35: from datetime import datetime
     36: from typing import Any, Dict, List, Optional, Tuple
     37: 
     38: import ahole
     39: import tones
     40: 
     41: TOXIC_MODEL = "unitary/toxic-bert"
     42: EMOTION_MODEL = "SamLowe/roberta-base-go_emotions"
     43: ZEROSHOT_MODEL = "MoritzLaurer/deberta-v3-base-zeroshot-v2.0"
     44: TOXIC_MODEL_2 = "Horizon-Labs/multilingual-toxicity-small"   # second opinion, Detoxify-style labels
     45: POLITE_MODEL = "Intel/polite-guard"                          # polite / somewhat polite / neutral / impolite
     46: 
     47: # Horizon label -> toxic-bert label
     48: TOX2_LABEL_MAP = {
     49:     "toxicity": "toxic", "severe_toxicity": "severe_toxic", "obscene": "obscene",
     50:     "threat": "threat", "insult": "insult", "identity_attack": "identity_hate",
     51: }
>>   52: CONSENSUS_LABELS = {"toxic", "insult", "obscene"}  # both toxicity models must agree (min); others: either (max)
     53: # A toxic/insult/obscene flag also needs ONE of these corroborating signals (see _is_corroborated).
     54: IMPOLITE_CORROBORATION = 0.50
     55: ANGER_CORROBORATION = 0.30
     56: ANNOYANCE_CORROBORATION = 0.40
     57: DISGUST_CORROBORATION = 0.30
     58: 
     59: BATCH_SIZE = 16
     60: MAX_CHARS = 1000           # hard character cap before tokenisation
     61: CONTEXT_CHARS = 240        # how much of the other person's previous message goes into the NLI premise
     62: # Context in the NLI premise made factual replies read as "dismissive" (the model judges the pair, not the
     63: # message), so it is off by default. Turn on only after checking it against your labelled set.
     64: USE_NLI_CONTEXT = False
     65: REACTIVE_MIN_SCORE = 0.85  # a reply only counts as "reactive" to a flag this confident (or any high-severity one)
     66: 
     67: # Hypotheses are phrased as predicates so "The current message {}." reads as a sentence.
     68: BEHAVIOR_QUERIES: Dict[str, str] = {
     69:     "manipulation": "is trying to guilt-trip or emotionally manipulate the other person",
     70:     "gaslighting": "is denying the other person's memory or feelings, or telling them they are imagining things",
     71:     "dismissive": "is coldly dismissing or brushing off the other person",
     72:     "aggressive": "is being hostile and aggressive toward the other person",
     73:     "unreasonable demand": "is making a controlling or unreasonable demand",
     74: }
     75: HEALTHY_ANCHOR = "is calm, friendly, or setting a healthy boundary"
     76: HYPOTHESIS_TEMPLATE = "The current message {}."
```

## Q39. `backend/classifier.py` — line 80

**Question (backend/classifier.py:80):** Explain how TOXIC_THRESHOLDS gates toxicity flags and why identity_hate has extra logic.

**Answer:** Thresholds are 0.55 toxic, 0.35 severe_toxic, 0.50 insult, 0.35 threat, 0.55 obscene, 0.40 identity_hate. _toxicity_flags skips labels below threshold, applies a higher 0.95 threshold to insults in playful banter, ignores mild idioms unless harsh, and for identity_hate requires either score >= 0.70 alone or corroboration by toxic/insult thresholds because toxic-bert over-fires on benign identity mentions. Consensus labels also require _is_corroborated.

**Syntax / language note:** Dict[str, float] literal; threshold comparison per label; DOCSTRING comments note thresholds are untuned defaults; floats compare with >=.

**Code excerpt — `backend/classifier.py` lines 55–104 (target line 80 marked `>>`):**

```python
     55: ANGER_CORROBORATION = 0.30
     56: ANNOYANCE_CORROBORATION = 0.40
     57: DISGUST_CORROBORATION = 0.30
     58: 
     59: BATCH_SIZE = 16
     60: MAX_CHARS = 1000           # hard character cap before tokenisation
     61: CONTEXT_CHARS = 240        # how much of the other person's previous message goes into the NLI premise
     62: # Context in the NLI premise made factual replies read as "dismissive" (the model judges the pair, not the
     63: # message), so it is off by default. Turn on only after checking it against your labelled set.
     64: USE_NLI_CONTEXT = False
     65: REACTIVE_MIN_SCORE = 0.85  # a reply only counts as "reactive" to a flag this confident (or any high-severity one)
     66: 
     67: # Hypotheses are phrased as predicates so "The current message {}." reads as a sentence.
     68: BEHAVIOR_QUERIES: Dict[str, str] = {
     69:     "manipulation": "is trying to guilt-trip or emotionally manipulate the other person",
     70:     "gaslighting": "is denying the other person's memory or feelings, or telling them they are imagining things",
     71:     "dismissive": "is coldly dismissing or brushing off the other person",
     72:     "aggressive": "is being hostile and aggressive toward the other person",
     73:     "unreasonable demand": "is making a controlling or unreasonable demand",
     74: }
     75: HEALTHY_ANCHOR = "is calm, friendly, or setting a healthy boundary"
     76: HYPOTHESIS_TEMPLATE = "The current message {}."
     77: BEHAVIOR_LABELS = list(BEHAVIOR_QUERIES.keys())
     78: 
     79: # NOTE: all thresholds are untuned defaults. Label ~100-200 messages and run evaluate().
>>   80: TOXIC_THRESHOLDS: Dict[str, float] = {
     81:     "toxic": 0.55,
     82:     "severe_toxic": 0.35,
     83:     "insult": 0.50,
     84:     "threat": 0.35,
     85:     "obscene": 0.55,
     86:     "identity_hate": 0.40,
     87: }
     88: IDENTITY_HATE_ALONE = 0.70        # identity_hate fires alone only above this; otherwise needs toxic/insult
     89: PLAYFUL_INSULT_THRESHOLD = 0.95   # inside playful banter ("lol you nerd 😂") an insult must be near-certain
     90: 
     91: # multi_label=True => independent probabilities, so thresholds are higher than the old softmax ones.
     92: BEHAVIOR_THRESHOLDS: Dict[str, float] = {
     93:     "manipulation": 0.70,
     94:     "gaslighting": 0.70,
     95:     "dismissive": 0.70,
     96:     "aggressive": 0.75,
     97:     "unreasonable demand": 0.70,
     98: }
     99: BEHAVIOR_MARGIN = 0.10            # tactic must beat the healthy anchor by this much
    100: PLAYFUL_NLI_ALLOWED = {"manipulation", "gaslighting", "dismissive"}  # passive-aggression hides behind "lol"
    101: PLAYFUL_NLI_BOOST = 0.15
    102: 
    103: BURST_MIN_MESSAGES = 4
    104: BURST_WINDOW_SECONDS = 600        # only enforced when timestamps are supplied
```

## Q40. `backend/classifier.py` — line 110

**Question (backend/classifier.py:110):** What does YOU_ALWAYS_NEVER_RE detect, and how is it used as a soft flag?

**Answer:** It matches absolutist accusations: 'you always/never ...', 'you're always ...', 'all you ever do', 'every time you...', plus ur/u variants and negative-trait 'all the time' phrasings, case-insensitive. It is listed in SOFT_FLAGS so it never marks a message flagged by itself; instead it feeds a soft signal that _determine_tone_and_severity can turn into tone 'critical' and tones.py maps you_always_never to critical 0.62. POSITIVE_ALWAYS_RE prevents 'you're always so helpful' from firing.

**Syntax / language note:** re.compile with raw string, re.I flag; `\b` word boundaries; non-capturing groups `(?:...)`; alternation `|`; `\s+` whitespace; optional `'re` via `(?:'re|\s+are)?`.

**Code excerpt — `backend/classifier.py` lines 85–134 (target line 110 marked `>>`):**

```python
     85:     "obscene": 0.55,
     86:     "identity_hate": 0.40,
     87: }
     88: IDENTITY_HATE_ALONE = 0.70        # identity_hate fires alone only above this; otherwise needs toxic/insult
     89: PLAYFUL_INSULT_THRESHOLD = 0.95   # inside playful banter ("lol you nerd 😂") an insult must be near-certain
     90: 
     91: # multi_label=True => independent probabilities, so thresholds are higher than the old softmax ones.
     92: BEHAVIOR_THRESHOLDS: Dict[str, float] = {
     93:     "manipulation": 0.70,
     94:     "gaslighting": 0.70,
     95:     "dismissive": 0.70,
     96:     "aggressive": 0.75,
     97:     "unreasonable demand": 0.70,
     98: }
     99: BEHAVIOR_MARGIN = 0.10            # tactic must beat the healthy anchor by this much
    100: PLAYFUL_NLI_ALLOWED = {"manipulation", "gaslighting", "dismissive"}  # passive-aggression hides behind "lol"
    101: PLAYFUL_NLI_BOOST = 0.15
    102: 
    103: BURST_MIN_MESSAGES = 4
    104: BURST_WINDOW_SECONDS = 600        # only enforced when timestamps are supplied
    105: REPEAT_WINDOW = 10                # repeated insults must fall within this many messages
    106: HIGHLIGHT_LIMIT = 8
    107: 
    108: # ----------------------------------------------------------------------------- regexes
    109: # Input is normalised first (curly quotes -> straight), so these only need plain apostrophes.
>>  110: YOU_ALWAYS_NEVER_RE = re.compile(
    111:     r"\b(?:you(?:'re|\s+are)?\s+(?:always|never)|(?:ur|u)\s+(?:always|never)|"
    112:     r"all\s+you\s+ever\s+(?:do|say|care)|every\s+(?:single\s+)?(?:time\s+you|day|weekend|week|night|month)|"
    113:     r"you\s+always\s+(?:do|say|need|want|ruin|start|complain|make)|"
    114:     r"you\s+never\s+(?:do|listen|care|help|cancel|answer|reply|try)|"
    115:     r"you(?:'re|\s+are|\s+ur)?\s+(?:so\s+|just\s+)?(?:negative|depressed|toxic|exhausting|needy|clingy|dramatic)\s+all\s+the\s+time)\b",
    116:     re.I,
    117: )
    118: POSITIVE_ALWAYS_RE = re.compile(
    119:     r"\byou(?:'re|\s+are)?\s+always\s+(?:so\s+)?(?:helpful|kind|sweet|funny|there|supportive|great|"
    120:     r"amazing|awesome|nice|right|making me (?:laugh|smile))\b",
    121:     re.I,
    122: )
    123: ALWAYS_STONEWALL_RE = re.compile(
    124:     r"^(?:k+|whatever|idc|idgaf|i\s+don'?t\s+care|don'?t\s+care|not\s+my\s+problem|"
    125:     r"(?:i'?m|we'?re)\s+not\s+doing\s+this(?:\s+(?:rn|right\s+now))?|"
    126:     r"i'?m\s+done\s+(?:with\s+)?(?:this|you)|whatev(?:er)?|meh|cool\s+story)\W*$",
    127:     re.I,
    128: )
    129: HOSTILE_DISMISSAL_RE = re.compile(
    130:     r"^(?:shut\s+up|shut\s+upp+|stfu|grow\s+up|get\s+over\s+it|cry\s+about\s+it|talk\s+to\s+the\s+hand|"
    131:     r"none\s+of\s+your\s+business|who\s+asked|nobody\s+asked|touch\s+grass|stay\s+mad|seethe|cope|"
    132:     r"get\s+a\s+life|kick\s+rocks|get\s+lost|go\s+away|ok\s+boomer|ok\s+buddy|sure\s+jan)\W*$",
    133:     re.I,
    134: )
```

## Q41. `backend/classifier.py` — line 150

**Question (backend/classifier.py:150):** What kinds of messages does ULTIMATUM_RE match, and where does it create a hard flag?

**Answer:** ULTIMATUM_RE matches controlling ultimatums such as 'if you don't ..., I will ...' style demands/conditions. In _detect_message_rules, if the message is not classified playful/positive/boundary and ULTIMATUM_RE matches stripped text, it appends 'unreasonable demand' to flags. That hard flag maps to FLAG_FAMILY manipulation and contributes to manipulation severity and tones.py controlling/pressuring scores. REPORTED_DEMAND_RE+ACTIVE_DEMAND_RE later remove false positives where someone is recounting a past demand rather than issuing one.

**Syntax / language note:** re.compile regex predicate; `.search` vs `.match`; list.append; set family lookup; conditional guard with `not (...)`.

**Code excerpt — `backend/classifier.py` lines 125–174 (target line 150 marked `>>`):**

```python
    125:     r"(?:i'?m|we'?re)\s+not\s+doing\s+this(?:\s+(?:rn|right\s+now))?|"
    126:     r"i'?m\s+done\s+(?:with\s+)?(?:this|you)|whatev(?:er)?|meh|cool\s+story)\W*$",
    127:     re.I,
    128: )
    129: HOSTILE_DISMISSAL_RE = re.compile(
    130:     r"^(?:shut\s+up|shut\s+upp+|stfu|grow\s+up|get\s+over\s+it|cry\s+about\s+it|talk\s+to\s+the\s+hand|"
    131:     r"none\s+of\s+your\s+business|who\s+asked|nobody\s+asked|touch\s+grass|stay\s+mad|seethe|cope|"
    132:     r"get\s+a\s+life|kick\s+rocks|get\s+lost|go\s+away|ok\s+boomer|ok\s+buddy|sure\s+jan)\W*$",
    133:     re.I,
    134: )
    135: CONDESCENDING_DISMISSAL_RE = re.compile(
    136:     r"\b(?:womp\s+womp|grow\s+up|act\s+your\s+age|not\s+that\s+deep|it'?s\s+not\s+that\s+deep|"
    137:     r"not\s+my\s+problem|deal\s+with\s+it\s+yourself|"
    138:     r"blowing\s+this\s+(?:way\s+)?out\s+of\s+proportion|"
    139:     r"talk\s+to\s+your\s+therapist|"
    140:     r"(?:done\s+being|stop\s+being)\s+(?:so\s+|too\s+)?(?:dramatic|sensitive|insecure|needy|emotional|crazy|delusional)|"
    141:     r"(?:you(?:'re|\s+are)|ur)\s+(?:just\s+)?(?:so|too)\s+(?:sensitive|dramatic|insecure|needy|emotional|crazy|delusional|pathetic)|"
    142:     r"you(?:'re|\s+are|\s+ur)?\s+(?:being\s+)?(?:cringe|mid|a\s+joke|so\s+mid|doing\s+too\s+much|too\s+much)|"
    143:     r"you\s+need\s+(?:help|therapy)|seek\s+help|get\s+a\s+grip|touch\s+grass|"
    144:     r"cry\s+about\s+it|stay\s+mad|seethe|cope\s+harder|"
    145:     r"you'?re\s+(?:a\s+)?walking\s+red\s+flag|walking\s+red\s+flag|"
    146:     r"nobody\s+asked|who\s+asked|ok\s+boomer|sure\s+jan|bless\s+your\s+heart|"
    147:     r"you\s+sound\s+(?:dumb|stupid|pathetic)|that'?s\s+cute)\b",
    148:     re.I,
    149: )
>>  150: ULTIMATUM_RE = re.compile(
    151:     r"\b(?:if\s+(?:we(?:'re|\s+are)\s+(?:gonna|going\s+to)|you\s+want\s+to)\s+(?:continue|keep|stay\s+in)\s+(?:this|our)\s+relationship|"
    152:     r"(?:right\s+now|today)\s+or\s+(?:else|we(?:'re|\s+are)\s+done|i(?:'m|\s+am)\s+done)|"
    153:     r"(?:send|share)\s+(?:me\s+)?your\s+(?:live\s+)?location|take\s+a\s+photo\s+(?:of|to\s+prove)|"
    154:     r"show\s+me\s+your\s+(?:phone|messages|texts|dms|location)|"
    155:     r"give\s+me\s+your\s+(?:password|phone|passcode|login)|"
    156:     r"you'?re\s+not\s+(?:allowed|going|wearing|talking)|"
    157:     r"(?:answer|reply\s+to)\s+me\s+(?:right\s+)?now|"
    158:     r"if\s+you\s+don'?t\s+(?:answer|reply|send|show|prove)|"
    159:     r"or\s+i'?ll\s+(?:leave|block|expose|post|tell)|or\s+it'?s\s+over|"
    160:     r"you'?ll\s+regret\s+(?:this|it)|watch\s+what\s+happens)\b",
    161:     re.I,
    162: )
    163: REPORTED_DEMAND_RE = re.compile(
    164:     r"\byou(?:'re|\s+are)?\s+(?:literally\s+|just\s+|actually\s+|already\s+)?"
    165:     r"(?:demanded|asked|told|forced|made|pressured)\b.{0,80}\b"
    166:     r"(?:photo|pic|picture|screenshot|prove|location|password|phone|passcode|track|clean|delete)\b",
    167:     re.I,
    168: )
    169: ACTIVE_DEMAND_RE = re.compile(
    170:     r"^\s*(?:send|share|show|give|delete|block|take|prove|answer|reply|stop|pick|call|text)\b|"
    171:     r"\b(?:right\s+now|or\s+else|or\s+we(?:'re|\s+are)\s+done|if\s+you\s+don'?t)\b",
    172:     re.I,
    173: )
    174: TERSE_STONEWALL_RE = re.compile(r"^(?:fine|ok|okay|sure|cool|whatev(?:er)?|meh|hm+|mm+|right|k)\W*$", re.I)
```

## Q42. `backend/classifier.py` — line 306

**Question (backend/classifier.py:306):** Why are some flags classified as SOFT_FLAGS and what is the difference from hard flags?

**Answer:** SOFT_FLAGS = {'you_always_never','stonewalling','message_burst'} are weak/contextual signals kept in message['soft_signals'] and never set message['flagged'] by themselves. Hard flags (toxicity, NLI tactics, all_caps, hostile dismissals, guilt conditionals, ultimatums) populate flags/flagged and affect severity. Soft flags can still influence tone and are visible in the UI/LLM prompt, but they cannot accuse a message alone.

**Syntax / language note:** Set literal; set difference `hard = fs - SOFT_FLAGS` later; membership tests `in`; separation of hard/soft lists in classify.

**Code excerpt — `backend/classifier.py` lines 281–330 (target line 306 marked `>>`):**

```python
    281: NLI_CUE_RE = re.compile(
    282:     r"\b(?:or\s+(?:else|we(?:'re|\s+are)\s+done|i(?:'m|\s+am)\s+done)|"
    283:     r"give\s+me|send\s+me|send\s+a\s+(?:photo|pic|picture|screenshot)|show\s+me|delete|block|"
    284:     r"not\s+my\s+problem|deal\s+with\s+it|prove\s+(?:it|where)|share\s+(?:your|ur)\s+location|"
    285:     r"overreact(?:ing)?|imagining|your\s+fault|blame|shut\s+up|"
    286:     r"that\s+never\s+happened|i\s+never\s+said|you(?:'re|\s+are|\s+ur)\s+(?:crazy|insane|dramatic|too\s+sensitive|being\s+dramatic|delusional|pathetic)|"
    287:     r"you\s+made\s+(?:that|it)\s+up|only\s+(?:asking|saying|doing\s+this)\s+because\s+i\s+care|"
    288:     r"after\s+all\s+i(?:'ve)?\s+done|i\s+was\s+(?:just\s+)?joking|can'?t\s+you\s+take\s+a\s+joke|"
    289:     r"why\s+aren'?t\s+you\s+answer|are\s+you\s+ignoring|pick\s+up\s+the\s+phone|answer\s+me|"
    290:     r"you'?re\s+(?:cooked|done|dead)|you\s+are\s+(?:cooked|done|dead)|"
    291:     r"i'?ll\s+(?:expose|post|tell|ruin)|you'?ll\s+regret|watch\s+what\s+happens|"
    292:     r"if\s+you\s+(?:really\s+|actually\s+)?(?:loved|cared)|you\s+owe\s+me|"
    293:     r"touch\s+grass|cry\s+about\s+it|stay\s+mad|cope|seethe|who\s+asked|nobody\s+asked)\b",
    294:     re.I,
    295: )
    296: DEMAND_OR_CONFLICT_CUE_RE = NLI_CUE_RE  # backwards-compatible alias
    297: YOU_RE = re.compile(r"\b(?:you|your|you're|youre|yourself|ur|u)\b", re.I)
    298: NOISE_RE = re.compile(
    299:     r"^\s*(?:delivered|seen|read|sent|typing\.*|today|yesterday|"
    300:     r"\[?(?:image|photo|video|sticker|gif|audio|voice\s+message|attachment|deleted\s+message)\]?|"
    301:     r"\d{1,2}[:.]\d{2}\s*(?:am|pm)?|\d{1,2}/\d{1,2}/\d{2,4}.*)\s*$",
    302:     re.I,
    303: )
    304: 
    305: # ----------------------------------------------------------------------------- flag taxonomy
>>  306: SOFT_FLAGS = {"you_always_never", "stonewalling", "message_burst"}
    307: HIGH_SEVERITY_FLAGS = {"threat", "severe_toxic", "identity_hate", "repeated_insults"}
    308: FLAG_FAMILY: Dict[str, str] = {
    309:     **{f: "hostility" for f in (
    310:         "toxic", "severe_toxic", "insult", "obscene", "identity_hate", "threat",
    311:         "aggressive", "all_caps", "repeated_insults",
    312:     )},
    313:     **{f: "manipulation" for f in ("manipulation", "gaslighting", "unreasonable demand")},
    314:     "dismissive": "dismissal",
    315: }
    316: SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}
    317: 
    318: # ----------------------------------------------------------------------------- models
    319: _toxic_pipe = None
    320: _toxic2_pipe = None      # optional second opinion; the classifier degrades to one model if it can't load
    321: _polite_pipe = None      # optional; without it corroboration relies on emotions only
    322: _emotion_pipe = None
    323: _zeroshot_pipe = None
    324: _load_lock = threading.Lock()
    325: # In auto mode require enough free VRAM for all FP16 pipelines plus headroom.
    326: # Explicit CLASSIFIER_DEVICE=cuda[...] bypasses this check.
    327: CLASSIFIER_GPU_MIN_FREE_MB = float(os.getenv("CLASSIFIER_GPU_MIN_FREE_MB", "2400"))
    328: 
    329: 
    330: def _resolve_classifier_device():
```

## Q43. `backend/classifier.py` — line 389

**Question (backend/classifier.py:389):** Explain _load_pipeline's GPU-to-CPU fallback strategy.

**Answer:** It builds load_kwargs = {'model': model_name, **kwargs}, adds dtype (e.g. torch.float16) if given, and tries pipeline(task, device=device, **load_kwargs). If any CUDA-specific failure occurs and the original device wasn't -1, it prints a warning, calls torch.cuda.empty_cache() defensively, removes dtype, and retries pipeline(task, device=-1, **load_kwargs) on CPU. If the already-CPU attempt fails, it re-raises. This keeps optional models loading rather than crashing the service.

**Syntax / language note:** `**kwargs` dictionary unpacking; try/except Exception with `as exc`; `load_kwargs.pop('dtype', None)`; function call with keyword arguments task/device/model.

**Code excerpt — `backend/classifier.py` lines 364–413 (target line 389 marked `>>`):**

```python
    364:         return -1, "cpu", None
    365: 
    366:     if index < 0 or index >= torch.cuda.device_count():
    367:         if pref == "auto":
    368:             print(f"[classifier] CUDA device {index} does not exist; using CPU.")
    369:             return -1, "cpu", None
    370:         raise RuntimeError(f"CLASSIFIER_DEVICE={pref!r} but only {torch.cuda.device_count()} CUDA device(s) found.")
    371: 
    372:     if pref == "auto":
    373:         try:
    374:             free_bytes, _ = torch.cuda.mem_get_info(index)
    375:             free_mb = free_bytes / (1024 * 1024)
    376:             if free_mb < CLASSIFIER_GPU_MIN_FREE_MB:
    377:                 print(
    378:                     f"[classifier] Only {free_mb:.0f} MiB VRAM free "
    379:                     f"(< {CLASSIFIER_GPU_MIN_FREE_MB:.0f}); using CPU."
    380:                 )
    381:                 return -1, "cpu", None
    382:         except Exception as exc:  # noqa: BLE001 - stay safe if memory query fails
    383:             print(f"[classifier] Could not query free VRAM ({exc}); using CPU.")
    384:             return -1, "cpu", None
    385: 
    386:     return torch.device(f"cuda:{index}"), f"cuda:{index}", torch.float16
    387: 
    388: 
>>  389: def _load_pipeline(pipeline, task: str, model_name: str, device, label: str, dtype, **kwargs):
    390:     """Load one pipeline, falling back to CPU if the CUDA load/run setup fails."""
    391:     load_kwargs = {"model": model_name, **kwargs}
    392:     if dtype is not None:
    393:         load_kwargs["dtype"] = dtype
    394:     try:
    395:         pipe = pipeline(task, device=device, **load_kwargs)
    396:         print(f"[classifier] loaded {model_name} on {label}" + (f" ({dtype})" if dtype else ""))
    397:         return pipe
    398:     except Exception as exc:  # noqa: BLE001 - fall back to CPU on CUDA-specific failures
    399:         if "-1" == str(device) or device == -1:
    400:             raise
    401:         print(f"[classifier] GPU load failed for {model_name} ({exc}); retrying on CPU.")
    402:         try:
    403:             import torch
    404:             torch.cuda.empty_cache()
    405:         except Exception:
    406:             pass
    407:         load_kwargs.pop("dtype", None)
    408:         return pipeline(task, device=-1, **load_kwargs)
    409: 
    410: 
    411: def load_models() -> None:
    412:     """Load the Hugging Face pipelines once (thread-safe). The two optional ones may be skipped."""
    413:     global _toxic_pipe, _toxic2_pipe, _polite_pipe, _emotion_pipe, _zeroshot_pipe
```

## Q44. `backend/classifier.py` — line 449

**Question (backend/classifier.py:449):** What normalization does _clean_text perform before classification?

**Answer:** It returns '' for None, applies unicodedata.normalize('NFKC', str(raw)) to normalize compatibility characters, then str.translate replaces curly apostrophes/quotes with straight ASCII and deletes zero-width characters (0x200B, 0x200D, 0xFEFF via mapping to None). It collapses all whitespace with re.sub(r'\s+',' ',text).strip() and returns '' when NOISE_RE matches the whole text. The output is what rules and final message text use; models see a lowercased variant via _model_text.

**Syntax / language note:** unicodedata.normalize; str.translate with dict mapping codepoints; `\s+` regex; `.strip()`; ternary/return expression.

**Code excerpt — `backend/classifier.py` lines 424–473 (target line 449 marked `>>`):**

```python
    424:         if _toxic_pipe is None:
    425:             _toxic_pipe = _load_pipeline(
    426:                 pipeline, "text-classification", TOXIC_MODEL, device, label, dtype, top_k=None
    427:             )
    428:         if _zeroshot_pipe is None:
    429:             _zeroshot_pipe = _load_pipeline(
    430:                 pipeline, "zero-shot-classification", ZEROSHOT_MODEL, device, label, dtype
    431:             )
    432:         if _toxic2_pipe is None:
    433:             try:
    434:                 _toxic2_pipe = _load_pipeline(
    435:                     pipeline, "text-classification", TOXIC_MODEL_2, device, label, dtype, top_k=None
    436:                 )
    437:             except Exception as exc:  # noqa: BLE001 - optional model
    438:                 print(f"[classifier] {TOXIC_MODEL_2} unavailable ({exc}); using toxic-bert only.")
    439:         if _polite_pipe is None:
    440:             try:
    441:                 _polite_pipe = _load_pipeline(
    442:                     pipeline, "text-classification", POLITE_MODEL, device, label, dtype, top_k=None
    443:                 )
    444:             except Exception as exc:  # noqa: BLE001 - optional model
    445:                 print(f"[classifier] {POLITE_MODEL} unavailable ({exc}); corroboration uses emotions only.")
    446: 
    447: 
    448: # ----------------------------------------------------------------------------- text helpers
>>  449: def _clean_text(raw: Any) -> str:
    450:     """Normalise quotes/unicode, drop zero-width chars, and blank out chat-export noise."""
    451:     if raw is None:
    452:         return ""
    453:     text = unicodedata.normalize("NFKC", str(raw))
    454:     text = text.translate({0x2019: "'", 0x2018: "'", 0x201C: '"', 0x201D: '"', 0x200B: None, 0x200D: None, 0xFEFF: None})
    455:     text = re.sub(r"\s+", " ", text).strip()
    456:     return "" if NOISE_RE.match(text) else text
    457: 
    458: 
    459: def _non_latin_ratio(text: str) -> float:
    460:     letters = [c for c in text if c.isalpha()]
    461:     if not letters:
    462:         return 0.0
    463:     return sum(1 for c in letters if not unicodedata.name(c, "").startswith("LATIN")) / len(letters)
    464: 
    465: 
    466: def _is_all_caps(text: str) -> bool:
    467:     letters = [c for c in text if c.isalpha()]
    468:     if len(letters) < 8:
    469:         return False
    470:     upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    471:     caps_words = re.findall(r"\b[A-Z]{2,}\b", text)
    472:     return upper_ratio >= 0.70 and len(caps_words) >= 2
    473: 
```

## Q45. `backend/classifier.py` — line 519

**Question (backend/classifier.py:519):** How does _score_toxicity batch texts through the pipeline and merge two models?

**Answer:** It locates the optional second toxin pipeline and scores batches of BATCH_SIZE (16) via _score_pipe, which yields per-text label->score dicts. _score_impolite/toxicity use function_to_apply='sigmoid' for multi-label models. Then for each text it maps model2 labels with TOX2_LABEL_MAP and merges: consensus labels take min of the two models, others take max; if the second model isn't available it falls back to the first model's scores. Results are rounded to 4 decimals.

**Syntax / language note:** Pipeline call with batch_size; zip over batches; dict comprehension mapping labels; generator `next((v for k,v in d.items() if ...), 0.0)`; round().

**Code excerpt — `backend/classifier.py` lines 494–543 (target line 519 marked `>>`):**

```python
    494: 
    495: # ----------------------------------------------------------------------------- scoring
    496: def _score_pipe(pipe, texts: List[str], idxs: List[int], function_to_apply: str = "sigmoid") -> List[Dict[str, float]]:
    497:     """Run a multi-label text-classification pipe on texts[idxs]; others get {}."""
    498:     out: List[Dict[str, float]] = [{} for _ in texts]
    499:     if not idxs:
    500:         return out
    501:     raw = pipe(
    502:         [texts[i][:MAX_CHARS] for i in idxs],
    503:         truncation=True,
    504:         max_length=256,
    505:         function_to_apply=function_to_apply,
    506:         batch_size=BATCH_SIZE,
    507:     )
    508:     for i, item in zip(idxs, raw):
    509:         scores = item if isinstance(item, list) else [item]
    510:         out[i] = {e["label"]: round(float(e["score"]), 4) for e in scores}
    511:     return out
    512: 
    513: 
    514: def _score_emotions(texts: List[str], idxs: Optional[List[int]] = None) -> List[Dict[str, float]]:
    515:     idxs = list(range(len(texts))) if idxs is None else idxs
    516:     return _score_pipe(_emotion_pipe, texts, idxs)
    517: 
    518: 
>>  519: def _score_toxicity(texts: List[str], idxs: Optional[List[int]] = None) -> List[Dict[str, float]]:
    520:     """toxic-bert, merged with a second toxicity model when available.
    521:     toxic/insult/obscene take the LOWER of the two scores (both must agree, which removes single-model
    522:     false positives); threat/severe_toxic/identity_hate take the HIGHER (safety bias)."""
    523:     idxs = list(range(len(texts))) if idxs is None else idxs
    524:     first = _score_pipe(_toxic_pipe, texts, idxs)
    525:     if _toxic2_pipe is None:
    526:         return first
    527:     second_raw = _score_pipe(_toxic2_pipe, texts, idxs)
    528:     merged: List[Dict[str, float]] = []
    529:     for a, b_raw in zip(first, second_raw):
    530:         if not a:
    531:             merged.append({})
    532:             continue
    533:         b = {TOX2_LABEL_MAP[k]: v for k, v in b_raw.items() if k in TOX2_LABEL_MAP}
    534:         out: Dict[str, float] = {}
    535:         for lbl in set(a) | set(b):
    536:             x, y = a.get(lbl), b.get(lbl)
    537:             if x is None or y is None:
    538:                 out[lbl] = x if y is None else y
    539:             else:
    540:                 out[lbl] = round(min(x, y) if lbl in CONSENSUS_LABELS else max(x, y), 4)
    541:         merged.append(out)
    542:     return merged
    543: 
```

## Q46. `backend/classifier.py` — line 557

**Question (backend/classifier.py:557):** What counts as corroboration for a toxic/insult/obscene flag?

**Answer:** _is_corroborated returns True if the politeness model is available and impolite >= 0.50, OR the emotion model gives anger >= 0.30, annoyance >= 0.40, or disgust >= 0.30. In _toxicity_flags, labels in CONSENSUS_LABELS are skipped unless corroborated. For identity_hate the corroboration is instead overlap with toxic/insult thresholds or score >= 0.70. This demands a second kind of evidence beyond a single toxicity probability.

**Syntax / language note:** Boolean `or`/`and` short-circuit; `impolite is not None` guard before comparison; dict.get with default 0.0; threshold constants.

**Code excerpt — `backend/classifier.py` lines 532–581 (target line 557 marked `>>`):**

```python
    532:             continue
    533:         b = {TOX2_LABEL_MAP[k]: v for k, v in b_raw.items() if k in TOX2_LABEL_MAP}
    534:         out: Dict[str, float] = {}
    535:         for lbl in set(a) | set(b):
    536:             x, y = a.get(lbl), b.get(lbl)
    537:             if x is None or y is None:
    538:                 out[lbl] = x if y is None else y
    539:             else:
    540:                 out[lbl] = round(min(x, y) if lbl in CONSENSUS_LABELS else max(x, y), 4)
    541:         merged.append(out)
    542:     return merged
    543: 
    544: 
    545: def _score_impolite(texts: List[str], idxs: Optional[List[int]] = None) -> List[Optional[float]]:
    546:     """P(impolite) from Intel/polite-guard (softmax over 4 classes). None when the model isn't loaded."""
    547:     if _polite_pipe is None:
    548:         return [None] * len(texts)
    549:     idxs = list(range(len(texts))) if idxs is None else idxs
    550:     raw = _score_pipe(_polite_pipe, texts, idxs, function_to_apply="softmax")
    551:     return [
    552:         next((v for k, v in d.items() if k.lower() == "impolite"), 0.0) if d else None
    553:         for d in raw
    554:     ]
    555: 
    556: 
>>  557: def _is_corroborated(emo: Dict[str, float], impolite: Optional[float]) -> bool:
    558:     """A toxic/insult/obscene flag needs a second kind of evidence: politeness model or negative affect."""
    559:     return bool(
    560:         (impolite is not None and impolite >= IMPOLITE_CORROBORATION)
    561:         or emo.get("anger", 0.0) >= ANGER_CORROBORATION
    562:         or emo.get("annoyance", 0.0) >= ANNOYANCE_CORROBORATION
    563:         or emo.get("disgust", 0.0) >= DISGUST_CORROBORATION
    564:     )
    565: 
    566: 
    567: def _score_behavior(premises: Dict[int, str], n: int) -> List[Optional[Dict[str, float]]]:
    568:     """Independent (multi_label) tactic scores. Messages not run stay None, never fake zeros."""
    569:     results: List[Optional[Dict[str, float]]] = [None] * n
    570:     if not premises:
    571:         return results
    572:     candidate_labels = list(BEHAVIOR_QUERIES.values()) + [HEALTHY_ANCHOR]
    573:     query_to_key = {q: k for k, q in BEHAVIOR_QUERIES.items()}
    574:     query_to_key[HEALTHY_ANCHOR] = "healthy_neutral"
    575: 
    576:     idxs = list(premises)
    577:     outputs = _zeroshot_pipe(
    578:         [premises[i] for i in idxs],
    579:         candidate_labels=candidate_labels,
    580:         hypothesis_template=HYPOTHESIS_TEMPLATE,
    581:         multi_label=True,
```

## Q47. `backend/classifier.py` — line 599

**Question (backend/classifier.py:599):** Walk through the conditions in _toxicity_flags.

**Answer:** It computes anger and harsh_tox_max (max of insult/threat/severe_toxic/identity_hate), then loops TOXIC_THRESHOLDS. In playful mode it skips toxic/obscene and raises the insult threshold to 0.95. Mild idioms (hell/pissed/damn/crap/sucks) are ignored unless harsh_tox_max/anger are high or toxic is high with 'you'. identity_hate requires high alone or toxic/insult corroboration. Otherwise below-threshold scores are skipped, consensus labels require corroboration, and passing labels are appended to flags.

**Syntax / language note:** for loop over dict.items(); `is_playful and lbl in (...)`; chained/implicit condition with `and`; text truthiness; list.append; continue control flow.

**Code excerpt — `backend/classifier.py` lines 574–623 (target line 599 marked `>>`):**

```python
    574:     query_to_key[HEALTHY_ANCHOR] = "healthy_neutral"
    575: 
    576:     idxs = list(premises)
    577:     outputs = _zeroshot_pipe(
    578:         [premises[i] for i in idxs],
    579:         candidate_labels=candidate_labels,
    580:         hypothesis_template=HYPOTHESIS_TEMPLATE,
    581:         multi_label=True,
    582:         batch_size=BATCH_SIZE,
    583:     )
    584:     if isinstance(outputs, dict):
    585:         outputs = [outputs]
    586:     for i, out in zip(idxs, outputs):
    587:         results[i] = {query_to_key[q]: round(float(s), 4) for q, s in zip(out["labels"], out["scores"])}
    588:     return results
    589: 
    590: 
    591: def _build_premise(text: str, reply_text: Optional[str]) -> str:
    592:     text = text[:MAX_CHARS]
    593:     if USE_NLI_CONTEXT and reply_text:
    594:         return f"Other person's previous message: {reply_text[:CONTEXT_CHARS]}\nCurrent message: {text}"
    595:     return text
    596: 
    597: 
    598: # ----------------------------------------------------------------------------- flag logic
>>  599: def _toxicity_flags(
    600:     tox: Dict[str, float],
    601:     is_playful: bool = False,
    602:     text: str = "",
    603:     emo: Optional[Dict[str, float]] = None,
    604:     corroborated: bool = True,
    605: ) -> List[str]:
    606:     flags = []
    607:     anger = (emo or {}).get("anger", 0.0)
    608:     harsh_tox_max = max((tox.get(k, 0.0) for k in ("insult", "threat", "severe_toxic", "identity_hate")), default=0.0)
    609:     for lbl, thresh in TOXIC_THRESHOLDS.items():
    610:         score = tox.get(lbl, 0.0)
    611:         if is_playful and lbl in ("toxic", "obscene"):
    612:             continue  # swearing as emphasis in banter
    613:         if is_playful and lbl == "insult":
    614:             thresh = PLAYFUL_INSULT_THRESHOLD
    615:         if (
    616:             lbl in ("toxic", "obscene")
    617:             and harsh_tox_max < 0.35
    618:             and anger < 0.35
    619:             and text
    620:             and MILD_IDIOM_RE.search(text)
    621:             and (score < 0.92 or not YOU_RE.search(text))
    622:         ):
    623:             continue  # mild colloquial idioms ("dry as hell", "oh crap", "you'd be pissed") aren't hostile abuse
```

## Q48. `backend/classifier.py` — line 639

**Question (backend/classifier.py:639):** How does _behavior_flags apply thresholds, the healthy anchor margin, and playful restrictions?

**Answer:** If there is no behavior dict it returns []. Otherwise healthy is the zero-shot score for HEALTHY_ANCHOR 'is calm, friendly, or setting a healthy boundary'. For each BEHAVIOR_THRESHOLDS label (manipulation/gaslighting/dismissive 0.70, aggressive 0.75, unreasonable demand 0.70), in playful context only PLAYFUL_NLI_ALLOWED {manipulation,gaslighting,dismissive} may fire and the threshold increases by 0.15. A flag is added only if score >= threshold and score >= healthy + BEHAVIOR_MARGIN (0.10).

**Syntax / language note:** healthy anchor subtraction; per-label dict lookup; playful branch with `continue`; list append; `min(0.99, thresh + PLAYFUL_NLI_BOOST)`.

**Code excerpt — `backend/classifier.py` lines 614–663 (target line 639 marked `>>`):**

```python
    614:             thresh = PLAYFUL_INSULT_THRESHOLD
    615:         if (
    616:             lbl in ("toxic", "obscene")
    617:             and harsh_tox_max < 0.35
    618:             and anger < 0.35
    619:             and text
    620:             and MILD_IDIOM_RE.search(text)
    621:             and (score < 0.92 or not YOU_RE.search(text))
    622:         ):
    623:             continue  # mild colloquial idioms ("dry as hell", "oh crap", "you'd be pissed") aren't hostile abuse
    624:         if lbl == "identity_hate":
    625:             corroborated = score >= thresh and (
    626:                 tox.get("toxic", 0.0) >= TOXIC_THRESHOLDS["toxic"]
    627:                 or tox.get("insult", 0.0) >= TOXIC_THRESHOLDS["insult"]
    628:             )
    629:             if score < IDENTITY_HATE_ALONE and not corroborated:
    630:                 continue  # toxic-bert over-fires on benign identity mentions
    631:         elif score < thresh:
    632:             continue
    633:         if lbl in CONSENSUS_LABELS and not corroborated:
    634:             continue  # one signal alone isn't enough: no impolite / angry / annoyed corroboration
    635:         flags.append(lbl)
    636:     return flags
    637: 
    638: 
>>  639: def _behavior_flags(beh: Optional[Dict[str, float]], is_playful: bool) -> List[str]:
    640:     if not beh:
    641:         return []
    642:     healthy = beh.get("healthy_neutral", 0.0)
    643:     flags = []
    644:     for lbl, thresh in BEHAVIOR_THRESHOLDS.items():
    645:         if is_playful:
    646:             if lbl not in PLAYFUL_NLI_ALLOWED:
    647:                 continue
    648:             thresh = min(0.99, thresh + PLAYFUL_NLI_BOOST)
    649:         score = beh.get(lbl, 0.0)
    650:         if score >= thresh and score >= healthy + BEHAVIOR_MARGIN:
    651:             flags.append(lbl)
    652:     return flags
    653: 
    654: 
    655: POSITIVE_CUE_RE = re.compile(
    656:     r"\b(?:thank(?:s| you| u)|thx|tysm|appreciate|grateful|thankful|aww+|yay|love\s+(?:you+|u+|ya|yuh)|"
    657:     r"miss\s+(?:you+|u+|ya)|bestie\w*|best\s+friend\w*|happy\s+(?:belated\s+)?(?:b-?day|birthday)|"
    658:     r"congrats|congratulations|so\s+glad|you'?re\s+the\s+best|proud\s+of\s+(?:you|u)|"
    659:     r"you'?re\s+so\s+(?:thoughtful|kind|sweet))\b|[:;]-?\)|❤|😊|🥰|😍",
    660:     re.I,
    661: )
    662: CONFRONTATION_JOKE_RE = re.compile(
    663:     r"\b(?:read that again|tell me how|what'?s funny|explain(?:ing)? (?:the|that) joke|"
```

## Q49. `backend/classifier.py` — line 928

**Question (backend/classifier.py:928):** Explain _is_stonewall's heuristics and why it requires context.

**Answer:** Stonewalling is contextual: the function looks at the stripped current message, the previous/other reply_text, and emotion scores. ALWAYS_STONEWALL_RE matches phrases like 'whatever', 'idc', 'not my problem', 'I'm done with this'. It only counts if the previous message is at least 40 chars and does not look like a short choice question ending in '?', so 'idc' answering 'where do you want to eat?' is not stonewalling. TERSE matches like 'fine/ok/sure' need a long previous message (>=60 chars) plus negative emotion or a disingenuous 'fine/whatev' without approval.

**Syntax / language note:** regex match vs full-string anchor; string length checks `len(prev) < 40`; `.endswith('?')`; sum of emotion probabilities; `.lower()` and `re.sub(r'\W','',...)` cleanup.

**Code excerpt — `backend/classifier.py` lines 903–952 (target line 928 marked `>>`):**

```python
    903: ) -> List[str]:
    904:     """Drop context-blind NLI false positives in an established friendly chat.
    905: 
    906:     Questions such as "Where are you even staying? At your mom's?" can trip the
    907:     zero-shot manipulation model. In a warm relationship require a concrete
    908:     textual conflict/control cue or strong negative affect to keep NLI flags.
    909:     """
    910:     if not flags:
    911:         return flags
    912:     if (
    913:         NLI_CUE_RE.search(text) or GUILT_CONDITIONAL_RE.search(text)
    914:         or ULTIMATUM_RE.search(text) or REPORTED_DEMAND_RE.search(text)
    915:         or ACTIVE_DEMAND_RE.search(text)
    916:         or HOSTILE_DISMISSAL_RE.match(text.strip()) or CONDESCENDING_DISMISSAL_RE.search(text)
    917:         or YOU_ALWAYS_NEVER_RE.search(text)
    918:         or max(tox.get("threat", 0.0), tox.get("identity_hate", 0.0)) >= 0.70
    919:     ):
    920:         return flags
    921:     neg = max(
    922:         emo.get("anger", 0.0), emo.get("annoyance", 0.0),
    923:         emo.get("disgust", 0.0), emo.get("disapproval", 0.0),
    924:     )
    925:     return flags if neg >= 0.50 else []
    926: 
    927: 
>>  928: def _is_stonewall(stripped: str, reply_text: str, emo: Dict[str, float]) -> bool:
    929:     prev = reply_text.strip()
    930:     if ALWAYS_STONEWALL_RE.match(stripped):
    931:         if len(prev) < 40:
    932:             return False
    933:         # "idc" to "where do you want to eat?" is an answer, not stonewalling.
    934:         if prev.endswith("?") and len(prev) < 80 and CHOICE_QUESTION_RE.search(prev):
    935:             return False
    936:         return True
    937:     if TERSE_STONEWALL_RE.match(stripped) and len(prev) >= 60:
    938:         neg = emo.get("anger", 0.0) + emo.get("annoyance", 0.0) + emo.get("disapproval", 0.0)
    939:         if neg >= 0.25:
    940:             return True
    941:         word = re.sub(r"\W", "", stripped).lower()
    942:         return word in ("fine", "whatev") and emo.get("approval", 0.0) < 0.40
    943:     return False
    944: 
    945: 
    946: def _detect_message_rules(
    947:     text: str,
    948:     reply_text: Optional[str],
    949:     emo: Dict[str, float],
    950:     is_playful: bool,
    951:     is_positive: bool,
    952:     is_boundary: bool,
```

## Q50. `backend/classifier.py` — line 1110

**Question (backend/classifier.py:1110):** Summarize the full pipeline in classify() from input messages to returned evidence.

**Answer:** classify normalizes texts, identifies non-Latin messages to skip, computes reply_idx (most recent different-speaker message), scores emotions/toxicity/politeness, derives conversation_context and shock_humor flags, decides which messages need the slow zero-shot NLI tactics model, runs pass 1 per-message flags/rules, pass 2 cross-message repeated-insult windows and bursts, pass 3 rich tone scoring/context/validation/reactive detection, then aggregates speaker totals, highlights, summary, tone_network, and ahole analysis. It returns a JSON-friendly dict consumed by /analyze and the frontend.

**Syntax / language note:** Long procedural function with typed input list and uploader; nested helpers; list comprehensions; dict.setdefault accumulation; early return for empty conversation.

**Code excerpt — `backend/classifier.py` lines 1085–1134 (target line 1110 marked `>>`):**

```python
   1085: ) -> List[Tuple[int, int]]:
   1086:     """4+ consecutive messages from one speaker, only when there is evidence of pressure."""
   1087:     bursts: List[Tuple[int, int]] = []
   1088:     n = len(conversation)
   1089:     start = 0
   1090:     for i in range(1, n + 1):
   1091:         if i < n and conversation[i].get("speaker") == conversation[start].get("speaker"):
   1092:             continue
   1093:         if i - start >= BURST_MIN_MESSAGES:
   1094:             idxs = range(start, i)
   1095:             stamps = [_parse_ts(conversation[j]) for j in idxs]
   1096:             in_window = (
   1097:                 True if any(s is None for s in stamps)
   1098:                 else (max(stamps) - min(stamps)) <= BURST_WINDOW_SECONDS
   1099:             )
   1100:             n_hard = sum(1 for j in idxs if hard[j])
   1101:             n_questions = sum(1 for j in idxs if "?" in texts[j])
   1102:             demand = any(NLI_CUE_RE.search(texts[j]) for j in idxs)
   1103:             if in_window and (n_hard >= 2 or (n_questions >= 2 and (n_hard >= 1 or demand))):
   1104:                 bursts.append((start, i - 1))
   1105:         start = i
   1106:     return bursts
   1107: 
   1108: 
   1109: # ----------------------------------------------------------------------------- main entry
>> 1110: def classify(conversation: List[dict], uploader: Optional[str] = None) -> dict:
   1111:     """
   1112:     Analyze a reconstructed conversation for toxic, manipulative, aggressive, or problematic patterns.
   1113: 
   1114:     Args:
   1115:         conversation: list of {"speaker": str, "text": str} with optional "id" and
   1116:                       optional "timestamp" (epoch seconds or ISO string).
   1117:         uploader: optional name of the person asking "Am I the A-hole?" (used by
   1118:                   the A-hole mechanism; defaults to "You" or the last speaker).
   1119: 
   1120:     Returns:
   1121:         {
   1122:           "messages": [ {id, speaker, text, evaluated, nli_evaluated, flagged, flags, soft_signals,
   1123:                          flag_scores, tone, severity, reactive, reply_to, toxicity, behavior,
   1124:                          emotions, rule_flags, warnings, tones, tone_scores, tone_intensity,
   1125:                          tone_context, tone_validation} ... ],
   1126:           "speaker_totals": {speaker: {...counts, first_flagged_message_id...}},
   1127:           "escalation": {"first_flagged_speaker", "first_flagged_message_id"} | None,
   1128:           "bursts": [...], "highlights": [...], "warnings": [...], "summary": str,
   1129:           "tone_network": {...}, "ahole": {...},
   1130:         }
   1131:     """
   1132:     if not conversation:
   1133:         return {
   1134:             "messages": [], "speaker_totals": {}, "escalation": None, "bursts": [],
```

## Q51. `backend/classifier.py` — line 1180

**Question (backend/classifier.py:1180):** Why are premises only built for a subset of messages before calling _score_behavior?

**Answer:** Zero-shot NLI is slow, so classify skips messages that are trivial or clearly calm: it requires at least 3 words, excludes boundaries, pure-neutral messages (neutral emotion >= .85, negligible negative affect/toxicity, no NLI cue), and undirected playful teasing. Positive/playful directed messages are kept because love-bombing or passive-aggressive 'lol' can hide there. premises maps message index -> _build_premise(text, other-person previous text) which truncates to MAX_CHARS and optionally prepends context; _score_behavior returns None for skipped indices rather than fake zeros.

**Syntax / language note:** Dict[int, str] comprehension; `texts[r] if r is not None else None` conditional; word count via re.findall; condition with multiple booleans.

**Code excerpt — `backend/classifier.py` lines 1155–1204 (target line 1180 marked `>>`):**

```python
   1155:     non_latin = [bool(t) and _non_latin_ratio(t) > 0.5 for t in texts]
   1156:     model_idx = [i for i, t in enumerate(texts) if t and not non_latin[i]]
   1157: 
   1158:     # most recent non-empty message from a DIFFERENT speaker (what this message replies to)
   1159:     reply_idx: List[Optional[int]] = []
   1160:     for i in range(n):
   1161:         j = i - 1
   1162:         while j >= 0 and (speakers[j] == speakers[i] or not texts[j]):
   1163:             j -= 1
   1164:         reply_idx.append(j if j >= 0 else None)
   1165: 
   1166:     emo_list = _score_emotions(model_texts, model_idx)
   1167:     tox_list = _score_toxicity(model_texts, model_idx)
   1168:     impolite_list = _score_impolite(model_texts, model_idx)
   1169:     conversation_context = _analyze_conversation_context(texts, emo_list, tox_list, speakers)
   1170:     shock_humor = [
   1171:         _is_friendly_shock_humor(i, texts, emo_list, tox_list, conversation_context)
   1172:         for i in range(n)
   1173:     ]
   1174:     friendly_context = bool(
   1175:         conversation_context.get("close_friendly") or conversation_context.get("friendly_banter")
   1176:     )
   1177: 
   1178:     # ---- decide who goes through the slow tactics model
   1179:     ctx: List[Tuple[bool, bool, bool]] = []
>> 1180:     premises: Dict[int, str] = {}
   1181:     for i in range(n):
   1182:         if i not in set(model_idx):
   1183:             ctx.append((False, False, False))
   1184:             continue
   1185:         emo, tox, text = emo_list[i], tox_list[i], texts[i]
   1186:         is_playful, is_positive, is_boundary = _classify_tone_context(model_texts[i], emo, tox)
   1187:         if shock_humor[i]:
   1188:             is_playful = True
   1189:         ctx.append((is_playful, is_positive, is_boundary))
   1190: 
   1191:         neg = sum(emo.get(k, 0.0) for k in ("anger", "annoyance", "disapproval", "disgust", "sadness"))
   1192:         pure_neutral = (
   1193:             emo.get("neutral", 0.0) >= 0.85 and neg < 0.08
   1194:             and tox.get("toxic", 0.0) < 0.10 and not NLI_CUE_RE.search(text)
   1195:         )
   1196:         words = len(re.findall(r"[A-Za-z]+", text))
   1197:         # Positive and directed playful messages DO run (love-bombing / "lol" passive-aggression hide there);
   1198:         # trivial text, calm boundaries, plainly neutral updates, and undirected playful teasing are skipped.
   1199:         undirected_playful = is_playful and not YOU_RE.search(text) and not NLI_CUE_RE.search(text)
   1200:         if words >= 3 and not is_boundary and not pure_neutral and not undirected_playful:
   1201:             r = reply_idx[i]
   1202:             premises[i] = _build_premise(model_texts[i], model_texts[r] if r is not None else None)
   1203:     beh_list = _score_behavior(premises, n)
   1204: 
```

## Q52. `backend/classifier.py` — line 1400

**Question (backend/classifier.py:1400):** How are highlights selected and ordered in the final result?

**Answer:** Flagged messages are ranked by severity descending (SEVERITY_RANK high=3) then by their highest flag_score descending, truncated to HIGHLIGHT_LIMIT=8 using tuple key `(-SEVERITY_RANK[m['severity']], -max(m['flag_scores'].values(), default=0.0))`. Then ranked items are re-sorted by original message id order for display and each highlight keeps id, speaker, text[:200], flags, severity, tone, reactive and flag_scores. This gives the LLM/UI the most serious messages in conversational order.

**Syntax / language note:** sorted key returning tuple of negatives for descending sort; generator passed to max with default; list slicing `[:HIGHLIGHT_LIMIT]`; nested list/dict comprehensions.

**Code excerpt — `backend/classifier.py` lines 1375–1424 (target line 1400 marked `>>`):**

```python
   1375:             "tone": tone,
   1376:             "tone_intensity": intensity,
   1377:             "tones": top,
   1378:             "tone_scores": {k: round(v, 3) for k, v in sorted(validated_ts.items(), key=lambda kv: kv[1], reverse=True) if v >= 0.05},
   1379:             "tone_validation": validation_out,
   1380:             "tone_context": {
   1381:                 "prev_message_id": tone_ctx.get("prev_message_id"),
   1382:                 "prev_other_id": tone_ctx.get("prev_other_id"),
   1383:                 "prev_other_tone": tone_ctx.get("prev_other_tone"),
   1384:                 "notes": tone_notes,
   1385:             },
   1386:             "severity": severity,
   1387:             "reactive": reactive,
   1388:             "reply_to": ids[r] if r is not None else None,
   1389:             "toxicity": tox_list[i],
   1390:             "impolite": impolite_list[i],
   1391:             "behavior": beh_list[i],
   1392:             "emotions": {k: v for k, v in sorted(emo.items(), key=lambda kv: kv[1], reverse=True)[:3] if v >= 0.15},
   1393:             "rule_flags": rule_flags_list[i],
   1394:             "warnings": warnings,
   1395:         }
   1396:         analyzed.append(item)
   1397:         tone_history.append({
   1398:             "id": ids[i], "speaker": speakers[i], "text": texts[i], "tone": tone,
   1399:             "tones": validated_ts, "flagged": bool(hard), "intensity": intensity,
>> 1400:         })
   1401: 
   1402:     # ---- aggregates
   1403:     totals: Dict[str, dict] = {}
   1404:     for item in analyzed:
   1405:         if not item["text"]:
   1406:             continue
   1407:         e = totals.setdefault(item["speaker"], {
   1408:             "total_messages": 0, "flagged_messages": 0, "flagged_ratio": 0.0,
   1409:             "high_severity_messages": 0, "reactive_flagged_messages": 0,
   1410:             "soft_signal_messages": 0, "flag_counts": Counter(), "soft_signal_counts": Counter(),
   1411:             "first_flagged_message_id": None,
   1412:         })
   1413:         e["total_messages"] += 1
   1414:         if item["flagged"]:
   1415:             e["flagged_messages"] += 1
   1416:             e["flag_counts"].update(item["flags"])
   1417:             e["high_severity_messages"] += item["severity"] == "high"
   1418:             e["reactive_flagged_messages"] += item["reactive"]
   1419:             if e["first_flagged_message_id"] is None:
   1420:                 e["first_flagged_message_id"] = item["id"]
   1421:         if item["soft_signals"]:
   1422:             e["soft_signal_messages"] += 1
   1423:             e["soft_signal_counts"].update(item["soft_signals"])
   1424:     for e in totals.values():
```

## Q53. `backend/ocr.py` — line 34

**Question (backend/ocr.py:34):** What are the main OCR tuning constants and how do they control layout detection?

**Answer:** MIN_CONF=0.25 drops weak OCR boxes; SIDE_TOLERANCE=0.12 defines how far from equal margins a line must be (fraction of width) to call left/right by alignment; LINE_GAP_RATIO=0.8 sets gap threshold in line heights for new messages; COLOR_SAME=30 and BOUNDARY_DIFF=18 are RGB distances for same-bubble and bubble-gap tests; COLOR_SEPARATION=45 is the minimum left/right color difference before color is trusted for side assignment; CENTER_BALANCE=0.06 and CENTER_MAX_WIDTH=0.70 identify centered chrome; UPSCALE_BELOW=900 doubles small screenshots before OCR.

**Syntax / language note:** Module-level uppercase constants; comments document units; floats used in geometric inequalities later. Tunable by editing these values or env vars for GPU.

**Code excerpt — `backend/ocr.py` lines 9–58 (target line 34 marked `>>`):**

```python
      9:   5. Speaker is decided in this order of trust:
     10:         a) ALIGNMENT   - bubble hugs the left or right edge   (works even if both sides share a colour)
     11:         b) COLOUR      - only for ambiguous full-width lines, and only if the two sides really differ in colour
     12:         c) NEIGHBOUR   - the line just above/below is a confident one from the same bubble
     13:         d) EDGE        - which bubble edge the line lines up with
     14:      Anything decided by b-d is flagged "uncertain" so the UI can ask the user to check it.
     15:   6. Lines are merged into messages using side, colour, line gap and a pixel probe between lines
     16:      that checks whether a bubble gap exists.
     17: """
     18: import colorsys
     19: import functools
     20: import os
     21: import re
     22: from dataclasses import dataclass
     23: from difflib import SequenceMatcher
     24: from statistics import median
     25: from typing import List, Optional, Tuple
     26: 
     27: import numpy as np
     28: from PIL import Image, ImageDraw, ImageOps
     29: 
     30: import profiles
     31: import timestamps
     32: 
     33: # ---------- tunable settings ----------
>>   34: MIN_CONF = 0.25           # ignore OCR boxes below this confidence
     35: SIDE_TOLERANCE = 0.12     # margin imbalance (x image width) needed to call a side by alignment
     36: LINE_GAP_RATIO = 0.8      # gap between lines (x line height) above which a new message starts
     37: COLOR_SAME = 30           # RGB distance under which two colours count as "the same"
     38: BOUNDARY_DIFF = 18        # pixel-probe RGB difference that indicates a gap between bubbles
     39: COLOR_SEPARATION = 45     # left/right bubble colours must differ this much before colour is trusted
     40: CENTER_BALANCE = 0.06     # lines with nearly equal margins ...
     41: CENTER_MAX_WIDTH = 0.70   # ... and narrower than this (x width) are centered chrome (timestamps, banners)
     42: UPSCALE_BELOW = 900       # upscale small screenshots 2x before OCR (helps accuracy)
     43: # --------------------------------------
     44: # Auto GPU mode needs this much free VRAM before EasyOCR inference (which can
     45: # use ~2 GB with cuDNN workspaces). Explicit OCR_GPU=1 bypasses this check.
     46: OCR_GPU_MIN_FREE_MB = float(os.getenv("OCR_GPU_MIN_FREE_MB", "3000"))
     47: 
     48: _reader = None
     49: 
     50: 
     51: def _use_gpu() -> bool:
     52:     """Whether EasyOCR should use CUDA, from OCR_GPU (auto|1|0)."""
     53:     pref = os.getenv("OCR_GPU", "auto").strip().lower() or "auto"
     54:     if pref in {"0", "false", "no", "off", "cpu"}:
     55:         return False
     56:     if pref in {"1", "true", "yes", "on", "gpu", "cuda"}:
     57:         return True
     58:     if pref != "auto":
```

## Q54. `backend/ocr.py` — line 51

**Question (backend/ocr.py:51):** How does _use_gpu decide whether EasyOCR uses CUDA?

**Answer:** It reads OCR_GPU env var, default 'auto', lowercased. Explicit 0/false/no/off/cpu returns False; 1/true/yes/on/gpu/cuda returns True; anything else warns and falls through to auto. In auto it imports torch, returns False if CUDA unavailable, queries torch.cuda.mem_get_info() free bytes, converts to MiB, and returns False if below OCR_GPU_MIN_FREE_MB (default 3000) so EasyOCR doesn't OOM; exceptions also fail safe to False.

**Syntax / language note:** os.getenv(...).strip().lower(); set membership `in {...}`; try/except Exception; tuple unpacking `free_bytes, _ = ...`; float byte conversion.

**Code excerpt — `backend/ocr.py` lines 26–75 (target line 51 marked `>>`):**

```python
     26: 
     27: import numpy as np
     28: from PIL import Image, ImageDraw, ImageOps
     29: 
     30: import profiles
     31: import timestamps
     32: 
     33: # ---------- tunable settings ----------
     34: MIN_CONF = 0.25           # ignore OCR boxes below this confidence
     35: SIDE_TOLERANCE = 0.12     # margin imbalance (x image width) needed to call a side by alignment
     36: LINE_GAP_RATIO = 0.8      # gap between lines (x line height) above which a new message starts
     37: COLOR_SAME = 30           # RGB distance under which two colours count as "the same"
     38: BOUNDARY_DIFF = 18        # pixel-probe RGB difference that indicates a gap between bubbles
     39: COLOR_SEPARATION = 45     # left/right bubble colours must differ this much before colour is trusted
     40: CENTER_BALANCE = 0.06     # lines with nearly equal margins ...
     41: CENTER_MAX_WIDTH = 0.70   # ... and narrower than this (x width) are centered chrome (timestamps, banners)
     42: UPSCALE_BELOW = 900       # upscale small screenshots 2x before OCR (helps accuracy)
     43: # --------------------------------------
     44: # Auto GPU mode needs this much free VRAM before EasyOCR inference (which can
     45: # use ~2 GB with cuDNN workspaces). Explicit OCR_GPU=1 bypasses this check.
     46: OCR_GPU_MIN_FREE_MB = float(os.getenv("OCR_GPU_MIN_FREE_MB", "3000"))
     47: 
     48: _reader = None
     49: 
     50: 
>>   51: def _use_gpu() -> bool:
     52:     """Whether EasyOCR should use CUDA, from OCR_GPU (auto|1|0)."""
     53:     pref = os.getenv("OCR_GPU", "auto").strip().lower() or "auto"
     54:     if pref in {"0", "false", "no", "off", "cpu"}:
     55:         return False
     56:     if pref in {"1", "true", "yes", "on", "gpu", "cuda"}:
     57:         return True
     58:     if pref != "auto":
     59:         print(f"[ocr] Unknown OCR_GPU={pref!r}; falling back to auto.")
     60:     try:
     61:         import torch
     62:         if not torch.cuda.is_available():
     63:             return False
     64:         free_bytes, _ = torch.cuda.mem_get_info()
     65:         free_mb = free_bytes / (1024 * 1024)
     66:         if free_mb < OCR_GPU_MIN_FREE_MB:
     67:             print(
     68:                 f"[ocr] Only {free_mb:.0f} MiB VRAM free "
     69:                 f"(< {OCR_GPU_MIN_FREE_MB:.0f}); using CPU for EasyOCR."
     70:             )
     71:             return False
     72:         return True
     73:     except Exception:
     74:         return False
     75: 
```

## Q55. `backend/ocr.py` — line 77

**Question (backend/ocr.py:77):** How is the EasyOCR reader initialized and why is it a singleton?

**Answer:** get_reader uses module global _reader; on first call it imports easyocr, checks _use_gpu(), tries easyocr.Reader(['en'], gpu=want_gpu). If GPU init fails and GPU was wanted, it logs and retries with gpu=False; CPU failure re-raises. Caching in _reader avoids reloading the ~100 MB model on every request. The languages list ['en'] restricts recognition to English.

**Syntax / language note:** global statement to rebind module-level _reader; try/except with conditional re-raise `if not want_gpu: raise`; keyword arg gpu=.

**Code excerpt — `backend/ocr.py` lines 52–101 (target line 77 marked `>>`):**

```python
     52:     """Whether EasyOCR should use CUDA, from OCR_GPU (auto|1|0)."""
     53:     pref = os.getenv("OCR_GPU", "auto").strip().lower() or "auto"
     54:     if pref in {"0", "false", "no", "off", "cpu"}:
     55:         return False
     56:     if pref in {"1", "true", "yes", "on", "gpu", "cuda"}:
     57:         return True
     58:     if pref != "auto":
     59:         print(f"[ocr] Unknown OCR_GPU={pref!r}; falling back to auto.")
     60:     try:
     61:         import torch
     62:         if not torch.cuda.is_available():
     63:             return False
     64:         free_bytes, _ = torch.cuda.mem_get_info()
     65:         free_mb = free_bytes / (1024 * 1024)
     66:         if free_mb < OCR_GPU_MIN_FREE_MB:
     67:             print(
     68:                 f"[ocr] Only {free_mb:.0f} MiB VRAM free "
     69:                 f"(< {OCR_GPU_MIN_FREE_MB:.0f}); using CPU for EasyOCR."
     70:             )
     71:             return False
     72:         return True
     73:     except Exception:
     74:         return False
     75: 
     76: 
>>   77: def get_reader():
     78:     """Load EasyOCR once (the first call downloads the model, ~100 MB)."""
     79:     global _reader
     80:     if _reader is None:
     81:         import easyocr
     82:         want_gpu = _use_gpu()
     83:         try:
     84:             _reader = easyocr.Reader(["en"], gpu=want_gpu)
     85:             print(f"[ocr] EasyOCR loaded on {'GPU' if want_gpu else 'CPU'}")
     86:         except Exception as exc:  # noqa: BLE001 - fall back to CPU if CUDA init fails
     87:             if not want_gpu:
     88:                 raise
     89:             print(f"[ocr] EasyOCR GPU init failed ({exc}); falling back to CPU.")
     90:             _reader = easyocr.Reader(["en"], gpu=False)
     91:     return _reader
     92: 
     93: 
     94: @dataclass
     95: class Box:
     96:     x0: float
     97:     y0: float
     98:     x1: float
     99:     y1: float
    100:     text: str
    101:     conf: float
```

## Q56. `backend/ocr.py` — line 152

**Question (backend/ocr.py:152):** Explain the Line.color property's dominant-color clustering.

**Answer:** Each Box has a sampled background color. A line may contain text on the bubble plus text on a white annotation/scribble patch, so a plain median could be skewed by an even count of boxes. The property buckets boxes by quantized color key (int(c)//32 per channel), accumulates weighted color sums and total weight (box area), picks the group with largest total weight, and returns its weighted-average RGB. This makes narrow annotation boxes unable to flip the line's color.

**Syntax / language note:** Dictionary `groups` accumulating mutable lists [r,g,b,weight]; setdefault; `max(groups.values(), key=lambda a: a[3])`; tuple construction; `for c in b.color`; floor division `//`.

**Code excerpt — `backend/ocr.py` lines 127–176 (target line 152 marked `>>`):**

```python
    127:     @property
    128:     def x0(self):
    129:         return min(b.x0 for b in self.boxes)
    130: 
    131:     @property
    132:     def x1(self):
    133:         return max(b.x1 for b in self.boxes)
    134: 
    135:     @property
    136:     def y0(self):
    137:         return min(b.y0 for b in self.boxes)
    138: 
    139:     @property
    140:     def y1(self):
    141:         return max(b.y1 for b in self.boxes)
    142: 
    143:     @property
    144:     def cy(self):
    145:         return sum(b.cy for b in self.boxes) / len(self.boxes)
    146: 
    147:     @property
    148:     def h(self):
    149:         return median(b.h for b in self.boxes)
    150: 
    151:     @property
>>  152:     def color(self):
    153:         # Boxes on a line can sit on a white annotation/scribble patch (Sis) while
    154:         # the rest of the line is on the bubble; a plain median would average the
    155:         # two when there are an even number of boxes. Pick the dominant colour
    156:         # cluster weighted by box area so narrow annotation boxes cannot flip it.
    157:         groups = {}
    158:         for b in self.boxes:
    159:             key = tuple(int(c) // 32 for c in b.color)
    160:             acc = groups.setdefault(key, [0.0, 0.0, 0.0, 0.0])
    161:             weight = max(1.0, (b.x1 - b.x0) * max(b.h, 1.0))
    162:             acc[0] += b.color[0] * weight
    163:             acc[1] += b.color[1] * weight
    164:             acc[2] += b.color[2] * weight
    165:             acc[3] += weight
    166:         best = max(groups.values(), key=lambda a: a[3])
    167:         return (best[0] / best[3], best[1] / best[3], best[2] / best[3])
    168: 
    169: 
    170: # ---------- small helpers ----------
    171: def color_dist(a, b) -> float:
    172:     return float(np.linalg.norm(np.array(a, dtype=float) - np.array(b, dtype=float)))
    173: 
    174: 
    175: def _mode_color(px: np.ndarray) -> Tuple[float, float, float]:
    176:     """Most common colour (16-level quantised) in an (N, 3) array of pixels."""
```

## Q57. `backend/ocr.py` — line 175

**Question (backend/ocr.py:175):** How does _mode_color find a representative background color from pixels?

**Answer:** It accepts an (N,3) numpy array, casts to int, quantizes each channel to 16 levels via `px // 16`, and encodes each quantized RGB into a single integer key `q0*256 + q1*16 + q2`. np.unique returns sorted unique keys and counts; it finds the most frequent key (argmax), masks the original pixels matching that key, and returns the mean RGB of that mode bucket as a tuple of floats. Quantization groups near-identical anti-aliased/compressed colors.

**Syntax / language note:** numpy vectorized arithmetic/broadcasting; `np.unique(..., return_counts=True)`; `vals[counts.argmax()]`; boolean mask `keys == val`; `.mean(axis=0)`; tuple(... for v in ...).

**Code excerpt — `backend/ocr.py` lines 150–199 (target line 175 marked `>>`):**

```python
    150: 
    151:     @property
    152:     def color(self):
    153:         # Boxes on a line can sit on a white annotation/scribble patch (Sis) while
    154:         # the rest of the line is on the bubble; a plain median would average the
    155:         # two when there are an even number of boxes. Pick the dominant colour
    156:         # cluster weighted by box area so narrow annotation boxes cannot flip it.
    157:         groups = {}
    158:         for b in self.boxes:
    159:             key = tuple(int(c) // 32 for c in b.color)
    160:             acc = groups.setdefault(key, [0.0, 0.0, 0.0, 0.0])
    161:             weight = max(1.0, (b.x1 - b.x0) * max(b.h, 1.0))
    162:             acc[0] += b.color[0] * weight
    163:             acc[1] += b.color[1] * weight
    164:             acc[2] += b.color[2] * weight
    165:             acc[3] += weight
    166:         best = max(groups.values(), key=lambda a: a[3])
    167:         return (best[0] / best[3], best[1] / best[3], best[2] / best[3])
    168: 
    169: 
    170: # ---------- small helpers ----------
    171: def color_dist(a, b) -> float:
    172:     return float(np.linalg.norm(np.array(a, dtype=float) - np.array(b, dtype=float)))
    173: 
    174: 
>>  175: def _mode_color(px: np.ndarray) -> Tuple[float, float, float]:
    176:     """Most common colour (16-level quantised) in an (N, 3) array of pixels."""
    177:     px = px.astype(int)
    178:     q = px // 16
    179:     keys = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    180:     vals, counts = np.unique(keys, return_counts=True)
    181:     mask = keys == vals[counts.argmax()]
    182:     return tuple(float(v) for v in px[mask].mean(axis=0))
    183: 
    184: 
    185: def bg_color(arr: np.ndarray, x0, y0, x1, y1):
    186:     """Colour surrounding a text box (bubble background / screen background).
    187: 
    188:     Samples strips just outside the box's left/right edges instead of inside it:
    189:     tight OCR boxes around bright text (status bar, input placeholder) can be
    190:     dominated by the glyph colour rather than the background behind them.
    191:     """
    192:     h, w, _ = arr.shape
    193:     x0, x1 = int(round(x0)), int(round(x1))
    194:     y0, y1 = int(round(y0)), int(round(y1))
    195:     bh = max(1, y1 - y0)
    196:     ym0, ym1 = max(0, y0 + bh // 5), min(h, y1 - bh // 5)
    197:     if ym1 <= ym0:
    198:         ym0, ym1 = max(0, y0), min(h, y0 + 1)
    199:     strip = max(2, min(6, bh // 3))
```

## Q58. `backend/ocr.py` — line 217

**Question (backend/ocr.py:217):** Explain in_bubble's reasoning for distinguishing real chat bubbles from chrome.

**Answer:** The function checks whether a box's sampled color differs from BOTH the left and right screen-edge colors by more than COLOR_SAME. Bubble backgrounds contrast with the screen background on both sides, whereas header bars, status bars and plain page text match the edge color. It uses the median color of a 3-pixel-wide strip at the left/right edges for the same y-range and returns a boolean; edge dimensions guard against very narrow images.

**Syntax / language note:** `arr[y0:y1, :3]` numpy slicing; np.median(..., axis=0); color_dist norm; boolean `and`; early false return for degenerate boxes; int rounding/clamping.

**Code excerpt — `backend/ocr.py` lines 192–241 (target line 217 marked `>>`):**

```python
    192:     h, w, _ = arr.shape
    193:     x0, x1 = int(round(x0)), int(round(x1))
    194:     y0, y1 = int(round(y0)), int(round(y1))
    195:     bh = max(1, y1 - y0)
    196:     ym0, ym1 = max(0, y0 + bh // 5), min(h, y1 - bh // 5)
    197:     if ym1 <= ym0:
    198:         ym0, ym1 = max(0, y0), min(h, y0 + 1)
    199:     strip = max(2, min(6, bh // 3))
    200:     samples = []
    201:     if x0 - strip >= 0:
    202:         samples.append(arr[ym0:ym1, x0 - strip:x0].reshape(-1, 3))
    203:     if x1 + strip <= w:
    204:         samples.append(arr[ym0:ym1, x1:x1 + strip].reshape(-1, 3))
    205:     if samples:
    206:         px = np.concatenate(samples)
    207:         if px.size:
    208:             return _mode_color(px)
    209:     # Fallback (box spans almost the full width): sample inside the box.
    210:     x0, x1 = max(0, x0), min(w, x1)
    211:     y0, y1 = max(0, y0), min(h, y1)
    212:     if x1 <= x0 or y1 <= y0:
    213:         return (128.0, 128.0, 128.0)
    214:     return _mode_color(arr[y0:y1, x0:x1].reshape(-1, 3))
    215: 
    216: 
>>  217: def in_bubble(arr: np.ndarray, b: "Box") -> bool:
    218:     """Is this text inside a chat bubble? A bubble's colour differs from the screen edges on BOTH sides
    219:     of its row, whereas header bars, status bars and plain text match the edge colour."""
    220:     h, w, _ = arr.shape
    221:     y0, y1 = max(0, int(b.y0)), min(h, int(b.y1))
    222:     if y1 <= y0 or w < 8:
    223:         return False
    224:     left = np.median(arr[y0:y1, :3].reshape(-1, 3), axis=0)
    225:     right = np.median(arr[y0:y1, w - 3:].reshape(-1, 3), axis=0)
    226:     return color_dist(b.color, left) > COLOR_SAME and color_dist(b.color, right) > COLOR_SAME
    227: 
    228: 
    229: def _is_saturated(color) -> bool:
    230:     """Bright, colourful bubble background (blue/green/purple) vs grey/black UI chrome."""
    231:     r, g, b_ = (float(c) / 255.0 for c in color[:3])
    232:     _, s, v = colorsys.rgb_to_hsv(r, g, b_)
    233:     return s > 0.30 and v > 0.30
    234: 
    235: 
    236: def _luma_stats(arr: np.ndarray, b: "Box") -> Tuple[float, float, float]:
    237:     """Return (p5, p95, bright_fraction) of luminance inside a text box."""
    238:     h, w, _ = arr.shape
    239:     x0, y0 = max(0, int(b.x0)), max(0, int(b.y0))
    240:     x1, y1 = min(w, int(np.ceil(b.x1))), min(h, int(np.ceil(b.y1)))
    241:     if x1 <= x0 or y1 <= y0:
```

## Q59. `backend/ocr.py` — line 249

**Question (backend/ocr.py:249):** How does is_faded_text detect low-contrast chrome such as placeholders or header bleed-through?

**Answer:** Saturated bubble colors are exempt (real messages) via _is_saturated. Otherwise _luma_stats computes luminance with dot product against [0.299,0.587,0.114], takes 5th/95th percentiles and fraction of pixels >200. Contrast p95-p5 <185 indicates faded text; also if p95<235 and fewer than 10% bright pixels it is faded. This flags input-bar placeholders and translucent header bleed while keeping normal high-contrast message text.

**Syntax / language note:** Dot product `reg @ np.array([...])`; np.percentile; `.astype(float)`; comparison chained with `or`; helper returning tuple unpacked via `p5, p95, bright = ...`.

**Code excerpt — `backend/ocr.py` lines 224–273 (target line 249 marked `>>`):**

```python
    224:     left = np.median(arr[y0:y1, :3].reshape(-1, 3), axis=0)
    225:     right = np.median(arr[y0:y1, w - 3:].reshape(-1, 3), axis=0)
    226:     return color_dist(b.color, left) > COLOR_SAME and color_dist(b.color, right) > COLOR_SAME
    227: 
    228: 
    229: def _is_saturated(color) -> bool:
    230:     """Bright, colourful bubble background (blue/green/purple) vs grey/black UI chrome."""
    231:     r, g, b_ = (float(c) / 255.0 for c in color[:3])
    232:     _, s, v = colorsys.rgb_to_hsv(r, g, b_)
    233:     return s > 0.30 and v > 0.30
    234: 
    235: 
    236: def _luma_stats(arr: np.ndarray, b: "Box") -> Tuple[float, float, float]:
    237:     """Return (p5, p95, bright_fraction) of luminance inside a text box."""
    238:     h, w, _ = arr.shape
    239:     x0, y0 = max(0, int(b.x0)), max(0, int(b.y0))
    240:     x1, y1 = min(w, int(np.ceil(b.x1))), min(h, int(np.ceil(b.y1)))
    241:     if x1 <= x0 or y1 <= y0:
    242:         return 0.0, 255.0, 0.0
    243:     reg = arr[y0:y1, x0:x1].reshape(-1, 3).astype(float)
    244:     lum = reg @ np.array([0.299, 0.587, 0.114])
    245:     p5, p95 = np.percentile(lum, [5, 95])
    246:     return float(p5), float(p95), float((lum > 200).mean())
    247: 
    248: 
>>  249: def is_faded_text(arr: np.ndarray, b: "Box") -> bool:
    250:     """Low-contrast text: translucent header bleed-through, input-bar placeholder overlay,
    251:     or other faded chrome. Normal message text is high-contrast; saturated bubbles
    252:     (blue/green) keep a lower luminance delta but are real messages."""
    253:     if _is_saturated(b.color):
    254:         return False
    255:     p5, p95, bright = _luma_stats(arr, b)
    256:     contrast = p95 - p5
    257:     return contrast < 185 or (p95 < 235 and bright < 0.10)
    258: 
    259: 
    260: # OCR-garbled or merged input-bar placeholders ("iMessage", "JiMessage ...",
    261: # "type a message") that can pick up nearby bubble text. Only applied near the
    262: # bottom of the screen.
    263: PLACEHOLDER_HINT = re.compile(
    264:     r"(?:i\s*message|type\s+(?:a\s+|to\s+)?(?:message|text)|send\s+(?:a\s+)?message|text\s+message)",
    265:     re.I,
    266: )
    267: 
    268: 
    269: def has_status_bar(boxes: List[Box], width: int, height: int) -> bool:
    270:     """Detect a phone status bar (clock top-left, battery digits top-right)."""
    271:     for b in boxes:
    272:         if b.cy >= 0.06 * height:
    273:             continue
```

## Q60. `backend/ocr.py` — line 340

**Question (backend/ocr.py:340):** What problem does normalize_pronoun_i solve and how does it avoid corrupting legitimate text?

**Answer:** OCR frequently reads the standalone pronoun 'I' as separators/corruption like 'I/', '|', or brackets, or misses spaces. The function uses compiled patterns for a pronoun-I followed by a verb/contraction (e.g. 'Idon't', 'Ithink') with _PRONOUN_I_PRE and _PRONOUN_I_VERB, and bracket markers like '[I]' handled by _bracket_is_literal so genuine bracket pairs ('[like]') are preserved. It rewrites the matched marker/adjacent spacing into a clean 'I ' before words. The following line in clean_text adds a narrow regex splitting glued 'I' before a list of common verbs.

**Syntax / language note:** _PRONOUN_I_VERB and _PRONOUN_I_CONTRACTION are regex fragments combined into larger compiled patterns; `_bracket_is_literal` does string slicing/rfind to distinguish literal brackets; re.sub with a function replacement or backreferences.

**Code excerpt — `backend/ocr.py` lines 315–364 (target line 340 marked `>>`):**

```python
    315:     r"can|could|will|would|should|may|might|must|think|thought|know|knew|feel|felt|"
    316:     r"want|wanted|need|needed|love|loved|hate|hated|like|liked|said|say|tell|told|"
    317:     r"guess|mean|meant|just|really|literally|honestly|actually|never|always|already|"
    318:     r"still|also|believe|hope|wish|tried|try|went|got|get|miss|remember|forgot|"
    319:     r"understand|agree|promise|swear|keep|kept|appreciate|apologize|apologise|"
    320:     r"screwed|fucked|messed)\b"
    321: )
    322: _PRONOUN_I_CONTRACTION = r"'(?:m|ve|ll|d)\b"
    323: _PRONOUN_I_PRE = r"(?:^|[\s(\[{,;:.!?\"'])"
    324: _MARKER = r"[/\[\]|]"
    325: 
    326: 
    327: def _bracket_is_literal(text: str, start: int, end: int) -> bool:
    328:     """Avoid rewriting genuine bracket pairs such as '[like]' or '[like this]'."""
    329:     marker = text[start:end]
    330:     if marker == "[":
    331:         return "]" in text[end:]
    332:     if marker == "]":
    333:         before = text[:start]
    334:         last_open = before.rfind("[")
    335:         last_close = before.rfind("]")
    336:         return last_open > last_close
    337:     return False
    338: 
    339: 
>>  340: def normalize_pronoun_i(text: str) -> str:
    341:     """Recover capital 'I' that OCR misread as '/', ']', '[' (or '|').
    342: 
    343:     Only converts a marker when it is in an unmistakable pronoun position:
    344:       * immediately before a contraction ('/m', "]ll") -> I'm / I'll
    345:       * immediately before a common pronoun-I verb (standalone or glued)
    346:       * at the end of a clause after a conjunction ("and /" -> "and I")
    347:     Literal slashes/URLs, '/s', fractions, emoji, and real bracket pairs are
    348:     left untouched.
    349:     """
    350:     if not re.search(r"[/\[\]|]", text):
    351:         return text
    352: 
    353:     def contraction_repl(m: re.Match) -> str:
    354:         return f"{m.group('pre')}I{m.group('ap')}"
    355: 
    356:     def standalone_repl(m: re.Match) -> str:
    357:         start, end = m.span("marker")
    358:         if _bracket_is_literal(text, start, end):
    359:             return m.group(0)
    360:         return f"{m.group('pre')}I"
    361: 
    362:     def glued_repl(m: re.Match) -> str:
    363:         start, end = m.span("marker")
    364:         if _bracket_is_literal(text, start, end):
```

## Q61. `backend/ocr.py` — line 419

**Question (backend/ocr.py:419):** Walk through run_ocr: resizing, coordinate scaling, confidence filtering, and color sampling.

**Answer:** It converts the image to RGB, chooses scale=2 when width < UPSCALE_BELOW (900) else 1, and resizes with Image.LANCZOS for OCR accuracy if scaling. It saves arr from the ORIGINAL-size RGB image (for background sampling), calls get_reader().readtext(np.array(work)), strips text, skips empty or conf < MIN_CONF, converts EasyOCR quadrilateral points back to original coordinates by dividing by scale, builds Box(min/max x/y, text, conf), samples b.color with bg_color(arr,...), and returns boxes.

**Syntax / language note:** Image.resize tuple size; conditional expression for scale; list comprehensions over points; `for points, text, conf in ...` tuple unpacking; coordinate transformation division.

**Code excerpt — `backend/ocr.py` lines 394–443 (target line 419 marked `>>`):**

```python
    394:         r"(?P<pre>^|\s+)(?P<conj>and|but|so|because|then|that|than|as|if|when|while|until|since)"
    395:         r"(?P<space>\s+)[/\[\]](?=\s*(?:$|[.,!?;:]))",
    396:         conjunction_repl, text, flags=re.I,
    397:     )
    398:     return text
    399: 
    400: 
    401: def clean_text(text: str) -> str:
    402:     """Remove OCR/UI artifacts while preserving emoji and meaningful symbols."""
    403:     text = STRAY_SYMBOLS.sub(" ", text)
    404:     text = re.sub(r"(?:^\s*[|\\]+\s*|\s*[|\\]+\s*$)", " ", text)
    405:     text = normalize_pronoun_i(text)
    406:     # EasyOCR frequently glues the pronoun "I" to the next word ("Ithink",
    407:     # "Idon't"). Only split before common verbs/contractions so proper nouns
    408:     # like "Instagram" are left alone.
    409:     text = re.sub(
    410:         r"\bI(?=(?:don'?t|feel|think|know|could|would|should|really|want|"
    411:         r"said|told|hate|love|mean|guess|just|need|have|am|can|will|did|do)\b)",
    412:         "I ",
    413:         text,
    414:     )
    415:     return " ".join(text.split())
    416: 
    417: 
    418: # ---------- OCR ----------
>>  419: def run_ocr(img: Image.Image) -> List[Box]:
    420:     img = img.convert("RGB")
    421:     scale = 2 if img.width < UPSCALE_BELOW else 1
    422:     work = img.resize((img.width * scale, img.height * scale), Image.LANCZOS) if scale > 1 else img
    423:     arr = np.array(img)
    424: 
    425:     boxes = []
    426:     for points, text, conf in get_reader().readtext(np.array(work)):
    427:         text = text.strip()
    428:         if not text or conf < MIN_CONF:
    429:             continue
    430:         xs = [p[0] / scale for p in points]
    431:         ys = [p[1] / scale for p in points]
    432:         b = Box(float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)), text, float(conf))
    433:         b.color = bg_color(arr, b.x0, b.y0, b.x1, b.y1)
    434:         boxes.append(b)
    435:     return boxes
    436: 
    437: 
    438: # ---------- side / app detection ----------
    439: def classify_side(obj, width: int) -> str:
    440:     """By alignment: far from the left edge = right-aligned bubble, and vice versa."""
    441:     diff = obj.x0 - (width - obj.x1)
    442:     tol = SIDE_TOLERANCE * width
    443:     if diff > tol:
```

## Q62. `backend/ocr.py` — line 450

**Question (backend/ocr.py:450):** How does detect_app combine keyword scoring and bubble color heuristics?

**Answer:** It joins all box text lowercase, initializes scores for every app in profiles.APP_KEYWORDS, adds +2 for each regex match from APP_KEYWORDS, then collects background colors of right-side boxes in the vertical 10%-92% band using classify_side. It computes the median RGB of those colors, converts to HSV (colorsys.rgb_to_hsv), and if saturated/bright adds +3 for hue ranges: green 95-175 -> whatsapp, blue 195-232 -> imessage (+1 sms), purple 233-310 -> instagram. Returns the best app only if score >=2, else 'generic'.

**Syntax / language note:** `" ".join(...)`; dict comprehension; re.search; np.median(cols, axis=0)/255; tuple unpacking `h,s,v = ...`; hue degrees `h*360`; max(scores, key=scores.get).

**Code excerpt — `backend/ocr.py` lines 425–474 (target line 450 marked `>>`):**

```python
    425:     boxes = []
    426:     for points, text, conf in get_reader().readtext(np.array(work)):
    427:         text = text.strip()
    428:         if not text or conf < MIN_CONF:
    429:             continue
    430:         xs = [p[0] / scale for p in points]
    431:         ys = [p[1] / scale for p in points]
    432:         b = Box(float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)), text, float(conf))
    433:         b.color = bg_color(arr, b.x0, b.y0, b.x1, b.y1)
    434:         boxes.append(b)
    435:     return boxes
    436: 
    437: 
    438: # ---------- side / app detection ----------
    439: def classify_side(obj, width: int) -> str:
    440:     """By alignment: far from the left edge = right-aligned bubble, and vice versa."""
    441:     diff = obj.x0 - (width - obj.x1)
    442:     tol = SIDE_TOLERANCE * width
    443:     if diff > tol:
    444:         return "right"
    445:     if diff < -tol:
    446:         return "left"
    447:     return "unknown"
    448: 
    449: 
>>  450: def detect_app(boxes: List[Box], width: int, height: int) -> str:
    451:     """Guess the app from keywords on screen and the colour of the sent bubbles."""
    452:     text = " ".join(b.text.lower() for b in boxes)
    453:     scores = {app: 0 for app in profiles.APP_KEYWORDS}
    454:     for app, patterns in profiles.APP_KEYWORDS.items():
    455:         for p in patterns:
    456:             if re.search(p, text):
    457:                 scores[app] += 2
    458: 
    459:     cols = [b.color for b in boxes
    460:             if 0.10 * height < b.cy < 0.92 * height and classify_side(b, width) == "right"]
    461:     if cols:
    462:         r, g, b_ = (np.median(cols, axis=0) / 255.0)
    463:         h, s, v = colorsys.rgb_to_hsv(r, g, b_)
    464:         hue = h * 360
    465:         if s > 0.25 and v > 0.25:
    466:             if 95 <= hue <= 175:
    467:                 scores["whatsapp"] += 3          # green bubbles
    468:             elif 195 <= hue <= 232:
    469:                 scores["imessage"] += 3          # blue bubbles (SMS apps are blue too, keywords decide)
    470:                 scores["sms"] += 1
    471:             elif 233 <= hue <= 310:
    472:                 scores["instagram"] += 3         # purple / violet bubbles
    473: 
    474:     best = max(scores, key=scores.get)
```

## Q63. `backend/ocr.py` — line 512

**Question (backend/ocr.py:512):** Describe the four-tier side assignment in assign_sides and which tiers mark lines uncertain.

**Answer:** First it classifies each line by alignment using bubble span if arr available: classify_side compares left margin x0 vs right margin width-x1 with tolerance SIDE_TOLERANCE*width; those are confident 'alignment'. Then bubble clustering rejoins wrapped lines to bubble-level alignment. For unknown lines it tries: (b) colour only if left/right median colors differ >= COLOR_SEPARATION and distance to one side is much closer -> source 'color'; (c) neighbor votes from confident lines above/below within LINE_GAP_RATIO*height; (d) edge alignment to median left/right bubble edges. Any source != 'alignment' later sets message uncertain=True so the user can verify.

**Syntax / language note:** Helper `classify_side(obj, width)` accepts any object with x0/x1; dynamic type('Span',(),...) creates a lightweight object with attributes; median from statistics; distance comparisons; dict return {'color_used': use_color}.

**Code excerpt — `backend/ocr.py` lines 487–536 (target line 512 marked `>>`):**

```python
    487:     return lines
    488: 
    489: 
    490: def _bubble_span(arr: np.ndarray, line: Line) -> Tuple[float, float]:
    491:     """Return horizontal bounds of the enclosing bubble (if any), falling back to text bounds.
    492:     Prevents inline stripped timestamps or trailing emojis from making a bubble look centered."""
    493:     h, w, _ = arr.shape
    494:     cy = max(0, min(h - 1, int(line.cy)))
    495:     if not any(in_bubble(arr, b) for b in line.boxes):
    496:         return line.x0, line.x1
    497:     ref = line.color
    498:     bx0, bx1 = int(line.x0), int(line.x1)
    499:     while bx0 > 0 and color_dist(arr[cy, bx0 - 1], ref) <= COLOR_SAME:
    500:         bx0 -= 1
    501:     while bx1 < w - 1 and color_dist(arr[cy, bx1 + 1], ref) <= COLOR_SAME:
    502:         bx1 += 1
    503:     return float(bx0), float(bx1)
    504: 
    505: 
    506: def is_centered(line: Line, width: int, arr: Optional[np.ndarray] = None) -> bool:
    507:     x0, x1 = _bubble_span(arr, line) if arr is not None else (line.x0, line.x1)
    508:     imbalance = abs(x0 - (width - x1))
    509:     return imbalance < CENTER_BALANCE * width and (x1 - x0) < CENTER_MAX_WIDTH * width
    510: 
    511: 
>>  512: def assign_sides(lines: List[Line], width: int, arr: Optional[np.ndarray] = None) -> dict:
    513:     """Decide left/right for every line. Returns info about whether colour could be used."""
    514:     n = len(lines)
    515:     for l in lines:
    516:         # Classify using the whole bubble span when possible: a wrapped short line
    517:         # (or one partly covered by a scribble) can look left-aligned even though
    518:         # its right-side bubble hugs the right edge.
    519:         if arr is not None:
    520:             x0, x1 = _bubble_span(arr, l)
    521:             span = type("Span", (), {"x0": x0, "x1": x1})()
    522:             l.side = classify_side(span, width)
    523:         else:
    524:             l.side = classify_side(l, width)
    525:         l.source = "alignment" if l.side != "unknown" else ""
    526: 
    527:     # A short wrapped line inside a multi-line bubble can look centered on its own;
    528:     # check alignment at the whole-bubble level so those lines stay "alignment"-confident.
    529:     if arr is not None and lines:
    530:         for cluster in _cluster_bubbles(lines, arr, width):
    531:             if len(cluster) > 1:
    532:                 span = type("Span", (), {
    533:                     "x0": min(l.x0 for l in cluster),
    534:                     "x1": max(l.x1 for l in cluster),
    535:                 })()
    536:                 bubble_side = classify_side(span, width)
```

## Q64. `backend/ocr.py` — line 589

**Question (backend/ocr.py:589):** How does boundary_between decide whether two stacked lines belong to different bubbles?

**Answer:** It first requires a vertical gap >=6 px. It picks the horizontal overlap of the two lines' x-ranges (falling back to union if too narrow), probes rows between a.y1 and b.y0, and for each row takes the median color across the shared x-range plus the median screen-edge color from the left/right 3-pixel strips. It returns True if the probe row is clearly different from both bubble colors, close to the screen edge color, and closer to edge than to the reference bubble. This detects a real gap even with input-bar overlays (overlays differ from edge color, so return stays False).

**Syntax / language note:** Slicing with int bounds/clamping; np.median; np.concatenate; color_dist; max/tol threshold formula; loop with early return True/False.

**Code excerpt — `backend/ocr.py` lines 564–613 (target line 589 marked `>>`):**

```python
    564:             if min(dl, dr) < COLOR_SAME * 1.5 and abs(dl - dr) > 15:
    565:                 l.side, l.source = ("left" if dl < dr else "right"), "color"
    566:                 continue
    567: 
    568:         # c) a confident neighbouring line of the same bubble
    569:         votes = []
    570:         for j in (i - 1, i + 1):
    571:             if 0 <= j < n and confident[j] != "unknown":
    572:                 gap = (l.y0 - lines[j].y1) if j < i else (lines[j].y0 - l.y1)
    573:                 if gap < LINE_GAP_RATIO * l.h:
    574:                     votes.append(confident[j])
    575:         if votes and len(set(votes)) == 1:
    576:             l.side, l.source = votes[0], "neighbor"
    577:             continue
    578: 
    579:         # d) which bubble edge does it line up with?
    580:         if left_ref is not None and right_ref is not None:
    581:             l.side = "left" if abs(l.x0 - left_ref) <= abs(l.x1 - right_ref) else "right"
    582:             l.source = "edge"
    583:         else:
    584:             l.side, l.source = "left", "default"
    585: 
    586:     return {"color_used": use_color}
    587: 
    588: 
>>  589: def boundary_between(arr: np.ndarray, a: Line, b: Line) -> bool:
    590:     """Pixel probe: is there a bubble gap (screen background) between line a and the line below it?
    591: 
    592:     Compare the probe row with the screen edge colour rather than only with the
    593:     bubble colour: a translucent input bar or overlay sitting between two lines
    594:     of the same bubble is NOT a bubble gap.
    595:     """
    596:     gap = b.y0 - a.y1
    597:     if gap < 6:
    598:         return False
    599:     xl, xr = int(max(a.x0, b.x0)), int(min(a.x1, b.x1))
    600:     if xr - xl < 10:
    601:         xl, xr = int(min(a.x0, b.x0)), int(max(a.x1, b.x1))
    602:     mid = int((a.y1 + b.y0) / 2)
    603:     H, W, _ = arr.shape
    604:     xl, xr = max(0, xl), min(W, xr)
    605:     if xr <= xl:
    606:         return False
    607:     y_lo = max(0, int(a.y1) + 1, mid - 3)
    608:     y_hi = min(H, int(b.y0), mid + 4)
    609:     if y_hi <= y_lo:
    610:         y_lo, y_hi = max(0, mid - 2), min(H, mid + 3)
    611:     ref = a.color
    612:     ref_b = b.color
    613:     for y in range(y_lo, y_hi):
```

## Q65. `backend/ocr.py` — line 683

**Question (backend/ocr.py:683):** Summarize extract_image: what is dropped as chrome and how are messages assembled?

**Answer:** It EXIF-transposes and converts to RGB, runs OCR unless boxes provided, detects app, gets profile and timestamps. It detects status bar, computes hard header zone (top 10% if status bar), identifies faded/placeholder input boxes in bottom 18%, then filters boxes: hard header, input boxes, hidden-by-input fragments, faded top/bottom zones, chrome crop zone unless in a bubble/saturated, pure timestamps/ticks, profile noise, or empty cleaned text go to dropped; kept boxes get cleaned text. build_lines merges rows, centered chrome clusters are dropped only if the whole bubble cluster is centered, assign_sides assigns sides, group_messages merges lines into messages, trailing times are stripped, and each message gets side/text/uncertain. Returns messages, stats, lines, dropped, timestamps.

**Syntax / language note:** Multiple generator/list comprehensions; set of input box ids; chained `or` conditions; `all(...)` over clusters; dict literal with stats; `TRAILING_TIME.sub` regex cleanup.

**Code excerpt — `backend/ocr.py` lines 658–707 (target line 683 marked `>>`):**

```python
    658:     if not lines:
    659:         return []
    660:     med_h = median(l.h for l in lines)
    661:     groups: List[List[Line]] = []
    662:     for l in lines:
    663:         if groups:
    664:             prev = groups[-1][-1]
    665:             gap = l.y0 - prev.y1
    666:             # Same side + same bubble colour. The gap between lines of one
    667:             # bubble can be up to ~2 line-heights when a translucent input bar
    668:             # overlaps the bubble; boundary_between suppresses that false split
    669:             # because the overlay isn't screen background.
    670:             if (
    671:                 prev.side == l.side
    672:                 and color_dist(prev.color, l.color) < COLOR_SAME
    673:                 and gap < LINE_GAP_RATIO * 2 * med_h
    674:                 and not boundary_between(arr, prev, l)
    675:             ):
    676:                 groups[-1].append(l)
    677:                 continue
    678:         groups.append([l])
    679:     return groups
    680: 
    681: 
    682: # ---------- public functions ----------
>>  683: def extract_image(img: Image.Image, app: str = "auto", boxes: Optional[List[Box]] = None):
    684:     """Process one screenshot. Returns messages, stats and debug info."""
    685:     img = ImageOps.exif_transpose(img).convert("RGB")
    686:     arr = np.array(img)
    687:     height, width = arr.shape[:2]
    688: 
    689:     if boxes is None:
    690:         boxes = run_ocr(img)
    691:     app_used = detect_app(boxes, width, height) if app == "auto" else app
    692:     prof = profiles.get_profile(app_used)
    693:     time_marks = timestamps.extract_timestamps(boxes, width, height)
    694: 
    695:     status_bar = has_status_bar(boxes, width, height)
    696:     header_hard = 0.10 * height if status_bar else 0.0
    697:     # Placeholder/input-bar overlay boxes (faded or matching the placeholder
    698:     # keyword) sit in the bottom zone. Drop them, and drop other boxes whose
    699:     # vertical centre falls inside their band (bubble fragments behind the bar).
    700:     input_boxes = [
    701:         b for b in boxes
    702:         if b.cy > 0.82 * height and (
    703:             is_faded_text(arr, b)
    704:             or PLACEHOLDER_HINT.search(b.text)
    705:         )
    706:     ]
    707:     input_ids = {id(b) for b in input_boxes}
```

## Q66. `backend/ocr.py` — line 791

**Question (backend/ocr.py:791):** What does _partial_similarity do, and why is lru_cache used?

**Answer:** It computes the best fuzzy similarity of a shorter OCR'd message against same-length windows of a longer one using difflib.SequenceMatcher. If no matching blocks exist it returns 0; it computes full-string ratio first, then if enough of the short text matched (>=52%) it generates candidate window starts from 0, max_start, and the top 4 matching blocks (plus/minus 3 chars), scores each window ratio, and returns the max. @functools.lru_cache(maxsize=8192) memoizes repeated text pairs across overlap attempts because SequenceMatcher is relatively expensive.

**Syntax / language note:** Decorator @functools.lru_cache; SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() returns named tuples with a,b,size; set comprehension for starts; min/max clamping; slicing windows.

**Code excerpt — `backend/ocr.py` lines 766–815 (target line 791 marked `>>`):**

```python
    766:         "boxes_used": len(kept),
    767:         "color_used_for_sides": info["color_used"],
    768:         "avg_confidence": round(sum(b.conf for b in boxes) / len(boxes), 3) if boxes else 0.0,
    769:     }
    770:     return {
    771:         "messages": messages,
    772:         "stats": stats,
    773:         "lines": lines,
    774:         "dropped": dropped,
    775:         "timestamps": time_marks,
    776:     }
    777: 
    778: 
    779: def _norm_overlap_text(text: str) -> str:
    780:     return re.sub(r"[\W_]+", " ", text.lower()).strip()
    781: 
    782: 
    783: STITCH_WINDOW = 30              # how many trailing/first messages may overlap
    784: STITCH_MIN_SIMILARITY = 0.62    # fuzzy match threshold (tolerates OCR drift between shots)
    785: STITCH_SINGLE_ANCHOR_CHARS = 12 # a lone overlap message must be this long to be trusted
    786: STITCH_SINGLE_SIMILARITY = 0.68 # ... and at least this similar
    787: STITCH_FRAGMENT_SIMILARITY = 0.58  # boundary fragments that belong to an overlapping bubble
    788: 
    789: 
    790: @functools.lru_cache(maxsize=8192)
>>  791: def _partial_similarity(short: str, long: str) -> float:
    792:     """Best fuzzy similarity of `short` against any same-length window of `long`.
    793: 
    794:     A message at the edge of one screenshot is often cut off (or starts partway
    795:     through the bubble) in the next screenshot. Full-string SequenceMatcher
    796:     ratio collapses for a 60-char prefix inside a 300-char bubble, so align the
    797:     shorter text to candidate windows suggested by the longest matching blocks.
    798:     """
    799:     if not short or not long:
    800:         return 0.0
    801:     if short == long:
    802:         return 1.0
    803:     sm = SequenceMatcher(None, short, long, autojunk=False)
    804:     blocks = [bl for bl in sm.get_matching_blocks() if bl.size]
    805:     if not blocks:
    806:         return 0.0
    807:     matched = sum(bl.size for bl in blocks)
    808:     full = 2.0 * matched / (len(short) + len(long))
    809:     # A window ratio cannot beat the fraction of the shorter text that matched;
    810:     # skip expensive re-alignments for obviously unrelated pairs.
    811:     if matched < 0.52 * len(short):
    812:         return full
    813:     max_start = max(0, len(long) - len(short))
    814:     starts = {0, max_start}
    815:     for bl in sorted(blocks, key=lambda x: x.size, reverse=True)[:4]:
```

## Q67. `backend/ocr.py` — line 876

**Question (backend/ocr.py:876):** Explain the dynamic-programming alignment in _align_overlap.

**Answer:** It compares the tail of prev (last STITCH_WINDOW=30) with the head of new (first 30) using a semi-local sequence alignment: dp[i][j] is best score for prefixes; match score comes from _match_score (>= -1.2 if sim below threshold; positive otherwise with anchor-length bonuses), delete/insert cost -gap (1.0), and scores clamp at 0 so alignments can start/end anywhere. choice records stop/match/del/ins. The best cell is found during fill, then traceback collects matched (prev_idx, new_idx, similarity) pairs, reversed to chronological order. This survives an OCR-misread message between anchors and partial screenshot overlap.

**Syntax / language note:** 2D list comprehensions `[[0.0]*(m+1) for _ in range(n+1)]`; nested for loops with enumerate offsets; max(0.0, match, delete, insert); traceback while loop; tuple comparisons `best_ij`; `pairs.reverse()`.

**Code excerpt — `backend/ocr.py` lines 851–900 (target line 876 marked `>>`):**

```python
    851:     if ta == tb:
    852:         return True
    853:     if min(len(ta), len(tb)) >= 8:
    854:         return _overlap_similarity(a, b) >= 0.78
    855:     return False
    856: 
    857: 
    858: def _match_score(a: dict, b: dict, sim: Optional[float] = None) -> float:
    859:     """Substitution score for the stitch alignment; <=0 means the pair should not match."""
    860:     if sim is None:
    861:         sim = _overlap_similarity(a, b)
    862:     if sim < STITCH_MIN_SIMILARITY:
    863:         return -1.2
    864:     ta, tb = _norm_overlap_text(a["text"]), _norm_overlap_text(b["text"])
    865:     anchor = min(len(ta), len(tb))
    866:     score = 2.0 + sim
    867:     if anchor >= STITCH_SINGLE_ANCHOR_CHARS:
    868:         score += 1.5
    869:     elif anchor >= 6:
    870:         score += 0.5
    871:     else:
    872:         score -= 0.75   # "ok"/"k" alone is weak evidence of overlap
    873:     return score
    874: 
    875: 
>>  876: def _align_overlap(prev: List[dict], new: List[dict]) -> List[Tuple[int, int, float]]:
    877:     """Fuzzy semi-local alignment of the tail of `prev` against the head of `new`.
    878: 
    879:     Returns matched (prev_index, new_index, similarity) pairs. Unlike a strict
    880:     suffix/prefix check this survives an OCR-misread message between two anchors
    881:     and lets a new screenshot start partway through the previous one.
    882:     """
    883:     if not prev or not new:
    884:         return []
    885:     p_off = max(0, len(prev) - STITCH_WINDOW)
    886:     prev_tail = prev[p_off:]
    887:     new_head = new[:STITCH_WINDOW]
    888:     n, m = len(prev_tail), len(new_head)
    889:     sims = [[_overlap_similarity(prev_tail[i], new_head[j]) for j in range(m)] for i in range(n)]
    890:     gap = 1.0
    891:     dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    892:     choice = [[0] * (m + 1) for _ in range(n + 1)]  # 0 stop, 1 match, 2 del(prev), 3 ins(new)
    893:     best, best_ij = 0.0, (0, 0)
    894:     for i in range(1, n + 1):
    895:         for j in range(1, m + 1):
    896:             sim = sims[i - 1][j - 1]
    897:             s = _match_score(prev_tail[i - 1], new_head[j - 1], sim)
    898:             match = dp[i - 1][j - 1] + s
    899:             delete = dp[i - 1][j] - gap
    900:             insert = dp[i][j - 1] - gap
```

## Q68. `backend/ocr.py` — line 1120

**Question (backend/ocr.py:1120):** How does stitch_conversation merge per-image messages and preserve conversation metadata?

**Answer:** For each image result it converts OCR side labels to speaker names (right -> right_name, else left_name) with uncertain/image_index fields. _find_overlap finds how many leading new messages overlap prev; _resolve_overlap returns consumed count, in-place text updates merged from fragments, and removals. It applies updates, filters removals, appends remaining new messages, marks gap_before on the first appended message if no reliable overlap and records a stitch warning, then stores per-image stitch stats. Finally it assigns 1-based ids, derives unique speaker list, computes average OCR confidence and metadata (num_images, num_messages, uncertain_messages, low_confidence <0.6, per_image, stitch_warnings).

**Syntax / language note:** Loop with enumerate; dict unpacking `{**appended[0], 'gap_before': True}`; conditional lazily evaluated `_find_overlap`; `round(sum(confs)/len(confs),3)` if confs else 0; list comprehension and dict construction.

**Code excerpt — `backend/ocr.py` lines 1095–1144 (target line 1120 marked `>>`):**

```python
   1095:         if not comp_prev or not comp_new:
   1096:             continue
   1097:         comp_prev.sort()
   1098:         comp_new.sort()
   1099:         primary_prev = comp_prev[0]
   1100:         # Merge all readings of this message; start with the cleanest/fullest
   1101:         # new screenshot text then fold in the old screenshot's reading.
   1102:         new_text = new[comp_new[0]]["text"]
   1103:         for n_idx in comp_new[1:]:
   1104:             new_text = _merge_overlap_text(new_text, new[n_idx]["text"])
   1105:         merged = _merge_overlap_text(prev[primary_prev]["text"], new_text)
   1106:         old = prev[primary_prev]
   1107:         if merged != old["text"]:
   1108:             updates[primary_prev] = {
   1109:                 "text": merged,
   1110:                 "uncertain": bool(old.get("uncertain") or any(
   1111:                     new[n_idx].get("uncertain") for n_idx in comp_new
   1112:                 )),
   1113:             }
   1114:         for p_idx in comp_prev:
   1115:             if p_idx != primary_prev:
   1116:                 removals.add(p_idx)
   1117:     return consumed, updates, removals, pairs
   1118: 
   1119: 
>> 1120: def stitch_conversation(results: List[dict], left_name="Them", right_name="You"):
   1121:     """Stitch per-image extraction results (already in chronological order)."""
   1122:     conversation, per_image, stitch_notes = [], [], []
   1123:     for idx, res in enumerate(results):
   1124:         new = [
   1125:             {"speaker": right_name if m["side"] == "right" else left_name,
   1126:              "text": m["text"], "uncertain": m["uncertain"], "image_index": idx}
   1127:             for m in res["messages"]
   1128:         ]
   1129:         overlap = _find_overlap(conversation, new)
   1130:         consumed, updates, removals, pairs = _resolve_overlap(conversation, new, overlap)
   1131:         if not overlap.get("matched_pairs"):
   1132:             consumed = overlap["consumed"]
   1133:         gap = overlap["gap"]
   1134:         # Update overlapping messages in place with the fuller OCR reading.
   1135:         if updates:
   1136:             for p_idx, upd in updates.items():
   1137:                 if p_idx in removals:
   1138:                     continue
   1139:                 conversation[p_idx].update(upd)
   1140:         if removals:
   1141:             conversation = [
   1142:                 m for i, m in enumerate(conversation) if i not in removals
   1143:             ]
   1144:         appended = new[consumed:]
```

## Q69. `backend/tones.py` — line 30

**Question (backend/tones.py:30):** Explain the TONE_META taxonomy structure and how canonical tone is derived.

**Answer:** TONE_META maps about 32 rich tone labels to a 3-tuple (canonical_tone, cluster, valence). Examples: affectionate -> ('positive','warm',0.8), hurt -> ('neutral','neutral',-0.4), hostile -> ('hostile','friction',-0.8), threatening -> ('hostile','friction',-1.0). The canonical tone is the backward-compatible label used by classifier; cluster is warm/neutral/friction; valence is a -1..1 sentiment weight. Derived sets RICH_TONES, FRICTION_TONES, WARM_TONES, NEUTRAL_TONES are computed at import from this single source of truth.

**Syntax / language note:** Type annotation Dict[str, Tuple[str, str, float]]; dict literal with tuple values; `.items()` iteration; set comprehension `{t for t,(_,cluster,_) in ... if cluster=='friction'}` uses tuple unpacking with underscores.

**Code excerpt — `backend/tones.py` lines 5–54 (target line 30 marked `>>`):**

```python
      5: (hostile / manipulative / dismissive / ...). This module models tone as a
      6: small network instead:
      7: 
      8:   * a taxonomy of ~30 rich tone nodes (affectionate, playful, vulnerable,
      9:     hurt, exasperated, sarcastic, condescending, gaslighting, controlling,
     10:     threatening, ...), each mapped to a backward-compatible canonical tone;
     11:   * a lexicon of Gen Z / internet slang, emoji and pragmatic markers layered
     12:     on top of the Hugging Face model signals;
     13:   * contextual adjustment using the previous turns (banter vs. hostility,
     14:     attacks on vulnerability, stonewalling, repair attempts, sarcasm);
     15:   * a graph of messages linked by tone relations (escalation, provocation,
     16:     deescalation, repair_attempt, attack_on_vulnerability, ...), plus
     17:     speaker tone profiles, escalation chains and repair arcs.
     18: 
     19: It is pure Python (no model loading) so it can be unit-tested directly.
     20: """
     21: from __future__ import annotations
     22: 
     23: import re
     24: from collections import Counter, defaultdict
     25: from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
     26: 
     27: 
     28: # --------------------------------------------------------------------------- taxonomy
     29: # rich tone -> (canonical tone, cluster, valence)
>>   30: TONE_META: Dict[str, Tuple[str, str, float]] = {
     31:     # warm / positive
     32:     "affectionate": ("positive", "warm", 0.8),
     33:     "supportive": ("positive", "warm", 0.7),
     34:     "grateful": ("positive", "warm", 0.8),
     35:     "enthusiastic": ("positive", "warm", 0.7),
     36:     "reassuring": ("positive", "warm", 0.6),
     37:     "playful": ("playful", "warm", 0.6),
     38:     "flirty": ("playful", "warm", 0.6),
     39:     "teasing": ("playful", "warm", 0.3),
     40:     "apologetic": ("neutral", "neutral", 0.3),
     41:     "accountable": ("neutral", "neutral", 0.4),
     42:     # neutral / reflective
     43:     "neutral": ("neutral", "neutral", 0.0),
     44:     "matter_of_fact": ("neutral", "neutral", 0.0),
     45:     "vulnerable": ("neutral", "neutral", -0.2),
     46:     "hurt": ("neutral", "neutral", -0.4),
     47:     "anxious": ("neutral", "neutral", -0.25),
     48:     "boundary": ("boundary", "neutral", 0.2),
     49:     "assertive": ("boundary", "neutral", 0.25),
     50:     # friction
     51:     "frustrated": ("frustrated", "friction", -0.45),
     52:     "annoyed": ("frustrated", "friction", -0.4),
     53:     "defensive": ("frustrated", "friction", -0.3),
     54:     "disappointed": ("frustrated", "friction", -0.35),
```

## Q70. `backend/tones.py` — line 113

**Question (backend/tones.py:113):** How are friction, warm, neutral and soft tone sets derived from TONE_META?

**Answer:** RICH_TONES = list(TONE_META) gives all labels. FRICTION_TONES selects entries whose second tuple field is 'friction'; WARM_TONES selects 'warm'; NEUTRAL_TONES selects 'neutral'. SOFT_EMOTIONAL_TONES is a fixed set {'vulnerable','hurt','anxious','disappointed'} because those vulnerability signals drive harm weighting and context handling even though some live in neutral cluster. These sets are reused throughout tones.py and imported by ahole.py and classifier.py (e.g. tones.FRICTION_TONES).

**Syntax / language note:** Set comprehension with tuple destructuring `(_, cluster, _)`; `list(dict)` materializes keys; set literal; cross-module constant import via `import tones` and attribute access.

**Code excerpt — `backend/tones.py` lines 88–137 (target line 113 marked `>>`):**

```python
     88:     "hurt": {"icon": "💔", "description": "Pain caused by something the other person said or did."},
     89:     "anxious": {"icon": "😰", "description": "Worry, fear, nervousness, or anticipating the worst."},
     90:     "boundary": {"icon": "🚧", "description": "Setting a limit, asking for space, or declining mistreatment."},
     91:     "assertive": {"icon": "🗣️", "description": "Direct, confident self-expression without attacking the other person."},
     92:     "frustrated": {"icon": "😤", "description": "Irritation or exasperation with the situation or the other person."},
     93:     "annoyed": {"icon": "😒", "description": "Mild-to-moderate irritation or impatience."},
     94:     "defensive": {"icon": "🛡️", "description": "Guarding oneself against blame or criticism, often reflexively."},
     95:     "disappointed": {"icon": "😞", "description": "Let down because expectations or hopes were not met."},
     96:     "critical": {"icon": "🔍", "description": "Evaluating or criticizing the other person's character or behavior."},
     97:     "dismissive": {"icon": "🙄", "description": "Brushing off the other person's feelings or message as unimportant."},
     98:     "condescending": {"icon": "👎", "description": "Talking down to the other person as if they are lesser or overreacting."},
     99:     "sarcastic": {"icon": "🙃", "description": "Saying the opposite of the literal meaning to jab or mock."},
    100:     "passive_aggressive": {"icon": "🫠", "description": "Indirect hostility, sighing, or pointed 'fine' / 'whatever' energy."},
    101:     "stonewalling": {"icon": "🧱", "description": "Shutting down or giving a minimal reply to block an emotional conversation."},
    102:     "manipulative": {"icon": "🎭", "description": "Trying to control the other person's feelings or choices through guilt or pressure."},
    103:     "guilt_tripping": {"icon": "🪝", "description": "Using guilt, obligation, or 'after all I did' to steer the other person."},
    104:     "gaslighting": {"icon": "🌀", "description": "Telling the other person their memory, perception, or feelings are not real."},
    105:     "controlling": {"icon": "⛓️", "description": "Demanding access, obedience, or control over the other person's life."},
    106:     "pressuring": {"icon": "⏳", "description": "Pushing for an immediate reply, decision, or action without respecting space."},
    107:     "hostile": {"icon": "😡", "description": "Open anger or aggression aimed at the other person."},
    108:     "contemptuous": {"icon": "🤬", "description": "Disdain or disgust that treats the other person as beneath respect."},
    109:     "threatening": {"icon": "⚠️", "description": "A threat to harm, expose, punish, or sabotage the other person."},
    110: }
    111: 
    112: RICH_TONES = list(TONE_META)
>>  113: FRICTION_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "friction"}
    114: WARM_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "warm"}
    115: NEUTRAL_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "neutral"}
    116: SOFT_EMOTIONAL_TONES = {"vulnerable", "hurt", "anxious", "disappointed"}
    117: 
    118: 
    119: # --------------------------------------------------------------------------- lexicon helpers
    120: def _rx(patterns: Sequence[Tuple[str, float]]) -> List[Tuple[re.Pattern, float]]:
    121:     return [(re.compile(p, re.I), w) for p, w in patterns]
    122: 
    123: 
    124: LEXICON: Dict[str, List[Tuple[re.Pattern, float]]] = {
    125:     "playful": _rx([
    126:         (r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|heh|jk|just kidding|kidding|smh|bruh moment|im dead|i'm dead|dying|lmaooo+|pls+|plz)\b", 0.5),
    127:         (r"\b(?:fr fr|ong|no cap|bet|say less|lowkey|highkey|deadass|periodt|slay|ate|goated|goat|valid|based|wholesome|vibing|vibe check|not me|i can'?t even)\b", 0.3),
    128:         (r"\b(?:you(?:'re|\s+are|\s+ur)?\s+(?:such\s+)?(?:a\s+)?(?:nerd|goof|dork|dummy|silly|drama queen|babygirl|baby boy|clown|bozo|freak|weirdo))\b", 0.35),
    129:         (r"\b(?:stoppp+|brooo+|bruhh+|dudeee+|girl+\s+please|chile)\b", 0.35),
    130:         (r"\b(?:chill|vibe|vibes)\b", 0.18),
    131:     ]),
    132:     "teasing": _rx([
    133:         (r"\b(?:shut\s+up|stfu|cry about it|skill issue|get rekt|ratio(?:ed)?|L\s*\+?\s*ratio|im dead|i'?m dead|you wish|in your dreams)\b", 0.35),
    134:         (r"\b(?:clown(?:ery)?|bozo|nerd|dork|goof|dummy|simp|pick me|npc)\b", 0.25),
    135:     ]),
    136:     "flirty": _rx([
    137:         (r"\b(?:flirt(?:ing)?|cutie|pretty (?:girl|boy|thing)|handsome|cute|hot|date night|kiss(?:es)?|crush|my love|babe|baby|girlfriend|boyfriend|wifey|hubby|mouth watering|outyearn)\b", 0.4),
```

## Q71. `backend/tones.py` — line 120

**Question (backend/tones.py:120):** What does the _rx helper do for the lexicon definitions?

**Answer:** _rx takes a sequence of (pattern, weight) tuples and returns a list of (re.Pattern, weight) where each pattern is compiled with re.I (case-insensitive). LEXICON is then constructed as label -> _rx([...]) so patterns are compiled once at import rather than for every message. This keeps _lexicon_scores fast while storing both the compiled regex and its numeric contribution weight together.

**Syntax / language note:** List comprehension over tuples `(re.compile(p, re.I), w) for p, w in patterns`; sequence type annotation; function returning list of tuples.

**Code excerpt — `backend/tones.py` lines 95–144 (target line 120 marked `>>`):**

```python
     95:     "disappointed": {"icon": "😞", "description": "Let down because expectations or hopes were not met."},
     96:     "critical": {"icon": "🔍", "description": "Evaluating or criticizing the other person's character or behavior."},
     97:     "dismissive": {"icon": "🙄", "description": "Brushing off the other person's feelings or message as unimportant."},
     98:     "condescending": {"icon": "👎", "description": "Talking down to the other person as if they are lesser or overreacting."},
     99:     "sarcastic": {"icon": "🙃", "description": "Saying the opposite of the literal meaning to jab or mock."},
    100:     "passive_aggressive": {"icon": "🫠", "description": "Indirect hostility, sighing, or pointed 'fine' / 'whatever' energy."},
    101:     "stonewalling": {"icon": "🧱", "description": "Shutting down or giving a minimal reply to block an emotional conversation."},
    102:     "manipulative": {"icon": "🎭", "description": "Trying to control the other person's feelings or choices through guilt or pressure."},
    103:     "guilt_tripping": {"icon": "🪝", "description": "Using guilt, obligation, or 'after all I did' to steer the other person."},
    104:     "gaslighting": {"icon": "🌀", "description": "Telling the other person their memory, perception, or feelings are not real."},
    105:     "controlling": {"icon": "⛓️", "description": "Demanding access, obedience, or control over the other person's life."},
    106:     "pressuring": {"icon": "⏳", "description": "Pushing for an immediate reply, decision, or action without respecting space."},
    107:     "hostile": {"icon": "😡", "description": "Open anger or aggression aimed at the other person."},
    108:     "contemptuous": {"icon": "🤬", "description": "Disdain or disgust that treats the other person as beneath respect."},
    109:     "threatening": {"icon": "⚠️", "description": "A threat to harm, expose, punish, or sabotage the other person."},
    110: }
    111: 
    112: RICH_TONES = list(TONE_META)
    113: FRICTION_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "friction"}
    114: WARM_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "warm"}
    115: NEUTRAL_TONES = {t for t, (_, cluster, _) in TONE_META.items() if cluster == "neutral"}
    116: SOFT_EMOTIONAL_TONES = {"vulnerable", "hurt", "anxious", "disappointed"}
    117: 
    118: 
    119: # --------------------------------------------------------------------------- lexicon helpers
>>  120: def _rx(patterns: Sequence[Tuple[str, float]]) -> List[Tuple[re.Pattern, float]]:
    121:     return [(re.compile(p, re.I), w) for p, w in patterns]
    122: 
    123: 
    124: LEXICON: Dict[str, List[Tuple[re.Pattern, float]]] = {
    125:     "playful": _rx([
    126:         (r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|heh|jk|just kidding|kidding|smh|bruh moment|im dead|i'm dead|dying|lmaooo+|pls+|plz)\b", 0.5),
    127:         (r"\b(?:fr fr|ong|no cap|bet|say less|lowkey|highkey|deadass|periodt|slay|ate|goated|goat|valid|based|wholesome|vibing|vibe check|not me|i can'?t even)\b", 0.3),
    128:         (r"\b(?:you(?:'re|\s+are|\s+ur)?\s+(?:such\s+)?(?:a\s+)?(?:nerd|goof|dork|dummy|silly|drama queen|babygirl|baby boy|clown|bozo|freak|weirdo))\b", 0.35),
    129:         (r"\b(?:stoppp+|brooo+|bruhh+|dudeee+|girl+\s+please|chile)\b", 0.35),
    130:         (r"\b(?:chill|vibe|vibes)\b", 0.18),
    131:     ]),
    132:     "teasing": _rx([
    133:         (r"\b(?:shut\s+up|stfu|cry about it|skill issue|get rekt|ratio(?:ed)?|L\s*\+?\s*ratio|im dead|i'?m dead|you wish|in your dreams)\b", 0.35),
    134:         (r"\b(?:clown(?:ery)?|bozo|nerd|dork|goof|dummy|simp|pick me|npc)\b", 0.25),
    135:     ]),
    136:     "flirty": _rx([
    137:         (r"\b(?:flirt(?:ing)?|cutie|pretty (?:girl|boy|thing)|handsome|cute|hot|date night|kiss(?:es)?|crush|my love|babe|baby|girlfriend|boyfriend|wifey|hubby|mouth watering|outyearn)\b", 0.4),
    138:         (r"\b(?:you look (?:amazing|great|hot|good|cute)|i like you|i love you|love you|ily|ilyy)\b", 0.45),
    139:     ]),
    140:     "affectionate": _rx([
    141:         (r"\b(?:love\s+(?:u|ya|you)|miss\s+(?:u|ya|you)|adore\s+you|care\s+about\s+you|sweetheart|honey|babe|baby|my (?:boy|guy|man|girl|person|favorite)|thankful for you|grateful for you|appreciate you|appreciate ya)\b", 0.5),
    142:         (r"\b(?:xoxo|muah|kisses|hugs|sending hugs|sending love|thinking of you)\b", 0.45),
    143:         (r"\b(?:happy (?:b-?day|birthday)|congrats|congratulations|so proud of you|proud of you)\b", 0.4),
    144:     ]),
```

## Q72. `backend/tones.py` — line 300

**Question (backend/tones.py:300):** What are LAUGHTER_RE, APOLOGY_RE, BARE_SORRY_RE and their roles?

**Answer:** These module-level compiled regexes detect pragmatic markers. LAUGHTER_RE recognizes lol/lmao/haha/hehe/jk plus laughing emoji characters for playful context; APOLOGY_RE matches explicit apologies and accountability phrases like 'I'm sorry', 'my bad', 'I was wrong', 'you're right', 'I take it back'; BARE_SORRY_RE matches only a bare 'sorry' (with optional 'like') so apply_context can flag bare_sorry_not_accountable, reducing repair credit in ahole.py. They use re.I and alternation over many phrasings.

**Syntax / language note:** re.compile raw strings with re.I; character class for emoji codepoints `[\U0001F602...]`; non-capturing groups; `\b` word boundaries; `^...$` anchors; `\s*` optional spaces.

**Code excerpt — `backend/tones.py` lines 275–324 (target line 300 marked `>>`):**

```python
    275:     "😡": {"frustrated": 0.55, "hostile": 0.35}, "🤬": {"hostile": 0.6, "contemptuous": 0.45},
    276:     "😒": {"annoyed": 0.4, "dismissive": 0.35, "sarcastic": 0.2}, "😑": {"annoyed": 0.35, "dismissive": 0.3},
    277:     "🙄": {"dismissive": 0.45, "condescending": 0.35, "frustrated": 0.25}, "😩": {"frustrated": 0.4},
    278:     "😫": {"frustrated": 0.4}, "😮‍💨": {"frustrated": 0.35, "reassuring": 0.15},
    279:     "🙃": {"sarcastic": 0.5, "passive_aggressive": 0.3}, "🤡": {"sarcastic": 0.45, "contemptuous": 0.35, "playful": 0.15},
    280:     "💀": {"playful": 0.3, "contemptuous": 0.15}, "😐": {"dismissive": 0.35, "neutral": 0.2},
    281:     "🤷": {"dismissive": 0.4, "annoyed": 0.2}, "🤷‍♂": {"dismissive": 0.4},
    282:     "🤷‍♀": {"dismissive": 0.4}, "💅": {"dismissive": 0.35, "playful": 0.2},
    283:     "🖕": {"hostile": 0.8, "contemptuous": 0.7},
    284:     "🫠": {"defensive": 0.2, "frustrated": 0.2, "playful": 0.15},
    285:     "😶": {"stonewalling": 0.3, "dismissive": 0.2},
    286: }
    287: # remove accidental duplicate keys harmless; build a clean map
    288: _EMOJI_SKIP = {"\ufe0f", "\u200d"}
    289: 
    290: 
    291: def _iter_emoji_chars(text: str) -> Iterable[str]:
    292:     for ch in text:
    293:         if ch in _EMOJI_SKIP or ch in "\u20e3":
    294:             continue
    295:         if ch in EMOJI_SCORES:
    296:             yield ch
    297: 
    298: 
    299: # Tone-word cues used for context rules.
>>  300: LAUGHTER_RE = re.compile(r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|jk|just kidding|kidding)\b|[\U0001F602\U0001F923\U0001F606\U0001F605]", re.I)
    301: APOLOGY_RE = re.compile(r"\b(?:i'?m sorry|im sorry|i am sorry|so sorry|apologiz(?:e|ing)|apologis(?:e|ing)|my bad|my fault|i was wrong|i messed up|that'?s on me|i shouldn'?t have|you'?re right|u right|fair enough|i take it back)\b", re.I)
    302: BARE_SORRY_RE = re.compile(r"^\s*(?:like\s+)?sorry\s*[.!]*\s*$", re.I)
    303: TERSE_RE = re.compile(r"^\s*(?:k+|ok(?:ay)?|sure|fine|cool|whatev(?:er)?|meh|idc|whatever|hm+|mm+|right|yep|yeah)\.?\s*$", re.I)
    304: QUESTION_RE = re.compile(r"\?\s*$")
    305: PLAYFUL_CUE_RE = re.compile(r"\b(?:lol|lmao|lmfao|rofl|haha+|hehe+|jk|just kidding|kidding|bro|bruh|dude|bestie|fr|ong|bet|no cap|lowkey|highkey)\b|[\U0001F602\U0001F923\U0001F606\U0001F605\U0001F92D\U0001F61C\U0001F61D\U0001F92A]", re.I)
    306: NEGATIVE_EMOJI_RE = re.compile("[\U0001F612\U0001F644\U0001F621\U0001F620\U0001F92C\U0001F595\U0001F480\U0001F921\U0001F61E\U0001F622\U0001F494]")
    307: POSITIVE_WORDS_RE = re.compile(r"\b(?:great|wonderful|amazing|awesome|love|loved|glad|happy|nice|fun|best|cool|perfect|fantastic|excited|thrilled)\b", re.I)
    308: PROVOCATION_RE = re.compile(r"\b(?:shut up|stfu|idiot|stupid|pathetic|loser|trash|garbage|worthless|useless|crazy|insane|delusional|needy|exhausting|disgusting|hate you|fuck off|fuck you|nobody asked|who asked|touch grass|cry about it|grow up|whining|clown)\b", re.I)
    309: CONFRONTATION_JOKE_RE = re.compile(
    310:     r"\b(?:read that again|tell me how|what'?s funny|explain(?:ing)? (?:the|that) joke|"
    311:     r"are jokes|was(?:n'?t)? a joke|not funny|so funny)\b",
    312:     re.I,
    313: )
    314: SUBMISSIVE_RE = re.compile(r"\b(?:i'?m sorry|maybe you'?re right|i guess|i'?m wrong|my bad|it'?s my fault|i didn'?t mean to|i don'?t know what i)\b", re.I)
    315: 
    316: 
    317: # --------------------------------------------------------------------------- base scoring
    318: def _clip(x: float) -> float:
    319:     return max(0.0, min(1.0, float(x)))
    320: 
    321: 
    322: def _merge(scores: Dict[str, float], label: str, value: float) -> None:
    323:     if value > scores.get(label, 0.0):
    324:         scores[label] = _clip(value)
```

## Q73. `backend/tones.py` — line 331

**Question (backend/tones.py:331):** Explain _lexicon_scores: repetition weighting, emoji accumulation and clipping.

**Answer:** It uses defaultdict(float) and for each label/pattern list runs rx.findall(text); matches contribute weight * (1 + 0.25*(min(len(matches),3)-1)) so repeated markers count a little more up to 3 occurrences. It then iterates emoji characters via _iter_emoji_chars (skipping variation selectors/ZWJ) and adds EMOJI_SCORES mappings per character. Finally returns only labels with scores clipped to [0,1] via _clip; `if total` avoids storing zero scores.

**Syntax / language note:** collections.defaultdict(float); rx.findall returns strings/groups; min cap; `_clip(v)` helper; dict comprehension `{k: _clip(v) for k,v in scores.items()}`; `.get(ch, {})` safe lookup.

**Code excerpt — `backend/tones.py` lines 306–355 (target line 331 marked `>>`):**

```python
    306: NEGATIVE_EMOJI_RE = re.compile("[\U0001F612\U0001F644\U0001F621\U0001F620\U0001F92C\U0001F595\U0001F480\U0001F921\U0001F61E\U0001F622\U0001F494]")
    307: POSITIVE_WORDS_RE = re.compile(r"\b(?:great|wonderful|amazing|awesome|love|loved|glad|happy|nice|fun|best|cool|perfect|fantastic|excited|thrilled)\b", re.I)
    308: PROVOCATION_RE = re.compile(r"\b(?:shut up|stfu|idiot|stupid|pathetic|loser|trash|garbage|worthless|useless|crazy|insane|delusional|needy|exhausting|disgusting|hate you|fuck off|fuck you|nobody asked|who asked|touch grass|cry about it|grow up|whining|clown)\b", re.I)
    309: CONFRONTATION_JOKE_RE = re.compile(
    310:     r"\b(?:read that again|tell me how|what'?s funny|explain(?:ing)? (?:the|that) joke|"
    311:     r"are jokes|was(?:n'?t)? a joke|not funny|so funny)\b",
    312:     re.I,
    313: )
    314: SUBMISSIVE_RE = re.compile(r"\b(?:i'?m sorry|maybe you'?re right|i guess|i'?m wrong|my bad|it'?s my fault|i didn'?t mean to|i don'?t know what i)\b", re.I)
    315: 
    316: 
    317: # --------------------------------------------------------------------------- base scoring
    318: def _clip(x: float) -> float:
    319:     return max(0.0, min(1.0, float(x)))
    320: 
    321: 
    322: def _merge(scores: Dict[str, float], label: str, value: float) -> None:
    323:     if value > scores.get(label, 0.0):
    324:         scores[label] = _clip(value)
    325: 
    326: 
    327: def _add(scores: Dict[str, float], label: str, value: float) -> None:
    328:     scores[label] = _clip(scores.get(label, 0.0) + value)
    329: 
    330: 
>>  331: def _lexicon_scores(text: str) -> Dict[str, float]:
    332:     scores: Dict[str, float] = defaultdict(float)
    333:     if not text:
    334:         return scores
    335:     for label, patterns in LEXICON.items():
    336:         total = 0.0
    337:         for rx, weight in patterns:
    338:             matches = rx.findall(text)
    339:             if matches:
    340:                 # a repeated marker counts slightly more, capped
    341:                 total += weight * (1.0 + 0.25 * (min(len(matches), 3) - 1))
    342:         if total:
    343:             scores[label] += total
    344:     for ch in _iter_emoji_chars(text):
    345:         for label, weight in EMOJI_SCORES.get(ch, {}).items():
    346:             scores[label] += weight
    347:     return {k: _clip(v) for k, v in scores.items()}
    348: 
    349: 
    350: def base_tone_scores(
    351:     text: str,
    352:     emo: Optional[Dict[str, float]] = None,
    353:     tox: Optional[Dict[str, float]] = None,
    354:     beh: Optional[Dict[str, float]] = None,
    355:     flags: Optional[Sequence[str]] = None,
```

## Q74. `backend/tones.py` — line 350

**Question (backend/tones.py:350):** Describe how base_tone_scores fuses model emotions, flags, context booleans, lexicon and emoji.

**Answer:** It initializes a defaultdict scores and defines helper e(k) to read emotion probabilities. It maps emotion scores to rich priors with max/weighted combinations: love/caring -> affectionate, sadness -> vulnerable/hurt, anger/annoyance/disapproval -> frustrated/annoyed/defensive/critical/hostile, remorse -> apologetic/accountable, neutral -> neutral. All-caps with negative affect/flag adds hostile/contemptuous/frustrated. Hard flags add evidence (toxic/insult -> hostile+contemptuous; threat/identity_hate -> threatening+hostile 0.85; manipulation -> manipulative/guilt_tripping; etc.); soft flags add stonewalling/critical/pressuring; context booleans add playful/supportive/reassuring/boundary. Then lexicon/emoji scores are added via _add, neutral handling, and values below 0.05 are stripped and clipped.

**Syntax / language note:** Nested local function `def e(k): return float(emo.get(k,0.0) or 0.0)`; `_merge(s,label,value)` for max-style updates; defaultdict; `**` none; set membership `flags & {...}`; list comprehension for letters; ternary expressions.

**Code excerpt — `backend/tones.py` lines 325–374 (target line 350 marked `>>`):**

```python
    325: 
    326: 
    327: def _add(scores: Dict[str, float], label: str, value: float) -> None:
    328:     scores[label] = _clip(scores.get(label, 0.0) + value)
    329: 
    330: 
    331: def _lexicon_scores(text: str) -> Dict[str, float]:
    332:     scores: Dict[str, float] = defaultdict(float)
    333:     if not text:
    334:         return scores
    335:     for label, patterns in LEXICON.items():
    336:         total = 0.0
    337:         for rx, weight in patterns:
    338:             matches = rx.findall(text)
    339:             if matches:
    340:                 # a repeated marker counts slightly more, capped
    341:                 total += weight * (1.0 + 0.25 * (min(len(matches), 3) - 1))
    342:         if total:
    343:             scores[label] += total
    344:     for ch in _iter_emoji_chars(text):
    345:         for label, weight in EMOJI_SCORES.get(ch, {}).items():
    346:             scores[label] += weight
    347:     return {k: _clip(v) for k, v in scores.items()}
    348: 
    349: 
>>  350: def base_tone_scores(
    351:     text: str,
    352:     emo: Optional[Dict[str, float]] = None,
    353:     tox: Optional[Dict[str, float]] = None,
    354:     beh: Optional[Dict[str, float]] = None,
    355:     flags: Optional[Sequence[str]] = None,
    356:     soft_flags: Optional[Sequence[str]] = None,
    357:     impolite: Optional[float] = None,
    358:     is_playful: bool = False,
    359:     is_positive: bool = False,
    360:     is_boundary: bool = False,
    361: ) -> Dict[str, float]:
    362:     """Combine model signals, flags, slang lexicon and emoji into rich tone scores."""
    363:     emo = emo or {}
    364:     tox = tox or {}
    365:     beh = beh or {}
    366:     flags = set(flags or [])
    367:     soft_flags = set(soft_flags or [])
    368:     s: Dict[str, float] = defaultdict(float)
    369: 
    370:     def e(k: str) -> float:
    371:         return float(emo.get(k, 0.0) or 0.0)
    372: 
    373:     # ---- model-driven priors
    374:     _merge(s, "affectionate", max(e("love"), e("caring") * 0.8, e("desire") * 0.6))
```

## Q75. `backend/tones.py` — line 506

**Question (backend/tones.py:506):** What does apply_context do with the previous turns and history?

**Answer:** apply_context copies scores and if history is empty returns unchanged. It identifies prev_any (last analysed message) and prev_other (most recent message from the other speaker, handling same-speaker consecutive turns). It reads previous tones, flags, text, and then applies contextual disambiguation rules: emoji meanings (😭/💀 as laughing vs mockery), banter with warm context, terse replies to long/vulnerable messages, bare sorry, minimizing phrases, responding to hostility, continuing conflict, slang 'you're/we're cooked', repairs, etc. Each rule mutates scores via local add/damp and appends human-readable notes and info fields (prev ids/tone, notes); returns filtered clipped scores, notes, info.

**Syntax / language note:** Local closures `add`/`damp` capture `s`; `history[-1]` negative index; reversed iteration with early break; `text_s` string checks like `'😭' in text_s`; `info['notes'] = list(notes)`.

**Code excerpt — `backend/tones.py` lines 481–530 (target line 506 marked `>>`):**

```python
    481:     # neutral is represented for calm text.
    482:     friction = max((s.get(t, 0.0) for t in FRICTION_TONES), default=0.0)
    483:     warm = max((s.get(t, 0.0) for t in WARM_TONES), default=0.0)
    484:     emotional = max((s.get(t, 0.0) for t in SOFT_EMOTIONAL_TONES), default=0.0)
    485:     if e("neutral") >= 0.6 and friction < 0.35 and warm < 0.35 and emotional < 0.35:
    486:         _merge(s, "neutral", e("neutral"))
    487:         _merge(s, "matter_of_fact", e("neutral") * 0.7)
    488: 
    489:     # Strip tiny noise values; cap.
    490:     return {k: round(_clip(v), 4) for k, v in s.items() if v >= 0.05}
    491: 
    492: 
    493: # --------------------------------------------------------------------------- context
    494: def _top(scores: Dict[str, float], k: int = 3) -> List[Tuple[str, float]]:
    495:     return sorted(((lbl, float(v)) for lbl, v in scores.items() if v > 0), key=lambda kv: kv[1], reverse=True)[:k]
    496: 
    497: 
    498: def _dominant(scores: Dict[str, float], exclude: Iterable[str] = ()) -> Optional[str]:
    499:     ex = set(exclude)
    500:     for lbl, val in _top(scores, 12):
    501:         if lbl not in ex and val >= 0.2:
    502:             return lbl
    503:     return None
    504: 
    505: 
>>  506: def apply_context(
    507:     scores: Dict[str, float],
    508:     text: str,
    509:     history: Sequence[dict],
    510:     emo: Optional[Dict[str, float]] = None,
    511:     speaker: Optional[str] = None,
    512: ) -> Tuple[Dict[str, float], List[str], Dict[str, Any]]:
    513:     """Adjust a message's tone scores using earlier turns.
    514: 
    515:     `history` is the already-analysed messages (in order); each has at least
    516:     speaker, text, tone, tones (dict) and flagged. Returns (scores, notes, info).
    517:     """
    518:     emo = emo or {}
    519:     s = dict(scores)
    520:     notes: List[str] = []
    521:     info: Dict[str, Any] = {}
    522:     if not history:
    523:         return s, notes, info
    524: 
    525:     def add(label: str, amount: float) -> None:
    526:         s[label] = _clip(s.get(label, 0.0) + amount)
    527: 
    528:     def damp(label: str, factor: float) -> None:
    529:         if label in s:
    530:             s[label] = _clip(s[label] * factor)
```

## Q76. `backend/tones.py` — line 715

**Question (backend/tones.py:715):** How is tone_intensity computed?

**Answer:** tone_intensity combines the top tone score (0.55 weight), emotional arousal = max of anger/annoyance/joy/excitement/sadness/fear (0.35 weight), plus small boosts: 0.1 for exclamation or multi punctuation `[!?]{2,}|!{1,}`, 0.1 for >75% uppercase letters, and 0.08 for any emoji present in EMOJI_SCORES. The result is clipped to [0,1] and rounded to 3 decimals. It is stored as message['tone_intensity'] and used by the tone network and frontend meters.

**Syntax / language note:** regex search for punctuation; generator sum over `c.isupper()` / `c.isalpha()` guarded by max(1, ...); weighted sum; `round(_clip(...),3)`; `any(ch in EMOJI_SCORES for ch in text)`.

**Code excerpt — `backend/tones.py` lines 690–739 (target line 715 marked `>>`):**

```python
    690:     # ---- "we're cooked" style resignation vs "you're cooked" attack
    691:     if re.search(r"\byou(?:'re|\s+are|\s+ur)?\s+(?:so\s+|lowkey\s+|highkey\s+)?cooked\b", text_s, re.I):
    692:         add("contemptuous", 0.25)
    693:         add("hostile", 0.2)
    694:         notes.append("slang_you_are_cooked")
    695:     elif re.search(r"\b(?:we'?re|im|i'?m)\s+(?:so\s+)?cooked\b", text_s, re.I):
    696:         add("frustrated", 0.25)
    697:         damp("hostile", 0.5)
    698:         notes.append("slang_we_are_cooked")
    699: 
    700:     # ---- rhetorical "not my problem" / minimising someone's pain
    701:     if re.search(r"\b(?:we all get hurt|everyone gets hurt|that'?s life|it'?s not that deep|not that deep|you'?re too sensitive|you'?re overreacting)\b", text_s, re.I):
    702:         add("dismissive", 0.25)
    703:         add("condescending", 0.18)
    704:         damp("supportive", 0.6)
    705:         notes.append("minimizing_phrase")
    706: 
    707:     info["prev_message_id"] = prev_any.get("id")
    708:     info["prev_other_id"] = prev_other.get("id")
    709:     info["prev_other_tone"] = prev_other.get("tone")
    710:     info["notes"] = list(notes)
    711:     return {k: round(_clip(v), 4) for k, v in s.items() if v >= 0.05}, notes, info
    712: 
    713: 
    714: # --------------------------------------------------------------------------- helpers
>>  715: def tone_intensity(scores: Dict[str, float], text: str = "", emo: Optional[Dict[str, float]] = None) -> float:
    716:     emo = emo or {}
    717:     arousal = max(
    718:         emo.get("anger", 0.0), emo.get("annoyance", 0.0), emo.get("joy", 0.0),
    719:         emo.get("excitement", 0.0), emo.get("sadness", 0.0), emo.get("fear", 0.0),
    720:     )
    721:     top = max(scores.values(), default=0.0)
    722:     punct = 0.1 if re.search(r"[!?]{2,}|!{1,}", text or "") else 0.0
    723:     upper = 0.1 if (any(c.isalpha() for c in (text or "")) and sum(c.isupper() for c in (text or "") if c.isalpha()) / max(1, sum(c.isalpha() for c in (text or ""))) > 0.75) else 0.0
    724:     emoji_boost = 0.08 if any(ch in EMOJI_SCORES for ch in (text or "")) else 0.0
    725:     return round(_clip(0.55 * top + 0.35 * arousal + punct + upper + emoji_boost), 3)
    726: 
    727: 
    728: def top_tones(
    729:     scores: Dict[str, float],
    730:     k: int = 5,
    731:     minimum: float = 0.15,
    732:     details: Optional[Dict[str, dict]] = None,
    733: ) -> List[dict]:
    734:     items = sorted(((lbl, val) for lbl, val in scores.items() if val >= minimum), key=lambda kv: kv[1], reverse=True)[:k]
    735:     out: List[dict] = []
    736:     for lbl, val in items:
    737:         canonical, cluster, valence = TONE_META.get(lbl, ("neutral", "neutral", 0.0))
    738:         info = TONE_INFO.get(lbl, {})
    739:         entry = {
```

## Q77. `backend/tones.py` — line 728

**Question (backend/tones.py:728):** What does top_tones return for a message and how does it enrich entries?

**Answer:** It filters scores >= minimum (default 0.15), sorts descending, takes up to k (default 5, classifier calls k=6, minimum=0.12). For each label it looks up TONE_META for canonical/cluster/valence and TONE_INFO for icon/description, returning a dict with label, rounded score, canonical, cluster, valence, icon, description, and optionally `why` and `evidence` from validation details passed in. This list is stored in message['tones'] and shown by ToneIndicator/LLM prompt.

**Syntax / language note:** sorted with key lambda over filtered generator; list slicing `[:k]`; `.get(lbl, default)`; conditional `if details and lbl in details`; dict literal with optional keys.

**Code excerpt — `backend/tones.py` lines 703–752 (target line 728 marked `>>`):**

```python
    703:         add("condescending", 0.18)
    704:         damp("supportive", 0.6)
    705:         notes.append("minimizing_phrase")
    706: 
    707:     info["prev_message_id"] = prev_any.get("id")
    708:     info["prev_other_id"] = prev_other.get("id")
    709:     info["prev_other_tone"] = prev_other.get("tone")
    710:     info["notes"] = list(notes)
    711:     return {k: round(_clip(v), 4) for k, v in s.items() if v >= 0.05}, notes, info
    712: 
    713: 
    714: # --------------------------------------------------------------------------- helpers
    715: def tone_intensity(scores: Dict[str, float], text: str = "", emo: Optional[Dict[str, float]] = None) -> float:
    716:     emo = emo or {}
    717:     arousal = max(
    718:         emo.get("anger", 0.0), emo.get("annoyance", 0.0), emo.get("joy", 0.0),
    719:         emo.get("excitement", 0.0), emo.get("sadness", 0.0), emo.get("fear", 0.0),
    720:     )
    721:     top = max(scores.values(), default=0.0)
    722:     punct = 0.1 if re.search(r"[!?]{2,}|!{1,}", text or "") else 0.0
    723:     upper = 0.1 if (any(c.isalpha() for c in (text or "")) and sum(c.isupper() for c in (text or "") if c.isalpha()) / max(1, sum(c.isalpha() for c in (text or ""))) > 0.75) else 0.0
    724:     emoji_boost = 0.08 if any(ch in EMOJI_SCORES for ch in (text or "")) else 0.0
    725:     return round(_clip(0.55 * top + 0.35 * arousal + punct + upper + emoji_boost), 3)
    726: 
    727: 
>>  728: def top_tones(
    729:     scores: Dict[str, float],
    730:     k: int = 5,
    731:     minimum: float = 0.15,
    732:     details: Optional[Dict[str, dict]] = None,
    733: ) -> List[dict]:
    734:     items = sorted(((lbl, val) for lbl, val in scores.items() if val >= minimum), key=lambda kv: kv[1], reverse=True)[:k]
    735:     out: List[dict] = []
    736:     for lbl, val in items:
    737:         canonical, cluster, valence = TONE_META.get(lbl, ("neutral", "neutral", 0.0))
    738:         info = TONE_INFO.get(lbl, {})
    739:         entry = {
    740:             "label": lbl,
    741:             "score": round(float(val), 3),
    742:             "canonical": canonical,
    743:             "cluster": cluster,
    744:             "valence": valence,
    745:             "icon": info.get("icon", "●"),
    746:             "description": info.get("description", ""),
    747:         }
    748:         if details and lbl in details:
    749:             d = details[lbl]
    750:             entry["why"] = d.get("why", "")
    751:             entry["evidence"] = d.get("evidence", [])
    752:         out.append(entry)
```

## Q78. `backend/tones.py` — line 893

**Question (backend/tones.py:893):** How does _tone_evidence justify a rich tone label and build its 'why' explanation?

**Answer:** It gathers evidence for a candidate label from multiple sources: matching lexicon pattern snippet via _lexicon_snippet, emoji via _emoji_for, emotion support from EMO_TONE_SUPPORT, flag support from FLAG_TONE_SUPPORT, soft flag support from SOFT_TONE_SUPPORT, context note support from CONTEXT_TONE_SUPPORT, and canonical support rules (boundary/playful/positive/frustrated etc.). It marks serious tones as requiring direct textual/flag evidence rather than emotion alone, and returns structured evidence plus a readable why string used in validation details and UI.

**Syntax / language note:** Multiple module-level support dicts mapping label -> set; set intersections `set(flags) & SUPPORT.get(label,set())`; helper lookups; tuple returns; string joining with separators.

**Code excerpt — `backend/tones.py` lines 868–917 (target line 893 marked `>>`):**

```python
    868: 
    869: 
    870: def _lexicon_snippet(label: str, text: str) -> Optional[str]:
    871:     if not text:
    872:         return None
    873:     for rx, _weight in LEXICON.get(label, []):
    874:         m = rx.search(text)
    875:         if not m:
    876:             continue
    877:         frag = re.sub(r"\s+", " ", m.group(0)).strip()
    878:         frag = frag.strip("^$")
    879:         if frag:
    880:             return frag[:48]
    881:     return None
    882: 
    883: 
    884: def _emoji_for(label: str, text: str) -> Optional[str]:
    885:     if not text:
    886:         return None
    887:     for ch in _iter_emoji_chars(text):
    888:         if label in EMOJI_SCORES.get(ch, {}):
    889:             return ch
    890:     return None
    891: 
    892: 
>>  893: def _tone_evidence(
    894:     label: str,
    895:     text: str,
    896:     emo: Dict[str, float],
    897:     flags: Sequence[str],
    898:     soft_flags: Sequence[str],
    899:     notes: Sequence[str],
    900:     is_playful: bool,
    901:     is_positive: bool,
    902:     is_boundary: bool,
    903: ) -> Tuple[bool, str, List[str], str]:
    904:     """Return (supported, why, evidence, drop_reason) for one tone label."""
    905:     if label in ("neutral", "matter_of_fact"):
    906:         ev = []
    907:         snip = _lexicon_snippet(label, text)
    908:         if snip:
    909:             ev.append(f"plain wording “{snip}”")
    910:         why = "Plain, low-charge wording with no strong emotional cue."
    911:         return True, why, ev, ""
    912: 
    913:     flag_set = set(flags or [])
    914:     soft_set = set(soft_flags or [])
    915:     note_set = set(notes or [])
    916: 
    917:     # Warm/playful tones cannot survive on a message that is explicitly
```

## Q79. `backend/tones.py` — line 1018

**Question (backend/tones.py:1018):** What does validate_tone_scores do to prevent hallucinated tone labels?

**Answer:** It takes adjusted scores, text, emotions, hard/soft flags, notes, and context booleans. For every rich label it calls _tone_evidence to collect support; unsupported labels are dropped into a `dropped` list with label and reason, while supported ones remain. Serious tones (hostile, manipulative, gaslighting, controlling, etc.) require flag/text/context evidence, not just emotion probabilities; warm tones need emotion or context support. It returns validated scores, a validation dict with dropped entries and per-label details/why, used by the classifier output and UI 'filtered tones' section.

**Syntax / language note:** Dict comprehension iterating scores.items(); sorting by value; lists of dicts; evidence helper returning (supported, why, evidence); no mutation of inputs (builds new dicts).

**Code excerpt — `backend/tones.py` lines 993–1042 (target line 1018 marked `>>`):**

```python
    993:             why = "Supported by " + ", ".join(evidence[:3]) + "."
    994:             return True, why, evidence, ""
    995:         strong_emo = []
    996:         if emo:
    997:             for k, v in sorted(emo.items(), key=lambda kv: kv[1], reverse=True):
    998:                 if k in soft_emo and float(v) >= 0.45:
    999:                     strong_emo.append((k, float(v)))
   1000:                     break
   1001:         if strong_emo:
   1002:             why = f"Supported by a strong {strong_emo[0][0]} emotional signal ({strong_emo[0][1]:.2f})."
   1003:             return True, why, evidence, ""
   1004:         return False, "", [], "No warm wording, emoji, or strong positive signal supports this tone"
   1005: 
   1006:     # Soft/emotional/frustration tones may rely on direct cues or emotion.
   1007:     if direct or emotional:
   1008:         why = "Supported by " + ", ".join(evidence[:3]) + "."
   1009:         return True, why, evidence, ""
   1010: 
   1011:     if label in ("apologetic", "accountable", "vulnerable", "hurt", "anxious",
   1012:                  "frustrated", "annoyed", "defensive", "disappointed"):
   1013:         return False, "", [], "No matching wording, emoji, flag, or emotional signal for this tone"
   1014: 
   1015:     return False, "", [], "No supporting evidence for this tone"
   1016: 
   1017: 
>> 1018: def validate_tone_scores(
   1019:     scores: Dict[str, float],
   1020:     text: str,
   1021:     emo: Optional[Dict[str, float]] = None,
   1022:     flags: Optional[Sequence[str]] = None,
   1023:     soft_flags: Optional[Sequence[str]] = None,
   1024:     context_notes: Optional[Sequence[str]] = None,
   1025:     is_playful: bool = False,
   1026:     is_positive: bool = False,
   1027:     is_boundary: bool = False,
   1028: ) -> Tuple[Dict[str, float], Dict[str, Any]]:
   1029:     """Post-flagging validation layer.
   1030: 
   1031:     Every tone score must be backed by concrete evidence in the message text,
   1032:     an emoji, a classifier flag, a context note, or a matching emotion signal.
   1033:     Unsupported tones are dropped instead of leaking into the canonical tone,
   1034:     tone chips, prompt hints or tone network.
   1035:     """
   1036:     emo = emo or {}
   1037:     flags = list(flags or [])
   1038:     soft_flags = list(soft_flags or [])
   1039:     notes = list(context_notes or [])
   1040:     validated: Dict[str, float] = {}
   1041:     details: Dict[str, Any] = {}
   1042:     dropped: List[dict] = []
```

## Q80. `backend/tones.py` — line 1083

**Question (backend/tones.py:1083):** How does validate_canonical_tone adjust a canonical tone that lacks evidence?

**Answer:** It defines a `supported(tone)` predicate checking whether that canonical label has backing rich tones, flags, or emotion/context signals (for example manipulative requires manipulative/gaslighting/pressuring/controlling or 'unreasonable demand', hostile requires hostile/contemptuous/threatening or hostile flags, boundary requires boundary/assertive or is_boundary, frustrated requires frustrated/annoyed/defensive/disappointed or emotion >=0.35). If the chosen tone is supported it returns (tone, None). Otherwise it gathers alternative candidate canonicals from scores >=0.25 and fallbacks, picks highest by a rank ordering, avoiding the same tone, and returns new_tone plus an adjustment message recorded in tone_validation['canonical_adjustment'].

**Syntax / language note:** Nested function `def supported(tone): return ...` with chained `or`; `has_any` helper; rank dict; set comprehension over scores; `max(candidates, key=lambda c: rank.get(c,0))`.

**Code excerpt — `backend/tones.py` lines 1058–1107 (target line 1083 marked `>>`):**

```python
   1058:         canonical, cluster, valence = TONE_META[label]
   1059:         info = TONE_INFO.get(label, {"icon": "●", "description": ""})
   1060:         validated[label] = score
   1061:         details[label] = {
   1062:             "label": label,
   1063:             "score": score,
   1064:             "canonical": canonical,
   1065:             "cluster": cluster,
   1066:             "valence": valence,
   1067:             "icon": info.get("icon", "●"),
   1068:             "description": info.get("description", ""),
   1069:             "why": why,
   1070:             "evidence": evidence,
   1071:         }
   1072:         kept.append({"label": label, "score": round(score, 3), "why": why})
   1073: 
   1074:     validation = {
   1075:         "all_valid": not dropped,
   1076:         "kept": kept,
   1077:         "dropped": dropped,
   1078:         "details": details,
   1079:     }
   1080:     return validated, validation
   1081: 
   1082: 
>> 1083: def validate_canonical_tone(
   1084:     tone: str,
   1085:     validated_scores: Dict[str, float],
   1086:     flags: Optional[Sequence[str]] = None,
   1087:     soft_flags: Optional[Sequence[str]] = None,
   1088:     emo: Optional[Dict[str, float]] = None,
   1089:     is_playful: bool = False,
   1090:     is_positive: bool = False,
   1091:     is_boundary: bool = False,
   1092: ) -> Tuple[str, Optional[str]]:
   1093:     """Confirm the canonical tone is backed by validated rich-tone/flag evidence.
   1094: 
   1095:     Returns (tone, adjustment_note). If the assigned canonical tone has no
   1096:     surviving evidence, it falls back to the best supported canonical tone.
   1097:     """
   1098:     scores = validated_scores or {}
   1099:     flags = set(flags or [])
   1100:     soft = set(soft_flags or [])
   1101:     emo = emo or {}
   1102: 
   1103:     def has_any(*labels: str, thresh: float = 0.25) -> bool:
   1104:         return any(float(scores.get(lbl, 0.0) or 0.0) >= thresh for lbl in labels)
   1105: 
   1106:     def supported(canon: str) -> bool:
   1107:         if canon == "neutral":
```

## Q81. `backend/tones.py` — line 1188

**Question (backend/tones.py:1188):** Explain _relation(prev, cur): how tone transitions become named relations with strengths.

**Answer:** It first derives booleans for friction/soft/warm tones and whether same speaker. For same-speaker consecutive messages it returns escalation/conflict_exchange/mood_shift/affinity/shared_vulnerability/continuation with strengths. For cross-speaker it applies ordered rules: repair after conflict (repair_attempt 0.8 if apology/accountability/support, deescalation 0.6); vulnerability -> supportive_response 0.75 or attack_on_vulnerability 0.85 (dismissive/hostile/critical rich tone) or escalation 0.65; boundary pushback 0.75/0.7; apology followed by manipulation/dismissal -> guilt_shift 0.75; affection after conflict -> affection_after_conflict 0.6; terse reply to intense/soft -> stonewalling 0.7; friction->friction -> escalation/provocation/conflict_exchange; warm->friction escalation/mood_shift; friction->warm deescalation/mood_shift; warm->warm banter/affinity; soft->soft shared_vulnerability; default response 0.35. Returns (relation, strength).

**Syntax / language note:** Tuple return `Tuple[str,float]`; set intersections and booleans; sequential if/return chain; helper `_tone_rank(tone)`; local `_rich_set(m)` normalizes tones/tone_scores; string fallback `cur.get('tone','neutral')`.

**Code excerpt — `backend/tones.py` lines 1163–1212 (target line 1188 marked `>>`):**

```python
   1163: ESCALATION_RELATIONS = {"escalation", "provocation", "attack_on_vulnerability", "boundary_pushback", "guilt_shift"}
   1164: REPAIR_RELATIONS = {"repair_attempt", "deescalation", "supportive_response"}
   1165: 
   1166: 
   1167: def _tone_rank(tone: str) -> int:
   1168:     order = {
   1169:         "neutral": 0, "positive": 0, "playful": 0,
   1170:         "boundary": 1, "frustrated": 2, "critical": 3,
   1171:         "dismissive": 3, "pressuring": 3, "manipulative": 4, "hostile": 5,
   1172:     }
   1173:     return order.get(tone, 0)
   1174: 
   1175: 
   1176: def _rich_set(m: dict) -> set:
   1177:     scores = m.get("tone_scores")
   1178:     if isinstance(scores, dict) and scores:
   1179:         return set(scores.keys())
   1180:     raw = m.get("tones")
   1181:     if isinstance(raw, dict):
   1182:         return set(raw.keys())
   1183:     if isinstance(raw, list):
   1184:         return {x.get("label") for x in raw if isinstance(x, dict) and x.get("label")}
   1185:     return set()
   1186: 
   1187: 
>> 1188: def _relation(prev: dict, cur: dict) -> Tuple[str, float]:
   1189:     """Name the tone connection between two consecutive/reply messages."""
   1190:     pt, ct = prev.get("tone", "neutral"), cur.get("tone", "neutral")
   1191:     p_rich = _rich_set(prev)
   1192:     c_rich = _rich_set(cur)
   1193:     p_flag, c_flag = bool(prev.get("flagged")), bool(cur.get("flagged"))
   1194:     prev_friction = pt in ("hostile", "manipulative", "dismissive", "critical", "frustrated", "pressuring") or p_flag
   1195:     cur_friction = ct in ("hostile", "manipulative", "dismissive", "critical", "frustrated", "pressuring") or c_flag
   1196:     prev_soft = bool(p_rich & SOFT_EMOTIONAL_TONES)
   1197:     cur_soft = bool(c_rich & SOFT_EMOTIONAL_TONES)
   1198:     prev_warm = pt in ("positive", "playful") or bool(p_rich & WARM_TONES)
   1199:     cur_warm = ct in ("positive", "playful") or bool(c_rich & WARM_TONES)
   1200:     same_speaker = prev.get("speaker") == cur.get("speaker")
   1201: 
   1202:     # Consecutive messages from the same speaker are a continuation/escalation
   1203:     # of their own turn, not a cross-speaker attack/repair dynamic.
   1204:     if same_speaker:
   1205:         if prev_friction and cur_friction:
   1206:             if _tone_rank(ct) > _tone_rank(pt):
   1207:                 return "escalation", 0.6
   1208:             return "conflict_exchange", 0.45
   1209:         if prev_friction and not cur_friction:
   1210:             return "mood_shift", 0.35
   1211:         if cur_friction and not prev_friction:
   1212:             return "mood_shift", 0.4
```

## Q82. `backend/tones.py` — line 1269

**Question (backend/tones.py:1269):** What does build_tone_network produce from analysed messages?

**Answer:** It builds nodes (id, speaker, canonical tone, top rich tone label, icon, cluster, tones, intensity, flagged, severity, reactive, reply_to) and edges. For each message after the first it adds a 'sequence' edge from previous message and optionally a 'reply' edge to reply_to if different, each labeled by _relation with strength. It computes escalation_chains as contiguous runs of escalation relations (length >=3 for flush, or final run >=2) with ids, start/end tone, peak severity, relations; repair_arcs; speaker_profiles with message counts, tone/rich/cluster counters, flagged count, avg intensity, dominant tones; transitions list; relation_counts; dynamic category (dismissal_of_vulnerability, repair_or_deescalation, conflict_escalation, warm_banter, neutral_exchange); and a readable summary string.

**Syntax / language note:** collections.Counter; nested function flush_run using `nonlocal`; `defaultdict`/setdefault profile accumulation; sorting/slicing top transitions; dict comprehension for speaker_profiles; list comprehension for repair_arcs; f-string summary.

**Code excerpt — `backend/tones.py` lines 1244–1293 (target line 1269 marked `>>`):**

```python
   1244:     if (prev_soft or prev.get("intensity", 0) >= 0.65) and (c_rich & {"stonewalling", "dismissive"} or ct in ("dismissive", "neutral")):
   1245:         if ct == "dismissive" or "stonewalling" in c_rich:
   1246:             return "stonewalling", 0.7
   1247:     # escalation / provocation
   1248:     if prev_friction and cur_friction:
   1249:         if _tone_rank(ct) > _tone_rank(pt) or (c_flag and not p_flag):
   1250:             return "escalation", 0.8
   1251:         if ct in ("hostile", "manipulative") and pt in ("hostile", "manipulative"):
   1252:             return "provocation", 0.75
   1253:         return "conflict_exchange", 0.55
   1254:     if prev_warm and cur_friction:
   1255:         if ct in ("hostile", "critical", "dismissive", "manipulative") or c_flag:
   1256:             return "escalation", 0.7
   1257:         return "mood_shift", 0.45
   1258:     if prev_friction and cur_warm:
   1259:         return "deescalation" if ct != "playful" else "mood_shift", 0.5
   1260:     if prev_warm and cur_warm:
   1261:         if "playful" in (pt, ct) or p_rich & {"playful", "teasing", "flirty"} or c_rich & {"playful", "teasing", "flirty"}:
   1262:             return "banter", 0.55
   1263:         return "affinity", 0.5
   1264:     if prev_soft and cur_soft:
   1265:         return "shared_vulnerability", 0.55
   1266:     return "response", 0.35
   1267: 
   1268: 
>> 1269: def build_tone_network(messages: Sequence[dict]) -> dict:
   1270:     """Build the tone graph, chains and speaker profiles from analysed messages."""
   1271:     nodes: List[dict] = []
   1272:     by_id: Dict[int, dict] = {}
   1273:     for m in messages:
   1274:         rich = m.get("tones") or []
   1275:         top_rich = rich[0] if isinstance(rich, list) and rich and isinstance(rich[0], dict) else {}
   1276:         top_label = top_rich.get("label") or next(
   1277:             (k for k, _ in sorted((m.get("tone_scores") or {}).items(), key=lambda kv: kv[1], reverse=True)),
   1278:             m.get("tone", "neutral"),
   1279:         )
   1280:         top_info = TONE_INFO.get(top_label, {})
   1281:         top_meta = TONE_META.get(top_label, (m.get("tone", "neutral"), "neutral", 0.0))
   1282:         node = {
   1283:             "id": m.get("id"),
   1284:             "speaker": m.get("speaker"),
   1285:             "tone": m.get("tone", "neutral"),
   1286:             "top_tone": top_label,
   1287:             "icon": top_rich.get("icon") or top_info.get("icon", "●"),
   1288:             "cluster": top_meta[1],
   1289:             "tones": m.get("tones", []),
   1290:             "intensity": m.get("tone_intensity", 0.0),
   1291:             "flagged": bool(m.get("flagged")),
   1292:             "severity": m.get("severity", "none"),
   1293:             "reactive": bool(m.get("reactive")),
```

## Q83. `backend/timestamps.py` — line 57

**Question (backend/timestamps.py:57):** What date formats do the timestamp regexes support, and why lookbehinds/lookaheads?

**Answer:** _ISO_DATE matches YYYY-MM-DD / YYYY.MM.DD / YYYY/MM/DD with negative lookbehind (?<!\d) and lookahead (?!\d) so it doesn't match inside longer digit runs. _DMY_NAME matches day month [year], _MDY_NAME matches month day [year], with optional ordinal suffixes and month names; _NUMERIC_DATE matches DD/MM/YYYY or MM/DD/YYYY with 2- or 4-digit year. _WEEKDAY_TOKEN, _RELATIVE_TOKEN (today/yesterday), _TIME12 (AM/PM) and _TIME24 (HH:MM) complete the vocabulary. _find_date tries them in priority order and returns day ordinals.

**Syntax / language note:** re.compile raw patterns; named groups? no, capturing groups used via m.group(1); lookarounds `(?<!\d)`/`(?!\d)`; `{1,2}`/`{4}` quantifiers; alternation and optional groups; re.I.

**Code excerpt — `backend/timestamps.py` lines 32–81 (target line 57 marked `>>`):**

```python
     32:     "january": 1, "jan": 1,
     33:     "february": 2, "feb": 2,
     34:     "march": 3, "mar": 3,
     35:     "april": 4, "apr": 4,
     36:     "may": 5,
     37:     "june": 6, "jun": 6,
     38:     "july": 7, "jul": 7,
     39:     "august": 8, "aug": 8,
     40:     "september": 9, "sept": 9, "sep": 9,
     41:     "october": 10, "oct": 10,
     42:     "november": 11, "nov": 11,
     43:     "december": 12, "dec": 12,
     44: }
     45: 
     46: _MONTH_TOKEN = (
     47:     r"(?<![a-z])(january|jan|february|feb|march|mar|april|apr|may|june|jun|"
     48:     r"july|jul|august|aug|september|sept|sep|october|oct|november|nov|december|dec)"
     49:     r"\.?(?![a-z])"
     50: )
     51: _WEEKDAY_TOKEN = (
     52:     r"(?<![a-z])(?:monday|mon|tuesday|tues|tue|wednesday|weds|wed|thursday|thurs|thur|thu|"
     53:     r"friday|fri|saturday|sat|sunday|sun)\.?(?![a-z])"
     54: )
     55: _RELATIVE_TOKEN = r"(?<![a-z])(?:today|yesterday)(?![a-z])"
     56: 
>>   57: _ISO_DATE = re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
     58: _DMY_NAME = re.compile(
     59:     r"(?<![\d])(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH_TOKEN +
     60:     r"(?:,?\s*(\d{4}|\d{2}))?(?!\d)",
     61:     re.I,
     62: )
     63: _MDY_NAME = re.compile(
     64:     _MONTH_TOKEN + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?!\d)(?:,?\s*(\d{4}|\d{2}))?", re.I
     65: )
     66: _NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})(?!\d)")
     67: _WEEKDAY_SEARCH = re.compile(_WEEKDAY_TOKEN, re.I)
     68: _RELATIVE_SEARCH = re.compile(_RELATIVE_TOKEN, re.I)
     69: 
     70: # 12-hour time with AM/PM: 10:42 PM, 10.42 p.m., 9:05am
     71: _TIME12 = re.compile(
     72:     r"(?<![\d:])(1[0-2]|0?[1-9])\s*[:.]\s*([0-5]\d)\s*([ap])\.?\s*m\.?(?![a-z])",
     73:     re.I,
     74: )
     75: # 24-hour (or bare) clock time: 22:42, 09:05
     76: _TIME24 = re.compile(
     77:     r"(?<![\d:])(2[0-3]|[01]?\d)\s*:\s*([0-5]\d)(?!\d|\s*[ap]\.?\s*m\b)",
     78:     re.I,
     79: )
     80: 
     81: # Lines that are receipts or UI states, not conversation timestamps.
```

## Q84. `backend/timestamps.py` — line 71

**Question (backend/timestamps.py:71):** How does _TIME12 parse 12-hour times and what prevents it matching inside other numbers?

**Answer:** _TIME12 is compiled with re.compile(..., re.I) and matches hour 1-12 or 0?1-9, optional whitespace, separator ':' or '.', minutes 00-59, optional whitespace, am/pm with optional dots and letters, bounded by `(?<![\d:])` and `(?![a-z])`. _time_from_match converts hour/minute/AM-PM into a minute value. The guard avoids matching '110:42' or digits embedded in words. _TIME24 separately matches 00-23 ':' 00-59 but excludes strings followed by am/pm via negative lookahead.

**Syntax / language note:** Raw regex string with re.I; `(?<!...)` negative lookbehind, `(?!...)` negative lookahead; capturing groups and alternation `(1[0-2]|0?[1-9])`; `[0-5]\d`; `\.?` and `\s*` optional pieces.

**Code excerpt — `backend/timestamps.py` lines 46–95 (target line 71 marked `>>`):**

```python
     46: _MONTH_TOKEN = (
     47:     r"(?<![a-z])(january|jan|february|feb|march|mar|april|apr|may|june|jun|"
     48:     r"july|jul|august|aug|september|sept|sep|october|oct|november|nov|december|dec)"
     49:     r"\.?(?![a-z])"
     50: )
     51: _WEEKDAY_TOKEN = (
     52:     r"(?<![a-z])(?:monday|mon|tuesday|tues|tue|wednesday|weds|wed|thursday|thurs|thur|thu|"
     53:     r"friday|fri|saturday|sat|sunday|sun)\.?(?![a-z])"
     54: )
     55: _RELATIVE_TOKEN = r"(?<![a-z])(?:today|yesterday)(?![a-z])"
     56: 
     57: _ISO_DATE = re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
     58: _DMY_NAME = re.compile(
     59:     r"(?<![\d])(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH_TOKEN +
     60:     r"(?:,?\s*(\d{4}|\d{2}))?(?!\d)",
     61:     re.I,
     62: )
     63: _MDY_NAME = re.compile(
     64:     _MONTH_TOKEN + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?!\d)(?:,?\s*(\d{4}|\d{2}))?", re.I
     65: )
     66: _NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})(?!\d)")
     67: _WEEKDAY_SEARCH = re.compile(_WEEKDAY_TOKEN, re.I)
     68: _RELATIVE_SEARCH = re.compile(_RELATIVE_TOKEN, re.I)
     69: 
     70: # 12-hour time with AM/PM: 10:42 PM, 10.42 p.m., 9:05am
>>   71: _TIME12 = re.compile(
     72:     r"(?<![\d:])(1[0-2]|0?[1-9])\s*[:.]\s*([0-5]\d)\s*([ap])\.?\s*m\.?(?![a-z])",
     73:     re.I,
     74: )
     75: # 24-hour (or bare) clock time: 22:42, 09:05
     76: _TIME24 = re.compile(
     77:     r"(?<![\d:])(2[0-3]|[01]?\d)\s*:\s*([0-5]\d)(?!\d|\s*[ap]\.?\s*m\b)",
     78:     re.I,
     79: )
     80: 
     81: # Lines that are receipts or UI states, not conversation timestamps.
     82: _RECEIPT_LIKE = re.compile(
     83:     r"^(?:read|seen|delivered|sent|edited|sending|failed|typing|online|last seen)\b",
     84:     re.I,
     85: )
     86: 
     87: _TRAIL_CLEAN = re.compile(r"[\s.,;:!|/\\\-–—()\[\]{}✓✔√vV]+$")
     88: _CONNECTOR_WORDS = {"at", "on", "of", "the", "around", "by"} | set(WEEKDAYS)
     89: 
     90: 
     91: # ---------- helpers ----------
     92: 
     93: def _as_lower(text: str) -> str:
     94:     return (text or "").lower()
     95: 
```

## Q85. `backend/timestamps.py` — line 97

**Question (backend/timestamps.py:97):** What cleanup does _prepare_text do before parsing a candidate timestamp?

**Answer:** It normalizes the text with unicodedata.normalize('NFKC'), replaces em/en dashes with '-' and curly apostrophe with straight quote, collapses whitespace with ' '.join(s.split()), strips leading decorative characters (spaces, pipes, bullets, brackets, etc.) with a regex, strips trailing decorative chars similarly, and removes trailing check marks/tick characters (single ✓/✔/√ or vv/vvv) plus whitespace. This makes OCR-garbled timestamps such as '| Today 10:42 PM ✓✓' parseable while preserving the time words.

**Syntax / language note:** unicodedata.normalize('NFKC', text); chained `.replace()`; `.split()`/`.join()`; regex anchors `^`/`$` with character classes; re.sub with raw strings.

**Code excerpt — `backend/timestamps.py` lines 72–121 (target line 97 marked `>>`):**

```python
     72:     r"(?<![\d:])(1[0-2]|0?[1-9])\s*[:.]\s*([0-5]\d)\s*([ap])\.?\s*m\.?(?![a-z])",
     73:     re.I,
     74: )
     75: # 24-hour (or bare) clock time: 22:42, 09:05
     76: _TIME24 = re.compile(
     77:     r"(?<![\d:])(2[0-3]|[01]?\d)\s*:\s*([0-5]\d)(?!\d|\s*[ap]\.?\s*m\b)",
     78:     re.I,
     79: )
     80: 
     81: # Lines that are receipts or UI states, not conversation timestamps.
     82: _RECEIPT_LIKE = re.compile(
     83:     r"^(?:read|seen|delivered|sent|edited|sending|failed|typing|online|last seen)\b",
     84:     re.I,
     85: )
     86: 
     87: _TRAIL_CLEAN = re.compile(r"[\s.,;:!|/\\\-–—()\[\]{}✓✔√vV]+$")
     88: _CONNECTOR_WORDS = {"at", "on", "of", "the", "around", "by"} | set(WEEKDAYS)
     89: 
     90: 
     91: # ---------- helpers ----------
     92: 
     93: def _as_lower(text: str) -> str:
     94:     return (text or "").lower()
     95: 
     96: 
>>   97: def _prepare_text(text: str) -> str:
     98:     """Normalize OCR whitespace and trim decorative punctuation/ticks."""
     99:     s = unicodedata.normalize("NFKC", text or "")
    100:     s = s.replace("—", "-").replace("–", "-").replace("’", "'")
    101:     s = " ".join(s.split())
    102:     s = re.sub(r"^[\s|•·,;:\-\[\](){}<>]+", "", s)
    103:     s = re.sub(r"[\s|•·,;:\-\[\](){}<>]+$", "", s)
    104:     s = re.sub(r"\s*(?:[✓✔√]+|[vV]{2,3})\s*$", "", s).strip()
    105:     return s
    106: 
    107: 
    108: def _year_value(raw: Optional[str]) -> Optional[int]:
    109:     if not raw:
    110:         return None
    111:     y = int(raw)
    112:     if len(raw) == 2:
    113:         return 2000 + y if y <= 69 else 1900 + y
    114:     return y
    115: 
    116: 
    117: def _day_ordinal(year: Optional[int], month: int, day: int) -> Optional[int]:
    118:     """Days relative to local today (Today = 0, Yesterday = -1)."""
    119:     today = date.today()
    120:     if year is None:
    121:         # A yearless date is assumed to be the most recent occurrence.
```

## Q86. `backend/timestamps.py` — line 117

**Question (backend/timestamps.py:117):** Explain how _day_ordinal resolves parsed dates relative to today.

**Answer:** It takes optional year, month, day and returns an integer day offset relative to date.today(). If a year is missing (e.g. '12 December'), it assumes the current year or adjusts by one year if the resulting date would be in the future (so Christmas dates near year end sort sensibly). It uses date(year, month, day) and subtracts today's date, returning (target - today).days, or None for invalid dates like Feb 30 (ValueError caught). _year_value maps 2-digit years <=69 to 2000+y else 1900+y.

**Syntax / language note:** datetime.date.today(); `date(y,m,d) - today` yields timedelta, `.days` int; try/except ValueError; conditional expression `2000 + y if y <= 69 else 1900 + y`.

**Code excerpt — `backend/timestamps.py` lines 92–141 (target line 117 marked `>>`):**

```python
     92: 
     93: def _as_lower(text: str) -> str:
     94:     return (text or "").lower()
     95: 
     96: 
     97: def _prepare_text(text: str) -> str:
     98:     """Normalize OCR whitespace and trim decorative punctuation/ticks."""
     99:     s = unicodedata.normalize("NFKC", text or "")
    100:     s = s.replace("—", "-").replace("–", "-").replace("’", "'")
    101:     s = " ".join(s.split())
    102:     s = re.sub(r"^[\s|•·,;:\-\[\](){}<>]+", "", s)
    103:     s = re.sub(r"[\s|•·,;:\-\[\](){}<>]+$", "", s)
    104:     s = re.sub(r"\s*(?:[✓✔√]+|[vV]{2,3})\s*$", "", s).strip()
    105:     return s
    106: 
    107: 
    108: def _year_value(raw: Optional[str]) -> Optional[int]:
    109:     if not raw:
    110:         return None
    111:     y = int(raw)
    112:     if len(raw) == 2:
    113:         return 2000 + y if y <= 69 else 1900 + y
    114:     return y
    115: 
    116: 
>>  117: def _day_ordinal(year: Optional[int], month: int, day: int) -> Optional[int]:
    118:     """Days relative to local today (Today = 0, Yesterday = -1)."""
    119:     today = date.today()
    120:     if year is None:
    121:         # A yearless date is assumed to be the most recent occurrence.
    122:         if (month, day) > (today.month, today.day):
    123:             year = today.year - 1
    124:         else:
    125:             year = today.year
    126:     try:
    127:         return date(year, month, day).toordinal() - today.toordinal()
    128:     except ValueError:
    129:         return None
    130: 
    131: 
    132: def _weekday_day(word: str) -> Optional[int]:
    133:     today = date.today()
    134:     wd = WEEKDAYS.get(word.lower().rstrip("."))
    135:     if wd is None:
    136:         return None
    137:     back = (today.weekday() - wd) % 7
    138:     return -back
    139: 
    140: 
    141: def _month_number(word: str) -> Optional[int]:
```

## Q87. `backend/timestamps.py` — line 145

**Question (backend/timestamps.py:145):** How does _find_date locate a date in OCR text?

**Answer:** It normalizes the text with _as_lower/_prepare_text-like cleanup and tries patterns in order: ISO date, day-month-name, month-day-name, numeric date, then weekday/today/yesterday. For each regex it extracts groups, validates month/day ranges (month 1-12, day 1-31 and month-day validity via _day_ordinal), and returns (day_ordinal, start, end) or None. The span start/end is used by _parse_pure_timestamp to blank out recognized date/time tokens and verify only connector words remain.

**Syntax / language note:** re.search on compiled patterns; `m.group(1)`, `int(...)`; try/except ValueError around date constructs; tuple returns; `match.start()/end()` positions.

**Code excerpt — `backend/timestamps.py` lines 120–169 (target line 145 marked `>>`):**

```python
    120:     if year is None:
    121:         # A yearless date is assumed to be the most recent occurrence.
    122:         if (month, day) > (today.month, today.day):
    123:             year = today.year - 1
    124:         else:
    125:             year = today.year
    126:     try:
    127:         return date(year, month, day).toordinal() - today.toordinal()
    128:     except ValueError:
    129:         return None
    130: 
    131: 
    132: def _weekday_day(word: str) -> Optional[int]:
    133:     today = date.today()
    134:     wd = WEEKDAYS.get(word.lower().rstrip("."))
    135:     if wd is None:
    136:         return None
    137:     back = (today.weekday() - wd) % 7
    138:     return -back
    139: 
    140: 
    141: def _month_number(word: str) -> Optional[int]:
    142:     return MONTHS.get(word.lower().rstrip("."))
    143: 
    144: 
>>  145: def _find_date(text: str) -> Optional[Tuple[int, int, int]]:
    146:     """Return (relative_day, start, end) for the first date expression in text."""
    147:     # ISO date first: 2026-12-12
    148:     m = _ISO_DATE.search(text)
    149:     if m:
    150:         day = _day_ordinal(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    151:         if day is not None:
    152:             return day, m.start(), m.end()
    153: 
    154:     # 12 December 2026 / 12 Dec
    155:     for m in _DMY_NAME.finditer(text):
    156:         mon = _month_number(m.group(2))
    157:         if mon is None:
    158:             continue
    159:         day = _day_ordinal(_year_value(m.group(3)), mon, int(m.group(1)))
    160:         if day is not None:
    161:             return day, m.start(), m.end()
    162: 
    163:     # December 12, 2026 / Dec 12
    164:     for m in _MDY_NAME.finditer(text):
    165:         mon = _month_number(m.group(1))
    166:         if mon is None:
    167:             continue
    168:         day = _day_ordinal(_year_value(m.group(3)), mon, int(m.group(2)))
    169:         if day is not None:
```

## Q88. `backend/timestamps.py` — line 232

**Question (backend/timestamps.py:232):** Summarize extract_timestamps: what OCR boxes become timestamp observations?

**Answer:** It returns [] for no boxes. It sorts nonempty boxes by (cy, x0), merges boxes whose centers are within 0.5*max(height) into visual rows (keeping running average cy and max height), skips rows in the status bar (cy < 6% height) or input bar (>95%), joins row box texts sorted by x0, normalizes, skips receipt-like rows via _RECEIPT_LIKE, and tries _parse_pure_timestamp (whole row timestamp/date) first; if not, for rows longer than 3 chars tries _trailing_time as weak fallback. Observations are deduplicated by (text.lower, day, minute, kind, strong) via an `add` helper that also stores _pos row order. Returns observations.

**Syntax / language note:** Nested `def add(obs,pos)` captures `seen` set and `observations`; sorting key tuple; `getattr(b,'text',None)`; default color; `row['boxes'].append(b)`; boolean conditions with ensure `row['cy']` average.

**Code excerpt — `backend/timestamps.py` lines 207–256 (target line 232 marked `>>`):**

```python
    207:     if has_ampm:
    208:         ampm = m.group(3).lower()
    209:         hour = hour % 12 + (12 if ampm == "p" else 0)
    210:     return hour * 60 + minute, m.end(), has_ampm
    211: 
    212: 
    213: def _find_time(text: str) -> Optional[Tuple[int, int, int]]:
    214:     """Return (minute_of_day, start, end) for the first clock time in text."""
    215:     m = _TIME12.search(text)
    216:     if m:
    217:         minute, end, _ = _time_from_match(m)
    218:         return minute, m.start(), end
    219:     m = _TIME24.search(text)
    220:     if m:
    221:         minute, end, _ = _time_from_match(m)
    222:         return minute, m.start(), end
    223:     return None
    224: 
    225: 
    226: def _tail_is_empty(tail: str) -> bool:
    227:     return tail.strip(" \t\r\n.,;:!|/\\-–—()[]{}✓✔√vV") == ""
    228: 
    229: 
    230: # ---------- public extraction ----------
    231: 
>>  232: def extract_timestamps(boxes: List[Any], width: int, height: int) -> List[Dict[str, Any]]:
    233:     """Collect timestamp observations from raw OCR boxes before chrome is dropped.
    234: 
    235:     Dates in the status bar (top 6% of the image) are ignored. Pure timestamp
    236:     labels ("Today 10:42 PM", "Yesterday", "12 December 2026", "10:42 PM") are
    237:     strong evidence. A clock time at the end of a message ("... see you at 9:30 PM")
    238:     is kept as a weak fallback used only when no strong timed label exists.
    239:     """
    240:     if not boxes:
    241:         return []
    242: 
    243:     # Group raw OCR boxes into visual rows the same way build_lines does.
    244:     ordered = sorted(
    245:         [b for b in boxes if getattr(b, "text", None)],
    246:         key=lambda b: (b.cy, b.x0),
    247:     )
    248:     rows: List[Dict[str, Any]] = []
    249:     for b in ordered:
    250:         b_h = getattr(b, "h", 0) or 1
    251:         if rows and abs(b.cy - rows[-1]["cy"]) < 0.5 * max(b_h, rows[-1]["h"]):
    252:             row = rows[-1]
    253:             row["boxes"].append(b)
    254:             # Keep the running row centre simple and stable.
    255:             row["cy"] = sum(x.cy for x in row["boxes"]) / len(row["boxes"])
    256:             row["h"] = max(row["h"], b_h)
```

## Q89. `backend/timestamps.py` — line 298

**Question (backend/timestamps.py:298):** What does _parse_pure_timestamp require to accept a full-row timestamp?

**Answer:** It rejects candidates over 80 chars, finds date_info and/or time_info; if neither exists returns None. It builds spans of matched tokens, rejects overlapping spans, blanks those spans in a char list, then lowercases and tokenizes the residual alphanumeric text. Every residual token must be in _CONNECTOR_WORDS ('at','on','of','the','around','by' plus weekdays); otherwise None. Depending on day/minute availability kind is 'datetime', 'date', or 'time'; returns dict with text, day, minute, kind and strong=True. This prevents ordinary messages containing a time from being treated as timestamp labels.

**Syntax / language note:** `list(candidate)` turns string into mutable chars; loop over spans replaces range; `.isalpha`; regex `[^a-z0-9]+` split; `any(tok not in set ...)`; conditional expression for kind; dict literal.

**Code excerpt — `backend/timestamps.py` lines 273–322 (target line 298 marked `>>`):**

```python
    273:         if row["cy"] < 0.06 * height or row["cy"] > 0.95 * height:
    274:             continue
    275:         text = " ".join(b.text for b in sorted(row["boxes"], key=lambda b: b.x0))
    276:         text = " ".join(text.split()).strip()
    277:         if not text:
    278:             continue
    279:         candidate = _prepare_text(text)
    280:         if not candidate or _RECEIPT_LIKE.match(candidate):
    281:             continue
    282: 
    283:         # 1) Whole row is a timestamp/date label.
    284:         pure = _parse_pure_timestamp(candidate)
    285:         if pure:
    286:             add(pure, pos)
    287:             continue
    288: 
    289:         # 2) Weak fallback: time at the end of a message row (common in bubbles).
    290:         if len(candidate) > 3:
    291:             trailing = _trailing_time(candidate)
    292:             if trailing:
    293:                 add(trailing, pos)
    294: 
    295:     return observations
    296: 
    297: 
>>  298: def _parse_pure_timestamp(candidate: str) -> Optional[Dict[str, Any]]:
    299:     if len(candidate) > 80:
    300:         return None
    301:     date_info = _find_date(candidate)
    302:     time_info = _find_time(candidate)
    303:     if not date_info and not time_info:
    304:         return None
    305: 
    306:     # Everything except the date/time tokens must be a harmless connector.
    307:     spans = []
    308:     if date_info:
    309:         spans.append((date_info[1], date_info[2]))
    310:     if time_info:
    311:         spans.append((time_info[1], time_info[2]))
    312:     spans.sort()
    313:     if len(spans) == 2 and spans[1][0] < spans[0][1]:
    314:         return None
    315:     chars = list(candidate)
    316:     for start, end in spans:
    317:         for i in range(start, min(end, len(chars))):
    318:             chars[i] = " "
    319:     residual = re.sub(r"[^a-z0-9]+", " ", "".join(chars).lower()).split()
    320:     if any(tok not in _CONNECTOR_WORDS for tok in residual):
    321:         return None
    322: 
```

## Q90. `backend/timestamps.py` — line 438

**Question (backend/timestamps.py:438):** Explain plan_order's modes and why tied timestamps trigger manual ordering.

**Answer:** It validates mode in {'auto','manual'}, summarizes each image via summarize_timestamps (start/end keys computed as day*1440+minute), and builds public infos (excluding private _start_key/_end_key). For <=1 image it returns method 'manual' or 'single' with no reordering. In manual mode it accepts upload order. In auto mode it requires every image to have a timestamp and all (start_key,end_key) pairs distinct; otherwise it returns {'method':'manual_required','needs_order':True,'order':None}. When valid it sorts by (start_key,end_key,index) and returns order of original 1-based indices with method 'timestamps'; `reordered` is True if order differs from upload indices.

**Syntax / language note:** Nested `def result(method, needs_order, order)` returns dict; list comprehensions filtering keys not startswith('_'); `all(...)`; set(keys) length comparison; sorted key tuple; bool comparison of index lists.

**Code excerpt — `backend/timestamps.py` lines 413–462 (target line 438 marked `>>`):**

```python
    413: 
    414:     keyed = [(key(t), idx, t) for idx, t in enumerate(items)]
    415:     start_key, _, start_obs = min(keyed, key=lambda x: (x[0], x[1]))
    416:     timed = [x for x in keyed if x[2].get("minute") is not None]
    417:     if timed:
    418:         end_key, _, end_obs = max(timed, key=lambda x: (x[0], x[1]))
    419:     else:
    420:         end_key, _, end_obs = max(keyed, key=lambda x: (x[0], x[1]))
    421: 
    422:     labels = []
    423:     for t in items:
    424:         label = t.get("text")
    425:         if label and label not in labels:
    426:             labels.append(label)
    427: 
    428:     return {
    429:         "detected": True,
    430:         "labels": labels[:8],
    431:         "start": start_obs.get("text"),
    432:         "end": end_obs.get("text"),
    433:         "start_key": start_key,
    434:         "end_key": end_key,
    435:     }
    436: 
    437: 
>>  438: def plan_order(images: List[Dict[str, Any]], mode: str = "auto") -> Dict[str, Any]:
    439:     """Plan the screenshot order.
    440: 
    441:     images: [{"index": 1-based upload index, "filename": str, "timestamps": [...]}]
    442:     mode:   "auto" sorts by timestamps when every image has one; "manual" trusts
    443:             the current upload order.
    444: 
    445:     Returns {"method", "needs_order", "order", "images", "reordered"}.
    446:     `order` is a list of the original 1-based image indices, or None when the
    447:     caller must ask the user.
    448:     """
    449:     if mode not in {"auto", "manual"}:
    450:         raise ValueError("mode must be 'auto' or 'manual'")
    451: 
    452:     infos = []
    453:     for i, item in enumerate(images):
    454:         summary = summarize_timestamps(item.get("timestamps") or [])
    455:         infos.append({
    456:             "index": int(item.get("index", i + 1)),
    457:             "filename": item.get("filename") or f"image_{i + 1}",
    458:             "has_timestamp": summary["detected"],
    459:             "timestamps": summary["labels"],
    460:             "start": summary["start"],
    461:             "end": summary["end"],
    462:             "_start_key": summary["start_key"],
```

## Q91. `frontend/src/api.js` — line 1

**Question (frontend/src/api.js:1):** How does the frontend determine the backend URL, and how does Vite expose env vars?

**Answer:** API_URL is `import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'`. Vite statically replaces import.meta.env values at build/dev time, exposing only variables prefixed with VITE_ from .env files. The `||` fallback means if VITE_API_URL is undefined or empty, local development talks to uvicorn on port 8000. Exported as a named ES module constant so other functions in api.js use it.

**Syntax / language note:** `import.meta.env` is an ESM/Vite feature; `export const` named export; `||` logical OR fallback; template literals interpolate later in request().

**Code excerpt — `frontend/src/api.js` lines 1–50 (target line 1 marked `>>`):**

```javascript
>>    1: export const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";
      2: 
      3: async function request(path, options) {
      4:   let res;
      5:   try {
      6:     res = await fetch(API_URL + path, options); // no timeout on purpose
      7:   } catch {
      8:     throw {
      9:       status: null,
     10:       message: `Could not reach the backend at ${API_URL}. Is uvicorn running?`,
     11:     };
     12:   }
     13: 
     14:   let data = null;
     15:   try {
     16:     data = await res.json();
     17:   } catch {
     18:     // non-JSON body
     19:   }
     20: 
     21:   if (!res.ok) {
     22:     let message = res.statusText || "Request failed.";
     23:     if (data && data.detail !== undefined) {
     24:       message =
     25:         typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
     26:     }
     27:     throw { status: res.status, message };
     28:   }
     29:   return data;
     30: }
     31: 
     32: export function extractConversation(files, leftName, rightName, orderMode = "auto") {
     33:   const form = new FormData();
     34:   files.forEach((f) => form.append("files", f));
     35:   form.append("left_name", leftName);
     36:   form.append("right_name", rightName);
     37:   form.append("chat_app", "auto");
     38:   form.append("order_mode", orderMode);
     39:   return request("/extract", { method: "POST", body: form });
     40: }
     41: 
     42: export function analyzeConversation(conversation, speakers, uploader) {
     43:   return request("/analyze", {
     44:     method: "POST",
     45:     headers: { "Content-Type": "application/json" },
     46:     body: JSON.stringify({
     47:       conversation: conversation.map(({ id, speaker, text }) => ({ id, speaker, text })),
     48:       speakers,
     49:       uploader,
     50:     }),
```

## Q92. `frontend/src/api.js` — line 3

**Question (frontend/src/api.js:3):** Explain the request() wrapper: error handling and why fetch has no timeout.

**Answer:** request(path, options) awaits fetch(API_URL + path, options) inside try/catch; network failure throws a plain object {status:null, message:'Could not reach the backend ...'}. It tries res.json() catching non-JSON bodies into data=null. If !res.ok it derives a message from statusText or FastAPI's data.detail (string or JSON.stringify(detail)) and throws {status: res.status, message}. Otherwise returns parsed data. The comment says no timeout on purpose because analysis/OCR can take minutes.

**Syntax / language note:** async/await; try/catch; `if (!res.ok)`; `typeof data.detail === 'string' ? ... : JSON.stringify(...)`; throwing non-Error object consumed as err.status/err.message in App.

**Code excerpt — `frontend/src/api.js` lines 1–50 (target line 3 marked `>>`):**

```javascript
      1: export const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";
      2: 
>>    3: async function request(path, options) {
      4:   let res;
      5:   try {
      6:     res = await fetch(API_URL + path, options); // no timeout on purpose
      7:   } catch {
      8:     throw {
      9:       status: null,
     10:       message: `Could not reach the backend at ${API_URL}. Is uvicorn running?`,
     11:     };
     12:   }
     13: 
     14:   let data = null;
     15:   try {
     16:     data = await res.json();
     17:   } catch {
     18:     // non-JSON body
     19:   }
     20: 
     21:   if (!res.ok) {
     22:     let message = res.statusText || "Request failed.";
     23:     if (data && data.detail !== undefined) {
     24:       message =
     25:         typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
     26:     }
     27:     throw { status: res.status, message };
     28:   }
     29:   return data;
     30: }
     31: 
     32: export function extractConversation(files, leftName, rightName, orderMode = "auto") {
     33:   const form = new FormData();
     34:   files.forEach((f) => form.append("files", f));
     35:   form.append("left_name", leftName);
     36:   form.append("right_name", rightName);
     37:   form.append("chat_app", "auto");
     38:   form.append("order_mode", orderMode);
     39:   return request("/extract", { method: "POST", body: form });
     40: }
     41: 
     42: export function analyzeConversation(conversation, speakers, uploader) {
     43:   return request("/analyze", {
     44:     method: "POST",
     45:     headers: { "Content-Type": "application/json" },
     46:     body: JSON.stringify({
     47:       conversation: conversation.map(({ id, speaker, text }) => ({ id, speaker, text })),
     48:       speakers,
     49:       uploader,
     50:     }),
```

## Q93. `frontend/src/api.js` — line 32

**Question (frontend/src/api.js:32):** How does extractConversation send multiple screenshots and form fields to /extract?

**Answer:** It creates a FormData, appends each File under the same field name 'files' (matching FastAPI List[UploadFile] = File(...)), then appends left_name, right_name, chat_app='auto' and order_mode strings. It POSTs to '/extract' with body=form; fetch automatically sets multipart/form-data with boundary when body is FormData (no manual Content-Type header). Returns the request promise.

**Syntax / language note:** FormData.append(name, value) repeated; fetch options object `{ method:'POST', body:form }`; template-free path concatenation inside request().

**Code excerpt — `frontend/src/api.js` lines 3–52 (target line 32 marked `>>`):**

```javascript
      3: async function request(path, options) {
      4:   let res;
      5:   try {
      6:     res = await fetch(API_URL + path, options); // no timeout on purpose
      7:   } catch {
      8:     throw {
      9:       status: null,
     10:       message: `Could not reach the backend at ${API_URL}. Is uvicorn running?`,
     11:     };
     12:   }
     13: 
     14:   let data = null;
     15:   try {
     16:     data = await res.json();
     17:   } catch {
     18:     // non-JSON body
     19:   }
     20: 
     21:   if (!res.ok) {
     22:     let message = res.statusText || "Request failed.";
     23:     if (data && data.detail !== undefined) {
     24:       message =
     25:         typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
     26:     }
     27:     throw { status: res.status, message };
     28:   }
     29:   return data;
     30: }
     31: 
>>   32: export function extractConversation(files, leftName, rightName, orderMode = "auto") {
     33:   const form = new FormData();
     34:   files.forEach((f) => form.append("files", f));
     35:   form.append("left_name", leftName);
     36:   form.append("right_name", rightName);
     37:   form.append("chat_app", "auto");
     38:   form.append("order_mode", orderMode);
     39:   return request("/extract", { method: "POST", body: form });
     40: }
     41: 
     42: export function analyzeConversation(conversation, speakers, uploader) {
     43:   return request("/analyze", {
     44:     method: "POST",
     45:     headers: { "Content-Type": "application/json" },
     46:     body: JSON.stringify({
     47:       conversation: conversation.map(({ id, speaker, text }) => ({ id, speaker, text })),
     48:       speakers,
     49:       uploader,
     50:     }),
     51:   });
     52: }
```

## Q94. `frontend/src/App.jsx` — line 30

**Question (frontend/src/App.jsx:30):** How does App track elapsed seconds while analysis is running?

**Answer:** A useEffect depends on [analyzing]. When analyzing becomes true it resets seconds to 0, starts setInterval(() => setSeconds(s => s+1), 1000), and returns a cleanup function that calls clearInterval(timer). When analyzing becomes false or component unmounts, the effect cleanup stops the timer. This drives the VerdictButton timer display without leaking intervals across runs.

**Syntax / language note:** React hooks: useState, useEffect(callback, deps); interval callback uses functional updater to avoid stale state; effect returns cleanup function; dependency array controls re-run.

**Code excerpt — `frontend/src/App.jsx` lines 5–54 (target line 30 marked `>>`):**

```jsx
      5: import ConversationStage from "./components/ConversationStage.jsx";
      6: import VerdictStage from "./components/VerdictStage.jsx";
      7: 
      8: const STEPS = [
      9:   { numeral: "I", label: "Evidence" },
     10:   { numeral: "II", label: "Review" },
     11:   { numeral: "III", label: "Verdict" },
     12: ];
     13: 
     14: export default function App() {
     15:   const [files, setFiles] = useState([]); // [{ key, file }]
     16:   const [leftName, setLeftName] = useState("Them");
     17:   const [rightName, setRightName] = useState("You");
     18: 
     19:   const [extracting, setExtracting] = useState(false);
     20:   const [extractError, setExtractError] = useState(null);
     21:   const [extracted, setExtracted] = useState(null); // { conversation, speakers, metadata }
     22:   const [orderInfo, setOrderInfo] = useState(null); // set when timestamps cannot order every image
     23: 
     24:   const [uploader, setUploader] = useState("");
     25:   const [analyzing, setAnalyzing] = useState(false);
     26:   const [seconds, setSeconds] = useState(0);
     27:   const [analyzeError, setAnalyzeError] = useState(null);
     28:   const [result, setResult] = useState(null);
     29: 
>>   30:   useEffect(() => {
     31:     if (!analyzing) return;
     32:     setSeconds(0);
     33:     const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
     34:     return () => clearInterval(timer);
     35:   }, [analyzing]);
     36: 
     37:   // Adding or removing files changes the set of images, so any previous
     38:   // "order required" result is stale. Reordering keeps the same count and
     39:   // therefore keeps the prompt open.
     40:   useEffect(() => {
     41:     setOrderInfo(null);
     42:   }, [files.length]);
     43: 
     44:   async function handleExtract(orderMode = "auto") {
     45:     setExtracting(true);
     46:     setExtractError(null);
     47:     setAnalyzeError(null);
     48:     setResult(null);
     49:     // Keep a manual-order prompt open during a manual retry so a failed
     50:     // request does not make the user lose the reordered list instructions.
     51:     if (orderMode === "auto") setOrderInfo(null);
     52:     try {
     53:       const data = await extractConversation(
     54:         files.map((f) => f.file),
```

## Q95. `frontend/src/App.jsx` — line 59

**Question (frontend/src/App.jsx:59):** How does App handle a needs_order response from /extract?

**Answer:** If data && data.needs_order, it clears extracted (setExtracted(null)), stores orderInfo from data.ordering or a fallback {method:'manual_required', images:[]}, and returns early. UploadStage receives orderInfo and shows the 'Order the screenshots' callout; its primary button then switches to onExtractManual. When the user reorders and retries with orderMode='manual', backend trusts that order. If extraction succeeds, orderInfo is cleared and extracted set.

**Syntax / language note:** Conditional early return inside async function; `setState` functional updates; logical `&&` in JSX conditional rendering; nullish fallback `||` for ordering object.

**Code excerpt — `frontend/src/App.jsx` lines 34–83 (target line 59 marked `>>`):**

```jsx
     34:     return () => clearInterval(timer);
     35:   }, [analyzing]);
     36: 
     37:   // Adding or removing files changes the set of images, so any previous
     38:   // "order required" result is stale. Reordering keeps the same count and
     39:   // therefore keeps the prompt open.
     40:   useEffect(() => {
     41:     setOrderInfo(null);
     42:   }, [files.length]);
     43: 
     44:   async function handleExtract(orderMode = "auto") {
     45:     setExtracting(true);
     46:     setExtractError(null);
     47:     setAnalyzeError(null);
     48:     setResult(null);
     49:     // Keep a manual-order prompt open during a manual retry so a failed
     50:     // request does not make the user lose the reordered list instructions.
     51:     if (orderMode === "auto") setOrderInfo(null);
     52:     try {
     53:       const data = await extractConversation(
     54:         files.map((f) => f.file),
     55:         leftName.trim() || "Them",
     56:         rightName.trim() || "You",
     57:         orderMode
     58:       );
>>   59:       if (data && data.needs_order) {
     60:         setExtracted(null);
     61:         setOrderInfo(data.ordering || { method: "manual_required", images: [] });
     62:         return;
     63:       }
     64:       setOrderInfo(null);
     65:       setExtracted(data);
     66:       // The backend may have sorted by timestamps. Mirror that order in the
     67:       // upload list so "Back to evidence" shows the same chronological order.
     68:       const order = data.metadata && data.metadata.ordering && data.metadata.ordering.order;
     69:       if (Array.isArray(order) && order.length === files.length) {
     70:         setFiles((prev) => {
     71:           if (prev.length !== order.length) return prev;
     72:           const next = order.map((idx) => prev[idx - 1]);
     73:           return next.every(Boolean) ? next : prev;
     74:         });
     75:       }
     76:       const speakers = data.speakers || [];
     77:       setUploader(speakers[speakers.length - 1] || "");
     78:     } catch (err) {
     79:       setExtracted(null);
     80:       setExtractError(err);
     81:     } finally {
     82:       setExtracting(false);
     83:     }
```

## Q96. `frontend/src/App.jsx` — line 110

**Question (frontend/src/App.jsx:110):** What does handleReset do to clean up state and object URLs?

**Answer:** It iterates files and calls URL.revokeObjectURL(f.url) for each created preview URL to free memory, then resets every piece of state: files [], leftName 'Them', rightName 'You', extracted null, extractError null, orderInfo null, uploader '', analyzeError null, result null. Resetting result/extracted returns the UI to stage 1 (Evidence). This prevents stale blob URLs and stale analysis results when starting over.

**Syntax / language note:** Array.forEach; URL.revokeObjectURL browser API; multiple React setState calls batched; function declaration inside component closes over current state.

**Code excerpt — `frontend/src/App.jsx` lines 85–134 (target line 110 marked `>>`):**

```jsx
     85: 
     86:   async function handleAnalyze() {
     87:     setAnalyzing(true);
     88:     setAnalyzeError(null);
     89:     setResult(null);
     90:     try {
     91:       const data = await analyzeConversation(
     92:         extracted.conversation,
     93:         extracted.speakers,
     94:         uploader
     95:       );
     96:       setResult(data);
     97:     } catch (err) {
     98:       setAnalyzeError(err);
     99:     } finally {
    100:       setAnalyzing(false);
    101:     }
    102:   }
    103: 
    104:   function handleBackToEvidence() {
    105:     setExtracted(null);
    106:     setResult(null);
    107:     setAnalyzeError(null);
    108:   }
    109: 
>>  110:   function handleReset() {
    111:     files.forEach((f) => URL.revokeObjectURL(f.url));
    112:     setFiles([]);
    113:     setLeftName("Them");
    114:     setRightName("You");
    115:     setExtracted(null);
    116:     setExtractError(null);
    117:     setOrderInfo(null);
    118:     setUploader("");
    119:     setAnalyzeError(null);
    120:     setResult(null);
    121:   }
    122: 
    123:   const step = result ? 3 : extracted ? 2 : 1;
    124: 
    125:   return (
    126:     <div className={`page page--stage-${step}`}>
    127:       <header className="masthead">
    128:         <div className="masthead-inner">
    129:           <BrandLogo />
    130:           <ol className="steps" aria-label="Case progress">
    131:             {STEPS.map((s, i) => (
    132:               <li
    133:                 key={s.label}
    134:                 className={step === i + 1 ? "step is-active" : step > i + 1 ? "step is-done" : "step"}
```

## Q97. `frontend/src/components/UploadStage.jsx` — line 41

**Question (frontend/src/components/UploadStage.jsx:41):** How does the add() helper in UploadStage accept dropped or picked files?

**Answer:** It converts the FileList/array with Array.from(list), filters to files whose MIME type starts with 'image/', maps each to {key: `${file.name}-${counter++}`, file, url: URL.createObjectURL(file)} where the module-level counter guarantees unique React keys even for same-named files, and if anything was picked appends to existing files via setFiles(prev => [...prev, ...picked]). URL.createObjectURL creates a local preview blob URL, which is revoked on remove/reset.

**Syntax / language note:** Array.from; Array.filter; Array.map; template literal with post-increment counter; object shorthand `{ key, file, url }`; functional setState spread concat.

**Code excerpt — `frontend/src/components/UploadStage.jsx` lines 16–65 (target line 41 marked `>>`):**

```jsx
     16: 
     17: export default function UploadStage({
     18:   files,
     19:   setFiles,
     20:   leftName,
     21:   setLeftName,
     22:   rightName,
     23:   setRightName,
     24:   extracting,
     25:   error,
     26:   orderInfo,
     27:   onExtract,
     28:   onExtractManual,
     29: }) {
     30:   const input = useRef(null);
     31:   const noticeRef = useRef(null);
     32:   const [drag, setDrag] = useState(false);
     33:   const orderRequired = Boolean(orderInfo);
     34: 
     35:   useEffect(() => {
     36:     if (orderRequired) {
     37:       noticeRef.current?.scrollIntoView({ block: "center" });
     38:     }
     39:   }, [orderRequired]);
     40: 
>>   41:   function add(list) {
     42:     const picked = Array.from(list)
     43:       .filter((f) => f.type.startsWith("image/"))
     44:       .map((file) => ({
     45:         key: `${file.name}-${counter++}`,
     46:         file,
     47:         url: URL.createObjectURL(file),
     48:       }));
     49:     if (picked.length) setFiles((prev) => [...prev, ...picked]);
     50:   }
     51: 
     52:   function remove(i) {
     53:     setFiles((prev) => {
     54:       URL.revokeObjectURL(prev[i].url);
     55:       return prev.filter((_, k) => k !== i);
     56:     });
     57:   }
     58: 
     59:   function move(i, d) {
     60:     setFiles((prev) => {
     61:       const next = [...prev];
     62:       const target = i + d;
     63:       if (target < 0 || target >= next.length) return prev;
     64:       [next[i], next[target]] = [next[target], next[i]];
     65:       return next;
```

## Q98. `frontend/src/components/ChatView.jsx` — line 30

**Question (frontend/src/components/ChatView.jsx:30):** Explain the nested ternary computing `sev` for a message annotation.

**Answer:** `problem` is true when annotate mode is on and highlights[m.id] !== undefined (the verdict listed this message as problematic). If problem, sev uses the classifier severity when it is non-empty/non-'none', otherwise defaults to 'high'. If not problem, it uses classifier severity when present/non-'none', else 'low'. This drives CSS class `sev-${sev}` on the aside note; soft classifier flags appear when annotate && !problem && c && c.flagged.

**Syntax / language note:** Nested ternary `cond ? a : (cond2 ? b : c)`; optional chaining not used here; `c && c.severity && c.severity !== 'none'` truthy guard; template literal `note--${...} sev-${sev}`.

**Code excerpt — `frontend/src/components/ChatView.jsx` lines 5–54 (target line 30 marked `>>`):**

```jsx
      5:   messages,
      6:   leftSpeaker,
      7:   rightSpeaker,
      8:   highlights = {},
      9:   classById = {},
     10:   annotate = false,
     11: }) {
     12:   return (
     13:     <div className={`chat${annotate ? " chat--annotated" : ""}`}>
     14:       <div className="chat-head">
     15:         <div className="chat-pair">
     16:           <strong>{leftSpeaker}</strong>
     17:           <span>&amp;</span>
     18:           <strong>{rightSpeaker}</strong>
     19:         </div>
     20:         <span className="chat-count">{messages.length} messages</span>
     21:       </div>
     22: 
     23:       <div className="chat-body">
     24:         {messages.map((m) => {
     25:           const side = m.speaker === leftSpeaker ? "left" : "right";
     26:           const reason = highlights[m.id];
     27:           const c = classById[m.id];
     28:           const problem = annotate && reason !== undefined;
     29:           const soft = annotate && !problem && c && c.flagged;
>>   30:           const sev = problem
     31:             ? c && c.severity && c.severity !== "none"
     32:               ? c.severity
     33:               : "high"
     34:             : c && c.severity && c.severity !== "none"
     35:               ? c.severity
     36:               : "low";
     37: 
     38:           return (
     39:             <div key={m.id} className={`msg msg--${side}`}>
     40:               <div className="msg-main">
     41:                 <span className="msg-speaker">{m.speaker}</span>
     42:                 <div
     43:                   className={`msg-bubble${problem ? " is-flagged" : ""}${soft ? " is-soft" : ""}`}
     44:                 >
     45:                   <span className="msg-text">{m.text}</span>
     46:                   {m.uncertain && <span className="unclear">unclear</span>}
     47:                 </div>
     48:               </div>
     49: 
     50:               {(problem || soft) && (
     51:                 <aside
     52:                   className={`note note--${side === "left" ? "right" : "left"} sev-${sev}`}
     53:                   aria-label={problem ? "Flagged message note" : "Classifier note"}
     54:                 >
```

## Q99. `frontend/src/components/AholeArena.jsx` — line 31

**Question (frontend/src/components/AholeArena.jsx:31):** How does AholeArena normalize stat bars so the largest value fills the track?

**Answer:** maxStat(key) computes Math.max(0.01, ...entries.map(([, s]) => Number(s[key]) || 0)) — the 0.01 floor avoids division by zero, spread `...` passes all values as arguments, and `Number(...) || 0` coerces missing/NaN to 0. statMax is precomputed for misconduct, harm, emotional_burden, and repair; each stat width becomes `Math.max(0, Math.min(100, (val / statMax[key]) * 100))`, while total bar width uses maxTotal with a minimum 4% for visibility.

**Syntax / language note:** Object.entries; destructuring in map callback `([, s]) => ...`; spread into Math.max; Number coercion with `||`; Math.min/Math.max clamping; inline style width percentage.

**Code excerpt — `frontend/src/components/AholeArena.jsx` lines 6–55 (target line 31 marked `>>`):**

```jsx
      6:   return n.toFixed(2);
      7: }
      8: 
      9: function titleize(v) {
     10:   const s = nice(v).trim();
     11:   return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
     12: }
     13: 
     14: const STATS = [
     15:   { label: "Misconduct", key: "misconduct" },
     16:   { label: "Harm caused", key: "harm" },
     17:   { label: "Hurt carried", key: "emotional_burden" },
     18:   { label: "Repair credit", key: "repair" },
     19: ];
     20: 
     21: export default function AholeArena({ ahole }) {
     22:   if (!ahole || !ahole.scores) return null;
     23:   const entries = Object.entries(ahole.scores);
     24:   if (!entries.length) return null;
     25: 
     26:   const likely = ahole.likely_ahole || "Neither";
     27:   const lean = ahole.verdict_lean || "NAH";
     28:   const confidence = pct(ahole.confidence);
     29:   const both = likely === "Both";
     30:   const neither = likely === "Neither";
>>   31:   const maxStat = (key) =>
     32:     Math.max(0.01, ...entries.map(([, s]) => Number(s[key]) || 0));
     33:   const maxTotal = Math.max(0.01, ...entries.map(([, s]) => Number(s.total) || 0));
     34:   const statMax = {
     35:     misconduct: maxStat("misconduct"),
     36:     harm: maxStat("harm"),
     37:     emotional_burden: maxStat("emotional_burden"),
     38:     repair: maxStat("repair"),
     39:   };
     40: 
     41:   return (
     42:     <div className={`tally lean-${lean}`}>
     43:       <div className="tally-top">
     44:         <div className="tally-finding">
     45:           <span className="tally-label">At fault</span>
     46:           <strong className="tally-name">
     47:             {both ? "Both parties" : neither ? "Neither party" : likely}
     48:           </strong>
     49:         </div>
     50:         <div className="tally-confidence">
     51:           <span className="tally-label">Confidence</span>
     52:           <strong>{confidence}%</strong>
     53:         </div>
     54:       </div>
     55: 
```

## Q100. `frontend/src/components/VerdictStage.jsx` — line 47

**Question (frontend/src/components/VerdictStage.jsx:47):** How does the download() function create and revoke the verdict text file?

**Answer:** It builds a Blob from result.verdict_text with type 'text/plain;charset=utf-8', creates a temporary object URL, creates an anchor element, sets href and download='verdict.txt', appends it to document.body, programmatically clicks it to trigger download, removes it, and calls URL.revokeObjectURL(url) to release the URL. The verdict_text comes from backend format_verdict_text, so the download matches the server-generated report.

**Syntax / language note:** new Blob([text], {type}); URL.createObjectURL; document.createElement('a'); a.click() dispatches activation; appendChild/remove DOM manipulation; revokeObjectURL cleanup.

**Code excerpt — `frontend/src/components/VerdictStage.jsx` lines 22–71 (target line 47 marked `>>`):**

```jsx
     22:     <svg viewBox="0 0 20 20" aria-hidden="true">
     23:       <path
     24:         d="M9 2h2v8.2l3.1-3.1 1.4 1.4L10 14 4.5 8.5l1.4-1.4L9 10.2V2ZM3 15h14v2H3v-2Z"
     25:         fill="currentColor"
     26:       />
     27:     </svg>
     28:   );
     29: }
     30: 
     31: export default function VerdictStage({ result, conversation, speakers, onReset }) {
     32:   const code = result.verdict || "";
     33:   const highlights = {};
     34:   (result.problematic_messages || []).forEach((p) => {
     35:     highlights[p.id] = p.reason;
     36:   });
     37:   const classById = {};
     38:   ((result.classification && result.classification.messages) || []).forEach((m) => {
     39:     classById[m.id] = m;
     40:   });
     41:   const perspectives = Object.entries(result.perspectives || {});
     42:   const summary = result.classification && result.classification.summary;
     43:   const network = result.classification && result.classification.tone_network;
     44:   const ahole = result.classification && result.classification.ahole;
     45:   const hasTally = Boolean(ahole && ahole.scores && Object.keys(ahole.scores).length);
     46: 
>>   47:   function download() {
     48:     const blob = new Blob([result.verdict_text || ""], { type: "text/plain;charset=utf-8" });
     49:     const url = URL.createObjectURL(blob);
     50:     const a = document.createElement("a");
     51:     a.href = url;
     52:     a.download = "verdict.txt";
     53:     document.body.appendChild(a);
     54:     a.click();
     55:     a.remove();
     56:     URL.revokeObjectURL(url);
     57:   }
     58: 
     59:   return (
     60:     <section className="stage stage--wide verdict-stage">
     61:       <div className="judgment">
     62:         <div className={`verdict-plaque v-${code}`}>
     63:           <div className="verdict-plaque-inner">
     64:             <span className="verdict-caption">Verdict</span>
     65:             <div className="verdict-code" role="heading" aria-level="1">
     66:               {code}
     67:             </div>
     68:             <div className="verdict-meaning">{MEANINGS[code] || "Verdict"}</div>
     69:           </div>
     70:         </div>
     71: 
```
