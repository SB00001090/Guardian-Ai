"""Redact Discord tokens and webhook secrets before logs or notifications."""
from __future__ import annotations

import re

# Bot tokens are three dot-separated segments. Require the middle segment so
# ordinary sentences are left alone.
_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{20,30}\.[A-Za-z0-9_\-]{5,10}\.[A-Za-z0-9_\-]{20,}(?![A-Za-z0-9_\-])"
)
_WEBHOOK_RE = re.compile(
    r"https?://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_\-]+",
    re.IGNORECASE,
)
_SECRET_PARAM_RE = re.compile(
    r"(?i)(\b(?:token|api[_-]?key|secret|password)\b\s*[:=]\s*)([^\s,&\"'}]+)"
)
_BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*")


def redact_secrets(text: str) -> str:
    """Replace token and webhook secret material with placeholders."""
    if not text:
        return text
    redacted = _WEBHOOK_RE.sub("https://discord.com/api/webhooks/[redacted]", text)
    redacted = _TOKEN_RE.sub("[redacted-token]", redacted)
    redacted = _BEARER_RE.sub(r"\1[redacted]", redacted)
    redacted = _SECRET_PARAM_RE.sub(r"\1[redacted]", redacted)
    return redacted
