"""ClickFix detector: knowledge base first, then rules, then optional local AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from monster_ai.modules.guardian.clickfix.ai_judge import LocalAIJudge, fallback_judgment
from monster_ai.modules.guardian.clickfix.indicators import (
    extract_feature_tokens,
    extract_lure_phrases,
    match_command_indicators,
    match_lure_indicators,
    match_process_indicators,
)
from monster_ai.modules.guardian.clickfix.knowledge_base import ClickFixKnowledgeBase
from monster_ai.modules.guardian.clickfix.logger import ClickFixLogger
from monster_ai.modules.guardian.clickfix.redact import redact_excerpt

_RANK = {"no": 0, "suspicious": 1, "yes": 2}


@dataclass
class DetectionResult:
    verdict: str
    reasons: list[str] = field(default_factory=list)
    indicators: list[str] = field(default_factory=list)
    recommended_action: str = "allow"
    excerpt: str = ""
    source: str = "text"
    kb_ids: list[str] = field(default_factory=list)
    kb_status: str | None = None
    matched_from: list[str] = field(default_factory=list)
    learned_id: str | None = None
    ai: dict[str, Any] | None = None
    clipboard_cleared: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "reasons": list(self.reasons),
            "indicators": list(self.indicators),
            "recommended_action": self.recommended_action,
            "excerpt": self.excerpt,
            "source": self.source,
            "kb_ids": list(self.kb_ids),
            "kb_status": self.kb_status,
            "matched_from": list(self.matched_from),
            "learned_id": self.learned_id,
            "ai": self.ai,
            "clipboard_cleared": self.clipboard_cleared,
        }


def _raise(current: str, incoming: str) -> str:
    return incoming if _RANK.get(incoming, 0) > _RANK.get(current, 0) else current


class ClickFixDetector:
    def __init__(
        self,
        knowledge_base: ClickFixKnowledgeBase,
        *,
        logger: ClickFixLogger | None = None,
        judge: LocalAIJudge | None = None,
        learn: bool = True,
        log_detections: bool = True,
    ) -> None:
        self.knowledge_base = knowledge_base
        self.logger = logger
        self.judge = judge or LocalAIJudge(enabled=False)
        self.learn = learn
        self.log_detections = log_detections

    def analyze(
        self,
        text: str,
        *,
        source: str = "text",
        extra_indicators: list[str] | None = None,
        log: bool | None = None,
    ) -> DetectionResult:
        excerpt = redact_excerpt(text)
        result = DetectionResult(verdict="no", excerpt=excerpt, source=source)
        features = extract_feature_tokens(text)
        for item in extra_indicators or []:
            if item not in features:
                features.append(item)

        kb_hits = self.knowledge_base.match(text, extra_indicators=extra_indicators)
        if kb_hits:
            result.matched_from.append("knowledge_base")
            result.kb_ids = [str(row.get("id")) for row in kb_hits]
            result.kb_status = str(kb_hits[0].get("status"))
            for row in kb_hits:
                for indicator in row.get("indicators") or []:
                    if indicator not in result.indicators:
                        result.indicators.append(str(indicator))
                result.reasons.append(f"kb:{row.get('status')}:{row.get('id')}")
            result.verdict = "yes" if result.kb_status == "approved" else "suspicious"
            result.recommended_action = "warn"

        rule_hits = match_command_indicators(text) + match_lure_indicators(text)
        if rule_hits:
            result.matched_from.append("rules")
            for hit in rule_hits:
                result.reasons.append(f"rule:{hit.rule_id}")
                for indicator in hit.indicators:
                    if indicator not in result.indicators:
                        result.indicators.append(indicator)
                result.verdict = _raise(result.verdict, hit.severity)
            if result.verdict != "no":
                result.recommended_action = "warn" if result.verdict == "yes" else "review"

        judgment = None
        if self.judge.enabled:
            judgment = self.judge.judge(text, source=source)
        if judgment is None:
            fallback = fallback_judgment(
                rule_hit=any(item.severity == "yes" for item in rule_hits),
                kb_hit=bool(kb_hits),
                suspicious=result.verdict == "suspicious",
                red_flags=list(result.indicators),
            )
            result.ai = fallback.to_dict()
        else:
            result.matched_from.append("local_llm")
            result.ai = judgment.to_dict()
            result.verdict = _raise(result.verdict, judgment.verdict)
            for flag in judgment.red_flags:
                if flag not in result.reasons:
                    result.reasons.append(f"ai:{flag}")
            if result.verdict != "no":
                result.recommended_action = judgment.recommended_action or result.recommended_action

        if result.verdict != "no" and self.learn:
            learned = self._learn_if_new(text, source=source, features=features, result=result)
            if learned:
                result.learned_id = learned["id"]
                result.reasons.append(f"learned_pending:{learned['id']}")

        should_log = self.log_detections if log is None else log
        if should_log and result.verdict != "no" and self.logger is not None:
            self.logger.log(
                {
                    "source": source,
                    "verdict": result.verdict,
                    "action": result.recommended_action,
                    "indicators": result.indicators,
                    "kb_ids": result.kb_ids,
                    "excerpt": excerpt,
                }
            )
        return result

    def analyze_process(
        self,
        *,
        parent_name: str,
        process_name: str,
        command_line: str,
        log: bool | None = None,
    ) -> DetectionResult:
        extra = []
        parent = (parent_name or "").lower().replace(".exe", "")
        child = (process_name or "").lower().replace(".exe", "")
        if parent:
            extra.append(parent)
        if child:
            extra.append(child)
        result = self.analyze(
            command_line,
            source="process",
            extra_indicators=extra,
            log=False,
        )
        process_hits = match_process_indicators(
            parent_name=parent_name,
            process_name=process_name,
            command_line=command_line,
        )
        if process_hits:
            if "rules" not in result.matched_from:
                result.matched_from.append("rules")
            for hit in process_hits:
                result.reasons.append(f"rule:{hit.rule_id}")
                for indicator in hit.indicators:
                    if indicator not in result.indicators:
                        result.indicators.append(indicator)
                result.verdict = _raise(result.verdict, hit.severity)
            if result.verdict != "no":
                result.recommended_action = "warn" if result.verdict == "yes" else "review"
        if result.verdict != "no" and self.learn and not result.learned_id:
            learned = self._learn_if_new(
                command_line,
                source="process",
                features=extract_feature_tokens(command_line) + extra,
                result=result,
            )
            if learned:
                result.learned_id = learned["id"]
                result.reasons.append(f"learned_pending:{learned['id']}")
        should_log = self.log_detections if log is None else log
        if should_log and result.verdict != "no" and self.logger is not None:
            self.logger.log(
                {
                    "source": "process",
                    "verdict": result.verdict,
                    "action": result.recommended_action,
                    "indicators": result.indicators,
                    "kb_ids": result.kb_ids,
                    "excerpt": result.excerpt,
                }
            )
        return result

    def _learn_if_new(
        self,
        text: str,
        *,
        source: str,
        features: list[str],
        result: DetectionResult,
    ) -> dict[str, Any] | None:
        phrases = extract_lure_phrases(text)
        category = "page_wording" if source in {"page", "clipboard"} and phrases else "command_pattern"
        if source == "process":
            category = "process_behavior"
        indicators = list(features or result.indicators)
        if not indicators and not phrases:
            return None
        # Seed and earlier reviews already cover the core indicator set. Learn
        # when wording or a feature combination is not yet in the knowledge base.
        if result.kb_status == "approved" and not phrases:
            return None
        return self.knowledge_base.learn(
            category=category,
            indicators=indicators or list(result.indicators),
            excerpt=text,
            notes=f"Learned from {source} detection.",
            phrases=phrases or None,
        )
