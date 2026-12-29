"""Local ClickFix knowledge base with review, versioning, and export."""

from __future__ import annotations

import json
import shutil
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from monster_ai.modules.guardian.clickfix.indicators import extract_feature_tokens, normalize
from monster_ai.modules.guardian.clickfix.redact import redact_excerpt

SCHEMA_VERSION = 1
SEED_PATH = Path(__file__).with_name("seed_knowledge_base.json")
_MATCHABLE = {"approved", "pending"}
_ALIASES = {
    "paste": {"paste", "paste_or_run", "paste_instruction", "ctrl+v"},
    "paste_or_run": {"paste", "paste_or_run", "paste_instruction", "ctrl+v"},
    "paste_instruction": {"paste", "paste_or_run", "paste_instruction", "ctrl+v"},
    "ctrl+v": {"ctrl+v", "paste", "paste_or_run", "paste_instruction"},
    "encodedcommand": {"encodedcommand", "base64"},
    "irm_or_iwr": {"irm_or_iwr", "download_cradle"},
    "download_cradle": {"download_cradle", "irm_or_iwr"},
}


def _expand_features(features: set[str]) -> set[str]:
    expanded = set(features)
    for item in list(features):
        expanded.update(_ALIASES.get(item, {item}))
    return expanded


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def default_runtime_dir(data_dir: str | Path = "data/guardian") -> Path:
    return Path(data_dir) / "clickfix"


def variant_key(category: str, indicators: list[str]) -> str:
    cleaned = sorted({item.strip().lower() for item in indicators if item and item.strip()})
    return f"{category}:{','.join(cleaned)}"


def _bump_patch(version: str) -> str:
    parts = (version or "1.0.0").split(".")
    while len(parts) < 3:
        parts.append("0")
    try:
        parts[2] = str(int(parts[2]) + 1)
    except ValueError:
        parts[2] = "1"
    return ".".join(parts[:3])


class ClickFixKnowledgeBase:
    """JSON knowledge base. Newly learned patterns stay pending until reviewed."""

    def __init__(self, path: str | Path, *, seed_path: str | Path | None = None) -> None:
        self.path = Path(path)
        self.seed_path = Path(seed_path) if seed_path else SEED_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.is_file():
            self._install_seed()
        self._data = self._load()
        self._merge_missing_seed_patterns()

    def _install_seed(self) -> None:
        if self.seed_path.is_file():
            shutil.copyfile(self.seed_path, self.path)
            return
        self.path.write_text(
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "kb_version": "1.0.0",
                    "updated_at": utc_now(),
                    "patterns": [],
                    "history": [],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    def _load(self) -> dict[str, Any]:
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        raw.setdefault("schema_version", SCHEMA_VERSION)
        raw.setdefault("kb_version", "1.0.0")
        raw.setdefault("patterns", [])
        raw.setdefault("history", [])
        return raw

    def _merge_missing_seed_patterns(self) -> None:
        """Append new seed ids to an existing runtime knowledge base.

        Learned, approved, and rejected rows stay in place. Existing seed ids
        are not rewritten, so a local review is preserved.
        """
        if not self.seed_path.is_file():
            return
        try:
            seed = json.loads(self.seed_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        existing_ids = {row.get("id") for row in self._data.get("patterns", [])}
        added: list[str] = []
        for pattern in seed.get("patterns") or []:
            pattern_id = pattern.get("id")
            if not pattern_id or pattern_id in existing_ids:
                continue
            self._data.setdefault("patterns", []).append(deepcopy(pattern))
            existing_ids.add(pattern_id)
            added.append(str(pattern_id))
        if not added:
            return
        self._record_history("seed_merge", ",".join(added))
        self.save()

    def save(self) -> None:
        self._data["updated_at"] = utc_now()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    @property
    def kb_version(self) -> str:
        return str(self._data.get("kb_version", "1.0.0"))

    def snapshot(self) -> dict[str, Any]:
        return deepcopy(self._data)

    def list_patterns(self, status: str | None = None) -> list[dict[str, Any]]:
        rows = list(self._data.get("patterns", []))
        if status:
            rows = [row for row in rows if row.get("status") == status]
        return deepcopy(rows)

    def match(self, text: str, *, extra_indicators: list[str] | None = None) -> list[dict[str, Any]]:
        """Return approved matches first, then pending matches."""
        features = extract_feature_tokens(text)
        for item in extra_indicators or []:
            if item not in features:
                features.append(item)
        feature_set = _expand_features({item.lower() for item in features})
        blob = normalize(text).casefold()
        approved: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        for pattern in self._data.get("patterns", []):
            status = pattern.get("status")
            if status not in _MATCHABLE:
                continue
            if not self._pattern_matches(pattern, feature_set, blob):
                continue
            row = deepcopy(pattern)
            if status == "approved":
                approved.append(row)
            else:
                pending.append(row)
        return approved + pending

    def _pattern_matches(self, pattern: dict[str, Any], features: set[str], blob: str) -> bool:
        spec = pattern.get("match") or {}
        match_type = spec.get("type", "all_indicators")
        if match_type == "all_indicators":
            needed = [str(item).lower() for item in spec.get("indicators") or pattern.get("indicators") or []]
            if needed and all(item in features for item in needed):
                return True
            alt = [str(item).lower() for item in spec.get("alt_indicators") or []]
            return bool(alt) and all(item in features for item in alt)
        if match_type == "any_phrase":
            phrases = [str(item).casefold() for item in spec.get("phrases") or []]
            return any(phrase and phrase in blob for phrase in phrases)
        if match_type == "tokens_and_phrase":
            needed = [str(item).lower() for item in spec.get("indicators") or []]
            phrases = [str(item).casefold() for item in spec.get("phrases") or []]
            token_ok = all(item in features for item in needed) if needed else True
            phrase_ok = any(phrase and phrase in blob for phrase in phrases) if phrases else True
            return token_ok and phrase_ok
        return False

    def has_variant(self, key: str) -> bool:
        return any(row.get("variant_key") == key and row.get("status") != "rejected" for row in self._data["patterns"])

    def learn(
        self,
        *,
        category: str,
        indicators: list[str],
        excerpt: str,
        notes: str = "",
        phrases: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Insert a pending pattern when this variant is new. Returns None if known."""
        key = variant_key(category, indicators)
        if phrases:
            phrase_key = ",".join(sorted({item.casefold() for item in phrases if item}))
            if phrase_key:
                key = f"{key}|{phrase_key}"
        if self.has_variant(key):
            return None
        pattern = {
            "id": f"cf-learned-{uuid4().hex[:12]}",
            "status": "pending",
            "category": category,
            "source": "learned",
            "created_at": utc_now(),
            "reviewed_at": None,
            "reviewer": None,
            "version": 1,
            "variant_key": key,
            "indicators": sorted({item for item in indicators if item}),
            "match": self._learn_match(indicators, phrases),
            "excerpt": redact_excerpt(excerpt),
            "notes": notes or "Learned from a local detection; waiting for human review.",
        }
        self._data["patterns"].append(pattern)
        self._record_history("learn_pending", pattern["id"])
        self.save()
        return deepcopy(pattern)

    def _learn_match(self, indicators: list[str], phrases: list[str] | None) -> dict[str, Any]:
        if phrases:
            return {
                "type": "tokens_and_phrase",
                "indicators": sorted({item for item in indicators if item}),
                "phrases": [item for item in phrases if item],
            }
        return {"type": "all_indicators", "indicators": sorted({item for item in indicators if item})}

    def review(self, pattern_id: str, *, approve: bool, reviewer: str = "local") -> dict[str, Any]:
        for pattern in self._data["patterns"]:
            if pattern.get("id") != pattern_id:
                continue
            if pattern.get("status") not in {"pending", "approved", "rejected"}:
                raise ValueError(f"pattern cannot be reviewed: {pattern_id}")
            pattern["status"] = "approved" if approve else "rejected"
            pattern["reviewed_at"] = utc_now()
            pattern["reviewer"] = reviewer
            pattern["version"] = int(pattern.get("version") or 1) + 1
            self._record_history("approve" if approve else "reject", pattern_id)
            self.save()
            return deepcopy(pattern)
        raise KeyError(pattern_id)

    def export(self, dest: str | Path) -> Path:
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = self.snapshot()
        payload["exported_at"] = utc_now()
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return target

    def _record_history(self, change: str, detail: str) -> None:
        self._data["kb_version"] = _bump_patch(self.kb_version)
        self._data.setdefault("history", []).append(
            {
                "kb_version": self._data["kb_version"],
                "at": utc_now(),
                "change": change,
                "detail": detail,
            }
        )
