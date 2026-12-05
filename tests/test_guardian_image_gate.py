"""Guardian quality gate wired into the image pipeline."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from monster_ai.app import create_app
from monster_ai.config import GuardianSettings, Settings, load_settings
from monster_ai.core.generation_repair import GenerationRepair
from monster_ai.core.vram_guard import VramGuard
from monster_ai.modules.guardian.service import GuardianService
from monster_ai.modules.image.comfyui import ImageService
from monster_ai.modules.image.guardian_quality import (
    apply_guardian_quality_gate,
    guardian_quality_payload,
)
from monster_ai.modules.image.quality import QualityIssue, QualityReport
from monster_ai.modules.mini.quality_guard import quality_passed
from monster_ai.modules.prompt.enhancer import PromptEnhancer
from monster_ai.modules.prompt.refinement import RefinedPrompt


class _Gate:
    def __init__(self, threshold: float = 0.70) -> None:
        self.threshold = threshold
        self.calls: list[tuple[float, bool | None]] = []

    def quality_gate(self, score: float, scorer_passed: bool | None = None) -> dict:
        self.calls.append((score, scorer_passed))
        score_ok = score >= self.threshold
        passed = score_ok if scorer_passed is None else (score_ok and scorer_passed)
        return {
            "score": score,
            "threshold": self.threshold,
            "passed": passed,
            "score_ok": score_ok,
            "status": "pass" if passed else "fail",
            "action": None if passed else "retry_generation",
            "scorer_passed": scorer_passed,
            "toddler": {"stage": "infant", "quality_success_rate": 1.0 if passed else 0.0},
        }


def test_apply_gate_rejects_low_score_that_scorer_accepted() -> None:
    gate = _Gate()
    report = QualityReport(passed=True, score=0.42, reasons=["rules ok"])
    updated, decision = apply_guardian_quality_gate(report, gate)
    assert decision is not None
    assert decision["passed"] is False
    assert updated.passed is False
    assert report.passed is True
    assert any("guardian_quality_gate" in reason for reason in updated.reasons)
    assert gate.calls == [(0.42, True)]


def test_apply_gate_keeps_scorer_failure() -> None:
    gate = _Gate()
    report = QualityReport(
        passed=False,
        score=0.91,
        issues=[QualityIssue.LOW_EDGE],
        reasons=["blurry"],
    )
    updated, decision = apply_guardian_quality_gate(report, gate)
    assert updated.passed is False
    assert decision is not None
    assert decision["passed"] is False
    assert decision["score_ok"] is True
    assert updated.reasons == ["blurry"]


def test_apply_gate_passes_when_both_agree() -> None:
    report = QualityReport(passed=True, score=0.88)
    updated, decision = apply_guardian_quality_gate(report, _Gate())
    assert updated.passed is True
    assert decision is not None and decision["passed"] is True
    payload = guardian_quality_payload(decision)
    assert payload is not None
    assert payload["toddler_stage"] == "infant"
    assert payload["action"] is None


def test_missing_gate_is_a_noop() -> None:
    report = QualityReport(passed=True, score=0.2)
    updated, decision = apply_guardian_quality_gate(report, None)
    assert updated is report
    assert decision is None
    assert guardian_quality_payload(None) is None


def test_quality_passed_honors_guardian_score_miss() -> None:
    blocked = {
        "quality": {
            "passed": True,
            "score": 0.6,
            "guardian": {"passed": False, "score_ok": False, "threshold": 0.7},
        }
    }
    assert quality_passed(blocked, min_score=0.52) is False
    soft = {
        "quality": {
            "passed": False,
            "score": 0.8,
            "guardian": {"passed": False, "score_ok": True},
        }
    }
    assert quality_passed(soft, min_score=0.52) is True


def test_guardian_service_combines_scorer_and_threshold(tmp_path: Path) -> None:
    svc = GuardianService(
        GuardianSettings(
            data_dir=str(tmp_path / "guardian"),
            training_encryption_enabled=False,
            min_quality_score=0.70,
        )
    )
    high = svc.quality_gate(0.85)
    assert high["passed"] is True
    assert high["score_ok"] is True
    assert "scorer_passed" not in high

    low = svc.quality_gate(0.55)
    assert low["passed"] is False
    assert low["action"] == "retry_generation"

    scorer_fail = svc.quality_gate(0.91, scorer_passed=False)
    assert scorer_fail["passed"] is False
    assert scorer_fail["score_ok"] is True
    assert scorer_fail["scorer_passed"] is False

    status = svc.toddler_status()
    assert status["milestones"]["quality_attempts"] == 3
    assert status["milestones"]["quality_passes"] == 1


def _image_service(tmp_path: Path, gate: _Gate | GuardianService | None) -> ImageService:
    settings = Settings()
    settings.modules.image.enabled = True
    settings.modules.image.output_dir = str(tmp_path / "outputs")
    settings.modules.image.quality.enabled = True
    settings.modules.image.quality.max_retries = 1
    settings.modules.image.quality.data_dir = str(tmp_path / "quality")
    settings.modules.image.quality.save_good = False
    settings.modules.image.quality.save_bad = False
    settings.modules.image.quality.auto_lora_on_retry = False
    settings.modules.prompt.enabled = False
    repair = AsyncMock()
    image = ImageService(
        settings,
        repair,
        GenerationRepair(max_retries=0),
        VramGuard(),
        PromptEnhancer(settings, repair),
        guardian_gate=gate,
    )

    async def _refine(positive: str, negative: str, _report: QualityReport, _attempt: int) -> RefinedPrompt:
        return RefinedPrompt(positive=positive, negative=negative)

    image.prompt_refiner.refine = _refine  # type: ignore[method-assign]
    image.list_loras = AsyncMock(return_value=[])  # type: ignore[method-assign]
    image.client.list_checkpoints = AsyncMock(return_value=["model.safetensors"])
    image.client.resolve_checkpoint_name = AsyncMock(return_value=("model.safetensors", None))
    image.gen_repair.run = AsyncMock(return_value=tmp_path / "out.png")  # type: ignore[method-assign]
    return image


@pytest.mark.asyncio
async def test_generate_retries_until_guardian_gate_passes(tmp_path: Path) -> None:
    gate = _Gate(threshold=0.70)
    image = _image_service(tmp_path, gate)
    scores = iter(
        [
            QualityReport(passed=True, score=0.40, reasons=["flat but not blank"]),
            QualityReport(passed=True, score=0.86),
        ]
    )

    def _evaluate(_path: Path, _prompt: str) -> QualityReport:
        return next(scores)

    image.quality_scorer.evaluate = _evaluate  # type: ignore[method-assign]
    result = await image.generate("a lantern in the rain", enhance_prompt=False, record_history=False)
    assert result["quality"]["passed"] is True
    assert result["quality"]["attempts"] == 2
    assert result["quality"]["guardian"]["passed"] is True
    assert result["quality"]["guardian"]["threshold"] == 0.70
    assert result["quality"]["guardian"]["toddler_stage"] == "infant"
    assert gate.calls == [(0.40, True), (0.86, True)]
    assert image.gen_repair.run.await_count == 2


@pytest.mark.asyncio
async def test_generate_rejects_when_gate_never_passes(tmp_path: Path) -> None:
    gate = _Gate(threshold=0.70)
    image = _image_service(tmp_path, gate)
    image.quality_scorer.evaluate = lambda _path, _prompt: QualityReport(  # type: ignore[method-assign]
        passed=True,
        score=0.33,
    )
    with pytest.raises(RuntimeError, match="quality_rejected:low_score"):
        await image.generate("still life", enhance_prompt=False, record_history=False)
    assert len(gate.calls) == 2


@pytest.mark.asyncio
async def test_generate_without_gate_accepts_scorer_pass(tmp_path: Path) -> None:
    image = _image_service(tmp_path, None)
    image.quality_scorer.evaluate = lambda _path, _prompt: QualityReport(  # type: ignore[method-assign]
        passed=True,
        score=0.40,
    )
    result = await image.generate("sketch", enhance_prompt=False, record_history=False)
    assert result["quality"]["passed"] is True
    assert "guardian" not in result["quality"]
    assert result["quality"]["attempts"] == 1


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "guardian:\n  enabled: true\n  data_dir: ./data/guardian\n",
        encoding="utf-8",
    )
    settings = load_settings(cfg)
    settings.protection.monsterlock.enabled = False
    settings.protection.monsterlock.self_destruct_enabled = False
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


def test_app_attaches_guardian_gate_to_image_service(client: TestClient) -> None:
    image = client.app.state.image
    guardian = client.app.state.guardian
    assert image.guardian_gate is guardian
    assert guardian.settings.enabled is True
