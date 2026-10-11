"""Random team selection and starting XI / bench generation."""

import random
from collections import Counter

import pytest

from app.models.roster import Position
from app.simulator.lineups import FORMATIONS, build_team_sheet
from app.simulator.team_selection import TeamSelectionError, select_teams


def test_random_home_and_away_are_different(rosters):
    ids = list(rosters)
    for seed in range(500):
        home, away = select_teams(random.Random(seed), ids)
        assert home != away
        assert home in rosters and away in rosters


def test_selection_is_roughly_uniform(rosters):
    # 20,000 draws -> each club expected ~1,000 times as home (and as away).
    rng = random.Random(123)
    home_counts, away_counts = Counter(), Counter()
    for _ in range(20_000):
        home, away = select_teams(rng, list(rosters))
        home_counts[home] += 1
        away_counts[away] += 1
    assert len(home_counts) == 20 and len(away_counts) == 20
    for counts in (home_counts, away_counts):
        assert min(counts.values()) > 850 and max(counts.values()) < 1_150


def test_manual_and_partial_selection(rosters):
    ids = list(rosters)
    assert select_teams(random.Random(1), ids, "ARS", "LIV") == ("ARS", "LIV")
    home, away = select_teams(random.Random(1), ids, home="CHE")
    assert home == "CHE" and away != "CHE"
    with pytest.raises(TeamSelectionError):
        select_teams(random.Random(1), ids, "ARS", "ARS")
    with pytest.raises(TeamSelectionError):
        select_teams(random.Random(1), ids, "XXX", "LIV")


def test_starting_xi_has_11_unique_players_with_valid_positions(rosters):
    for team_id, roster in rosters.items():
        for seed in range(5):
            sheet = build_team_sheet(roster, random.Random(seed))
            xi = sheet.starting_xi
            assert len(xi) == 11
            assert len({p.player_id for p in xi}) == 11
            counts = Counter(p.position for p in xi)
            assert counts[Position.GK] == 1
            for position, needed in FORMATIONS[sheet.formation].items():
                assert counts[position] == needed, (team_id, sheet.formation)
            valid_ids = {p.player_id for p in roster.players if p.available_for_selection}
            assert {p.player_id for p in xi + sheet.bench} <= valid_ids


def test_no_player_in_both_xi_and_bench(rosters):
    for roster in rosters.values():
        sheet = build_team_sheet(roster, random.Random(7))
        assert not ({p.player_id for p in sheet.starting_xi} & {p.player_id for p in sheet.bench})
        assert 1 <= len(sheet.bench) <= 9
        assert any(p.position == Position.GK for p in sheet.bench) or sum(
            p.position == Position.GK for p in roster.players if p.available_for_selection
        ) == 1


def test_lineup_is_reproducible(rosters):
    roster = rosters["MCI"]
    assert build_team_sheet(roster, random.Random(99)) == build_team_sheet(roster, random.Random(99))
