"""Optional local LLM judgment for ClickFix. Falls back to rules when unavailable."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse

from monster_ai.modules.guardian.clickfix.redact import redact_excerpt

JUDGE_SYSTEM = """You are a local defensive classifier for ClickFix social-engineering.
Return JSON only:
{"verdict":"yes|no|suspicious","red_flags":["..."],"recommended_action":"warn|allow|review"}
Decide whether the excerpt looks like a fake verification lure, an AI or
deepfake impersonation that asks the user to paste or run a command, or a
paste-and-run command. Do not generate commands, payloads, or attack steps."""

_JSON = re.compile(r"\{.*\}", re.S)
GenerateFn = Callable[[str, str], str]


@dataclass
class Judgment:
    verdict: str
    red_flags: list[str] = field(default_factory=list)
    recommended_action: str = "allow"
    backend: str = "rules"

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "red_flags": list(self.red_flags),
            "recommended_action": self.recommended_action,
            "backend": self.backend,
        }


def is_local_llm_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def fallback_judgment(
    *,
    rule_hit: bool,
    kb_hit: bool,
    suspicious: bool,
    red_flags: list[str],
) -> Judgment:
    if rule_hit or kb_hit:
        return Judgment(
            verdict="yes",
            red_flags=red_flags or ["rule_or_kb_match"],
            recommended_action="warn",
            backend="knowledge_base" if kb_hit and not rule_hit else "rules",
        )
    if suspicious:
        return Judgment(
            verdict="suspicious",
            red_flags=red_flags or ["weak_indicator"],
            recommended_action="review",
            backend="rules",
        )
    return Judgment(verdict="no", red_flags=[], recommended_action="allow", backend="rules")


def parse_judgment(text: str) -> Judgment | None:
    match = _JSON.search(text or "")
    if not match:
        return None
    try:
        data = json.loads(match.group())
    except json.JSONDecodeError:
        return None
    verdict = str(data.get("verdict", "")).strip().lower()
    if verdict not in {"yes", "no", "suspicious"}:
        return None
    flags = data.get("red_flags") or []
    if not isinstance(flags, list):
        flags = [str(flags)]
    action = str(data.get("recommended_action") or ("warn" if verdict != "no" else "allow"))
    return Judgment(
        verdict=verdict,
        red_flags=[str(item) for item in flags][:12],
        recommended_action=action,
        backend="local_llm",
    )


class LocalAIJudge:
    """Call a local model when configured. Never uses a remote cloud API by default."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        ollama_url: str = "http://127.0.0.1:11434",
        model: str = "llama3.2:3b",
        timeout_seconds: float = 8.0,
        generate: GenerateFn | None = None,
        allow_remote: bool = False,
    ) -> None:
        self.enabled = enabled
        self.ollama_url = ollama_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.generate = generate
        self.allow_remote = allow_remote

    def available(self) -> bool:
        if not self.enabled:
            return False
        if self.generate is not None:
            return True
        return self.allow_remote or is_local_llm_url(self.ollama_url)

    def judge(self, text: str, *, source: str = "clipboard") -> Judgment | None:
        if not self.available():
            return None
        excerpt = redact_excerpt(text, limit=240)
        prompt = f"Source: {source}\nExcerpt: {excerpt}\nClassify this excerpt."
        try:
            raw = self._generate(prompt)
        except Exception:
            return None
        return parse_judgment(raw)

    def _generate(self, prompt: str) -> str:
        if self.generate is not None:
            return self.generate(prompt, JUDGE_SYSTEM)
        if not (self.allow_remote or is_local_llm_url(self.ollama_url)):
            raise RuntimeError("remote LLM blocked by default")
        import httpx

        payload = {
            "model": self.model,
            "prompt": prompt,
            "system": JUDGE_SYSTEM,
            "stream": False,
        }
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(f"{self.ollama_url}/api/generate", json=payload)
            response.raise_for_status()
            return str(response.json().get("response") or "")
