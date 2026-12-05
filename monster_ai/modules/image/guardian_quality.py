"""Guardian quality gate applied to scored image outputs.

The image scorer still owns pixel and prompt issues. Guardian owns the
numeric threshold (`min_quality_score`) and toddler learning record.
A score below the threshold forces another generation attempt. A scorer
failure stays a failure even when the numeric score is above the threshold.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Protocol

from monster_ai.modules.image.quality import QualityReport


class GuardianQualityGate(Protocol):
    def quality_gate(
        self,
        score: float,
        scorer_passed: bool | None = None,
    ) -> dict[str, Any]: ...


def apply_guardian_quality_gate(
    report: QualityReport,
    gate: GuardianQualityGate | None,
) -> tuple[QualityReport, dict[str, Any] | None]:
    """Record the score with Guardian and fail the report when the gate rejects it."""
    if gate is None:
        return report, None
    decision = gate.quality_gate(float(report.score), scorer_passed=report.passed)
    if not isinstance(decision, dict):
        return report, None
    if decision.get("passed") is False and report.passed:
        threshold = decision.get("threshold")
        report = replace(
            report,
            passed=False,
            reasons=[
                *report.reasons,
                f"guardian_quality_gate score={report.score:.4f} < {threshold}",
            ],
        )
    return report, decision


def guardian_quality_payload(decision: dict[str, Any] | None) -> dict[str, Any] | None:
    """Compact gate decision safe to attach to an image API response."""
    if not decision:
        return None
    toddler = decision.get("toddler")
    stage = None
    rate = None
    if isinstance(toddler, dict):
        stage = toddler.get("stage")
        rate = toddler.get("quality_success_rate")
    return {
        "passed": bool(decision.get("passed")),
        "score_ok": decision.get("score_ok"),
        "threshold": decision.get("threshold"),
        "status": decision.get("status"),
        "action": decision.get("action"),
        "score": decision.get("score"),
        "scorer_passed": decision.get("scorer_passed"),
        "toddler_stage": stage,
        "quality_success_rate": rate,
    }
