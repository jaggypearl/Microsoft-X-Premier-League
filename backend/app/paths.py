"""Well-known filesystem locations, resolved relative to the repository root.

Computing paths from this file's location (instead of the current working
directory) means the CLI and tests behave the same no matter where they are run.
"""

from pathlib import Path

# backend/app/paths.py -> parents[0]=app, [1]=backend, [2]=repo root
REPO_ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = REPO_ROOT / "data"
TEAMS_DIR = DATA_DIR / "teams"
SOURCES_DIR = DATA_DIR / "sources"
GENERATED_DIR = DATA_DIR / "generated"

# Snapshot of the official sources used to build the 2026/27 rosters.
ROSTER_SOURCES_2026_27 = SOURCES_DIR / "premier_league_2026_27"
COMMENTARY_DIR = GENERATED_DIR / "commentary"  # recordings, response cache, audio (git-ignored)
