"""Phase 3D model properties and validated pipeline regression tests."""

import copy
import json
import math

import pytest

from app.analytics import AnalyticsEngine, MatchAnalyticsSnapshot, replay_events, replay_match_document
from app.analytics.cli import main
from app.analytics.momentum import MomentumTracker, action_weight
from app.analytics.win_probability import (
    estimate_win_probability, outcome_probabilities, poisson_probabilities, remaining_seconds,
)
from app.models.events import Coordinates, parse_event
from app.state import MatchIngestor
from tests.test_chance_creation import chance_match, as_document  # noqa: F401


def state_at(metadata, minute=0, period=1, status="first_half", home=0, away=0):
    state = MatchIngestor(metadata).live_snapshot()
    state.clock.period, state.clock.minute = period, minute
    state.status = status
    state.score.home, state.score.away = home, away
    return state


def test_pressure_formula_decay_and_quiet(chance_match):
    meta, events = chance_match
    state = state_at(meta)
    shot = parse_event(events[2])
    tracker = MomentumTracker()
    first = tracker.update(shot, state, 0.5)
    assert first.home_pressure == 4
    assert first.score == pytest.approx(100 * 4 / 9)
    quiet = parse_event(events[0])
    state.clock.minute, state.clock.second = 2, 30
    halfway = tracker.update(quiet, state)
    assert halfway.home_pressure == 2
    assert 0 < halfway.score < first.score
    state.clock.minute, state.clock.second = 5, 0
    assert tracker.update(quiet, state).score == 0
    assert not tracker._actions


@pytest.mark.parametrize("side", ["home", "away"])
def test_attacking_sequences_bounds_and_balance(chance_match, side):
    meta, events = chance_match
    state = state_at(meta)
    shot = parse_event(events[2])
    shot.team_id = state.home_team_id if side == "home" else state.away_team_id
    tracker = MomentumTracker()
    for _ in range(100):
        result = tracker.update(shot, state, 0.8)
        assert -100 <= result.score <= 100
    assert (result.score > 95) if side == "home" else (result.score < -95)
    shot.team_id = state.away_team_id if side == "home" else state.home_team_id
    for _ in range(100):
        result = tracker.update(shot, state, 0.8)
    assert result.score == 0


def test_weights_missing_context_and_followups(chance_match):
    _, events = chance_match
    shot = parse_event(events[2])
    shot.coordinates = None  # defensive calculator test; invalid in today's feed
    assert action_weight(shot, None) == 2
    for index in (3, 17, 18):  # save, goal, restart
        assert action_weight(parse_event(events[index]), 0.9) == 0
    passed = parse_event(events[1])
    assert action_weight(passed, None) == 0  # missing start
    passed.coordinates = Coordinates(x=60, y=50)
    assert action_weight(passed, None) == 0.25
    passed.coordinates.x = 85
    assert action_weight(passed, None) == 0  # backward pass
    tackle = parse_event(events[12])
    tackle.coordinates = Coordinates(x=75, y=50)
    assert action_weight(tackle, None) == 0
    tackle.details.outcome = "won"
    assert action_weight(tackle, None) == 0.5


def test_added_time_and_period_reset(chance_match):
    meta, events = chance_match
    state = state_at(meta, minute=46)
    tracker = MomentumTracker()
    tracker.update(parse_event(events[2]), state, 0.5)
    state.clock.minute, state.status = 47, "halftime"
    result = tracker.update(parse_event(events[24]), state)
    assert result.home_pressure == pytest.approx(3.2)
    state.clock.minute, state.clock.period, state.status = 45, 2, "second_half"
    assert tracker.update(parse_event(events[25]), state).score == 0
    state.clock.minute = 94
    tracker.update(parse_event(events[2]), state, 0.5)
    state.clock.minute, state.status = 95, "full_time"
    assert tracker.update(parse_event(events[-1]), state).home_pressure == pytest.approx(3.2)


@pytest.mark.parametrize("seconds", [0, 1, 60, 600, 2700, 5400])
@pytest.mark.parametrize("difference", [-30, -3, -1, 0, 1, 3, 30])
def test_probability_bounds_totals_symmetry(seconds, difference):
    h, d, a = outcome_probabilities(difference, seconds)
    assert all(math.isfinite(p) and 0 <= p <= 1 for p in (h, d, a))
    assert h + d + a == pytest.approx(1, abs=1e-14)
    other = outcome_probabilities(-difference, seconds)
    assert (h, d, a) == pytest.approx(other[::-1], abs=1e-14)


def test_score_and_time_sensitivity():
    assert outcome_probabilities(1, 2700)[0] > outcome_probabilities(0, 2700)[0] + 0.2
    times = [5400, 2700, 600, 60, 0]
    leader = [outcome_probabilities(1, t)[0] for t in times]
    draws = [outcome_probabilities(0, t)[1] for t in times]
    assert leader == sorted(leader)
    assert draws == sorted(draws)


@pytest.mark.parametrize("difference, expected", [(1, (1, 0, 0)), (0, (0, 1, 0)), (-1, (0, 0, 1))])
def test_full_time_exact(one_match, difference, expected):
    state = state_at(one_match.metadata, 96, 2, "full_time", max(difference, 0), max(-difference, 0))
    result = estimate_win_probability(state)
    assert (result.home_win, result.draw, result.away_win) == expected
    assert result.remaining_seconds_estimate == 0


def test_remaining_time_policy(one_match):
    state = state_at(one_match.metadata, 44)
    assert remaining_seconds(state) == 2760
    state.clock.minute = 48
    assert remaining_seconds(state) == 2700  # first-half added time doesn't eat second half
    state.status = "halftime"
    assert remaining_seconds(state) == 2700
    state.clock.period, state.clock.minute, state.status = 2, 45, "second_half"
    assert remaining_seconds(state) == 2700
    for minute in (89, 90, 95, 105):
        state.clock.minute = minute
        assert remaining_seconds(state) == 60
        assert estimate_win_probability(state).draw < 1


@pytest.mark.parametrize("mean", [0, 1e-15, 0.015, 0.675, 1.35])
def test_poisson_tail_and_independent_reference(mean):
    values = poisson_probabilities(mean)
    assert 0 <= 1 - math.fsum(values) <= 1.1e-14
    reference = [math.exp(-mean) * mean ** k / math.factorial(k) for k in range(60)]
    assert values == pytest.approx(reference[:len(values)], abs=1e-16)
    assert math.fsum(reference[len(values):]) <= 1e-14
    if mean:
        seconds = round(mean * 5400 / 1.35)
        actual = outcome_probabilities(0, seconds)
        mu = 1.35 * seconds / 5400
        draw = math.fsum((math.exp(-mu) * mu ** k / math.factorial(k)) ** 2 for k in range(60))
        assert actual == pytest.approx(((1-draw)/2, draw, (1-draw)/2), abs=3e-14)


@pytest.mark.parametrize("mean", [-1, 2, math.inf, math.nan])
def test_poisson_rejects_out_of_domain(mean):
    with pytest.raises(ValueError):
        poisson_probabilities(mean)


def test_pipeline_prefixes_isolation_and_rejections(chance_match):
    meta, events = chance_match
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for index, event in enumerate(events):
        result = ingestor.ingest_event(event)
        state = ingestor.live_snapshot()
        before = state.model_dump_json()
        engine.consume(result, state)
        snapshot = engine.snapshot()
        assert snapshot == replay_events(meta, events, index + 1).analytics
        assert state.model_dump_json() == before
        engine.consume(result, state)  # repeated consumer delivery
        duplicate = ingestor.ingest_event(event)
        engine.consume(duplicate, ingestor.live_snapshot())
        assert engine.snapshot() == snapshot
        snapshot.momentum.score = -99
        snapshot.win_probability.draw = 0.123
        assert engine.snapshot() != snapshot
    before = engine.snapshot()
    bad = ingestor.ingest_event({"event_type": "shot"})
    assert bad.status == "rejected"
    engine.consume(bad, ingestor.live_snapshot())
    assert engine.snapshot() == before


def test_goal_followup_only_changes_probability(chance_match):
    meta, events = chance_match
    shot = replay_events(meta, events, 17).analytics
    goal = replay_events(meta, events, 18).analytics
    assert goal.momentum.home_pressure < shot.momentum.home_pressure  # one second decay
    assert goal.win_probability.home_win > shot.win_probability.home_win


def test_no_future_metadata_or_events(chance_match):
    meta, events = chance_match
    original = replay_events(meta, events, 18).analytics
    altered = meta.model_copy(deep=True)
    altered.final_score.home = 99
    altered.added_time.second_half_minutes = 15
    future = copy.deepcopy(events)
    future[-1]["details"]["score"]["home"] = 99
    assert replay_events(altered, future, 18).analytics == original


@pytest.mark.parametrize("index", range(30))
def test_generated_matches_deterministic_and_reference(sample_matches, index):
    match = sample_matches[index]
    first = replay_match_document(match)
    assert first.clean
    assert first.analytics == replay_match_document(match).analytics
    snap = first.analytics
    # Independent window calculation from the accepted source, not tracker state.
    now = match.events[-1].clock_seconds()
    h, a = [], []
    xgs = {c.shot_event_id: c.xg for c in snap.chances}
    for event in match.events:
        if event.period != 2 or not 0 <= now-event.clock_seconds() < 300:
            continue
        weight = 0
        if event.event_type == "shot":
            weight = 1 + event.details.on_target + 4*xgs[event.event_id]
        elif event.event_type == "pass" and event.coordinates is not None:
            end = event.details.end_coordinates.x
            if event.details.outcome == "complete" and end >= 200/3 and end > event.coordinates.x:
                weight = 0.25
        elif event.event_type == "tackle" and event.details.outcome == "won" and event.coordinates is not None:
            weight = 0.5 if event.coordinates.x >= 200/3 else 0
        target = h if event.team_id == snap.home.team_id else a
        target.append(weight*(1-(now-event.clock_seconds())/300))
    assert snap.momentum.home_pressure == pytest.approx(math.fsum(h))
    assert snap.momentum.away_pressure == pytest.approx(math.fsum(a))
    assert snap.momentum.score == pytest.approx(100*(math.fsum(h)-math.fsum(a))/(math.fsum(h)+math.fsum(a)+5))
    assert MatchAnalyticsSnapshot.model_validate_json(snap.model_dump_json()) == snap


def test_cli_json_and_text(chance_match, tmp_path, capsys):
    path = tmp_path / "match.json"
    path.write_text(json.dumps(as_document(chance_match)), encoding="utf-8")
    assert main(["replay", str(path), "--until", "18", "--json"]) == 0
    output = capsys.readouterr()
    snapshot = json.loads(output.out)
    assert snapshot["analytics_schema_version"] == "1.3"
    assert snapshot["momentum"]["designation"] == "heuristic_pressure_indicator"
    assert snapshot["win_probability"]["designation"] == "heuristic_uncalibrated"
    assert snapshot["processed_events"] == 18
    assert main(["replay", str(path)]) == 0
    text = capsys.readouterr().out
    assert "ADVANCED ANALYTICS" in text and "uncalibrated" in text
    assert "Expected metrics" in text and "Momentum" in text
