"""Minimal local mask for common personal data.

Guardian already encrypts vaults and strips outbound learning fields, and
Discord redacts tokens. None of those hide HKID, phone, email, or card
numbers inside a message before it is written to a log. This mask does that
locally. It does not upload anything.
"""

from __future__ import annotations

import re
from typing import Any

_HKID = re.compile(r"(?<![A-Za-z])[A-Za-z]{1,2}\d{6}\([0-9A]\)", re.IGNORECASE)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_HK_PHONE = re.compile(
    r"(?<!\d)(?:\+?852[\s-]?)?(?:[23569]\d{3}[\s-]?\d{4}|[23569][\s-]?\d{7})(?!\d)"
)
_OTP = re.compile(
    r"(驗證碼|验证码|一次性密碼|一次性密码|OTP|otp)([\s:：是為为]*)(\d{4,8})"
)

_TEXT_KEYS = ("content", "text", "message", "body")


def mask_personal_data(text: str) -> str:
    """Replace common personal-data tokens. Safe to call more than once."""
    if not text:
        return text
    masked = _HKID.sub("[HKID]", text)
    masked = _EMAIL.sub("[email]", masked)
    masked = _CARD.sub("[card]", masked)
    masked = _HK_PHONE.sub("[phone]", masked)
    masked = _OTP.sub(lambda match: f"{match.group(1)}{match.group(2)}[otp]", masked)
    return masked


def mask_text_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Mask personal data in message fields, then mask once more before storage."""
    out = dict(payload)
    for key in _TEXT_KEYS:
        value = out.get(key)
        if isinstance(value, str):
            out[key] = mask_personal_data(mask_personal_data(value))
    return out
