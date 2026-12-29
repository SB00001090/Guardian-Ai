"""Read-only process and RunMRU observation for ClickFix follow-on behavior.

The monitor alerts and logs. It never kills processes.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from monster_ai.modules.guardian.clickfix.detector import ClickFixDetector, DetectionResult
from monster_ai.modules.guardian.clickfix.indicators import match_command_indicators, match_lure_indicators

SnapshotFn = Callable[[], list["ProcessSnapshot"]]
RunMruFn = Callable[[], list[str]]


@dataclass
class ProcessSnapshot:
    pid: int
    parent_pid: int
    name: str
    parent_name: str
    command_line: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "parent_pid": self.parent_pid,
            "name": self.name,
            "parent_name": self.parent_name,
            "command_line": self.command_line,
        }


def read_windows_run_mru() -> list[str]:
    if sys.platform != "win32":
        return []
    import winreg

    values: list[str] = []
    path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\RunMRU"
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ)
    except OSError:
        return []
    try:
        index = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(key, index)
            except OSError:
                break
            index += 1
            if name.upper() == "MRULIST":
                continue
            if isinstance(value, str) and value.strip():
                values.append(value.rstrip("\\1"))
    finally:
        winreg.CloseKey(key)
    return values


def snapshot_windows_processes() -> list[ProcessSnapshot]:
    """Read process names, parents, and command lines through CIM. Observation only."""
    if sys.platform != "win32":
        return []
    command = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "Get-CimInstance Win32_Process | "
        "Select-Object ProcessId,ParentProcessId,Name,CommandLine | ConvertTo-Json -Compress",
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0 or not completed.stdout.strip():
        return []
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return []
    rows = payload if isinstance(payload, list) else [payload]
    by_pid: dict[int, dict[str, Any]] = {}
    for row in rows:
        try:
            pid = int(row.get("ProcessId"))
        except (TypeError, ValueError):
            continue
        by_pid[pid] = row
    snapshots: list[ProcessSnapshot] = []
    for pid, row in by_pid.items():
        try:
            parent_pid = int(row.get("ParentProcessId") or 0)
        except (TypeError, ValueError):
            parent_pid = 0
        parent = by_pid.get(parent_pid) or {}
        snapshots.append(
            ProcessSnapshot(
                pid=pid,
                parent_pid=parent_pid,
                name=str(row.get("Name") or ""),
                parent_name=str(parent.get("Name") or ""),
                command_line=str(row.get("CommandLine") or ""),
            )
        )
    return snapshots


class ProcessMonitor:
    def __init__(
        self,
        detector: ClickFixDetector,
        *,
        snapshot: SnapshotFn | None = None,
        run_mru: RunMruFn | None = None,
        correlate_run_mru: bool = True,
        warn: Callable[[DetectionResult], None] | None = None,
    ) -> None:
        self.detector = detector
        self.snapshot = snapshot or snapshot_windows_processes
        self.run_mru = run_mru or read_windows_run_mru
        self.correlate_run_mru = correlate_run_mru
        self.warn = warn
        self._seen: set[tuple[int, str]] = set()
        self._last_run_mru: tuple[str, ...] = ()

    def poll_once(self) -> list[DetectionResult]:
        findings: list[DetectionResult] = []
        run_values = self.run_mru() if self.correlate_run_mru else []
        run_tuple = tuple(run_values)
        run_changed = bool(self._last_run_mru) and run_tuple != self._last_run_mru
        self._last_run_mru = run_tuple
        suspicious_run = [
            value
            for value in run_values
            if match_command_indicators(value) or match_lure_indicators(value)
        ]

        for proc in self.snapshot():
            key = (proc.pid, proc.command_line)
            if key in self._seen:
                continue
            result = self.detector.analyze_process(
                parent_name=proc.parent_name,
                process_name=proc.name,
                command_line=proc.command_line,
                log=False,
            )
            if result.verdict == "no":
                continue
            self._seen.add(key)
            if self.correlate_run_mru and (run_changed or suspicious_run):
                if "run_mru" not in result.indicators:
                    result.indicators.append("run_mru")
                result.reasons.append("correlated:run_mru")
            if self.detector.logger is not None:
                self.detector.logger.log(
                    {
                        "source": "process",
                        "verdict": result.verdict,
                        "action": result.recommended_action,
                        "indicators": result.indicators,
                        "kb_ids": result.kb_ids,
                        "excerpt": result.excerpt,
                    }
                )
            findings.append(result)
            if self.warn:
                self.warn(result)
            else:
                print(
                    f"[ClickFix] process {result.verdict}: {proc.name} "
                    f"from {proc.parent_name} — {result.recommended_action}",
                    flush=True,
                )
        return findings

    def status(self) -> dict[str, Any]:
        return {
            "platform": sys.platform,
            "read_only": True,
            "kills_processes": False,
            "correlate_run_mru": self.correlate_run_mru,
        }
