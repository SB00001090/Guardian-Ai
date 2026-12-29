"""Guardian ClickFix service: local analysis, optional watchers, knowledge-base review."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

from monster_ai.modules.guardian.clickfix.ai_judge import LocalAIJudge
from monster_ai.modules.guardian.clickfix.clipboard_monitor import ClipboardMonitor
from monster_ai.modules.guardian.clickfix.detector import ClickFixDetector, DetectionResult
from monster_ai.modules.guardian.clickfix.knowledge_base import (
    ClickFixKnowledgeBase,
    default_runtime_dir,
)
from monster_ai.modules.guardian.clickfix.logger import ClickFixLogger
from monster_ai.modules.guardian.clickfix.process_monitor import ProcessMonitor


class ClickFixService:
    name = "clickfix"

    def __init__(
        self,
        data_dir: str | Path = "data/guardian",
        *,
        use_local_llm: bool = True,
        ollama_url: str = "http://127.0.0.1:11434",
        model: str = "llama3.2:3b",
        clear_clipboard: bool = False,
        correlate_run_mru: bool = True,
        learn: bool = True,
    ) -> None:
        runtime = default_runtime_dir(data_dir)
        runtime.mkdir(parents=True, exist_ok=True)
        self.data_dir = Path(data_dir)
        self.runtime_dir = runtime
        self.clear_clipboard = bool(clear_clipboard)
        self.knowledge_base = ClickFixKnowledgeBase(runtime / "knowledge_base.json")
        self.logger = ClickFixLogger(runtime / "detections.jsonl")
        self.judge = LocalAIJudge(
            enabled=use_local_llm,
            ollama_url=ollama_url,
            model=model,
        )
        self.detector = ClickFixDetector(
            self.knowledge_base,
            logger=self.logger,
            judge=self.judge,
            learn=learn,
        )
        self.clipboard = ClipboardMonitor(
            self.detector,
            clear_on_detect=self.clear_clipboard,
        )
        self.processes = ProcessMonitor(
            self.detector,
            correlate_run_mru=correlate_run_mru,
        )
        self._recent_alerts: list[dict[str, Any]] = []
        self.hydrate_alerts_from_log()

    def hydrate_alerts_from_log(self, limit: int = 20) -> None:
        from monster_ai.modules.guardian.clickfix.alerts import alert_from_log

        for record in self.logger.recent(limit):
            alert = alert_from_log(record)
            if alert is not None:
                self.remember_alert(alert)

    def remember_alert(self, alert: dict[str, Any]) -> None:
        event_id = str(alert.get("id") or "")
        if event_id and any(str(row.get("id") or "") == event_id for row in self._recent_alerts):
            return
        self._recent_alerts.append(dict(alert))
        self._recent_alerts = self._recent_alerts[-100:]

    def recent_alerts(self, limit: int = 20) -> list[dict[str, Any]]:
        return list(reversed(self._recent_alerts[-limit:]))

    def analyze(self, text: str, *, source: str = "text") -> DetectionResult:
        return self.detector.analyze(text, source=source)

    def analyze_process(
        self,
        *,
        parent_name: str,
        process_name: str,
        command_line: str,
    ) -> DetectionResult:
        return self.detector.analyze_process(
            parent_name=parent_name,
            process_name=process_name,
            command_line=command_line,
        )

    def watch(self, *, clipboard: bool = True, processes: bool = True, interval: float = 1.0) -> None:
        """Poll local observers until interrupted. Windows live APIs; injectable in tests."""
        while True:
            if clipboard:
                self.clipboard.poll_once()
            if processes:
                self.processes.poll_once()
            time.sleep(max(0.2, interval))

    def review(self, pattern_id: str, *, approve: bool, reviewer: str = "local") -> dict[str, Any]:
        return self.knowledge_base.review(pattern_id, approve=approve, reviewer=reviewer)

    def export_knowledge_base(self, dest: str | Path) -> Path:
        return self.knowledge_base.export(dest)

    def status(self) -> dict[str, Any]:
        pending = self.knowledge_base.list_patterns("pending")
        approved = self.knowledge_base.list_patterns("approved")
        return {
            "module": "clickfix",
            "enabled": True,
            "platform": sys.platform,
            "live_watch_default": True,
            "live_watch_with_server": True,
            "clear_clipboard_default": False,
            "clear_clipboard": self.clear_clipboard,
            "kills_processes": False,
            "uploads_clipboard": False,
            "webui_alerts": True,
            "alert_channel": "/api/security/ws/alerts",
            "stores_unrelated_clipboard_history": False,
            "local_llm": self.judge.enabled,
            "local_llm_url": self.judge.ollama_url,
            "kb_version": self.knowledge_base.kb_version,
            "kb_approved": len(approved),
            "kb_pending": len(pending),
            "runtime_dir": str(self.runtime_dir),
        }

    async def health(self) -> dict[str, Any]:
        payload = self.status()
        payload["healthy"] = True
        return payload
