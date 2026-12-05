# Turnitin Clone — Feedback Studio-style web app

A Python **FastAPI** web app with a single-page HTML + **Tailwind CSS (CDN)** +
vanilla JavaScript frontend modeled after Turnitin's **Feedback Studio**:

- **Upload** `.txt`, `.docx`, or `.pdf` files (text is extracted server-side), **or paste text** directly.
- **Split-screen layout**: highlighted document on the left; right sidebar with
  **Similarity %**, **AI Writing %**, matched-source links, and toggles to
  **exclude quotes** and **exclude bibliography**.
- **Demo Mode** returns realistic sample similarity / AI highlights immediately
  with no API keys. Clean **Copyleaks API hooks** are built in for live scans.
- Not affiliated with Turnitin. Demo highlighting uses sample data / local
  heuristics — it is **not** a real plagiarism or AI detector.

## File structure

```
turnitin-clone/
├── main.py            # FastAPI app: routes /, /health, /api/analyze, /api/analyze/upload
├── demo.py            # Demo Mode + local-heuristic engine (sentence offsets, sample sources)
├── copyleaks.py       # Copyleaks integration hook (login → submit → poll, normalize → demo shape)
├── extraction.py      # .txt / .docx (python-docx) / .pdf (pypdf) text extraction
├── static/
│   └── index.html     # Single-page UI: Tailwind CDN + vanilla JS, split-screen Feedback Studio layout
├── requirements.txt   # fastapi, uvicorn[standard], python-multipart, python-docx, pypdf, python-dotenv, httpx
├── .env.example       # Copy to .env — Copyleaks + app settings (never commit .env)
├── .gitignore         # Excludes .env, __pycache__/, venv, uploads/, logs
└── README.md          # This file
```

## Setup

Requires Python 3.10+. From inside the `turnitin-clone/` folder:

```bash
# 1. (Recommended) create a virtual environment
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment (optional for Demo Mode)
cp .env.example .env             # then edit .env if you have Copyleaks credentials

# 4. Run the server on port 8000
python main.py
# …or equivalently:
# uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Then open **http://localhost:8000** in your browser (on this phone/emulator
environment the server binds `0.0.0.0:8000`). Click **"Load sample essay"**
and then **Analyze** to see Demo Mode highlights instantly, or upload/paste
your own text.

Quick smoke test from a terminal:

```bash
curl http://localhost:8000/health
curl -s -X POST http://localhost:8000/api/analyze -H 'Content-Type: application/json' \
  -d '{"text":"Photosynthesis is the process by which plants convert sunlight into energy, and machine learning models analyze large datasets to find patterns.","mode":"demo","exclude_quotes":false,"exclude_bibliography":false}'
curl -s -X POST -F file=@my-essay.docx -F mode=demo http://localhost:8000/api/analyze/upload
```

## How it works

### Frontend (`static/index.html`)
- Tailwind via CDN (`https://cdn.tailwindcss.com`) + vanilla JS, no build step.
- Intake panel: file picker (.txt/.docx/.pdf), paste textarea, sample-essay
  loader, **Exclude quotes** / **Exclude bibliography** toggles, mode selector.
- Document pane renders server-returned character offsets (`start`/`end`) as
  `<span>` highlights — rose underline = similarity match, blue = AI suspect.
  Clicking a highlight rings its source card; clicking a source card scrolls
  to its first highlight.
- Sidebar shows big Similarity % / AI Writing % score cards with bars, filter
  summary + server notes, and source cards (title, publisher, %, match count,
  outbound link).

### Backend
| Piece | Role |
|---|---|
| `main.py` | FastAPI routes; validates size/length; dispatches demo / local / Copyleaks; serves the SPA at `/`. |
| `extraction.py` | Decodes uploads to text: `.txt` (UTF-8), `.docx` paragraphs+tables (python-docx), `.pdf` page text (pypdf). Image-only PDFs raise a clear "needs OCR" error. |
| `demo.py` | Sentence segmentation **with character offsets**; keyword→sample-source rules plus a deterministic hash fallback (~26% of sentences); quote/bibliography exclusion; AI score from formal-transition phrases ("Furthermore…", "It is important to note…"). Same text always yields the same result. |
| `copyleaks.py` | Optional live provider. No credentials → no-op. With credentials it performs login → base64 text submit → result fetch and normalizes into the `demo.py` response shape. Any failure returns `None` and the API falls back to the local heuristic with an explanatory note. |

### API

- `GET /` — the single-page app.
- `GET /health` — `{status, demo_mode_default, copyleaks_configured, max_upload_mb}`.
- `POST /api/analyze` — JSON `{text, mode, exclude_quotes, exclude_bibliography}`
  where `mode` ∈ `demo | local | copyleaks`.
- `POST /api/analyze/upload` — multipart `file` + form fields `mode`,
  `exclude_quotes`, `exclude_bibliography`.

Response shape (all modes):

```json
{
  "text": "…full extracted/pasted text…",
  "word_count": 123, "char_count": 800, "judged_char_count": 700,
  "mode": "demo", "result_source": "demo",
  "similarity": {
    "score": 18.4,
    "matches": [{"start": 0, "end": 95, "text": "…", "source_id": "src-1", "confidence": 91}],
    "sources": [{"id": "src-1", "title": "…", "url": "https://…", "publisher": "…", "percent": 12.1, "match_count": 2}]
  },
  "ai_writing": {
    "score": 42.0,
    "highlights": [{"start": 100, "end": 210, "text": "…", "probability": 81}]
  },
  "exclude_quotes": false, "exclude_bibliography": false, "notes": ["…"]
}
```

Limits: uploads ≤ `MAX_UPLOAD_MB` (default 10 MB); text truncated/validated
at 500,000 characters; minimum ~40 characters to analyze.

## Copyleaks integration

`.env.example` documents the expected variables (`COPYLEAKS_API_KEY`,
`COPYLEAKS_EMAIL`, `COPYLEAKS_API_URL`, `COPYLEAKS_SANDBOX`). Copy it to
`.env` (git-ignored) and fill in real credentials from your Copyleaks account.

Before going live, complete this checklist in `copyleaks.py`:

1. **Verify against the official Copyleaks API docs** — endpoints, auth
   (login returns an access token used as a Bearer token), and the text-scan
   payload (historically base64-encoded `text` + `sandbox` flag) change over
   time; confirm the current v3 contract rather than trusting this scaffold.
2. **Use the webhook model**: Copyleaks scans complete asynchronously.
   Register a webhook endpoint (e.g. `POST /api/copyleaks/webhook`) to receive
   completion callbacks instead of polling `GET /v3/scans/{id}`; store the
   scan ID against the submission.
3. **Persist results**: add a database (SQLite/Postgres) for submissions,
   scan IDs, and normalized results; the demo currently analyzes statelessly.
4. **Tighten `normalize_result()`**: capture a real/sandbox response, map the
   overall % and per-source hits, and locate hit fragments in the submitted
   text (string search) to produce `start`/`end` offsets the UI expects.
5. **Sandbox first**: keep `COPYLEAKS_SANDBOX=true` during development.

Until that mapping is verified, selecting "Copyleaks API" in the UI safely
falls back to local-heuristic results with a note in the response — the app
never errors out or fabricates live data.

## Next steps

### For Claude (codebase / backend work)
1. Add a database (SQLAlchemy + SQLite locally) and a `submissions` table;
   persist uploads, extracted text, and analysis results; add
   `GET /api/submissions` history endpoints.
2. Implement the Copyleaks webhook flow described above; move scan polling
   to a background task (FastAPI `BackgroundTasks` or Celery/RQ) with status
   states (`queued → scanning → done/failed`) and a results endpoint the
   frontend polls.
3. Add tests: `extraction.py` (txt/docx/pdf fixtures), `demo.py` offset
   correctness, exclusion toggles, and API contract tests with `TestClient`.
4. Harden uploads: content-type sniffing beyond extension, virus scanning in
   production, per-user quotas, rate limiting.
5. Consider OCR (e.g. Tesseract/pymupdf) for scanned PDFs.
6. Add auth (e.g. faculty/student roles) before any real deployment; add
   instructor comments/grades panel to mimic Feedback Studio more fully.

### For Manus (product / frontend / deployment work)
1. Polish the UI: match-density/% breakdown views, source filtering by type,
   local-language (EN/AR) toggle, print/export report (PDF) of the results.
2. Replace the Tailwind CDN with a built asset pipeline (Vite) for production
   caching and offline use; add a loading/progress state for live scans.
3. Deploy: containerize (`Dockerfile` + `docker-compose`), put behind a
   reverse proxy with HTTPS, wire `.env` via the host's secret manager —
   never commit `.env`.
4. Demo content: expand sample sources and the built-in sample essay;
   add a one-click "Try with sample .docx/.pdf" download.
5. User testing: run both Demo and live modes with a handful of real essays;
   collect false-positive/negative notes to tune `demo.py` thresholds if the
   heuristic mode is kept for offline use.

## Git

```bash
git status            # .env and __pycache__/ are ignored
git add -A && git commit -m "Turnitin clone: FastAPI + Feedback Studio UI, demo mode, Copyleaks hooks"
```

## Disclaimer

Educational/demo project. Not affiliated with Turnitin. Similarity and
AI-writing numbers in Demo/local mode are simulated heuristics for UI
development — they must not be used for academic-integrity decisions.
