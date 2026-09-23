#!/usr/bin/env python3
"""Start the optional Freyja 6.2 Discord DM transport."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from connectors.discord.transport import run_discord_transport  # noqa: E402


if __name__ == "__main__":
    run_discord_transport()
