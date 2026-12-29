"""Guardian-server ClickFix runtime: local watchers and web-UI alert fan-out.

Clipboard clearing stays off unless configured. Processes are never killed.
Clipboard contents are never uploaded.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from monster_ai.modules.guardian.clickfix.alerts import alert_from_log, alert_from_result
from monster_ai.modules.guardian.clickfix.detector import DetectionResult
from monster_ai.modules.guardian.clickfix.service import ClickFixService
from monster_ai.protection.notifications.hub import NotificationHub, SecurityAlert

logger = logging.getLogger(__name__)


class ClickFixRuntime:
    def __init__(
        self,
        service: ClickFixService,
        hub: NotificationHub,
        *,
        watch_clipboard: bool = True,
        watch_processes: bool = True,
        interval: float = 1.0,
    ) -> None:
        self.service = service
        self.hub = hub
        self.watch_clipboard = bool(watch_clipboard)
        self.watch_processes = bool(watch_processes)
        self.interval = max(0.4, float(interval))
        self._task: asyncio.Task | None = None
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._seen: set[str] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.service.logger.subscribe(self._on_log)

    def _on_log(self, record: dict[str, Any]) -> None:
        loop = self._loop
        if loop is None:
            return
        loop.call_soon_threadsafe(self._queue.put_nowait, record)

    async def start(self) -> None:
        if self._task is not None:
            return
        # Keep historical rows in the alert list, but do not replay them as live toasts.
        for record in self.service.logger.recent(100):
            event_id = str(record.get("id") or "")
            if event_id:
                self._seen.add(event_id)
        self.service.hydrate_alerts_from_log()
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._run(), name="clickfix-runtime")

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def publish_result(self, result: DetectionResult) -> dict[str, Any] | None:
        alert = alert_from_result(result)
        if alert is None:
            return None
        latest = self.service.logger.recent(1)
        if latest:
            alert["id"] = str(latest[0].get("id") or alert.get("id") or "")
            alert["time"] = str(latest[0].get("ts") or alert["time"])
            alert["excerpt"] = str(latest[0].get("excerpt") or alert["excerpt"])
        await self._emit(alert)
        return alert

    async def _emit(self, alert: dict[str, Any]) -> None:
        event_id = str(alert.get("id") or "")
        if event_id:
            if event_id in self._seen:
                return
            self._seen.add(event_id)
            if len(self._seen) > 500:
                self._seen = set(list(self._seen)[-250:])
        self.service.remember_alert(alert)
        extra = dict(alert)
        await self.hub.notify(
            SecurityAlert(
                level=str(alert.get("level") or "warn"),
                message=str(alert.get("message") or "ClickFix 安全攔截"),
                action=str(alert.get("action") or "warn"),
                extra=extra,
            )
        )

    async def _run(self) -> None:
        logger.info(
            "ClickFix web-UI alerts active (clipboard=%s processes=%s clear_clipboard=%s)",
            self.watch_clipboard,
            self.watch_processes,
            self.service.clear_clipboard,
        )
        while True:
            try:
                await self._poll_watchers()
                await self._drain_logs()
                await self._tail_external_log()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("ClickFix runtime tick failed")
            await asyncio.sleep(self.interval)

    async def _poll_watchers(self) -> None:
        if self.watch_clipboard:
            await asyncio.to_thread(self.service.clipboard.poll_once)
        if self.watch_processes:
            await asyncio.to_thread(self.service.processes.poll_once)

    async def _drain_logs(self) -> None:
        while True:
            try:
                record = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            alert = alert_from_log(record)
            if alert is not None:
                await self._emit(alert)

    async def _tail_external_log(self) -> None:
        """Pick up detections written by a separate `clickfix watch` process."""
        for record in self.service.logger.recent(40):
            event_id = str(record.get("id") or "")
            if event_id and event_id in self._seen:
                continue
            alert = alert_from_log(record)
            if alert is not None:
                await self._emit(alert)
