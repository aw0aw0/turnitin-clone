"""Turnitin-clone — FastAPI app.

Serves a single-page Feedback Studio-style UI, accepts .txt/.docx/.pdf
uploads or pasted text, and returns similarity + AI-writing highlights.

Modes:
  * Demo Mode (default): deterministic sample-data analysis (demo.py).
  * Live Copyleaks: attempted only when COPYLEAKS_API_KEY + COPYLEAKS_EMAIL
    are set AND the request asks for mode=copyleaks; any failure silently
    falls back to the local heuristic so the UI never breaks. See
    copyleaks.py and README.md before enabling in production.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from copyleaks import analyze_with_copyleaks, is_configured as copyleaks_configured
from demo import analyze_text
from extraction import extract_text

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("turnitin-clone")

BASE_DIR = Path(__file__).resolve().parent
INDEX_PATH = BASE_DIR / "static" / "index.html"

try:
    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "10"))
except ValueError:
    MAX_UPLOAD_MB = 10
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_TEXT_CHARS = 500_000

app = FastAPI(title="Turnitin Clone", description="Feedback Studio-style similarity & AI-writing demo", version="0.1.0")


class AnalyzeRequest(BaseModel):
    text: str = Field(default="", max_length=MAX_TEXT_CHARS)
    mode: str = "demo"  # "demo" | "local" | "copyleaks"
    exclude_quotes: bool = False
    exclude_bibliography: bool = False


def _meta(mode_used: str, source: str) -> dict:
    return {
        "demo_mode_default": os.getenv("DEMO_MODE", "true").lower() == "true",
        "copyleaks_configured": copyleaks_configured(),
        "mode_used": mode_used,
        "result_source": source,  # demo | local-heuristic | copyleaks | copyleaks-fallback
    }


def _require_text(text: str) -> str:
    cleaned = (text or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="No text to analyze. Paste text or upload a file.")
    if len(cleaned) < 40:
        raise HTTPException(status_code=400, detail="Text is too short to analyze (minimum ~40 characters).")
    return cleaned


@app.get("/")
def index():
    if not INDEX_PATH.exists():
        raise HTTPException(status_code=500, detail="Frontend not found (static/index.html).")
    return FileResponse(INDEX_PATH, media_type="text/html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "demo_mode_default": os.getenv("DEMO_MODE", "true").lower() == "true",
        "copyleaks_configured": copyleaks_configured(),
        "max_upload_mb": MAX_UPLOAD_MB,
    }


@app.post("/api/analyze")
async def analyze(req: AnalyzeRequest):
    text = _require_text(req.text)
    requested = (req.mode or "demo").lower()
    if requested == "local":
        requested = "local-heuristic"

    if requested == "copyleaks":
        live = await analyze_with_copyleaks(text)
        if live is not None:
            return JSONResponse({**live, **_meta("copyleaks", "copyleaks")})
        log.info("Copyleaks requested but unavailable; falling back to local heuristic.")
        result = analyze_text(text, mode="local-heuristic",
                              exclude_quotes=req.exclude_quotes,
                              exclude_bibliography=req.exclude_bibliography)
        result["notes"] = result.get("notes", []) + [
            "Live Copyleaks scan was requested but is not configured/available; "
            "showing local-heuristic results. See README."
        ]
        return JSONResponse({**result, **_meta("local-heuristic", "copyleaks-fallback")})

    result = analyze_text(text, mode=requested,
                          exclude_quotes=req.exclude_quotes,
                          exclude_bibliography=req.exclude_bibliography)
    source = "demo" if result["mode"] == "demo" else "local-heuristic"
    return JSONResponse({**result, **_meta(result["mode"], source)})


@app.post("/api/analyze/upload")
async def analyze_upload(
    file: UploadFile = File(...),
    mode: str = Form("demo"),
    exclude_quotes: bool = Form(False),
    exclude_bibliography: bool = Form(False),
):
    data = await file.read()
    if len(data) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File too large (max {MAX_UPLOAD_MB} MB).")
    try:
        text = extract_text(file.filename or "", data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    text = _require_text(text[:MAX_TEXT_CHARS])

    requested = (mode or "demo").lower()
    if requested == "local":
        requested = "local-heuristic"

    if requested == "copyleaks":
        live = await analyze_with_copyleaks(text, title=file.filename or "upload")
        if live is not None:
            return JSONResponse({**live, "filename": file.filename, **_meta("copyleaks", "copyleaks")})
        result = analyze_text(text, mode="local-heuristic",
                              exclude_quotes=exclude_quotes,
                              exclude_bibliography=exclude_bibliography)
        result["notes"] = result.get("notes", []) + [
            "Live Copyleaks scan was requested but is not configured/available; "
            "showing local-heuristic results. See README."
        ]
        return JSONResponse({**result, "filename": file.filename, **_meta("local-heuristic", "copyleaks-fallback")})

    result = analyze_text(text, mode=requested,
                          exclude_quotes=exclude_quotes,
                          exclude_bibliography=exclude_bibliography)
    source = "demo" if result["mode"] == "demo" else "local-heuristic"
    return JSONResponse({**result, "filename": file.filename, **_meta(result["mode"], source)})


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("HOST", "0.0.0.0")
    try:
        port = int(os.getenv("PORT", "8000"))
    except ValueError:
        port = 8000
    uvicorn.run(app, host=host, port=port)
