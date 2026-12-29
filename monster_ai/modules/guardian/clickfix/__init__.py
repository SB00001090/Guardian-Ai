"""Defensive ClickFix detection for Guardian AI.

Clipboard and process monitors observe locally, log redacted findings, and
never upload clipboard contents. When the Guardian server is running and
ClickFix is enabled, clipboard watching feeds web UI alerts. Clipboard
clearing is off by default. Processes are never killed.
"""

from monster_ai.modules.guardian.clickfix.detector import ClickFixDetector, DetectionResult
from monster_ai.modules.guardian.clickfix.knowledge_base import ClickFixKnowledgeBase
from monster_ai.modules.guardian.clickfix.service import ClickFixService

__all__ = [
    "ClickFixDetector",
    "ClickFixKnowledgeBase",
    "ClickFixService",
    "DetectionResult",
]
