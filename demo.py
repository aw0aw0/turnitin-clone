"""Demo / local-heuristic analysis engine.

Demo Mode is intentionally self-contained: it needs no API keys and returns
plausible, deterministic highlights immediately so the UI can be explored.

How it works (sentence level, with character offsets into the source text):
  * Split the document into sentences, keeping start/end offsets.
  * Keyword rules map obvious topic sentences to sample sources.
  * A stable hash fallback marks roughly a quarter of remaining sentences
    as similarity matches, so any pasted/uploaded text still demos well.
  * AI-writing probability is a heuristic: formal transition phrases score
    high, everything else gets a stable hash-derived probability.
  * "Exclude quotes" drops similarity matches overlapping quoted passages.
  * "Exclude bibliography" judges only the text before a References /
    Bibliography / Works Cited heading (when one is detected).

This is a *simulation heuristic*, not a real plagiarism or AI detector.
Live checking is delegated to the Copyleaks hook in copyleaks.py.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

# Sample sources returned in Demo Mode. URLs are illustrative sample links.
SAMPLE_SOURCES: list[dict[str, str]] = [
    {
        "id": "src-1",
        "title": "Photosynthesis — Wikipedia",
        "url": "https://en.wikipedia.org/wiki/Photosynthesis",
        "publisher": "Wikipedia",
    },
    {
        "id": "src-2",
        "title": "Climate change: causes, effects and solutions — Britannica",
        "url": "https://www.britannica.com/science/climate-change",
        "publisher": "Encyclopaedia Britannica",
    },
    {
        "id": "src-3",
        "title": "Machine learning — Wikipedia",
        "url": "https://en.wikipedia.org/wiki/Machine_learning",
        "publisher": "Wikipedia",
    },
    {
        "id": "src-4",
        "title": "Democracy — Wikipedia",
        "url": "https://en.wikipedia.org/wiki/Democracy",
        "publisher": "Wikipedia",
    },
    {
        "id": "src-5",
        "title": "Scientific method — Wikipedia",
        "url": "https://en.wikipedia.org/wiki/Scientific_method",
        "publisher": "Wikipedia",
    },
    {
        "id": "src-6",
        "title": "Photosynthesis in plants — Khan Academy",
        "url": "https://www.khanacademy.org/science/biology/photosynthesis-in-plants",
        "publisher": "Khan Academy",
    },
]

# (keyword group, index into SAMPLE_SOURCES)
KEYWORD_RULES: list[tuple[tuple[str, ...], int]] = [
    (("photosynthesis", "chlorophyll", "light-dependent", "calvin cycle"), 0),
    (("climate change", "greenhouse gas", "global warming", "carbon dioxide"), 1),
    (("machine learning", "neural network", "artificial intelligence", "algorithm"), 2),
    (("democracy", "republic", "citizen", "voting", "election"), 3),
    (("scientific method", "hypothesis", "experiment", "observation"), 4),
]

HIGH_AI_PHRASES = (
    "furthermore",
    "moreover",
    "additionally",
    "in conclusion",
    "it is important to note",
    "it is worth noting",
    "plays a crucial role",
    "plays an important role",
    "in today's world",
    "in the modern world",
    "a wide range of",
    "delve into",
    "firstly",
    "secondly",
    "lastly",
    "overall,",
)


def _stable_bucket(text: str) -> int:
    """Deterministic 0-99 bucket for a sentence (same input -> same output)."""
    return int(hashlib.md5(text.strip().lower().encode("utf-8")).hexdigest()[:2], 16) % 100


def sentence_spans(text: str) -> list[tuple[int, int, str]]:
    """Return (start, end, sentence) with offsets into `text`, trimmed."""
    spans: list[tuple[int, int, str]] = []
    for m in re.finditer(r"[^.!?\n]+(?:[.!?]+|$)", text):
        raw = m.group()
        stripped = raw.strip()
        if not stripped:
            continue
        start = m.start() + (len(raw) - len(raw.lstrip()))
        spans.append((start, start + len(stripped), stripped))
    return spans


def quote_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for m in re.finditer(r'"[^"]{20,}"|“[^”]{20,}”|\'[^\']{20,}\'', text):
        spans.append((m.start(), m.end()))
    return spans


def bibliography_start(text: str) -> int | None:
    m = re.search(
        r"^\s*(references|bibliography|works cited|literature cited)\s*$",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    return m.start() if m else None


def _overlaps(a_start: int, a_end: int, spans: list[tuple[int, int]]) -> bool:
    """True when a quote covers a substantial part of the span.

    (A sentence splitter may leave a stray closing quote attached to the
    next sentence; a 1-character overlap must not mark it as quoted.)
    """
    length = max(a_end - a_start, 1)
    for s, e in spans:
        overlap = min(a_end, e) - max(a_start, s)
        if overlap > 0 and overlap / length > 0.3:
            return True
    return False


def _source_for(sentence_lower: str, bucket: int, mode: str) -> dict[str, str] | None:
    for keywords, idx in KEYWORD_RULES:
        if any(k in sentence_lower for k in keywords):
            return SAMPLE_SOURCES[idx]
    if bucket < 26:  # hash fallback: ~26% of remaining sentences
        if mode == "demo":
            return SAMPLE_SOURCES[bucket % len(SAMPLE_SOURCES)]
        return {
            "id": "local-1",
            "title": "Unverified local heuristic match",
            "url": "",
            "publisher": "Local heuristic (connect Copyleaks for real sources)",
        }
    return None


def _ai_probability(sentence_lower: str, bucket: int) -> int:
    hits = sum(1 for p in HIGH_AI_PHRASES if p in sentence_lower)
    if hits:
        return min(98, 72 + hits * 9 + bucket % 12)
    return 12 + bucket % 55  # 12..66


def analyze_text(
    text: str,
    mode: str = "demo",
    exclude_quotes: bool = False,
    exclude_bibliography: bool = False,
) -> dict[str, Any]:
    """Analyze `text`; return the API response payload (minus transport meta)."""
    mode = "demo" if mode == "demo" else "local-heuristic"
    bib_start = bibliography_start(text)
    judged_end = bib_start if (exclude_bibliography and bib_start is not None) else len(text)
    judged_text = text[:judged_end]
    quotes = quote_spans(judged_text)

    matches: list[dict[str, Any]] = []
    ai_highlights: list[dict[str, Any]] = []
    per_source_chars: dict[str, int] = {}
    per_source_info: dict[str, dict[str, str]] = {}
    matched_chars = 0

    for start, end, sentence in sentence_spans(judged_text):
        if len(sentence) < 30:
            continue
        lower = sentence.lower()
        bucket = _stable_bucket(sentence)
        in_quote = _overlaps(start, end, quotes)

        # --- Similarity -------------------------------------------------
        if not (exclude_quotes and in_quote):
            source = _source_for(lower, bucket, mode)
            if source is not None:
                confidence = 86 + bucket % 14 if mode == "demo" else 60 + bucket % 35
                matches.append(
                    {
                        "start": start,
                        "end": end,
                        "text": sentence,
                        "source_id": source["id"],
                        "confidence": confidence,
                    }
                )
                matched_chars += end - start
                per_source_chars[source["id"]] = per_source_chars.get(source["id"], 0) + (end - start)
                per_source_info[source["id"]] = source

        # --- AI writing ---------------------------------------------------
        probability = _ai_probability(lower, bucket)
        if probability >= 60:
            ai_highlights.append(
                {"start": start, "end": end, "text": sentence, "probability": probability}
            )

    # Guarantee a lively demo on short inputs.
    if mode == "demo" and not matches:
        spans = [(s, e, t) for s, e, t in sentence_spans(judged_text) if len(t) >= 30]
        if spans:
            s, e, t = spans[0]
            src = SAMPLE_SOURCES[0]
            matches.append(
                {"start": s, "end": e, "text": t, "source_id": src["id"], "confidence": 92}
            )
            matched_chars += e - s
            per_source_chars[src["id"]] = per_source_chars.get(src["id"], 0) + (e - s)
            per_source_info[src["id"]] = src
    if mode == "demo" and not ai_highlights:
        spans = [(s, e, t) for s, e, t in sentence_spans(judged_text) if len(t) >= 30]
        if spans:
            s, e, t = max(spans, key=lambda x: _ai_probability(x[2].lower(), _stable_bucket(x[2])))
            ai_highlights.append(
                {
                    "start": s,
                    "end": e,
                    "text": t,
                    "probability": max(61, _ai_probability(t.lower(), _stable_bucket(t))),
                }
            )

    judged_len = max(len(judged_text.strip()), 1)
    similarity_score = round(min(97.0, matched_chars / judged_len * 100), 1)

    sources: list[dict[str, Any]] = []
    for sid, chars in per_source_chars.items():
        info = per_source_info[sid]
        sources.append(
            {
                **info,
                "percent": round(chars / judged_len * 100, 1),
                "match_count": sum(1 for m in matches if m["source_id"] == sid),
            }
        )
    sources.sort(key=lambda s: s["percent"], reverse=True)

    ai_chars = sum(h["end"] - h["start"] for h in ai_highlights)
    ai_score = round(min(98.0, ai_chars / judged_len * 100), 1) if ai_highlights else 0.0
    # Blend length share with average probability for a more realistic headline number.
    if ai_highlights:
        avg_prob = sum(h["probability"] for h in ai_highlights) / len(ai_highlights)
        ai_score = round(min(98.0, (ai_score + avg_prob) / 2 * 0.9 + ai_score * 0.1), 1)

    notes: list[str] = []
    if exclude_bibliography and bib_start is not None:
        notes.append("Bibliography/references section excluded from scoring.")
    elif exclude_bibliography:
        notes.append("No bibliography heading detected; nothing was excluded.")
    if exclude_quotes:
        notes.append("Quoted passages excluded from the similarity score.")

    return {
        "text": text,
        "word_count": len(text.split()),
        "char_count": len(text),
        "judged_char_count": judged_len,
        "mode": mode,
        "similarity": {
            "score": similarity_score,
            "matches": matches,
            "sources": sources,
        },
        "ai_writing": {
            "score": ai_score,
            "highlights": ai_highlights,
        },
        "exclude_quotes": exclude_quotes,
        "exclude_bibliography": exclude_bibliography,
        "notes": notes,
    }
