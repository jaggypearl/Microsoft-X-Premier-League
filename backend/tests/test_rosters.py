"""Roster data: the 20 clubs, verified players, enough players to field a team."""

from app.models.roster import Position
from app.rosters.clubs import EXPECTED_TEAM_IDS
from app.rosters.loader import load_manifest, team_ids
from app.rosters.verify import PLACEHOLDER_PATTERN, verify_rosters
from app.simulator.lineups import feasible_formations, selectable_players


def test_all_20_teams_load(rosters):
    assert len(rosters) == 20
    assert set(rosters) == EXPECTED_TEAM_IDS
    assert len(set(team_ids())) == 20


def test_manifest_matches_expected_clubs():
    manifest = load_manifest()
    names = {entry.name for entry in manifest.teams}
    assert "Brighton & Hove Albion" in names
    assert "Coventry City" in names and "Hull City" in names and "Ipswich Town" in names
    assert manifest.season == "2026/27"


def test_roster_verification_passes():
    # Runs every check, including provenance against the official source snapshots.
    assert verify_rosters() == []


def test_player_ids_unique_and_belong_to_their_club(rosters):
    seen = set()
    for team_id, roster in rosters.items():
        assert roster.club.team_id == team_id
        for player in roster.players:
            assert player.team_id == team_id
            assert player.player_id not in seen
            seen.add(player.player_id)


def test_every_team_can_field_a_starting_xi(rosters):
    for team_id, roster in rosters.items():
        players = selectable_players(roster)
        assert any(p.position == Position.GK for p in players), team_id
        assert len(players) >= 14, team_id
        assert feasible_formations(roster), team_id


def test_no_placeholder_players(rosters):
    for roster in rosters.values():
        for player in roster.players:
            assert not PLACEHOLDER_PATTERN.search(player.display_name)
            assert player.pl_player_id.isdigit()
            assert player.registered_name  # traced to the official squad list
        assert roster.sources, "every roster must cite its sources"


def test_loan_marked_players_are_not_selectable(rosters):
    for roster in rosters.values():
        for player in roster.players:
            if any("(Loan)" in note for note in player.notes):
                assert not player.available_for_selection
