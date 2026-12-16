"""Chat and roleplay message handling."""
from __future__ import annotations

from typing import Any

from typing import TYPE_CHECKING

from monster_ai.config import Settings
from monster_ai.core.self_repair import SelfRepairEngine
from monster_ai.modules.guardian.brain.gate import BrainGate, brain_log_path
from monster_ai.persona.grok import resolve_persona

if TYPE_CHECKING:
    from monster_ai.modules.learning.engine import LearningEngine


class ChatService:
    name = "chat"

    def __init__(
        self,
        repair: SelfRepairEngine,
        settings: Settings,
        learning: LearningEngine | None = None,
    ) -> None:
        self.repair = repair
        self.settings = settings
        self.learning = learning
        self.brain = BrainGate(brain_log_path(settings.guardian.data_dir))

    async def health(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "backend": self.repair.state.active_backend,
            "primary_ok": self.repair.state.primary_ok,
        }

    async def send(
        self,
        message: str,
        system: str | None = None,
        persona_mode: str | None = None,
        *,
        user_id: str = "default",
        session_id: str = "chat",
    ) -> dict[str, Any]:
        screen = self.brain.screen(message, channel="message")
        if screen.blocked:
            return {
                "role": "assistant",
                "content": screen.warning,
                "backend": "guardian-brain",
                "blocked": True,
                "scam": screen.public_dict(),
            }

        persona = self.settings.persona
        mode = persona_mode or (persona.default_mode if persona.enabled else "off")
        if persona_mode and not persona.allow_user_override:
            mode = persona.default_mode if persona.enabled else "off"
        resolved = resolve_persona(
            mode,
            system,
            chat_mode="chat",
            locale=self.settings.persona.response_locale,
        )
        if self.learning and self.learning.settings.enabled:
            result = await self.learning.generate(
                user_message=message,
                system=resolved,
                user_id=user_id,
                session_id=session_id,
                extra_system=screen.system_note,
                scam_checked=True,
                scam_risk=screen.risk_level,
            )
            content = result["content"]
            if screen.warning and screen.warning not in content:
                content = f"{screen.warning}\n\n{content}"
            return {
                "role": "assistant",
                "content": content,
                "backend": result["backend"],
                "quality": result.get("quality"),
                "blocked": bool(result.get("blocked")),
                "scam": screen.public_dict(),
            }
        enriched = resolved
        if self.learning:
            enriched = self.learning.enrich_system(resolved, user_id=user_id)
        if screen.system_note:
            enriched = f"{enriched}\n\n{screen.system_note}"
        content = await self.repair.generate(message, system=enriched)
        if screen.warning:
            content = f"{screen.warning}\n\n{content}"
        return {
            "role": "assistant",
            "content": content,
            "backend": self.repair.state.active_backend,
            "blocked": False,
            "scam": screen.public_dict(),
        }