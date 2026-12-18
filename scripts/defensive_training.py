#!/usr/bin/env python3
"""Start or stop Guardian's automatic defensive training.

One cycle (checks, bridge exchange, repair, brain memory):

    python scripts/defensive_training.py

24/7, one defensive cycle every 60 seconds until stopped:

    python scripts/defensive_training.py --forever

    python scripts/defensive_training.py --24-7 --interval 120

Stop the 24/7 loop:

    python scripts/defensive_training.py --stop

Status:

    python scripts/defensive_training.py --status

Run the same command inside each local environment (PCMClaw sandbox and the
MonsterGuard container). They exchange JSON findings through the bridge
folders. This script does not open ports or enable Discord.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from monster_ai.modules.guardian.defensive_training import main

if __name__ == "__main__":
    raise SystemExit(main())
