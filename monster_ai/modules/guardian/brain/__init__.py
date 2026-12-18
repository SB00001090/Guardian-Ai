"""Guardian Brain — foundational scam screening and local personal-data masking.

Call Guard is not a separate product. Call, SMS, and chat inputs are screened here
before the rest of Guardian AI handles them.
"""

from monster_ai.modules.guardian.brain.gate import BrainGate, ScreenResult
from monster_ai.modules.guardian.brain.memory import BrainMemory
from monster_ai.modules.guardian.brain.scam_filter import ScamAssessment, ScamFilter
from monster_ai.modules.guardian.brain.vulnerability_logger import VulnerabilityLogger

__all__ = [
    "BrainGate",
    "BrainMemory",
    "ScamAssessment",
    "ScamFilter",
    "ScreenResult",
    "VulnerabilityLogger",
]
