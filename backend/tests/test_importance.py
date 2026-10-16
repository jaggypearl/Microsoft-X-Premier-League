"""Phase 4: importance detection and commentary triggers.

Scripted matches (tests/importance_scripts.py) have known answers; generated
matches check invariants that must hold for any valid match.
"""

import copy
import json

import pytest

from app.analytics import replay_events as analytics_replay
from app.importance import (
    CommentaryTrigger, EventBoundary, ImportanceConfig, ImportanceDetector, ImportancePipeline, PressureMonitor,
    replay_events, replay_match_document,
)
from app.importance.cli import main
from app.importance.models import DEFAULT_POINTS
from app.importance.rules import total_variation
from app.analytics.models import MomentumEstimate
from app.state import MatchIngestor
from tests.importance_scripts import LONG_RANGE, NEAR_GOAL, MatchScript


# --- fixtures and helpers --------------------------------------------------------


@pytest.fixture(scope="session")
def sample_replays(sample_matches):
    return [replay_match_document(match) for match in sample_matches]


@pytest.fixture
def script(one_match):
    return MatchScript(one_match.metadata)


def run(match, config=None, until=None, clean=True):
    result = replay_events(*match, until_sequence=until, config=config)
    if clean:
        assert result.clean, ([r.issues for r in result.rejected], result.end_issues)
    return result


def triggers_of(result, category=None):
    return [t for t in result.triggers if category is None or t.category == category]


def trigger_for(result, event_id):
    return next(t for t in result.triggers if t.source_event_id == event_id)


def goal_id_after(match, shot_id):
    events = match[1]
    index = next(i for i, event in enumerate(events) if event["event_id"] == shot_id)
    assert events[index + 1]["event_type"] == "goal"
    return events[index + 1]["event_id"]


def goals_script(script, goals, end=5400):
    """Kick-off, then (clock, team) goals, with half-time in the right place."""
    script.kickoff()
    shots = []
    for clock, team in goals:
        if clock >= 2700 and script.period == 1:
            script.halftime()
            script.second_half()
        shots.append(script.shot(clock, team, "goal"))
    if script.period == 1:
        script.halftime()
        script.second_half()
    script.full_time(end)
    match = script.build()
    return match, [goal_id_after(match, shot) for shot in shots]


def pressure_script(script, start, team=None, shots=4, gap=30):
    """Repeated saved long-range shots: lots of pressure, but no single big chance."""
    team = team or script.H
    return [script.shot(start + i * gap, team, "saved", at=LONG_RANGE) for i in range(shots)]


# --- configuration and levels -------------------------------------------------------


def test_levels_and_config_validation():
    config = ImportanceConfig()
    assert [config.level(s) for s in (0, 24, 25, 49, 50, 74, 75, 100)] == [
        "low", "low", "medium", "medium", "high", "high", "critical", "critical"]
    assert ImportanceConfig(points={"yellow_card": 45}).points == {**DEFAULT_POINTS, "yellow_card": 45}
    for bad in (dict(medium_min=60), dict(momentum_exit_score=50), dict(points={"nope": 1}),
                dict(cooldown_seconds={"goal": 10}), dict(late_minute=90, very_late_minute=85)):
        with pytest.raises(ValueError):
            ImportanceConfig(**bad)


# --- goals --------------------------------------------------------------------------


def test_goals_always_high_or_critical_and_emitted(sample_replays, sample_matches):
    for match, result in zip(sample_matches, sample_replays):
        goal_ids = [e.event_id for e in match.events if e.event_type == "goal"]
        goal_triggers = triggers_of(result, "goal")
        assert [t.source_event_id for t in goal_triggers] == goal_ids
        assert all(t.importance_level in ("high", "critical") for t in goal_triggers)


def test_goal_floor_survives_config_override(script):
    match, _ = goals_script(script, [(1000, script.A), (1200, script.A), (1400, script.A)])
    config = ImportanceConfig(points={"goal": 5, "two_goal_lead": 0}, emit_threshold=90)
    result = run(match, config)
    assert len(triggers_of(result, "goal")) == 3  # mandatory despite the threshold
    assert all(t.importance_score == config.high_min for t in triggers_of(result, "goal")[1:])


def test_opening_go_ahead_and_equaliser(script):
    match, (first, second) = goals_script(script, [(600, script.H), (1500, script.A)])
    result = run(match)
    opener, equaliser = trigger_for(result, first), trigger_for(result, second)
    assert {"goal", "opening_goal", "go_ahead_goal"} <= set(opener.reason_codes)
    assert "equaliser" in equaliser.reason_codes and "opening_goal" not in equaliser.reason_codes
    assert equaliser.supporting_facts.score_before.model_dump() == {"home": 1, "away": 0}
    assert equaliser.supporting_facts.score_after.model_dump() == {"home": 1, "away": 1}
    assert opener.importance_level == equaliser.importance_level == "critical"
    assert opener.team_id == script.H and equaliser.team_id == script.A


def test_lead_change_versus_retaking_the_lead(script, one_match):
    match, goals = goals_script(script, [(600, script.H), (1500, script.A), (2000, script.A)])
    assert "lead_change" in trigger_for(run(match), goals[2]).reason_codes
    other = MatchScript(one_match.metadata)
    match, goals = goals_script(other, [(600, other.H), (1500, other.A), (2000, other.H)])
    codes = trigger_for(run(match), goals[2]).reason_codes
    assert "go_ahead_goal" in codes and "lead_change" not in codes  # H led before, so it is retaking


def test_extending_and_reducing(script):
    match, goals = goals_script(script, [(600, script.H), (900, script.H), (1200, script.H), (1500, script.A), (1800, script.A)])
    result = run(match)
    codes = [trigger_for(result, goal).reason_codes for goal in goals]
    assert "two_goal_lead" in codes[1] and "extends_lead" in codes[2]
    assert "deficit_reduced" in codes[3] and "deficit_reduced_to_one" in codes[4]
    assert trigger_for(result, goals[2]).importance_score < trigger_for(result, goals[4]).importance_score


def test_late_goals_and_potential_winner(script):
    match, goals = goals_script(script, [(4900, script.H), (5300, script.A), (5640, script.A)], end=5700)
    result = run(match)
    late, equaliser, winner = (trigger_for(result, goal) for goal in goals)
    assert "late_goal" in late.reason_codes and "very_late_goal" not in late.reason_codes
    assert "very_late_goal" in equaliser.reason_codes and "potential_winning_goal" not in equaliser.reason_codes
    assert {"very_late_goal", "potential_winning_goal", "lead_change"} <= set(winner.reason_codes)
    assert winner.importance_score > late.importance_score
    assert not any("winning_goal" == code for t in result.triggers for code in t.reason_codes)


def test_first_half_added_time_goal_is_not_late(script):
    script.meta.added_time.first_half_minutes = 3
    script.kickoff()
    shot = script.shot(2760, script.H, "goal")
    script.possession = None
    script.emit("halftime", 2880, details=dict(score=dict(home=1, away=0), added_time_minutes=3))
    script.period = 2
    script.second_half()
    script.full_time()
    match = script.build()
    codes = trigger_for(run(match), goal_id_after(match, shot)).reason_codes
    assert "first_half_added_time_goal" in codes and "late_goal" not in codes


def test_successive_goals_bypass_cooldown(script):
    match, goals = goals_script(script, [(3000, script.H), (3060, script.A)])
    config = ImportanceConfig(cooldown_seconds={"momentum_shift": 5000, "win_probability_shift": 5000})
    result = run(match, config)
    assert [t.source_event_id for t in triggers_of(result, "goal")] == goals


# --- chances and saves ------------------------------------------------------------


def chance_match(script, outcome, at=NEAR_GOAL, clock=600):
    script.kickoff()
    shot = script.shot(clock, script.H, outcome, at=at)
    script.halftime()
    script.second_half()
    script.full_time()
    return script.build(), shot


def test_high_xg_saved_chance_merges_with_save(script):
    match, shot = chance_match(script, "saved")
    result = run(match)
    trigger = trigger_for(result, shot)
    save_id = match[1][2]["event_id"]
    assert trigger.category == "dangerous_chance" and trigger.importance_level == "high"
    assert {"high_xg_chance", "big_chance", "shot_saved"} <= set(trigger.reason_codes)
    assert trigger.detected_at_event_id == save_id and save_id in trigger.related_event_ids
    chance = trigger.supporting_facts.chance
    assert chance.save_event_id == save_id and chance.save_result == "caught"
    assert chance.xg == result.analytics.chances[0].xg >= 0.25
    assert {p.role for p in trigger.supporting_facts.players} == {"shooter", "goalkeeper"}
    shot_evaluations = [e for e in result.evaluations if e.source_event_id == shot]
    assert [e.decision for e in shot_evaluations] == ["deferred_awaiting_followup", "emitted"]
    assert not any(e.source_event_type == "save" for e in result.evaluations)
    assert len([t for t in result.triggers if t.category == "dangerous_chance"]) == 1


@pytest.mark.parametrize("outcome", ["missed", "blocked"])
def test_missed_big_chance(script, outcome):
    match, shot = chance_match(script, outcome)
    trigger = trigger_for(run(match), shot)
    assert "big_chance_missed" in trigger.reason_codes and trigger.detected_at_event_id == shot
    assert trigger.importance_score == 10 + 40 + 10  # quality: max(xG points, big chance), not both
    breakdown = {part.code: part for part in trigger.score_breakdown}
    assert breakdown["big_chance"].counted and not breakdown["chance_quality_xg"].counted
    assert sum(part.points for part in trigger.score_breakdown if part.counted) == trigger.importance_score


def test_long_range_shot_is_low_and_silent(script):
    match, shot = chance_match(script, "missed", at=LONG_RANGE)
    result = run(match)
    evaluation = next(e for e in result.evaluations if e.source_event_id == shot)
    assert evaluation.importance_level == "low" and evaluation.decision == "below_threshold"
    assert not any(t.source_event_id == shot for t in result.triggers)


def test_goal_and_its_shot_are_one_opportunity(sample_replays, sample_matches):
    for match, result in zip(sample_matches, sample_replays):
        shots = {e.event_id for e in match.events if e.event_type == "shot"}
        covered = [t.supporting_facts.chance.shot_event_id for t in result.triggers if t.supporting_facts.chance]
        assert len(covered) == len(set(covered)) and set(covered) <= shots
        assert not any(t.source_event_type == "save" for t in result.triggers)
        for trigger in triggers_of(result, "goal"):
            assert trigger.source_event_type == "goal"
            assert trigger.supporting_facts.chance.goal_event_id == trigger.source_event_id


# --- momentum -------------------------------------------------------------------------


def momentum_match(script, *, second_half_pressure=False):
    script.kickoff()
    shots = pressure_script(script, 1200)
    if second_half_pressure:
        pressure_script(script, 2500)
        script.halftime()
        script.substitution(2700, script.A)
        script.second_half()
    else:
        script.halftime()
        script.second_half()
    script.full_time()
    return script.build(), shots


def test_sustained_pressure_creates_one_momentum_trigger(script):
    match, shots = momentum_match(script)
    result = run(match)
    momentum = triggers_of(result, "momentum_shift")
    assert len(momentum) == 1
    trigger = momentum[0]
    assert trigger.team_id == script.H and trigger.source_event_id in shots[1:]
    facts = trigger.supporting_facts.momentum
    assert facts.pressure_team_id_before is None and facts.pressure_team_id_after == script.H
    assert facts.after.home_pressure >= 6.0 and facts.after.score >= 40
    assert "momentum_recent_pressure_indicator" in trigger.caveats
    # the individual long-range shots are not chances worth commentary
    assert not triggers_of(result, "dangerous_chance")


def test_single_action_never_enters_pressure_state(one_match):
    config = ImportanceConfig()
    monitor = PressureMonitor(config, "H", "A")
    # Largest possible single action: 1 + 1 + 4*xG < 6, so even a huge score is not "sustained".
    single = MomentumEstimate(score=100 * 5.9 / 10.9, home_pressure=5.9, away_pressure=0)
    assert monitor.observe(1, 600, single, is_marker=False).entered is None


def test_hysteresis_swing_and_markers():
    config = ImportanceConfig()
    monitor = PressureMonitor(config, "H", "A")
    home = MomentumEstimate(score=50, home_pressure=7, away_pressure=0)
    assert monitor.observe(1, 600, home, False).entered == "H"
    wobble = MomentumEstimate(score=30, home_pressure=4, away_pressure=1)  # below enter, above exit
    assert monitor.observe(1, 620, wobble, False).team_after == "H"
    assert monitor.observe(1, 630, home, False).entered is None  # no re-trigger while in the state
    away = MomentumEstimate(score=-50, home_pressure=0, away_pressure=7)
    swing = monitor.observe(1, 700, away, False)
    assert swing.entered == "A" and swing.swing_from == "H"
    quiet = MomentumEstimate(score=0, home_pressure=0, away_pressure=0)
    assert monitor.observe(1, 800, quiet, False).team_after is None
    assert monitor.observe(1, 810, home, is_marker=True).entered is None  # markers are not play
    reset = monitor.observe(2, 2700, home, False)
    assert reset.team_before is None and reset.swing_from is None  # new period, no history


def test_momentum_cooldown_suppresses_and_preserves(script):
    script.kickoff()
    pressure_script(script, 1200)                          # home enters a pressure state (~21:30)
    pressure_script(script, 1340, team=script.A, shots=2)  # away pressure pushes home out of it
    pressure_script(script, 1420, shots=6, gap=25)         # home re-enters inside 300 s
    script.shot(2400, script.H, "missed")  # a big chance after the cooldown
    script.halftime()
    script.second_half()
    script.full_time()
    config = ImportanceConfig(momentum_exit_score=39)  # quick exits so a re-entry happens inside 300 s
    result = run(script.build(), config)
    momentum = [e for e in result.evaluations if "momentum_shift" == e.category and e.decision != "deferred_awaiting_followup"]
    assert [e.decision for e in momentum][:2] == ["emitted", "suppressed_cooldown"]
    first, suppressed = momentum[0], momentum[1]
    assert suppressed.source_clock.minute * 60 + suppressed.source_clock.second - (
        first.source_clock.minute * 60 + first.source_clock.second) < 300
    later = next(t for t in result.triggers if t.detected_at_sequence > suppressed.detected_at_sequence)
    notes = [n.source_event_id for n in later.suppressed_since_previous]
    assert notes[0] == suppressed.source_event_id
    assert set(notes) <= {e.source_event_id for e in momentum if e.decision == "suppressed_cooldown"}


def test_halftime_reset_is_not_a_momentum_shift(script):
    match, _ = momentum_match(script, second_half_pressure=True)
    result = run(match)
    halftime_seq = next(e["sequence_number"] for e in match[1] if e["event_type"] == "halftime")
    after_break = [e for e in result.evaluations if e.source_sequence >= halftime_seq]
    assert not any("momentum_shift" in e.reason_codes for e in after_break)
    marker_triggers = [t for t in result.triggers if t.source_event_type in ("halftime", "second_half_kickoff")]
    assert all(t.category == "match_milestone" for t in marker_triggers)


def test_second_half_pressure_is_not_a_swing_from_first_half(script):
    script.kickoff()
    pressure_script(script, 2300, team=script.H)
    script.halftime()
    script.second_half()
    pressure_script(script, 2800, team=script.A)
    script.full_time()
    result = run(script.build())
    momentum = triggers_of(result, "momentum_shift")
    assert [t.team_id for t in momentum] == [script.H, script.A]
    assert "pressure_swing" not in momentum[1].reason_codes


# --- win probability ---------------------------------------------------------------------


def quiet_match(script, every=300):
    """0-0: only possession changes every few minutes, so probability drifts with time."""
    script.kickoff()
    team = script.A
    for clock in range(every, 2700, every):
        script.gain(team, clock)
        team = script.other(team)
    script.halftime()
    script.second_half()
    for clock in range(2700 + every, 5400, every):
        script.gain(script.H if script.possession == script.A else script.A, clock)
    script.full_time()
    return script.build()


def test_probability_drift_trigger_as_one_distribution(script):
    result = run(quiet_match(script))
    drift = triggers_of(result, "win_probability_shift")
    assert drift
    first = drift[0]
    facts = first.supporting_facts.win_probability
    assert facts.reference_event_id is None and facts.drift_from_reference >= 0.20
    assert facts.drift_from_reference == pytest.approx(total_variation(facts.reference, facts.after))
    assert "most_likely_outcome_changed" in first.reason_codes and facts.most_likely_after == "draw"
    assert first.team_id is None
    # each later drift is measured from the previous emitted trigger, not from kickoff
    for previous, current in zip(drift, drift[1:]):
        assert current.supporting_facts.win_probability.reference_event_id == previous.detected_at_event_id
    assert len(drift) <= 4


def test_probability_cooldown_and_notes(script):
    config = ImportanceConfig(probability_drift_threshold=0.02)
    result = run(quiet_match(script, every=120), config)
    shifts = [e for e in result.evaluations if e.category == "win_probability_shift"]
    emitted = [e for e in shifts if e.decision == "emitted"]
    suppressed = [e for e in shifts if e.decision == "suppressed_cooldown"]
    assert emitted and suppressed
    for a, b in zip(emitted, emitted[1:]):
        if a.source_clock.period == b.source_clock.period:
            gap = (b.source_clock.minute - a.source_clock.minute) * 60 + b.source_clock.second - a.source_clock.second
            assert gap >= 600
    noted = {n.source_event_id for t in result.triggers for n in t.suppressed_since_previous}
    assert noted and noted <= {e.source_event_id for e in suppressed}


def test_goal_carries_probability_swing_without_extra_alert(sample_replays):
    for result in sample_replays:
        goal_points = {t.detected_at_sequence for t in triggers_of(result, "goal")}
        assert not any(t.detected_at_sequence in goal_points for t in triggers_of(result, "win_probability_shift"))
        assert not any(t.source_event_type in ("goal", "full_time") for t in triggers_of(result, "win_probability_shift"))
        for trigger in triggers_of(result, "goal"):
            probability = trigger.supporting_facts.win_probability
            if probability.total_variation_distance >= 0.10:
                assert "win_probability_swing" in trigger.reason_codes
            assert not any(p.code == "win_probability_shift" for p in trigger.score_breakdown)


# --- routine events, cards and substitutions ------------------------------------------


def test_routine_events_do_not_spam(sample_replays, sample_matches):
    routine = {"pass", "possession_change", "tackle", "foul"}
    for match, result in zip(sample_matches, sample_replays):
        kinds = {e.event_id: e.event_type for e in match.events}
        for evaluation in result.evaluations:
            if kinds[evaluation.source_event_id] in routine and evaluation.importance_score:
                assert evaluation.category in ("momentum_shift", "win_probability_shift")
        assert len(result.triggers) <= 25
        assert sum(e.decision == "no_signal" for e in result.evaluations) > 0.9 * len(match.events)


def test_ordinary_cards_and_substitutions(script):
    script.kickoff()
    card = script.card(600, script.A)
    sub = script.substitution(900, script.H)
    script.halftime()
    script.second_half()
    late_card = script.card(5000, script.H)
    script.full_time()
    result = run(script.build())
    by_id = {e.source_event_id: e for e in result.evaluations}
    assert (by_id[card].importance_score, by_id[card].decision) == (30, "below_threshold")
    assert (by_id[sub].importance_score, by_id[sub].decision) == (20, "below_threshold")
    assert by_id[late_card].importance_score == 40 and "late_card_close_game" in by_id[late_card].reason_codes
    assert by_id[late_card].related_event_ids == [script.events[[e["event_id"] for e in script.events].index(late_card) - 1]["event_id"]]
    assert not any(t.category in ("discipline", "substitution") for t in result.triggers)


def test_substituting_a_scorer_or_booked_player(script):
    script.kickoff()
    script.shot(600, script.H, "goal")
    scorer = script.outfield[script.H][-1]
    sub = script.substitution(1200, script.H, player_out=scorer)
    card = script.card(1500, script.A)
    booked = script.events[-1]["player_id"]
    sub2 = script.substitution(1800, script.A, player_out=booked)
    script.halftime()
    script.second_half()
    script.full_time()
    result = run(script.build())
    by_id = {e.source_event_id: e for e in result.evaluations}
    assert "goal_involved_player_substituted" in by_id[sub].reason_codes and by_id[sub].importance_score == 30
    assert "booked_player_substituted" in by_id[sub2].reason_codes and by_id[sub2].importance_level == "medium"
    assert card


def test_cards_and_subs_never_critical(sample_replays):
    for result in sample_replays:
        for evaluation in result.evaluations:
            if evaluation.category in ("discipline", "substitution"):
                assert evaluation.importance_level in ("low", "medium")


# --- delivery problems ---------------------------------------------------------------------


def test_duplicate_deliveries(chance_like_match):
    meta, events = chance_like_match
    clean = run(chance_like_match)
    doubled = [event for event in events for _ in range(2)]
    assert run((meta, doubled), clean=False).triggers == clean.triggers
    pipeline = ImportancePipeline(meta)
    step = pipeline.ingest_event(events[0])
    again = pipeline.ingest_event(events[0])
    assert again.ingest.status == "duplicate" and again.detection is None
    detector = ImportanceDetector(MatchIngestor(meta).live_snapshot())
    first = detector.process(step.boundary)
    assert first.triggers and not first.duplicate
    repeat = detector.process(step.boundary)
    assert repeat.duplicate and not repeat.triggers and not repeat.evaluations


@pytest.fixture
def chance_like_match(script):
    script.kickoff()
    script.shot(600, script.H, "saved")
    script.shot(900, script.A, "goal")
    script.card(1200, script.H)
    script.halftime()
    script.second_half()
    script.shot(3500, script.H, "goal")
    script.full_time()
    return script.build()


def test_rejected_events_do_not_advance_detector(chance_like_match):
    meta, events = chance_like_match
    clean = run(chance_like_match)
    noisy = list(events)
    conflicting = copy.deepcopy(events[1])
    conflicting["minute"] = 0  # same event_id, different content -> duplicate_event_id rejection
    conflicting["second"] = 30
    # Insert after the saved shot's save and restart, never inside a shot -> save chain
    # (a rejection there would correctly reject the save too, as a knock-on).
    assert [e["event_type"] for e in events[1:4]] == ["shot", "save", "possession_change"]
    noisy.insert(4, conflicting)
    noisy.insert(4, {"event_type": "shot", "match_id": meta.match_id})  # schema rejection
    result = run((meta, noisy), clean=False)
    assert len(result.rejected) == 2
    assert result.triggers == clean.triggers
    assert result.evaluations == clean.evaluations


def test_rejected_goal_flushes_shot_without_claiming_a_goal(chance_like_match):
    meta, events = chance_like_match
    broken = copy.deepcopy(events)
    goal_index = next(i for i, e in enumerate(broken) if e["event_type"] == "goal")
    broken[goal_index]["details"]["score_after"] = {"home": 5, "away": 5}
    result = run((meta, broken), clean=False)
    assert result.rejected[0].event.event_id == broken[goal_index]["event_id"]
    shot_id = broken[goal_index - 1]["event_id"]
    flushed = [e for e in result.evaluations if e.source_event_id == shot_id]
    assert [e.decision for e in flushed][0] == "deferred_awaiting_followup"
    assert "followup_not_received" in flushed[-1].reason_codes and flushed[-1].category == "dangerous_chance"
    assert flushed[-1].detected_at_sequence == broken[goal_index + 1]["sequence_number"]
    trigger = trigger_for(result, shot_id)
    assert trigger.supporting_facts.chance.goal_event_id is None
    assert trigger.supporting_facts.score_after == trigger.supporting_facts.score_before
    assert broken[goal_index]["event_id"] not in {t.source_event_id for t in result.triggers}


def test_unexpected_orderings_are_rejected_or_raise(chance_like_match):
    meta, events = chance_like_match
    swapped = list(events)
    swapped[3], swapped[4] = swapped[4], swapped[3]
    result = run((meta, swapped), clean=False)
    assert result.rejected  # the validator, not the detector, decides
    pipeline = ImportancePipeline(meta)
    boundaries = [pipeline.ingest_event(event).boundary for event in events[:4]]
    detector = ImportanceDetector(MatchIngestor(meta).live_snapshot())
    detector.process(boundaries[0])
    with pytest.raises(ValueError):
        detector.process(boundaries[2])  # skipped a boundary
    with pytest.raises(ValueError):
        ImportanceDetector(boundaries[1].state_after)  # attached after kickoff
    bad = EventBoundary(boundaries[1].event, boundaries[1].state_before, boundaries[1].state_after,
                        boundaries[1].analytics_before, None)
    with pytest.raises(ValueError):
        detector.process(bad)


# --- snapshots, leakage, determinism ---------------------------------------------------


def test_boundaries_are_true_pre_and_post_snapshots(chance_like_match):
    meta, events = chance_like_match
    pipeline = ImportancePipeline(meta)
    previous = None
    for event in events:
        step = pipeline.ingest_event(event)
        boundary = step.boundary
        sequence = event["sequence_number"]
        live_before = MatchIngestor(meta)
        for raw in events[:sequence - 1]:
            live_before.ingest_event(raw)
        assert boundary.state_before == live_before.live_snapshot()
        assert boundary.analytics_before == analytics_replay(meta, events, sequence - 1).analytics
        assert boundary.analytics_after == analytics_replay(meta, events, sequence).analytics
        if previous is not None:
            assert boundary.state_before is previous.state_after
        previous = boundary


def test_detector_never_mutates_snapshots_and_triggers_are_detached(chance_like_match):
    meta, events = chance_like_match
    pipeline = ImportancePipeline(meta)
    detector = ImportanceDetector(MatchIngestor(meta).live_snapshot())
    emitted = []
    for event in events:
        boundary = pipeline.ingest_event(event).boundary
        dumps = [obj.model_dump_json() for obj in (boundary.state_before, boundary.state_after,
                                                   boundary.analytics_before, boundary.analytics_after)]
        result = detector.process(boundary)
        assert dumps == [obj.model_dump_json() for obj in (boundary.state_before, boundary.state_after,
                                                           boundary.analytics_before, boundary.analytics_after)]
        for trigger in result.triggers:
            frozen = trigger.model_dump_json()
            boundary.analytics_after.win_probability.home_win = 0.999  # caller edits its own copy
            boundary.analytics_after.momentum.score = 99
            boundary.state_after.score.home = 42
            assert trigger.model_dump_json() == frozen
            emitted.append(trigger)
    assert emitted


def test_no_future_information(chance_like_match):
    meta, events = chance_like_match
    cut = next(e["sequence_number"] for e in events if e["event_type"] == "halftime") - 1
    original = run(chance_like_match, until=cut, clean=False)
    altered_meta = meta.model_copy(deep=True)
    altered_meta.final_score.home = 9
    future = copy.deepcopy(events)
    for event in future[cut:]:
        if event["event_type"] == "goal":
            event["details"]["score_after"] = {"home": 7, "away": 7}
    altered = run((altered_meta, future), until=cut, clean=False)
    assert altered.triggers == original.triggers and altered.evaluations == original.evaluations


def test_incremental_equals_prefix_replay(chance_like_match):
    meta, events = chance_like_match
    pipeline = ImportancePipeline(meta)
    triggers, evaluations = [], []
    for event in events:
        step = pipeline.ingest_event(event)
        triggers += step.detection.triggers
        evaluations += step.detection.evaluations
        prefix = run(chance_like_match, until=event["sequence_number"], clean=False)
        assert prefix.triggers == triggers and prefix.evaluations == evaluations
    assert not pipeline.finish().detection.evaluations


def test_incremental_equals_replay_on_generated_match(sample_matches, sample_replays):
    match = sample_matches[0]
    pipeline = ImportancePipeline(match.metadata)
    triggers = []
    for event in match.events:
        triggers += pipeline.ingest_event(event).detection.triggers
    triggers += pipeline.finish().detection.triggers
    assert triggers == sample_replays[0].triggers


def test_deterministic_ids_and_stable_json(sample_matches, sample_replays):
    for match, result in list(zip(sample_matches, sample_replays))[:5]:
        again = replay_match_document(match)
        first = json.dumps([t.model_dump(mode="json") for t in result.triggers])
        assert first == json.dumps([t.model_dump(mode="json") for t in again.triggers])
        for trigger in result.triggers:
            assert trigger.trigger_id == f"{match.metadata.match_id}_trg{trigger.source_sequence:04d}"
            assert CommentaryTrigger.model_validate_json(trigger.model_dump_json()) == trigger
        ids = [t.trigger_id for t in result.triggers]
        assert len(ids) == len(set(ids))


# --- generated matches -----------------------------------------------------------------------


@pytest.mark.parametrize("index", range(30))
def test_generated_match_invariants(sample_matches, sample_replays, index):
    match, result = sample_matches[index], sample_replays[index]
    config = result.config
    assert result.clean
    squads = {p.player_id for sheet in (match.metadata.home_team, match.metadata.away_team) for p in sheet.starting_xi + sheet.bench}
    chances = {c.shot_event_id: c for c in result.analytics.chances}
    previous_detected = 0
    for trigger in result.triggers:
        assert config.level(trigger.importance_score) == trigger.importance_level
        assert trigger.priority == {"critical": 1, "high": 2, "medium": 3, "low": 4}[trigger.importance_level]
        assert trigger.importance_score >= config.emit_threshold or trigger.category == "goal" or "full_time" in trigger.reason_codes
        counted = sum(p.points for p in trigger.score_breakdown if p.counted)
        assert counted == trigger.importance_score or (trigger.category == "goal" and counted < config.high_min)
        assert trigger.reason_codes[0] == trigger.score_breakdown[0].code
        assert trigger.detected_at_sequence >= trigger.source_sequence >= 1
        assert trigger.detected_at_sequence >= previous_detected
        previous_detected = trigger.detected_at_sequence
        assert all(p.player_id in squads for p in trigger.supporting_facts.players)
        assert trigger.data_origin == "synthetic" and "synthetic_match_data" in trigger.caveats
        chance = trigger.supporting_facts.chance
        if chance is not None:
            assert chance.xg == chances[chance.shot_event_id].xg
            assert chance.big_chance == chances[chance.shot_event_id].big_chance
    final = result.triggers[-1]
    assert final.source_event_type == "full_time" and final.importance_level == "critical"
    score = result.analytics.score
    expected = "home_win" if score.home > score.away else "away_win" if score.away > score.home else "draw"
    assert final.supporting_facts.final_result == expected
    assert (final.supporting_facts.decisive_goal_event_id is None) == (expected == "draw")


def test_end_of_match_decisive_goal(script):
    match, goals = goals_script(script, [(600, script.H), (1500, script.A), (4000, script.H), (5000, script.H)])
    final = run(match).triggers[-1]
    assert final.supporting_facts.final_result == "home_win"
    assert final.supporting_facts.decisive_goal_event_id == goals[2]  # 2-1, the lead was never lost after it
    assert {s.team_id for s in final.supporting_facts.team_summaries} == {script.H, script.A}


def test_finish_without_pending_and_late_stoppage(script):
    script.kickoff()
    script.halftime()
    script.second_half()
    shot = script.shot(5640, script.A, "goal")
    script.full_time(5700)
    meta, events = script.build()
    meta.added_time.second_half_minutes = 0
    result = run((meta, events))
    goal = trigger_for(result, goal_id_after((meta, events), shot))
    assert {"very_late_goal", "potential_winning_goal"} <= set(goal.reason_codes)
    assert goal.importance_level == "critical"
    assert result.triggers[-1].supporting_facts.final_result == "away_win"


# --- missing optional analytics --------------------------------------------------------------


def test_state_only_mode_without_analytics(chance_like_match):
    meta, events = chance_like_match
    ingestor = MatchIngestor(meta)
    detector = ImportanceDetector(ingestor.live_snapshot())
    before = ingestor.live_snapshot()
    triggers = []
    for event in events:
        result = ingestor.ingest_event(event)
        after = ingestor.live_snapshot()
        triggers += detector.process(EventBoundary(result.event, before, after, None, None)).triggers
        before = after
    categories = [t.category for t in triggers]
    assert categories.count("goal") == 2 and "momentum_shift" not in categories and "win_probability_shift" not in categories
    for trigger in triggers:
        assert trigger.supporting_facts.win_probability is None and trigger.supporting_facts.momentum is None
        if trigger.supporting_facts.chance is not None:
            assert trigger.supporting_facts.chance.xg is None and trigger.supporting_facts.chance.creation is None
    # Without xG or a big-chance flag a saved shot scores only 10 + 10 = 20: no chance trigger.
    assert "dangerous_chance" not in categories


def test_missing_xg_and_big_chance_are_unavailable_not_zero(chance_like_match):
    meta, events = chance_like_match
    pipeline = ImportancePipeline(meta)
    detector = ImportanceDetector(MatchIngestor(meta).live_snapshot())
    results = []
    for event in events:
        boundary = pipeline.ingest_event(event).boundary
        after = boundary.analytics_after.model_copy(deep=True)
        for record in after.chances:
            record.xg, record.big_chance = None, None
        results.append(detector.process(EventBoundary(boundary.event, boundary.state_before, boundary.state_after,
                                                      boundary.analytics_before, after)))
    evaluations = [e for r in results for e in r.evaluations if e.category == "dangerous_chance"]
    assert evaluations and all("xg_unavailable" in e.reason_codes for e in evaluations)
    goals = [t for r in results for t in r.triggers if t.category == "goal"]
    assert all(t.supporting_facts.chance.xg is None for t in goals)
    assert all("xg_heuristic_uncalibrated" not in t.caveats for t in goals)


# --- CLI ------------------------------------------------------------------------------------


@pytest.fixture
def match_file(chance_like_match, tmp_path):
    meta, events = chance_like_match
    path = tmp_path / "match.json"
    document = dict(schema_version="1.0", event_schema_version="1.0", metadata=meta.model_dump(mode="json"), events=events)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_cli_text_and_filters(match_file, capsys):
    assert main(["replay", str(match_file)]) == 0
    text = capsys.readouterr().out
    assert "IMPORTANCE TRIGGERS" in text and "SYNTHETIC" in text and "EMIT" in text and "GOAL" in text
    assert "discipline" in text  # medium card shown by default, not emitted
    assert main(["replay", str(match_file), "--important-only"]) == 0
    important = capsys.readouterr().out
    assert "discipline" not in important
    assert not [line for line in important.splitlines() if line.startswith("---- ")]
    assert main(["replay", str(match_file), "--include-suppressed"]) == 0
    assert "HOLD" in capsys.readouterr().out


def test_cli_json_report(match_file, capsys):
    assert main(["replay", str(match_file), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["trigger_schema_version"] == "1.0" and report["detector_version"] == "importance_rules_v1"
    assert report["data_origin"] == "synthetic"
    assert [CommentaryTrigger.model_validate(t).category for t in report["triggers"]].count("goal") == 2
    assert report["decision_counts"]["emitted"] == len(report["triggers"])
    assert main(["replay", str(match_file), "--json", "--important-only"]) == 0
    only = json.loads(capsys.readouterr().out)
    assert all(e["decision"] == "emitted" for e in only["evaluations"])
    assert main(["replay", str(match_file), "--json", "--until", "3"]) == 0
    partial = json.loads(capsys.readouterr().out)
    assert partial["processed_events"] == 3 and all(t["detected_at_sequence"] <= 3 for t in partial["triggers"])


def test_cli_errors(tmp_path, capsys):
    assert main(["replay", str(tmp_path / "missing.json")]) == 2
    assert "ERROR" in capsys.readouterr().err
