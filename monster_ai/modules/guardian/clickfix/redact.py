"""Redact and truncate ClickFix excerpts before they are stored locally."""

from __future__ import annotations

import re

from monster_ai.modules.guardian.brain.personal_mask import mask_personal_data

EXCERPT_LIMIT = 120
_URL = re.compile(r"https?://[^\s\"']+", re.IGNORECASE)
_LONG_B64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=])")
_WHITESPACE = re.compile(r"\s+")


def redact_excerpt(text: str, *, limit: int = EXCERPT_LIMIT) -> str:
    """Keep a short, masked excerpt. URLs and long blobs are replaced."""
    if not text:
        return ""
    masked = mask_personal_data(text)
    masked = _URL.sub("[url]", masked)
    masked = _LONG_B64.sub("[blob]", masked)
    masked = _WHITESPACE.sub(" ", masked).strip()
    if len(masked) <= limit:
        return masked
    return masked[: max(0, limit - 1)].rstrip() + "…"


def fingerprint_text(text: str) -> str:
    """Stable short fingerprint used only to skip unchanged clipboard polls."""
    import hashlib

    digest = hashlib.sha256((text or "").encode("utf-8", errors="replace")).hexdigest()
    return digest[:16]
