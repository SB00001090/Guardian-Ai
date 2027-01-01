"""Input gate: scam screen, then mask, then mask again before the audit log."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from monster_ai.modules.guardian.brain.personal_mask import mask_personal_data
from monster_ai.modules.guardian.brain.prompts import HIGH_WARNING, medium_system_note, medium_warning
from monster_ai.modules.guardian.brain.scam_filter import ScamFilter
from monster_ai.modules.guardian.brain.vulnerability_logger import VulnerabilityLogger

_BLOCKED_PLACEHOLDER = "[已攔截高風險詐騙內容]"


def brain_log_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / "brain" / "screen.jsonl"


@dataclass
class ScreenResult:
    risk_level: str
    reasons: list[str] = field(default_factory=list)
    action: str = "allow"
    channel: str = "message"
    warning: str = ""
    system_note: str = ""
    stored_text: str = ""
    blocked: bool = False

    def public_dict(self) -> dict[str, object]:
        return {
            "risk_level": self.risk_level,
            "reasons": list(self.reasons),
            "action": self.action,
            "channel": self.channel,
            "warning": self.warning,
            "blocked": self.blocked,
            "stored_text": self.stored_text,
        }


class BrainGate:
    def __init__(
        self,
        log_path: Path | str | None = None,
        scam_filter: ScamFilter | None = None,
        vulnerability_logger: VulnerabilityLogger | None = None,
    ) -> None:
        self.log_path = Path(log_path) if log_path else Path("data/guardian/brain/screen.jsonl")
        self.vulnerability_logger = (
            vulnerability_logger if vulnerability_logger is not None else VulnerabilityLogger()
        )
        if scam_filter is None:
            self.scam_filter = ScamFilter(vulnerability_logger=self.vulnerability_logger)
        else:
            self.scam_filter = scam_filter
            if self.scam_filter.vulnerability_logger is None:
                self.scam_filter.vulnerability_logger = self.vulnerability_logger

    def screen(
        self,
        text: str,
        *,
        channel: str,
        known_contact: bool = False,
        number: str | None = None,
        sender: str | None = None,
        network_type: str | None = None,
        write_log: bool = True,
    ) -> ScreenResult:
        assessment = self.scam_filter.evaluate(
            text,
            channel=channel,
            known_contact=known_contact,
            number=number,
            sender=sender,
            network_type=network_type,
        )
        blocked = assessment.action == "block"
        if blocked:
            warning = HIGH_WARNING
            system_note = ""
            stored = _BLOCKED_PLACEHOLDER
        elif assessment.action == "warn":
            warning = medium_warning(assessment.reasons)
            system_note = medium_system_note(assessment.reasons)
            stored = mask_personal_data(text)
        else:
            warning = ""
            system_note = ""
            stored = mask_personal_data(text)

        result = ScreenResult(
            risk_level=assessment.risk_level,
            reasons=list(assessment.reasons),
            action=assessment.action,
            channel=assessment.channel,
            warning=warning,
            system_note=system_note,
            stored_text=stored,
            blocked=blocked,
        )
        if write_log:
            self.write_log(result)
        return result

    def write_log(self, result: ScreenResult) -> None:
        """Persist a masked audit line. High-risk bodies are omitted."""
        text: str | None
        if result.action == "block" or result.risk_level == "high":
            text = None
        elif result.risk_level == "medium":
            text = result.stored_text[:180]
        else:
            text = None
        record = {
            "ts": time.time(),
            "channel": result.channel,
            "risk_level": result.risk_level,
            "action": result.action,
            "reasons": result.reasons,
            "text": text,
        }
        # Second mask pass immediately before the log write.
        line = mask_personal_data(json.dumps(record, ensure_ascii=False))
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
