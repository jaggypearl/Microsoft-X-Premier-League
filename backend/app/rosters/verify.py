"""Roster verification: checks the data in data/teams/ before it is used.

Run:

    python -m app.rosters.verify

Exit code 0 means every check passed; 1 means problems were found (each is
printed). The same checks run in the test suite.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from app.models.roster import TeamRoster
from app.paths import ROSTER_SOURCES_2026_27, TEAMS_DIR
from app.rosters.build import article_sections, clean_text
from app.rosters.clubs import CLUBS, EXPECTED_TEAM_IDS
from app.rosters.loader import MANIFEST_FILE, load_manifest, load_roster
from app.simulator.lineups import FORMATIONS, feasible_formations

# Names that would indicate an invented stand-in rather than a real player.
PLACEHOLDER_PATTERN = re.compile(r"placeholder|trialist|unknown|\btbd\b|\btbc\b|\btest\b|player\s*\d|\d", re.I)


def verify_rosters(teams_dir: Path = TEAMS_DIR, source_dir: Path | None = ROSTER_SOURCES_2026_27) -> list[str]:
    """Return a list of human-readable problems (empty list = all good)."""
    problems: list[str] = []
    manifest = load_manifest(teams_dir)

    # 1. Exactly the 20 expected clubs, each listed once.
    manifest_ids = [entry.team_id for entry in manifest.teams]
    if len(manifest_ids) != 20 or len(set(manifest_ids)) != 20:
        problems.append(f"Manifest must list 20 unique clubs, found {len(manifest_ids)} ({len(set(manifest_ids))} unique)")
    if set(manifest_ids) != EXPECTED_TEAM_IDS:
        problems.append(
            f"Club mismatch. Missing: {sorted(EXPECTED_TEAM_IDS - set(manifest_ids))}; "
            f"unexpected: {sorted(set(manifest_ids) - EXPECTED_TEAM_IDS)}"
        )
    on_disk = {p.name for p in teams_dir.glob("*.json")} - {MANIFEST_FILE}
    listed = {entry.file for entry in manifest.teams}
    if on_disk != listed:
        problems.append(f"Files on disk differ from manifest: extra={sorted(on_disk - listed)}, missing={sorted(listed - on_disk)}")

    # Official source snapshots, used for the provenance check (no invented players).
    registered_names, api_ids = load_provenance(source_dir)

    seen_player_ids: dict[str, str] = {}
    for entry in manifest.teams:
        try:
            roster = load_roster(entry.team_id, teams_dir)
        except Exception as error:  # Report and continue checking other clubs.
            problems.append(f"{entry.file}: failed to load: {error}")
            continue
        problems += check_team(roster, manifest.roster_version, seen_player_ids, registered_names, api_ids)
    return problems


def check_team(
    roster: TeamRoster,
    roster_version: str,
    seen_player_ids: dict[str, str],
    registered_names: dict[str, set[str]] | None,
    api_ids: set[str] | None,
) -> list[str]:
    problems: list[str] = []
    team_id = roster.club.team_id
    if roster.roster_version != roster_version:
        problems.append(f"{team_id}: roster_version {roster.roster_version} != manifest {roster_version}")
    if not roster.sources:
        problems.append(f"{team_id}: no source references recorded")

    numbers: dict[int, str] = {}
    for player in roster.players:
        label = f"{team_id} {player.display_name} ({player.player_id})"
        # 2. Player IDs unique across all clubs.
        if player.player_id in seen_player_ids:
            problems.append(f"{label}: duplicate player_id (also in {seen_player_ids[player.player_id]})")
        seen_player_ids[player.player_id] = team_id
        # 3. Player belongs to this club.
        if player.team_id != team_id:
            problems.append(f"{label}: team_id is {player.team_id}, expected {team_id}")
        # 4. No placeholders, and every player traces back to the official sources.
        for name in (player.display_name, player.full_name):
            if PLACEHOLDER_PATTERN.search(name):
                problems.append(f"{label}: name {name!r} looks like a placeholder")
        if registered_names is not None and player.registered_name not in registered_names.get(team_id, set()):
            problems.append(f"{label}: registered name {player.registered_name!r} not on the official squad list snapshot")
        if api_ids is not None and player.pl_player_id not in api_ids:
            problems.append(f"{label}: PL player ID {player.pl_player_id} not found in the PL API snapshot")
        # Shirt numbers are unique within a club.
        if player.shirt_number is not None:
            if player.shirt_number in numbers:
                problems.append(f"{label}: shirt number {player.shirt_number} also used by {numbers[player.shirt_number]}")
            numbers[player.shirt_number] = player.display_name

    # 5. Enough selectable players for a valid XI in at least one formation, plus a bench.
    if not feasible_formations(roster):
        problems.append(f"{team_id}: cannot field any supported formation ({', '.join(FORMATIONS)})")
    selectable = sum(p.available_for_selection for p in roster.players)
    if selectable < 14:
        problems.append(f"{team_id}: only {selectable} selectable players (need 11 + at least 3 substitutes)")
    return problems


def load_provenance(source_dir: Path | None) -> tuple[dict[str, set[str]] | None, set[str] | None]:
    """Registered names per club and all PL API player IDs from the snapshots.

    Returns (None, None) if the snapshot folder is not available, in which case
    the provenance check is skipped (and reported by the CLI).
    """
    if source_dir is None or not (source_dir / "squad_lists.html").exists():
        return None, None
    sections = article_sections((source_dir / "squad_lists.html").read_text(encoding="utf-8"))
    registered: dict[str, set[str]] = {}
    for club in CLUBS:
        names = set()
        for line in sections.get(club["article_heading"], []):
            name = re.sub(r"\(loan\)", "", clean_text(line), flags=re.I).strip()
            name = name.rstrip("*").strip()
            if name.endswith(" HG"):
                name = name[:-3].strip()
            names.add(name)
        registered[club["team_id"]] = names

    api_ids: set[str] = set()
    for squad_file in (source_dir / "api_squads").glob("*.json"):
        api_ids |= {str(p["id"]) for p in json.loads(squad_file.read_text(encoding="utf-8"))["players"]}
    season_file = source_dir / "api_players.json"
    if season_file.exists():
        data = json.loads(season_file.read_text(encoding="utf-8"))["data"]
        api_ids |= {str(p["id"]["playerId"]) for p in data}
    return registered, api_ids


def main() -> int:
    problems = verify_rosters()
    manifest = load_manifest()
    if not (ROSTER_SOURCES_2026_27 / "squad_lists.html").exists():
        print("WARNING: source snapshots missing; provenance check skipped.", file=sys.stderr)
    if problems:
        print(f"Roster verification FAILED with {len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    total = 0
    for entry in manifest.teams:
        roster = load_roster(entry.team_id)
        selectable = sum(p.available_for_selection for p in roster.players)
        total += len(roster.players)
        print(f"  {entry.team_id}  {entry.name:<26} {len(roster.players):>3} players ({selectable} selectable)")
    print(f"Roster verification passed: {len(manifest.teams)} clubs, {total} players, roster version {manifest.roster_version}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
