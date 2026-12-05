"""Text extraction for uploaded documents (.txt, .docx, .pdf).

Kept separate from the web layer so extraction can be unit-tested and
swapped (e.g. OCR for scanned PDFs) without touching routes.
"""

from __future__ import annotations

import io
import re

SUPPORTED_EXTENSIONS = {".txt", ".docx", ".pdf"}


def _clean(text: str) -> str:
    """Collapse runs of blank lines left by extractors; keep offsets stable
    for the returned string (analysis runs on exactly this text)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_text(filename: str, data: bytes) -> str:
    """Extract plain text from an uploaded file.

    Raises:
        ValueError: unsupported extension or unreadable document.
    """
    lower = (filename or "").lower()
    if lower.endswith(".txt"):
        return _clean(data.decode("utf-8-sig", errors="replace"))
    if lower.endswith(".docx"):
        return _clean(_extract_docx(data))
    if lower.endswith(".pdf"):
        return _clean(_extract_pdf(data))
    ext = lower.rsplit(".", 1)[-1] if "." in lower else "(none)"
    raise ValueError(
        f"Unsupported file type '.{ext}'. Please upload a .txt, .docx, or .pdf file."
    )


def _extract_docx(data: bytes) -> str:
    try:
        from docx import Document  # python-docx
    except ImportError as exc:  # pragma: no cover
        raise ValueError("python-docx is not installed; cannot read .docx files.") from exc

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"Could not read .docx file: {exc}") from exc

    parts: list[str] = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:  # include table cell text, row by row
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append("\t".join(cells))
    return "\n".join(parts)


def _extract_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ValueError("pypdf is not installed; cannot read .pdf files.") from exc

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        raise ValueError(f"Could not read .pdf file: {exc}") from exc

    text = "\n".join(pages)
    if not text.strip():
        raise ValueError(
            "No extractable text found in this PDF. It may be scanned/image-based "
            "(OCR is not included in this demo)."
        )
    return text
