"""Phase 3C: heuristic xG (location logistic) and xA (linked-pass shot xG sum).

Reuses the hand-authored Phase 3B match (shots at known locations, a key pass,
a key pass through a lost tackle, a linked assist and a free-kick goal whose
recorded assist has no linked pass) plus 30 generated seeds.
"""

import ast
import inspect
import json
import math
from pathlib import Path

import pytest

from app.analytics import AnalyticsEngine, MatchAnalyticsSnapshot, replay_events, replay_match_document, replay_match_file
from app.analytics.chance_creation import ChanceTracker
from app.analytics.cli import main
from app.analytics.expected_metrics import (
    ANGLE_COEFFICIENT, DISTANCE_COEFFICIENT, INTERCEPT, apply_expected_metrics, calculate_expected_totals,
    estimate_xg, logistic, xg_from_geometry,
)
from app.analytics.geometry import PITCH_LENGTH_M, PITCH_WIDTH_M, measure_shot
from app.models.events import Coordinates, parse_event
from app.simulator.engine import generate_match
from app.state import MatchIngestor
from tests.test_chance_creation import (  # noqa: F401 (chance_match is a pytest fixture)
    ASSIST_PASS, BIG_SAVED_SHOT, BLOCKED_BIG_SHOT, FREE_KICK_GOAL, FREE_KICK_SHOT, GOAL, GOAL_SHOT, KEY_PASS,
    KEY_PASS_A, LONG_SHOT, LOST_TACKLE, actor, as_document, chance, chance_match, event_id, reference_links,
    replay,
)

SHOTS = (BIG_SAVED_SHOT, LONG_SHOT, BLOCKED_BIG_SHOT, GOAL_SHOT, FREE_KICK_SHOT)


def at(along_m: float, across_m: float = 0.0) -> Coordinates:
    """A shot location given in metres from the goal (contract coordinates are percentages)."""
    return Coordinates(x=100 - along_m / PITCH_LENGTH_M * 100, y=50 + across_m / PITCH_WIDTH_M * 100)


def xg_of(match, sequence):
    location = match[1][sequence - 1]["coordinates"]
    return estimate_xg(Coordinates(**location))


# --- the model ------------------------------------------------------------------


def test_formula_is_the_documented_logistic():
    c = at(11)
    distance, angle = measure_shot(c)
    z = INTERCEPT + DISTANCE_COEFFICIENT * distance + ANGLE_COEFFICIENT * angle
    # The overflow-safe branch (z < 0 here) is algebraically identical; allow last-bit float differences.
    assert estimate_xg(c) == pytest.approx(1 / (1 + math.exp(-z)), rel=1e-15)
    assert (INTERCEPT, DISTANCE_COEFFICIENT, ANGLE_COEFFICIENT) == (-1.75, -0.10, 2.0)


def test_closer_shots_have_higher_xg():
    angle = math.radians(30)
    by_distance = [xg_from_geometry(d, angle) for d in (2, 5, 10, 20, 40)]
    assert by_distance == sorted(by_distance, reverse=True) and len(set(by_distance)) == 5
    central = [estimate_xg(at(d)) for d in (1, 5.5, 11, 16.5, 25, 35, 60)]
    assert central == sorted(central, reverse=True) and len(set(central)) == 7


def test_better_angles_have_higher_xg():
    by_angle = [xg_from_geometry(12, math.radians(a)) for a in (5, 15, 30, 45, 60)]
    assert by_angle == sorted(by_angle) and len(set(by_angle)) == 5
    # Same distance (12 m), moving away from the centre line narrows the goal mouth.
    same_distance = [at(12 * math.cos(t), 12 * math.sin(t)) for t in (0.0, 0.4, 0.8, 1.2)]
    distances = [measure_shot(c)[0] for c in same_distance]
    assert max(distances) - min(distances) < 0.05
    xgs = [estimate_xg(c) for c in same_distance]
    assert xgs == sorted(xgs, reverse=True) and len(set(xgs)) == 4


def test_probability_bounds_over_the_whole_pitch():
    for x in range(0, 101, 2):
        for y in range(0, 101, 2):
            xg = estimate_xg(Coordinates(x=x, y=y))
            assert 0 < xg < 1 and math.isfinite(xg)


def test_numerical_edge_cases():
    on_line = estimate_xg(Coordinates(x=100, y=50))           # distance 0, angle pi
    assert measure_shot(Coordinates(x=100, y=50)) == (0.0, math.pi)
    assert 0.98 < on_line < 1
    assert estimate_xg(Coordinates(x=99.99, y=50)) < on_line
    outside_post = Coordinates(x=100, y=30)                    # on the goal line beside the goal: angle 0
    assert measure_shot(outside_post)[1] == 0.0 and 0 < estimate_xg(outside_post) < 0.05
    corner = estimate_xg(Coordinates(x=100, y=0))              # near-zero angle at the corner flag
    assert 0 < corner < 0.01
    assert 0 < estimate_xg(Coordinates(x=0, y=50)) < 1e-4     # own goal line
    # The logistic never overflows, even far outside the model's input range.
    assert logistic(1000.0) == 1.0 and logistic(-1000.0) == 0.0 and logistic(0.0) == 0.5
    for distance, angle in ((-1, 0.5), (5, -0.1), (5, 4.0), (math.nan, 0.5), (5, math.inf)):
        with pytest.raises(ValueError):
            xg_from_geometry(distance, angle)


def test_identical_locations_give_identical_xg():
    a, b = Coordinates(x=88.3, y=41.7), Coordinates(x=88.3, y=41.7)
    assert estimate_xg(a) == estimate_xg(b) == estimate_xg(a)


def test_missing_location_is_unavailable_not_zero(chance_match):
    assert estimate_xg(None) is None
    meta, events = chance_match
    snapshot = AnalyticsEngine(MatchIngestor(meta).live_snapshot()).snapshot()
    tracker = ChanceTracker()
    shot = parse_event(events[BIG_SAVED_SHOT - 1])
    shot.coordinates = None  # contract 1.0 forbids this; future feeds might not
    for event in (parse_event(events[0]), parse_event(events[KEY_PASS - 1]), shot):
        tracker.apply(snapshot, event)
        apply_expected_metrics(snapshot, event)
    calculate_expected_totals(snapshot)
    record = snapshot.chances[0]
    assert record.xg is None and record.xa is None
    assert record.xa_player_id == actor(chance_match, KEY_PASS)  # qualifying creator, value unavailable
    creator = snapshot.players[record.xa_player_id]
    assert (creator.xa, creator.xa_unavailable) == (0.0, 1)
    assert (snapshot.home.xg, snapshot.home.shots_with_xg, snapshot.home.shots_xg_unavailable) == (0.0, 0, 1)
    assert snapshot.home.xg_per_shot is None and snapshot.home.xa_unavailable == 1
    # Through the real pipeline a location-less shot is rejected and gets no xG at all.
    events[BIG_SAVED_SHOT - 1]["coordinates"] = None
    result = replay_events(meta, events[:BIG_SAVED_SHOT], until_sequence=BIG_SAVED_SHOT)
    assert len(result.rejected) == 1 and result.analytics.home.xg == 0 and result.analytics.home.shots_with_xg == 0


def test_goals_do_not_get_xg_one(chance_match):
    snapshot = replay(chance_match)
    for sequence in (GOAL_SHOT, FREE_KICK_SHOT):
        record = chance(snapshot, sequence)
        assert record.outcome == "goal" and record.xg == xg_of(chance_match, sequence) < 0.6


def test_outcome_never_influences_xg(chance_match):
    assert list(inspect.signature(estimate_xg).parameters) == ["coordinates"]
    events = chance_match[1]
    events[GOAL_SHOT - 1]["coordinates"] = events[BIG_SAVED_SHOT - 1]["coordinates"]  # goal from the saved shot's spot
    snapshot = replay(chance_match)
    assert chance(snapshot, GOAL_SHOT).xg == chance(snapshot, BIG_SAVED_SHOT).xg


def test_expected_metrics_code_never_reads_outcomes_or_big_chances():
    tree = ast.parse((Path(__file__).parents[1] / "app" / "analytics" / "expected_metrics.py").read_text(encoding="utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert "app.analytics.big_chances" not in imported
    assert not attributes & {"outcome", "on_target", "big_chance", "goal_event_id"}


# --- attribution and aggregation -------------------------------------------------------


def test_xg_per_shot_and_aggregation(chance_match):
    snapshot = replay(chance_match)
    for sequence in SHOTS:
        assert chance(snapshot, sequence).xg == xg_of(chance_match, sequence)
    home = [xg_of(chance_match, s) for s in (BIG_SAVED_SHOT, LONG_SHOT, GOAL_SHOT)]
    away = [xg_of(chance_match, s) for s in (BLOCKED_BIG_SHOT, FREE_KICK_SHOT)]
    assert snapshot.home.xg == math.fsum(home) and snapshot.away.xg == math.fsum(away)
    assert snapshot.match_xg == math.fsum(home + away)
    assert snapshot.home.xg_per_shot == snapshot.home.xg / 3 and snapshot.home.shots_with_xg == 3
    for team in (snapshot.home, snapshot.away):
        players = [p for p in snapshot.players.values() if p.team_id == team.team_id]
        assert team.xg == pytest.approx(sum(p.xg for p in players), abs=1e-12)
        assert team.xa == pytest.approx(sum(p.xa for p in players), abs=1e-12)
        assert team.shots_with_xg == sum(p.shots_with_xg for p in players) == team.shots
    shooter = snapshot.players[actor(chance_match, BLOCKED_BIG_SHOT)]  # took shots 14 and 22
    assert shooter.xg == math.fsum(away) and shooter.shots_with_xg == 2


def test_xa_for_key_pass_shots(chance_match):
    snapshot = replay(chance_match)
    for shot, passer in ((BIG_SAVED_SHOT, KEY_PASS), (BLOCKED_BIG_SHOT, KEY_PASS_A)):
        record = chance(snapshot, shot)
        assert record.creation == "key_pass" and record.xa_player_id == actor(chance_match, passer)
        assert record.xa == record.xg
        assert snapshot.players[record.xa_player_id].xa == record.xg


def test_xa_for_goal_with_verified_creating_pass(chance_match):
    snapshot = replay(chance_match)
    record = chance(snapshot, GOAL_SHOT)
    assert record.creator_basis == "linked_pass" and record.xa_player_id == actor(chance_match, ASSIST_PASS)
    assert snapshot.players[record.xa_player_id].xa == record.xg == record.xa
    assert snapshot.home.xa == math.fsum([xg_of(chance_match, BIG_SAVED_SHOT), xg_of(chance_match, GOAL_SHOT)])


def test_no_xa_from_recorded_assist_only(chance_match):
    snapshot = replay(chance_match)
    record = chance(snapshot, FREE_KICK_SHOT)
    assert record.creator_basis == "recorded_assist_only" and record.creator_id is not None
    assert record.linked_pass_event_id is None  # the foul broke the chain: nothing verified
    assert record.xa_player_id is None and record.xa is None
    assister = snapshot.players[record.creator_id]
    assert assister.assists == 1 and assister.xa == 0 and assister.xa_unavailable == 0
    assert snapshot.away.xa == xg_of(chance_match, BLOCKED_BIG_SHOT)  # only the key-pass shot


def test_no_xa_for_unknown_or_missing_creators(chance_match):
    snapshot = replay(chance_match)
    assert chance(snapshot, LONG_SHOT).xa_player_id is None  # creation "none"
    chance_match[1][LOST_TACKLE - 1]["details"]["tackled_player_id"] = actor(chance_match, KEY_PASS_A)
    snapshot = replay(chance_match)
    record = chance(snapshot, BLOCKED_BIG_SHOT)
    assert record.creation == "unknown" and record.linked_pass_event_id is None
    assert record.xa_player_id is None and record.xa is None
    assert record.xg == xg_of(chance_match, BLOCKED_BIG_SHOT)  # xG still counts for the shooter
    assert snapshot.players[actor(chance_match, KEY_PASS_A)].xa == 0


def test_unassisted_goal_with_verified_linked_pass_still_gets_xa(chance_match):
    """Regression: xA follows the verified pass, not the recorded-assist field."""
    chance_match[1][GOAL - 1]["details"]["assist_player_id"] = None
    snapshot = replay(chance_match)
    record = chance(snapshot, GOAL_SHOT)
    passer = actor(chance_match, ASSIST_PASS)
    # Phase 3B credit is unchanged: no recorded assist means no assist or chance created.
    assert (record.creation, record.creator_id, record.creator_basis, record.creating_pass_event_id) == ("none", None, None, None)
    assert snapshot.players[passer].assists == snapshot.players[passer].chances_created == 0
    # The verified link is kept, and its passer gets the shot's xG as xA.
    assert record.linked_pass_event_id == event_id(chance_match, ASSIST_PASS) and record.linked_passer_id == passer
    assert record.xa_player_id == passer and record.xa == record.xg
    assert snapshot.players[passer].xa == record.xg


def test_conflicting_recorded_assist_gives_xa_to_the_linked_passer(chance_match):
    """The recorded assister made no linked pass: they keep the assist, the verified passer gets the xA."""
    other = actor(chance_match, KEY_PASS)
    chance_match[1][GOAL - 1]["details"]["assist_player_id"] = other
    snapshot = replay(chance_match)
    record = chance(snapshot, GOAL_SHOT)
    passer = actor(chance_match, ASSIST_PASS)
    assert (record.creation, record.creator_id, record.creator_basis) == ("assist", other, "recorded_assist_only")
    assert record.creating_pass_event_id is None and record.linked_passer_id == passer
    assert record.xa_player_id == passer
    assert snapshot.players[passer].xa == record.xg and snapshot.players[passer].assists == 0
    assert snapshot.players[other].assists == 1
    assert snapshot.players[other].xa == xg_of(chance_match, BIG_SAVED_SHOT)  # only their own key pass


def test_every_shot_has_at_most_one_xa_recipient(chance_match):
    snapshot = replay(chance_match)
    recipients = [c.xa_player_id for c in snapshot.chances if c.xa_player_id]
    assert len(recipients) == 3
    for record in snapshot.chances:
        if record.xa_player_id:
            assert record.xa_player_id == record.linked_passer_id and record.linked_pass_event_id
            assert snapshot.players[record.xa_player_id].team_id == record.team_id
        if record.creator_basis == "linked_pass":  # the 3B pass link and the xA link always agree
            assert record.creating_pass_event_id == record.linked_pass_event_id


# --- pipeline guarantees ------------------------------------------------------------------


def test_goal_and_save_follow_ups_never_double_count(chance_match):
    after_shot, after_save = replay(chance_match, BIG_SAVED_SHOT), replay(chance_match, BIG_SAVED_SHOT + 1)
    assert (after_shot.home.xg, after_shot.home.xa) == (after_save.home.xg, after_save.home.xa)
    shot_only, with_goal = replay(chance_match, GOAL_SHOT), replay(chance_match, GOAL)
    # xG and xA are both set when the shot is accepted; the goal event adds nothing.
    assert chance(shot_only, GOAL_SHOT).xa_player_id == actor(chance_match, ASSIST_PASS)
    assert (shot_only.home.xg, shot_only.home.xa) == (with_goal.home.xg, with_goal.home.xa)
    assert chance(shot_only, GOAL_SHOT).xa == chance(with_goal, GOAL_SHOT).xa
    final = replay(chance_match)
    assert (final.home.xg, final.home.xa) == (with_goal.home.xg, with_goal.home.xa)


def test_rejected_events_never_affect_expected_metrics(chance_match):
    meta, events = chance_match
    events[BIG_SAVED_SHOT - 1]["player_id"] = "unknown-player"  # rejected shot
    result = replay_events(meta, events[:BIG_SAVED_SHOT], until_sequence=BIG_SAVED_SHOT)
    assert len(result.rejected) == 1 and result.analytics.home.xg == result.analytics.match_xg == 0
    assert result.analytics.home.xa == 0


def test_rejected_goal_event_keeps_shot_xg_and_xa(chance_match):
    """The shot and its creating pass were accepted, so both estimates stand; the goal does not count."""
    meta, events = chance_match
    events[GOAL - 1]["details"]["shot_event_id"] = "missing-shot"
    result = replay_events(meta, events[:GOAL], until_sequence=GOAL)
    assert len(result.rejected) == 1 and result.analytics.home.goals == 0
    record = chance(result.analytics, GOAL_SHOT)
    assert record.xg == xg_of(chance_match, GOAL_SHOT) and record.xa_player_id == actor(chance_match, ASSIST_PASS)
    assert record.creation == "awaiting_goal_event"  # no assist or chance created without the goal event
    assert result.analytics.players[actor(chance_match, ASSIST_PASS)].assists == 0


def test_rejected_pass_in_chain_gives_no_xa(chance_match):
    meta, events = chance_match
    events[ASSIST_PASS - 1]["details"]["recipient_id"] = "unknown-player"
    result = replay_events(meta, events)
    assert len(result.rejected) == 1
    record = chance(result.analytics, GOAL_SHOT)
    assert record.linked_pass_event_id is None and record.xa_player_id is None
    assert record.creation == "assist"  # the recorded assist is still honoured by 3B


def test_duplicate_deliveries(chance_match):
    meta, events = chance_match
    result = replay_events(meta, [event for event in events for _ in range(2)])
    assert result.clean and result.analytics == replay(chance_match)


def test_incremental_equals_prefix_replay(chance_match):
    meta, events = chance_match
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for event in events:
        result = ingestor.ingest_line(json.dumps(event))
        engine.consume(result, ingestor.live_snapshot())
        engine.consume(result, ingestor.live_snapshot())  # repeated notification is harmless
        assert engine.snapshot() == replay(chance_match, event["sequence_number"])


def test_deterministic_and_json_round_trip(rosters, chance_match, tmp_path):
    first = replay_match_document(generate_match(seed=4242, rosters=rosters)).analytics
    second = replay_match_document(generate_match(seed=4242, rosters=rosters)).analytics
    assert first.model_dump_json() == second.model_dump_json()
    path = tmp_path / "match.json"
    path.write_text(json.dumps(as_document(chance_match)), encoding="utf-8")
    snapshot = replay_match_file(path).analytics
    restored = MatchAnalyticsSnapshot.model_validate_json(snapshot.model_dump_json())
    assert restored == snapshot and restored.home.xg == snapshot.home.xg  # floats survive unrounded
    assert snapshot.analytics_schema_version == "1.3"
    assert (snapshot.xg_model, snapshot.xa_method) == ("location_logistic_v1", "linked_pass_shot_xg_sum")


def test_snapshot_isolation(chance_match):
    meta, events = chance_match
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for event in events:
        result = ingestor.ingest_event(event)
        state = ingestor.live_snapshot()
        before = state.model_dump_json()
        engine.consume(result, state)
        assert state.model_dump_json() == before
    published = engine.snapshot()
    expected = published.model_copy(deep=True)
    published.chances[0].xg = 0.99
    published.chances[0].xa_player_id = "tampered"
    published.home.xg = 42.0
    published.match_xg = 0.0
    assert engine.snapshot() == expected


# --- generated matches -------------------------------------------------------------------


@pytest.mark.parametrize("seed_index", range(30))
def test_generated_matches(sample_matches, seed_index):
    document = sample_matches[seed_index]
    result = replay_match_document(document)
    assert result.clean
    snapshot = result.analytics
    shots = [e for e in document.events if e.event_type == "shot"]
    links = reference_links(document.events)
    xg_by_owner, xa_by_owner = {}, {}
    for shot, record in zip(shots, snapshot.chances, strict=True):
        assert record.xg == estimate_xg(shot.coordinates) and 0 < record.xg < 1
        link = links[shot.event_id]
        if link is not None:
            assert (record.linked_pass_event_id, record.xa_player_id) == (link.event_id, link.player_id)
            assert record.xa == record.xg
            # Simulator property (500-seed audit): every linked goal has the passer as recorded assister.
            assert record.outcome != "goal" or record.creator_basis == "linked_pass"
        else:
            assert record.linked_pass_event_id is None and record.xa_player_id is None and record.xa is None
        for owner in (record.team_id, record.shooter_id):
            xg_by_owner.setdefault(owner, []).append(record.xg)
        if record.xa_player_id:
            for owner in (record.team_id, record.xa_player_id):
                xa_by_owner.setdefault(owner, []).append(record.xa)
    for owner, stats in [(t.team_id, t) for t in (snapshot.home, snapshot.away)] + list(snapshot.players.items()):
        assert stats.xg == math.fsum(xg_by_owner.get(owner, []))
        assert stats.xa == math.fsum(xa_by_owner.get(owner, []))
        assert stats.shots_xg_unavailable == stats.xa_unavailable == 0
        assert stats.shots_with_xg == stats.shots
    assert snapshot.match_xg == pytest.approx(snapshot.home.xg + snapshot.away.xg, abs=1e-12)
    for team in (snapshot.home, snapshot.away):
        assert team.xa <= team.xg + 1e-12  # xA is a subset of the team's own shots
        assert team.xg_per_shot == (team.xg / team.shots if team.shots else None)


# --- CLI ------------------------------------------------------------------------------------


def test_cli_text_json_and_until(chance_match, tmp_path, capsys):
    path = tmp_path / "match.json"
    path.write_text(json.dumps(as_document(chance_match)), encoding="utf-8")
    assert main(["replay", str(path)]) == 0
    out = capsys.readouterr().out
    for text in ("Possession estimate", "Chance creation", "Expected metrics (heuristic)", "xA (linked-pass shots)",
                 "Shots with xG / xG unavailable", "Match xG:", "not official Premier League/Opta xG/xA",
                 "Top players by xG + xA"):
        assert text in out
    snapshot = replay(chance_match)
    assert f"{snapshot.home.xg:.2f}" in out and f"{snapshot.match_xg:.2f}" in out
    assert main(["replay", str(path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["home"]["xg"] == snapshot.home.xg  # unrounded in JSON
    assert data["chances"][0]["xa_player_id"] == actor(chance_match, KEY_PASS)
    assert main(["replay", str(path), "--json", "--until", str(BIG_SAVED_SHOT)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["home"]["xg"] == data["match_xg"] == xg_of(chance_match, BIG_SAVED_SHOT) and data["away"]["xg"] == 0
    assert main(["replay", str(path), "--until", "0"]) == 0
    out = capsys.readouterr().out
    assert "Top players by xG + xA: none yet" in out and "unavailable" in out  # xG per shot before any shot
