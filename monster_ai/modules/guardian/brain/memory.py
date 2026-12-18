"""Append-only Guardian brain memory.

Rows keep the brain screen-log fields ``ts``, ``channel``, ``risk_level``,
``action``, ``reasons``, and ``text``. Training adds defensive fields beside
those. High-risk rows store no text body. The serialized line is personal-data
masked before it is written, matching ``BrainGate.write_log``.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from monster_ai.modules.guardian.brain.personal_mask import mask_personal_data

_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_ROLE = re.compile(r"^[a-z][a-z0-9_-]{0,32}$")
_CYCLE = re.compile(r"^c[0-9]+-[0-9]+$")
_TOKEN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_PEER_STATUS = {"absent", "received", "bridge_unavailable"}
_BRIDGE = {"local", "pcmclaw", "monsterguard", "custom"}
_MODE = {"cycle", "24/7"}
_RISK = {"low", "medium", "high"}
_ACTION = {"allow", "repair"}
_REPAIR_ACTIONS = {
    "policy_restore",
    "vulnerability_log",
    "error_learning",
    "self_heal",
    "self_heal_error",
}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    names: list[str] = []
    for item in value:
        if isinstance(item, str) and _NAME.fullmatch(item) and item not in names:
            names.append(item)
        if len(names) >= 32:
            break
    return names


def _checks(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            continue
        cleaned.append({"name": name, "ok": bool(item.get("ok"))})
        if len(cleaned) >= 32:
            break
    return cleaned


def _small_int(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    if number < 0:
        return 0
    return min(number, 1_000_000)


def _repairs(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        actions = item.get("actions")
        safe_actions: list[str] = []
        if isinstance(actions, list):
            for action in actions:
                if action in _REPAIR_ACTIONS and action not in safe_actions:
                    safe_actions.append(action)
        cleaned.append(
            {
                "checks": _names(item.get("checks")),
                "actions": safe_actions,
                "heal_checks": _small_int(item.get("heal_checks")),
                "heal_recoveries": _small_int(item.get("heal_recoveries")),
            }
        )
        if len(cleaned) >= 8:
            break
    return cleaned


class BrainMemory:
    """Writer for ``data/guardian/brain/memory.jsonl``."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        risk = record.get("risk_level")
        if risk not in _RISK:
            risk = "low"
        text = record.get("text")
        if risk == "high" or not isinstance(text, str):
            stored_text = None
        else:
            stored_text = text[:200]
        role = record.get("role")
        cycle_id = record.get("cycle_id")
        peer_role = record.get("peer_role")
        rules_version = record.get("rules_version")
        kind = record.get("kind")
        stored: dict[str, Any] = {
            "ts": float(record["ts"]) if _is_number(record.get("ts")) else time.time(),
            "kind": kind if isinstance(kind, str) and _KIND.fullmatch(kind) else "defensive_training",
            "channel": "defensive_training",
            "role": role if isinstance(role, str) and _ROLE.fullmatch(role) else "local",
            "cycle_id": cycle_id if isinstance(cycle_id, str) and _CYCLE.fullmatch(cycle_id) else None,
            "risk_level": risk,
            "action": record.get("action") if record.get("action") in _ACTION else "allow",
            "reasons": _names(record.get("reasons")),
            "text": stored_text,
            "ok": bool(record.get("ok")),
            "post_repair_ok": bool(record.get("post_repair_ok", record.get("ok"))),
            "peer_status": (
                record.get("peer_status") if record.get("peer_status") in _PEER_STATUS else "absent"
            ),
            "peer_role": peer_role if isinstance(peer_role, str) and _ROLE.fullmatch(peer_role) else None,
            "peer_ok": record.get("peer_ok") if isinstance(record.get("peer_ok"), bool) else None,
            "peer_failures": _names(record.get("peer_failures")),
            "checks": _checks(record.get("checks")),
            "repairs": _repairs(record.get("repairs")),
            "mode": record.get("mode") if record.get("mode") in _MODE else "cycle",
            "bridge": record.get("bridge") if record.get("bridge") in _BRIDGE else "local",
            "rules_version": (
                rules_version
                if isinstance(rules_version, str) and _TOKEN.fullmatch(rules_version)
                else None
            ),
        }
        line = mask_personal_data(json.dumps(stored, ensure_ascii=False, sort_keys=True))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        return stored
