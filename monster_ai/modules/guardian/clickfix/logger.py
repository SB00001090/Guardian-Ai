"""Append-only local ClickFix detection log. Nothing is uploaded."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from monster_ai.modules.guardian.clickfix.redact import redact_excerpt

LogListener = Callable[[dict[str, Any]], None]


class ClickFixLogger:
    def __init__(self, log_path: str | Path) -> None:
        self.log_path = Path(log_path)
        self._listeners: list[LogListener] = []

    def subscribe(self, listener: LogListener) -> None:
        if listener not in self._listeners:
            self._listeners.append(listener)

    def log(self, event: dict[str, Any]) -> dict[str, Any]:
        record = {
            "id": str(event.get("id") or uuid.uuid4().hex[:16]),
            "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "source": event.get("source", "unknown"),
            "verdict": event.get("verdict", "no"),
            "action": event.get("action", "allow"),
            "indicators": list(event.get("indicators") or []),
            "kb_ids": list(event.get("kb_ids") or []),
            "excerpt": redact_excerpt(str(event.get("excerpt") or "")),
            "clipboard_cleared": bool(event.get("clipboard_cleared", False)),
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        for listener in list(self._listeners):
            listener(record)
        return record

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.log_path.is_file():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows[-limit:]
