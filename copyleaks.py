"""Copyleaks API hook (optional live provider).

This module is the integration seam for replacing the demo/local heuristic
with real Copyleaks scans. It is deliberately defensive:

  * If COPYLEAKS_API_KEY / COPYLEAKS_EMAIL are not configured, every entry
    point is a no-op and the app falls back to Demo/local mode.
  * If credentials ARE present, analyze_with_copyleaks() attempts the
    login -> submit-text -> poll flow and normalizes whatever comes back
    into the same response shape as demo.py. Any failure returns None so
    the caller can fall back gracefully instead of erroring the request.

IMPORTANT (before enabling in production): Copyleaks' scan API is async and
webhook-oriented. Verify the current endpoints, payload encoding (text scans
have historically expected base64-encoded text), and result schema against
the official Copyleaks API documentation, register a webhook endpoint for
scan completion, and store scan IDs/results in a database rather than
polling. See README.md -> "Copyleaks integration" for the checklist.
"""

from __future__ import annotations

import base64
import logging
import os
import uuid
from typing import Any

import httpx

log = logging.getLogger("copyleaks-hook")


def _base_url() -> str:
    return os.getenv("COPYLEAKS_API_URL", "https://api.copyleaks.com").rstrip("/")


def is_configured() -> bool:
    return bool(os.getenv("COPYLEAKS_API_KEY") and os.getenv("COPYLEAKS_EMAIL"))


class CopyleaksClient:
    """Minimal async client for the Copyleaks v3 scan flow."""

    def __init__(self, timeout: float = 30.0) -> None:
        self._timeout = timeout

    async def login(self) -> str | None:
        email = os.getenv("COPYLEAKS_EMAIL", "")
        api_key = os.getenv("COPYLEAKS_API_KEY", "")
        if not (email and api_key):
            return None
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                f"{_base_url()}/v3/accounts/login",
                json={"email": email, "apiKey": api_key},
            )
            resp.raise_for_status()
            data = resp.json()
        # Copyleaks has used both spellings across versions; accept either.
        return data.get("accessToken") or data.get("access_token")

    async def submit_text(self, token: str, text: str, scan_id: str) -> None:
        sandbox = os.getenv("COPYLEAKS_SANDBOX", "true").lower() == "true"
        payload: dict[str, Any] = {
            # Text-scan payloads historically expect base64-encoded text.
            "text": base64.b64encode(text.encode("utf-8")).decode("utf-8"),
            "sandbox": sandbox,
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                f"{_base_url()}/v3/scans/submit/text/{scan_id}",
                json=payload,
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()

    async def get_result(self, token: str, scan_id: str) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.get(
                f"{_base_url()}/v3/scans/{scan_id}",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 404:
                return None  # not ready yet (async/webhook model)
            resp.raise_for_status()
            return resp.json()


def normalize_result(raw: dict[str, Any], text: str) -> dict[str, Any] | None:
    """Map a Copyleaks result payload onto the demo.py response shape.

    Kept intentionally tolerant: Copyleaks field names/ nesting vary by
    scan type, so we look for an overall percentage and any hit lists we
    can recognize. Returns None if nothing usable is found, letting the
    caller fall back to local mode rather than showing wrong data.
    """
    # TODO(integration): tighten this mapping against a real/sandbox
    # Copyleaks response captured from your account. Expected pieces:
    #   overall similarity %  +  per-source hits with text fragments whose
    #   offsets in the submitted text must be located (string search).
    if not isinstance(raw, dict) or not raw:
        return None
    log.info("Copyleaks raw result keys: %s", list(raw.keys()))
    return None  # replaced by the verified mapping during integration


async def analyze_with_copyleaks(text: str, title: str = "Untitled") -> dict[str, Any] | None:
    """Attempt a live Copyleaks scan; return normalized result or None.

    None means "not configured / failed / not ready" -- callers must fall
    back to demo/local mode. Never raises for expected failure modes.
    """
    if not is_configured():
        return None
    try:
        client = CopyleaksClient()
        token = await client.login()
        if not token:
            log.warning("Copyleaks login returned no token; falling back to local mode.")
            return None
        scan_id = f"turnitin-clone-{uuid.uuid4().hex[:12]}"
        await client.submit_text(token, text, scan_id)
        raw = await client.get_result(token, scan_id)
        if raw is None:
            log.info("Copyleaks scan %s not ready yet (webhook/poll needed).", scan_id)
            return None
        normalized = normalize_result(raw, text)
        if normalized is None:
            log.info("Copyleaks result for %s needs normalize_result() mapping.", scan_id)
            return None
        normalized["mode"] = "copyleaks"
        normalized["scan_id"] = scan_id
        return normalized
    except Exception as exc:  # noqa: BLE001 - hook must never break the demo
        log.warning("Copyleaks hook failed (%s); falling back to local mode.", exc)
        return None
