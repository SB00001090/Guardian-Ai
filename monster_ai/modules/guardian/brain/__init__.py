"""Guardian Brain — foundational scam screening and local personal-data masking.

Call Guard is not a separate product. Call, SMS, and chat inputs are screened here
before the rest of Guardian AI handles them.
"""

from monster_ai.modules.guardian.brain.gate import BrainGate, ScreenResult
from monster_ai.modules.guardian.brain.scam_filter import ScamAssessment, ScamFilter

__all__ = ["BrainGate", "ScamAssessment", "ScamFilter", "ScreenResult"]
