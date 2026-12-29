"""Build local ClickFix web-UI alerts from detection results.

Alerts carry a redacted excerpt only. Clipboard contents are never uploaded.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from monster_ai.modules.guardian.clickfix.detector import DetectionResult
from monster_ai.modules.guardian.clickfix.redact import redact_excerpt


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def red_flags_from_result(result: DetectionResult) -> list[str]:
    flags: list[str] = []
    for item in result.indicators:
        text = str(item).strip()
        if text and text not in flags:
            flags.append(text)
    ai = result.ai or {}
    for item in ai.get("red_flags") or []:
        text = str(item).strip()
        if text and text not in flags:
            flags.append(text)
    return flags


def alert_from_result(
    result: DetectionResult,
    *,
    event_id: str = "",
    ts: str | None = None,
) -> dict[str, Any] | None:
    """Return a UI alert for a suspicious or positive verdict. Benign results are omitted."""
    if result.verdict == "no":
        return None
    flags = red_flags_from_result(result)
    source = result.source or "text"
    when = ts or utc_now()
    excerpt = redact_excerpt(result.excerpt)
    level = "block" if result.verdict == "yes" else "warn"
    message = "ClickFix 安全攔截"
    return {
        "id": event_id,
        "kind": "clickfix",
        "level": level,
        "message": message,
        "action": result.recommended_action,
        "verdict": result.verdict,
        "red_flags": flags,
        "source": source,
        "time": when,
        "excerpt": excerpt,
        "recommended_action": result.recommended_action,
        "clipboard_cleared": bool(result.clipboard_cleared),
        "uploads_clipboard": False,
    }


def alert_from_log(record: dict[str, Any]) -> dict[str, Any] | None:
    """Rebuild a UI alert from a local detections.jsonl row."""
    verdict = str(record.get("verdict") or "no")
    if verdict == "no":
        return None
    flags = [str(item) for item in (record.get("indicators") or []) if str(item).strip()]
    source = str(record.get("source") or "unknown")
    when = str(record.get("ts") or utc_now())
    excerpt = redact_excerpt(str(record.get("excerpt") or ""))
    level = "block" if verdict == "yes" else "warn"
    return {
        "id": str(record.get("id") or ""),
        "kind": "clickfix",
        "level": level,
        "message": "ClickFix 安全攔截",
        "action": str(record.get("action") or "warn"),
        "verdict": verdict,
        "red_flags": flags,
        "source": source,
        "time": when,
        "excerpt": excerpt,
        "recommended_action": str(record.get("action") or "warn"),
        "clipboard_cleared": bool(record.get("clipboard_cleared", False)),
        "uploads_clipboard": False,
    }
