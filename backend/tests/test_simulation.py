"""Generated matches are reproducible and obey football/consistency rules."""

from collections import Counter

from app.simulator.engine import generate_match
from tests.invariants import check_match


def test_same_seed_gives_identical_match(rosters):
    first = generate_match(seed=555, rosters=rosters)
    second = generate_match(seed=555, rosters=rosters)
    assert first.model_dump() == second.model_dump()


def test_different_seeds_give_different_matches(rosters):
    a = generate_match(seed=1, home="ARS", away="LIV", rosters=rosters)
    b = generate_match(seed=2, home="ARS", away="LIV", rosters=rosters)
    assert a.model_dump()["events"] != b.model_dump()["events"]
    assert a.metadata.match_id != b.metadata.match_id


def test_match_ids_are_unique_across_sample(sample_matches):
    ids = [m.metadata.match_id for m in sample_matches]
    assert len(ids) == len(set(ids))


def test_all_invariants_hold_for_many_seeds(sample_matches):
    # Active players only, substitutions, possession, shots/saves/goals, score,
    # chronology and period scores (see tests/invariants.py).
    for document in sample_matches:
        check_match(document)


def test_events_are_chronological(sample_matches):
    for document in sample_matches:
        keys = [(e.period, e.clock_seconds()) for e in document.events]
        assert keys == sorted(keys)
        assert [e.sequence_number for e in document.events] == list(range(1, len(document.events) + 1))


def test_goals_determine_final_score(sample_matches):
    for document in sample_matches:
        meta = document.metadata
        goals = Counter(e.team_id for e in document.events if e.event_type == "goal")
        assert goals[meta.home_team.team_id] == meta.final_score.home
        assert goals[meta.away_team.team_id] == meta.final_score.away
        assert document.events[-1].details.score == meta.final_score


def test_period_markers_and_full_time_at_end(sample_matches):
    for document in sample_matches:
        events = document.events
        types = [e.event_type for e in events]
        assert types[0] == "kickoff"
        assert types.count("kickoff") == types.count("halftime") == 1
        assert types.count("second_half_kickoff") == types.count("full_time") == 1
        assert types[-1] == "full_time"
        assert types.index("halftime") < types.index("second_half_kickoff")

        halftime = events[types.index("halftime")]
        assert halftime.period == 1
        assert halftime.clock_seconds() >= (45 + document.metadata.added_time.first_half_minutes) * 60
        assert all(e.period == 1 for e in events[: types.index("halftime") + 1])
        assert all(e.period == 2 for e in events[types.index("halftime") + 1 :])

        full_time = events[-1]
        assert full_time.period == 2
        assert full_time.clock_seconds() >= (90 + document.metadata.added_time.second_half_minutes) * 60
        assert full_time.clock_seconds() == max(e.clock_seconds() for e in events)


def test_second_half_is_kicked_off_by_the_other_team(sample_matches):
    for document in sample_matches:
        second = next(e for e in document.events if e.event_type == "second_half_kickoff")
        assert second.team_id != document.metadata.kickoff_team_id
        assert document.events[0].team_id == document.metadata.kickoff_team_id


def test_player_ids_belong_to_participating_teams(sample_matches):
    for document in sample_matches:
        meta = document.metadata
        squads = meta.home_team.squad_ids() | meta.away_team.squad_ids()
        for event in document.events:
            if event.team_id is not None:
                assert event.team_id in (meta.home_team.team_id, meta.away_team.team_id)
            if event.player_id is not None:
                assert event.player_id in squads


def test_substitution_limits_and_roles(sample_matches):
    for document in sample_matches:
        subs = Counter(e.team_id for e in document.events if e.event_type == "substitution")
        assert all(count <= 5 for count in subs.values())
        sub_events = [e for e in document.events if e.event_type == "substitution"]
        assert all(e.player_id is None for e in sub_events)


def test_scorelines_vary_including_goalless_and_multi_goal(sample_matches, rosters):
    totals = {m.metadata.final_score.home + m.metadata.final_score.away for m in sample_matches}
    extra = [generate_match(seed=s, rosters=rosters) for s in range(100, 160)]
    totals |= {m.metadata.final_score.home + m.metadata.final_score.away for m in extra}
    assert 0 in totals  # a 0-0 is possible and still valid
    assert max(totals) >= 3
    for document in extra:
        check_match(document)


def test_forwards_shoot_more_and_midfielders_pass_more(sample_matches):
    shots_by_position, passes_by_position = Counter(), Counter()
    for document in sample_matches:
        meta = document.metadata
        position = {p.player_id: p.position.value for s in (meta.home_team, meta.away_team) for p in s.starting_xi + s.bench}
        for event in document.events:
            if event.event_type == "shot":
                shots_by_position[position[event.player_id]] += 1
            if event.event_type == "pass":
                passes_by_position[position[event.player_id]] += 1
    assert shots_by_position["FWD"] > shots_by_position["DEF"]
    assert passes_by_position["MID"] > passes_by_position["FWD"]
    assert shots_by_position["GK"] == 0


def test_metadata_records_seed_settings_and_synthetic_origin(one_match):
    meta = one_match.metadata
    assert meta.simulation.seed == 2026
    assert meta.simulation.team_selection == "manual"
    assert meta.data_origin == "synthetic"
    assert "Fictional" in meta.disclaimer
    assert meta.roster_version.startswith("2026-27")
    assert meta.season == "2026/27"


def test_invariant_checker_catches_a_substituted_off_player_returning(one_match):
    """Guard against a test oracle that silently passes everything."""
    import pytest

    from app.models.match import MatchDocument

    data = one_match.model_dump(mode="json")
    events = data["events"]
    sub_index = next(i for i, e in enumerate(events) if e["event_type"] == "substitution")
    player_out = events[sub_index]["details"]["player_out_id"]
    team = events[sub_index]["team_id"]
    later_pass = next(e for e in events[sub_index + 1 :] if e["event_type"] == "pass" and e["team_id"] == team)
    later_pass["player_id"] = player_out
    corrupted = MatchDocument.model_validate(data)  # still contract-valid...
    with pytest.raises(AssertionError):
        check_match(corrupted)  # ...but breaks the participation rule


def test_team_styles_are_recorded_and_change_the_match(rosters):
    from app.models.match import TeamStyle

    styles = {"ARS": TeamStyle(attack=1.4, passing=1.2)}
    neutral = generate_match(seed=8, home="ARS", away="EVE", rosters=rosters)
    styled = generate_match(seed=8, home="ARS", away="EVE", rosters=rosters, team_styles=styles)
    assert styled.metadata.simulation.team_styles == styles
    assert neutral.metadata.simulation.team_styles == {}
    assert styled.model_dump()["events"] != neutral.model_dump()["events"]
    check_match(styled)
