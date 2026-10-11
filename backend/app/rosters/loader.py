"""Load and validate the club roster files in ``data/teams/``.

The simulator only ever reads rosters through these functions, so the roster
data can be refreshed (see app.rosters.build) without touching simulation code.
"""

from __future__ import annotations

from pathlib import Path

from app.models.roster import RosterManifest, TeamRoster
from app.paths import TEAMS_DIR

MANIFEST_FILE = "manifest.json"


class RosterError(Exception):
    """Raised when roster data is missing or invalid."""


def load_manifest(teams_dir: Path = TEAMS_DIR) -> RosterManifest:
    path = teams_dir / MANIFEST_FILE
    if not path.exists():
        raise RosterError(f"Roster manifest not found: {path}. Run `python -m app.rosters.build`.")
    return RosterManifest.model_validate_json(path.read_text(encoding="utf-8"))


def team_ids(teams_dir: Path = TEAMS_DIR) -> list[str]:
    """All team IDs in manifest order, e.g. ['ARS', 'AVL', ...]."""
    return [entry.team_id for entry in load_manifest(teams_dir).teams]


def load_roster(team_id: str, teams_dir: Path = TEAMS_DIR) -> TeamRoster:
    """Load one club's roster by team ID (e.g. 'ARS')."""
    manifest = load_manifest(teams_dir)
    for entry in manifest.teams:
        if entry.team_id == team_id:
            roster = TeamRoster.model_validate_json((teams_dir / entry.file).read_text(encoding="utf-8"))
            if roster.club.team_id != team_id:
                raise RosterError(f"{entry.file} contains team {roster.club.team_id}, expected {team_id}")
            return roster
    known = ", ".join(e.team_id for e in manifest.teams)
    raise RosterError(f"Unknown team ID {team_id!r}. Known team IDs: {known}")


def load_all_rosters(teams_dir: Path = TEAMS_DIR) -> dict[str, TeamRoster]:
    """Load every club listed in the manifest, keyed by team ID."""
    return {team_id: load_roster(team_id, teams_dir) for team_id in team_ids(teams_dir)}
