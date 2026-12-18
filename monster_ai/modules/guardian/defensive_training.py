"""Automatic defensive training for the two local Guardian environments.

Each cycle runs the in-repo defensive checks, writes pass/fail findings to the
JSON file bridge, reads the other side's findings, and repairs local failures
with the existing policy restore, vulnerability log, error-learning, and
self-heal path. Self-heal runs with Discord, MonsterLock, Ollama, and API
checks turned off.

24/7 mode repeats that cycle until ``--stop``. The default gap between cycles
is 60 seconds and is never shorter than 1 second.

This module does not generate exploits, open ports, enable Discord, or print
tokens. It does not contact any machine except through bridge folders that
already exist on this host.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import signal
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from monster_ai.config import FirewallSettings, OrchestratorSettings
from monster_ai.core.self_heal_orchestrator import SelfHealOrchestrator
from monster_ai.modules.guardian.brain.memory import BrainMemory
from monster_ai.modules.guardian.brain.scam_filter import ScamFilter
from monster_ai.modules.guardian.brain.scam_rules import HIGH_RISK_KEYWORDS, RULES_VERSION
from monster_ai.modules.guardian.brain.vulnerability_logger import VulnerabilityLogger
from monster_ai.modules.guardian.error_learning import ErrorLearningStore
from monster_ai.protection.rules import score_request

logger = logging.getLogger(__name__)

SCHEMA = "guardian.defensive_finding.v1"
DEFAULT_INTERVAL_SECONDS = 60.0
MIN_INTERVAL_SECONDS = 1.0
DEFAULT_PEER_WAIT_SECONDS = 6.0
MAX_PEER_WAIT_SECONDS = 120.0
_SLICE_SECONDS = 0.5
_PEER_POLL_SECONDS = 0.25
_MAX_FINDING_BYTES = 65_536
_BRIDGE_KEEP = 20

PCMCLAW_INBOX = Path("/opt/guardian-bridge/inbox")
PCMCLAW_OUTBOX = Path("/opt/guardian-bridge/outbox")
MONSTERGUARD_INBOX = Path("/app/data/guard/bridge/inbox")
MONSTERGUARD_OUTBOX = Path("/app/data/guard/bridge/outbox")

BUILTIN_CHECK_NAMES = frozenset(
    {
        "scam_rules_loaded",
        "high_risk_keyword_blocks",
        "benign_text_allowed",
        "firewall_traversal_scores",
        "firewall_injection_scores",
        "firewall_benign_allowed",
        "firewall_default_enabled",
        "policy_intact",
    }
)
_ROLE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,32}$")
_CHECK_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class TrainingAlreadyRunning(RuntimeError):
    def __init__(self, pid: int) -> None:
        super().__init__("defensive training already running")
        self.pid = pid


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool


@dataclass(frozen=True)
class BridgeLayout:
    inbox: Path
    outbox: Path
    role: str
    kind: str
    manage_dirs: bool


@dataclass(frozen=True)
class PeerView:
    status: str
    failures: list[str]
    role: str | None
    ok: bool | None


def bounded_interval(seconds: float) -> float:
    """Return a sleep gap of at least one second."""
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL_SECONDS
    if value < MIN_INTERVAL_SECONDS:
        return MIN_INTERVAL_SECONDS
    return value


def bounded_peer_wait(seconds: float) -> float:
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return DEFAULT_PEER_WAIT_SECONDS
    if value < 0:
        return 0.0
    return min(value, MAX_PEER_WAIT_SECONDS)


def normalize_role(role: str | None, default: str = "local") -> str:
    if role and _ROLE_RE.fullmatch(role):
        return role
    if _ROLE_RE.fullmatch(default):
        return default
    return "local"


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def required_policy() -> dict[str, Any]:
    return {
        "defense_every_cycle": True,
        "firewall_enabled": True,
        "scam_screen_enabled": True,
        "repair_on_failure": True,
        "rules_version": RULES_VERSION,
    }


def load_policy(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def policy_is_intact(data: dict[str, Any] | None) -> bool:
    if not isinstance(data, dict):
        return False
    required = required_policy()
    return all(data.get(key) == value for key, value in required.items())


def write_policy(path: Path, policy: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(policy, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)


def resolve_bridge(
    data_dir: Path,
    *,
    inbox: Path | None = None,
    outbox: Path | None = None,
    role: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> BridgeLayout:
    """Pick the file bridge for this host. Never creates the system bridge dirs."""
    env = os.environ if environ is None else environ
    if inbox is not None and outbox is not None:
        return BridgeLayout(
            Path(inbox),
            Path(outbox),
            normalize_role(role, "local"),
            "custom",
            True,
        )
    env_in = str(env.get("GUARDIAN_BRIDGE_INBOX", "")).strip()
    env_out = str(env.get("GUARDIAN_BRIDGE_OUTBOX", "")).strip()
    if env_in and env_out:
        env_role = role or str(env.get("GUARDIAN_ROLE", "")).strip() or None
        return BridgeLayout(Path(env_in), Path(env_out), normalize_role(env_role, "local"), "custom", True)
    if PCMCLAW_INBOX.is_dir() and PCMCLAW_OUTBOX.is_dir():
        return BridgeLayout(PCMCLAW_INBOX, PCMCLAW_OUTBOX, "pcmclaw", "pcmclaw", False)
    if MONSTERGUARD_INBOX.is_dir() and MONSTERGUARD_OUTBOX.is_dir():
        return BridgeLayout(MONSTERGUARD_INBOX, MONSTERGUARD_OUTBOX, "monsterguard", "monsterguard", False)
    return BridgeLayout(
        data_dir / "bridge" / "inbox",
        data_dir / "bridge" / "outbox",
        normalize_role(role, "local"),
        "local",
        True,
    )


def peer_note(bridge: str, peer_status: str) -> str | None:
    if peer_status == "received":
        return None
    if bridge == "local" and peer_status == "absent":
        return (
            "PCMClaw and MonsterGuard bridge folders are not on this machine. "
            "Findings were written to the local bridge."
        )
    if peer_status == "absent":
        return "No peer finding arrived. Start the trainer in the other environment to exchange findings."
    if peer_status == "bridge_unavailable":
        return "Bridge folders could not be written. Results were still saved to brain memory."
    return None


def _run_coro(coro: Any) -> Any:
    try:
        return asyncio.run(coro)
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()


def default_heal(root: Path) -> dict[str, Any]:
    """Run one self-heal cycle without Discord, MonsterLock, Ollama, or API calls."""
    settings = OrchestratorSettings(
        enabled=True,
        check_discord=False,
        check_monsterlock=False,
        check_ollama=False,
        check_api=False,
        auto_recover_monsterlock=False,
    )
    orchestrator = SelfHealOrchestrator(settings, root)
    result = _run_coro(orchestrator.run_cycle())
    return {
        "checks": int(result.get("checks", 0)),
        "recoveries": int(result.get("recoveries", 0)),
        "check_discord": settings.check_discord,
        "check_monsterlock": settings.check_monsterlock,
        "check_ollama": settings.check_ollama,
        "check_api": settings.check_api,
        "auto_recover_monsterlock": settings.auto_recover_monsterlock,
    }


def _small(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(number, 1_000_000))


def check_scam_rules_loaded() -> CheckResult:
    ok = bool(RULES_VERSION) and len(HIGH_RISK_KEYWORDS) > 0
    return CheckResult("scam_rules_loaded", ok)


def check_high_risk_keyword_blocks() -> CheckResult:
    """A keyword already in the defensive rule list must still block."""
    result = ScamFilter().evaluate(HIGH_RISK_KEYWORDS[0], channel="sms")
    ok = result.action == "block" and result.risk_level == "high"
    return CheckResult("high_risk_keyword_blocks", ok)


def check_benign_text_allowed() -> CheckResult:
    result = ScamFilter().evaluate("你好", channel="message")
    ok = result.action == "allow" and result.risk_level == "low"
    return CheckResult("benign_text_allowed", ok)


def check_firewall_traversal_scores() -> CheckResult:
    """The firewall must still flag its built-in traversal marker."""
    result = score_request(path="../", method="GET")
    ok = "path_traversal" in result.reasons and result.score >= 80
    return CheckResult("firewall_traversal_scores", ok)


def check_firewall_injection_scores() -> CheckResult:
    """The firewall must still flag its built-in injection marker."""
    result = score_request(path="/api/chat", body_preview="<script", method="POST")
    ok = "injection_pattern" in result.reasons and result.score >= 70
    return CheckResult("firewall_injection_scores", ok)


def check_firewall_benign_allowed() -> CheckResult:
    result = score_request(path="/api/guardian/status", method="GET")
    ok = result.score == 0 and not result.reasons
    return CheckResult("firewall_benign_allowed", ok)


def check_firewall_default_enabled() -> CheckResult:
    settings = FirewallSettings()
    ok = settings.enabled is True and settings.mode != "disabled"
    return CheckResult("firewall_default_enabled", ok)


def builtin_check_runners(policy_path: Path) -> list[Callable[[], CheckResult]]:
    def check_policy_intact() -> CheckResult:
        if not policy_path.exists():
            write_policy(policy_path, required_policy())
            return CheckResult("policy_intact", True)
        if policy_is_intact(load_policy(policy_path)):
            return CheckResult("policy_intact", True)
        return CheckResult("policy_intact", False)

    return [
        check_scam_rules_loaded,
        check_high_risk_keyword_blocks,
        check_benign_text_allowed,
        check_firewall_traversal_scores,
        check_firewall_injection_scores,
        check_firewall_benign_allowed,
        check_firewall_default_enabled,
        check_policy_intact,
    ]


class DefensiveRepair:
    """Policy restore plus the existing log, learning, and self-heal path."""

    def __init__(
        self,
        *,
        root: Path,
        policy_path: Path,
        vulnerability_logger: VulnerabilityLogger,
        errors: ErrorLearningStore,
        heal: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.root = root
        self.policy_path = policy_path
        self.logger = vulnerability_logger
        self.errors = errors
        self._heal = heal if heal is not None else (lambda: default_heal(root))

    def apply(self, failures: list[CheckResult]) -> dict[str, Any]:
        names: list[str] = []
        for item in failures:
            if _CHECK_RE.fullmatch(item.name) and item.name not in names:
                names.append(item.name)
        actions: list[str] = []
        if "policy_intact" in names or not policy_is_intact(load_policy(self.policy_path)):
            write_policy(self.policy_path, required_policy())
            actions.append("policy_restore")
        for name in names:
            self.logger.log(
                "defensive_training_failure",
                "high",
                channel="message",
                content="",
                reasons=name,
                check=name,
            )
        actions.append("vulnerability_log")
        self.errors.ingest(
            error_type="defensive_training",
            message=",".join(names),
            context="defensive_training",
            source="defensive_training",
            fix_suggestion="Defensive policy was restored and the self-heal cycle ran.",
        )
        actions.append("error_learning")
        heal_checks = 0
        heal_recoveries = 0
        try:
            healed = self._heal()
            heal_checks = _small(healed.get("checks"))
            heal_recoveries = _small(healed.get("recoveries"))
            actions.append("self_heal")
        except Exception as exc:
            logger.warning("defensive self-heal failed: %s", type(exc).__name__)
            actions.append("self_heal_error")
        return {
            "checks": names,
            "actions": actions,
            "heal_checks": heal_checks,
            "heal_recoveries": heal_recoveries,
        }


class DefensiveTrainingLoop:
    def __init__(
        self,
        root: Path,
        data_dir: Path | None = None,
        *,
        inbox: Path | None = None,
        outbox: Path | None = None,
        role: str | None = None,
        peer_wait_seconds: float = DEFAULT_PEER_WAIT_SECONDS,
        sleeper: Callable[[float], None] = time.sleep,
        pid_alive_fn: Callable[[int], bool] = pid_alive,
        heal: Callable[[], dict[str, Any]] | None = None,
        environ: Mapping[str, str] | None = None,
        extra_checks: list[Callable[[], CheckResult]] | None = None,
    ) -> None:
        self.root = Path(root)
        self.data_dir = Path(data_dir) if data_dir is not None else self.root / "data" / "guardian"
        self.bridge = resolve_bridge(
            self.data_dir,
            inbox=inbox,
            outbox=outbox,
            role=role,
            environ=environ,
        )
        self.peer_wait_seconds = bounded_peer_wait(peer_wait_seconds)
        self._sleeper = sleeper
        self._pid_alive = pid_alive_fn
        self._stop = threading.Event()
        self._previous_signals: list[tuple[int, Any]] = []
        self.cycle_index = 0
        self.policy_path = self.data_dir / "defense" / "policy.json"
        self.memory = BrainMemory(self.data_dir / "brain" / "memory.jsonl")
        self.pid_path = self.data_dir / "defense" / "training.pid"
        self.stop_path = self.data_dir / "defense" / "training.stop"
        self.state_path = self.data_dir / "defense" / "training_state.json"
        self._heal = heal
        self._repair: DefensiveRepair | None = None
        self._check_fns = builtin_check_runners(self.policy_path)
        if extra_checks:
            self._check_fns.extend(extra_checks)

    @property
    def repair(self) -> DefensiveRepair:
        if self._repair is None:
            self._repair = DefensiveRepair(
                root=self.root,
                policy_path=self.policy_path,
                vulnerability_logger=VulnerabilityLogger(self.data_dir / "logs"),
                errors=ErrorLearningStore(self.data_dir),
                heal=self._heal,
            )
        return self._repair

    def install_signals(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return

        def handler(signum: int, frame: Any) -> None:
            del signum, frame
            self.request_stop(notify=False)

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                previous = signal.getsignal(sig)
                signal.signal(sig, handler)
            except (ValueError, OSError):
                continue
            self._previous_signals.append((sig, previous))

    def restore_signals(self) -> None:
        for sig, previous in self._previous_signals:
            try:
                signal.signal(sig, previous)
            except (ValueError, OSError):
                continue
        self._previous_signals = []

    def request_stop(self, *, notify: bool = False) -> dict[str, Any]:
        self._stop.set()
        self.stop_path.parent.mkdir(parents=True, exist_ok=True)
        self.stop_path.write_text("stop\n", encoding="utf-8")
        pid = self.read_pid()
        notified = False
        if notify and pid and pid != os.getpid() and self._pid_alive(pid) and os.name != "nt":
            try:
                os.kill(pid, signal.SIGTERM)
                notified = True
            except OSError:
                notified = False
        return {"pid": pid, "notified": notified, "running": bool(pid and self._pid_alive(pid))}

    def clear_stop(self) -> None:
        self._stop.clear()
        try:
            self.stop_path.unlink()
        except OSError:
            return

    def stop_requested(self) -> bool:
        return self._stop.is_set() or self.stop_path.is_file()

    def read_pid(self) -> int | None:
        if not self.pid_path.is_file():
            return None
        try:
            data = json.loads(self.pid_path.read_text(encoding="utf-8"))
            pid = int(data.get("pid"))
        except (OSError, json.JSONDecodeError, TypeError, ValueError, AttributeError):
            return None
        if pid <= 0:
            return None
        return pid

    def already_running(self) -> int | None:
        pid = self.read_pid()
        if pid is None or pid == os.getpid():
            return None
        if self._pid_alive(pid):
            return pid
        return None

    def ensure_not_running(self) -> None:
        other = self.already_running()
        if other is not None:
            raise TrainingAlreadyRunning(other)

    def write_pid(self) -> None:
        self.pid_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"pid": os.getpid()}) + "\n"
        tmp = self.pid_path.with_name(self.pid_path.name + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(self.pid_path)

    def clear_pid(self) -> None:
        try:
            current = self.read_pid()
            if current is not None and current != os.getpid():
                return
            self.pid_path.unlink()
        except OSError:
            return

    def write_state(
        self,
        *,
        running: bool,
        cycles: int,
        last: dict[str, Any] | None,
        interval: float,
        mode: str,
    ) -> None:
        payload = {
            "running": running,
            "pid": os.getpid() if running else None,
            "interval_seconds": interval,
            "mode": mode,
            "cycles": cycles,
            "last_ok": None if last is None else bool(last.get("ok")),
            "last_peer_status": None if last is None else last.get("peer_status"),
            "last_cycle_id": None if last is None else last.get("cycle_id"),
            "memory": str(self.memory.path),
        }
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.state_path)

    def read_state(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def status_snapshot(self) -> dict[str, Any]:
        pid = self.read_pid()
        alive = pid is not None and self._pid_alive(pid)
        state = self.read_state()
        return {
            "running": alive,
            "pid": pid if alive else None,
            "stop_requested": self.stop_path.is_file(),
            "interval_seconds": state.get("interval_seconds"),
            "cycles": state.get("cycles"),
            "last_ok": state.get("last_ok"),
            "last_peer_status": state.get("last_peer_status"),
            "mode": state.get("mode"),
            "memory": str(self.memory.path),
        }

    def run_checks(self) -> list[CheckResult]:
        results: list[CheckResult] = []
        for fn in self._check_fns:
            result = fn()
            if not isinstance(result, CheckResult) or not _CHECK_RE.fullmatch(result.name):
                continue
            results.append(result)
        return results

    def ensure_bridge(self) -> bool:
        if not self.bridge.manage_dirs:
            return self.bridge.inbox.is_dir() and self.bridge.outbox.is_dir()
        try:
            self.bridge.inbox.mkdir(parents=True, exist_ok=True)
            self.bridge.outbox.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        return self.bridge.inbox.is_dir() and self.bridge.outbox.is_dir()

    def _cycle_id(self) -> str:
        return f"c{self.cycle_index}-{int(time.time())}"

    def publish(self, payload: dict[str, Any]) -> Path | None:
        name = f"defensive-{self.bridge.role}-{payload['cycle_id']}.json"
        target = self.bridge.outbox / name
        tmp = target.with_name(target.name + ".tmp")
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(target)
        except OSError:
            return None
        return target

    def read_peer(self) -> PeerView:
        inbox = self.bridge.inbox
        if not inbox.is_dir():
            return PeerView("absent", [], None, None)
        newest: dict[str, Any] | None = None
        newest_key = (-1.0, "")
        try:
            paths = list(inbox.glob("defensive-*.json"))
        except OSError:
            return PeerView("absent", [], None, None)
        for path in paths:
            if path.is_symlink() or not path.is_file():
                continue
            try:
                if path.stat().st_size > _MAX_FINDING_BYTES:
                    continue
                data = json.loads(path.read_text(encoding="utf-8"))
                stamp = path.stat().st_mtime
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict) or data.get("schema") != SCHEMA:
                continue
            role = data.get("role")
            if not isinstance(role, str) or not _ROLE_RE.fullmatch(role) or role == self.bridge.role:
                continue
            key = (stamp, path.name)
            if key >= newest_key:
                newest = data
                newest_key = key
        if newest is None:
            return PeerView("absent", [], None, None)
        failures: list[str] = []
        raw_failures = newest.get("failures")
        if isinstance(raw_failures, list):
            for name in raw_failures:
                if isinstance(name, str) and name in BUILTIN_CHECK_NAMES and name not in failures:
                    failures.append(name)
        peer_ok = newest.get("ok") if isinstance(newest.get("ok"), bool) else None
        return PeerView("received", failures, str(newest.get("role")), peer_ok)

    def wait_for_peer(self) -> PeerView:
        deadline = time.monotonic() + self.peer_wait_seconds
        while True:
            found = self.read_peer()
            if found.status == "received":
                return found
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self.stop_requested():
                return found
            self._sleeper(min(_PEER_POLL_SECONDS, remaining))

    def prune(self, directory: Path) -> None:
        try:
            files = [
                path
                for path in directory.glob("defensive-*.json")
                if path.is_file() and not path.is_symlink()
            ]
        except OSError:
            return
        files.sort(key=lambda path: (path.stat().st_mtime, path.name), reverse=True)
        for old in files[_BRIDGE_KEEP:]:
            try:
                old.unlink()
            except OSError:
                continue

    def run_cycle(self, *, mode: str = "cycle") -> dict[str, Any]:
        self.cycle_index += 1
        cycle_id = self._cycle_id()
        checks = self.run_checks()
        failures = [item for item in checks if not item.ok]
        repairs: list[dict[str, Any]] = []
        if failures:
            repairs.append(self.repair.apply(failures))
            checks = self.run_checks()
            post_ok = all(item.ok for item in checks)
        else:
            post_ok = True
        peer = PeerView("bridge_unavailable", [], None, None)
        if self.ensure_bridge():
            public_checks = [item for item in checks if item.name in BUILTIN_CHECK_NAMES]
            payload = {
                "schema": SCHEMA,
                "role": self.bridge.role,
                "cycle_id": cycle_id,
                "ts": time.time(),
                "ok": post_ok,
                "failures": [item.name for item in failures if item.name in BUILTIN_CHECK_NAMES],
                "checks": [{"name": item.name, "ok": item.ok} for item in public_checks],
                "mode": "24/7" if mode == "24/7" else "cycle",
            }
            if self.publish(payload) is None:
                peer = PeerView("bridge_unavailable", [], None, None)
            else:
                peer = self.wait_for_peer()
                self.prune(self.bridge.outbox)
                self.prune(self.bridge.inbox)
        record = {
            "ts": time.time(),
            "kind": "defensive_training",
            "role": self.bridge.role,
            "cycle_id": cycle_id,
            "risk_level": "high" if failures else "low",
            "action": "repair" if failures else "allow",
            "reasons": [item.name for item in failures],
            "text": None if failures else "defensive checks passed",
            "ok": post_ok,
            "post_repair_ok": post_ok,
            "peer_status": peer.status,
            "peer_role": peer.role,
            "peer_ok": peer.ok,
            "peer_failures": peer.failures,
            "checks": [{"name": item.name, "ok": item.ok} for item in checks],
            "repairs": repairs,
            "mode": "24/7" if mode == "24/7" else "cycle",
            "bridge": self.bridge.kind,
            "rules_version": RULES_VERSION,
        }
        stored = self.memory.append(record)
        logger.info(
            "defensive cycle role=%s ok=%s peer=%s mode=%s",
            stored["role"],
            stored["ok"],
            stored["peer_status"],
            stored["mode"],
        )
        return stored

    def wait_interval(self, seconds: float) -> None:
        remaining = bounded_interval(seconds)
        while remaining > 0:
            if self.stop_requested():
                return
            step = _SLICE_SECONDS if remaining > _SLICE_SECONDS else remaining
            self._sleeper(step)
            remaining -= step

    def run(
        self,
        cycles: int = 1,
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
        *,
        mode: str = "cycle",
        honor_stop_file: bool = False,
    ) -> list[dict[str, Any]]:
        if cycles < 1:
            raise ValueError("cycles must be >= 1")
        interval = bounded_interval(interval_seconds)
        results: list[dict[str, Any]] = []
        for index in range(cycles):
            if self._stop.is_set() or (honor_stop_file and self.stop_path.is_file()):
                break
            results.append(self.run_cycle(mode=mode))
            if index >= cycles - 1:
                break
            if self._stop.is_set() or (honor_stop_file and self.stop_path.is_file()):
                break
            self.wait_interval(interval)
        return results

    def run_forever(self, interval_seconds: float = DEFAULT_INTERVAL_SECONDS) -> dict[str, Any]:
        self.ensure_not_running()
        self.clear_stop()
        self.write_pid()
        interval = bounded_interval(interval_seconds)
        count = 0
        last: dict[str, Any] | None = None
        try:
            self.write_state(running=True, cycles=0, last=None, interval=interval, mode="24/7")
            while not self.stop_requested():
                last = self.run_cycle(mode="24/7")
                count += 1
                self.write_state(running=True, cycles=count, last=last, interval=interval, mode="24/7")
                if self.stop_requested():
                    break
                self.wait_interval(interval)
        finally:
            self.clear_pid()
            self.write_state(running=False, cycles=count, last=last, interval=interval, mode="24/7")
        return {"cycles": count, "last": last, "interval_seconds": interval}


def default_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _resolve_dir(root: Path, value: str | None, default: Path) -> Path:
    if not value:
        return default
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    return path


def _print(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _summary_from_record(
    record: dict[str, Any] | None,
    *,
    mode: str,
    cycles: int,
    interval: float,
    memory: Path,
    role: str,
    bridge: str,
) -> dict[str, Any]:
    peer_status = "absent" if record is None else str(record.get("peer_status") or "absent")
    bridge_kind = str(record.get("bridge") or bridge) if record else bridge
    failures = list(record.get("reasons") or []) if record else []
    ok = True if record is None else bool(record.get("ok"))
    payload: dict[str, Any] = {
        "ok": ok,
        "mode": mode,
        "role": role,
        "bridge": bridge_kind,
        "cycles": cycles,
        "interval_seconds": interval,
        "peer_status": peer_status,
        "memory": str(memory),
        "failures": failures,
    }
    note = peer_note(bridge_kind, peer_status)
    if note:
        payload["note"] = note
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run Guardian defensive training. One cycle is the default. "
            "--forever runs 24/7 until --stop. The default interval is 60 seconds."
        ),
    )
    parser.add_argument("--root", default=None, help="Repository root. Defaults to this checkout.")
    parser.add_argument("--data-dir", default=None, help="Guardian data directory. Default: data/guardian")
    parser.add_argument(
        "--inbox",
        default=None,
        help="Bridge inbox. Default: detect PCMClaw, MonsterGuard, or local.",
    )
    parser.add_argument("--outbox", default=None, help="Bridge outbox. Pair with --inbox.")
    parser.add_argument("--role", default=None, help="Role name when bridge paths are set explicitly.")
    parser.add_argument("--cycles", type=int, default=1, help="Cycles to run when not using --forever.")
    parser.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL_SECONDS,
        help=(
            f"Seconds between cycles (minimum {MIN_INTERVAL_SECONDS:g}, "
            f"default {DEFAULT_INTERVAL_SECONDS:g})."
        ),
    )
    parser.add_argument(
        "--peer-wait",
        type=float,
        default=DEFAULT_PEER_WAIT_SECONDS,
        help=(
            "Seconds to wait for the other environment "
            f"(default {DEFAULT_PEER_WAIT_SECONDS:g})."
        ),
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--forever",
        "--24-7",
        action="store_true",
        help="Keep running defensive cycles until --stop.",
    )
    group.add_argument("--stop", action="store_true", help="Ask the running 24/7 trainer to stop.")
    group.add_argument("--status", action="store_true", help="Show whether the 24/7 trainer is running.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve() if args.root else default_root()
    data_dir = _resolve_dir(root, args.data_dir, root / "data" / "guardian")
    if args.role and not _ROLE_RE.fullmatch(args.role):
        _print({"ok": False, "error": "invalid_role"})
        return 2
    if bool(args.inbox) != bool(args.outbox):
        _print({"ok": False, "error": "inbox_and_outbox_required"})
        return 2
    if not args.forever and not args.stop and not args.status and args.cycles < 1:
        _print({"ok": False, "error": "invalid_cycles"})
        return 2

    inbox = _resolve_dir(root, args.inbox, root) if args.inbox else None
    outbox = _resolve_dir(root, args.outbox, root) if args.outbox else None
    loop = DefensiveTrainingLoop(
        root,
        data_dir,
        inbox=inbox,
        outbox=outbox,
        role=args.role,
        peer_wait_seconds=args.peer_wait,
    )
    if args.status:
        _print(loop.status_snapshot())
        return 0
    if args.stop:
        stopped = loop.request_stop(notify=True)
        _print({"ok": True, "stopped": True, "running": stopped["running"], "notified": stopped["notified"]})
        return 0

    interval = bounded_interval(args.interval)
    loop.install_signals()
    try:
        try:
            loop.ensure_not_running()
        except TrainingAlreadyRunning as exc:
            _print({"ok": False, "error": "already_running", "pid": exc.pid})
            return 2
        loop.clear_stop()
        try:
            exit_code = _run_training(loop, args, interval)
        except TrainingAlreadyRunning as exc:
            _print({"ok": False, "error": "already_running", "pid": exc.pid})
            return 2
        return exit_code
    finally:
        loop.restore_signals()


def _run_training(loop: DefensiveTrainingLoop, args: argparse.Namespace, interval: float) -> int:
    if args.forever:
        outcome = loop.run_forever(interval)
        last = outcome.get("last")
        summary = _summary_from_record(
            last if isinstance(last, dict) else None,
            mode="24/7",
            cycles=int(outcome.get("cycles", 0)),
            interval=float(outcome.get("interval_seconds", interval)),
            memory=loop.memory.path,
            role=loop.bridge.role,
            bridge=loop.bridge.kind,
        )
    else:
        loop.write_pid()
        try:
            results = loop.run(args.cycles, interval, honor_stop_file=True)
        finally:
            loop.clear_pid()
        last = results[-1] if results else None
        loop.write_state(
            running=False,
            cycles=len(results),
            last=last,
            interval=interval,
            mode="cycle",
        )
        summary = _summary_from_record(
            last,
            mode="cycle",
            cycles=len(results),
            interval=interval,
            memory=loop.memory.path,
            role=loop.bridge.role,
            bridge=loop.bridge.kind,
        )
    _print(summary)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
