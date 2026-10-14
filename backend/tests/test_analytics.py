"""Independent counting oracles, hand-authored events and generated replays."""

import copy
import json
from pathlib import Path

import pytest

from app.analytics import AnalyticsEngine, MatchAnalyticsSnapshot, replay_events, replay_match_document, replay_match_file
from app.analytics.cli import main
from app.state import MatchIngestor


@pytest.fixture
def scripted(one_match):
    """Small valid match with deliberately known counts and possession intervals."""
    meta = one_match.metadata.model_copy(deep=True)
    h, a = meta.home_team, meta.away_team
    hp = [p.player_id for p in h.starting_xi]
    ap = [p.player_id for p in a.starting_xi]
    keeper = next(p.player_id for p in h.starting_xi if p.position == "GK")
    meta.kickoff_team_id = h.team_id
    meta.added_time.first_half_minutes = 2
    meta.added_time.second_half_minutes = 0
    meta.final_score.home, meta.final_score.away = 1, 0
    events = []

    def emit(kind, seconds, team=None, player=None, details=None, period=1):
        event_id = f"script_{len(events) + 1}"
        events.append(dict(
            schema_version="1.0", event_id=event_id, match_id=meta.match_id,
            sequence_number=len(events) + 1, period=period, minute=seconds // 60,
            second=seconds % 60, event_type=kind, team_id=team, player_id=player,
            coordinates={"x": 70, "y": 50} if kind == "shot" else None,
            details=details or {},
        ))
        return event_id

    def change(seconds, gaining, losing, player):
        emit("possession_change", seconds, gaining, player,
             dict(gaining_team_id=gaining, losing_team_id=losing, cause="loose_ball"))

    emit("kickoff", 0, h.team_id, hp[1])
    emit("pass", 10, h.team_id, hp[1], dict(outcome="complete", recipient_id=hp[2], end_coordinates=dict(x=60, y=50)))
    emit("pass", 20, h.team_id, hp[2], dict(outcome="incomplete", recipient_id=None, end_coordinates=dict(x=65, y=50)))
    change(20, a.team_id, h.team_id, ap[1])
    emit("tackle", 25, h.team_id, hp[3], dict(tackled_player_id=ap[1], outcome="lost"))
    foul = emit("foul", 30, h.team_id, hp[3], dict(fouled_player_id=ap[1]))
    emit("yellow_card", 30, h.team_id, hp[3], dict(card_type="yellow", reason="foul", related_event_id=foul))
    shot = emit("shot", 40, a.team_id, ap[1], dict(outcome="saved", on_target=True))
    emit("save", 41, h.team_id, keeper, dict(shot_event_id=shot, shooter_id=ap[1], result="parried"))
    change(45, h.team_id, a.team_id, hp[2])
    emit("shot", 50, h.team_id, hp[2], dict(outcome="blocked", on_target=False, blocked_by_player_id=ap[3]))
    emit("shot", 55, h.team_id, hp[2], dict(outcome="missed", on_target=False))
    shot = emit("shot", 60, h.team_id, hp[2], dict(outcome="goal", on_target=True))
    emit("goal", 61, h.team_id, hp[2], dict(shot_event_id=shot, scorer_id=hp[2], assist_player_id=hp[1], scoring_team_id=h.team_id, score_after=dict(home=1, away=0)))
    change(65, a.team_id, h.team_id, ap[1])
    emit("substitution", 70, h.team_id, details=dict(player_out_id=hp[2], player_in_id=h.bench[1].player_id))
    emit("halftime", 2820, details=dict(score=dict(home=1, away=0), added_time_minutes=2))
    emit("substitution", 2700, a.team_id, details=dict(player_out_id=ap[2], player_in_id=a.bench[1].player_id), period=2)
    emit("second_half_kickoff", 2700, a.team_id, ap[1], period=2)
    emit("full_time", 5400, details=dict(score=dict(home=1, away=0), added_time_minutes=0), period=2)
    return meta, events


def replay_script(scripted, until=None):
    result = replay_events(*scripted, until_sequence=until)
    assert result.clean, (result.rejected, result.end_issues)
    return result.analytics


def test_initial_statistics(one_match):
    ingestor = MatchIngestor(one_match.metadata)
    snapshot = AnalyticsEngine(ingestor.live_snapshot()).snapshot()
    assert snapshot.processed_events == 0
    assert snapshot.score.home == snapshot.score.away == 0
    assert snapshot.clock.period is None
    for team in (snapshot.home, snapshot.away):
        assert team.goals == team.shots == team.passes_attempted == team.saves == 0
        assert team.pass_completion_percentage == team.shot_conversion_percentage == 0
        assert team.possession_estimate_percentage is None
    assert sum(p.started for p in snapshot.players.values()) == 22
    assert not any(p.entered_as_substitute or p.substituted_off for p in snapshot.players.values())


def test_goals_assists_and_no_inferred_goal(scripted):
    before = replay_script(scripted, 13)
    final = replay_script(scripted)
    assert before.home.shots == 3 and before.home.goals == 0
    assert final.home.goals == final.score.home == 1
    assert final.home.assists == 1
    assert final.home.shot_conversion_percentage == 33.33
    goal = scripted[1][13]
    assert final.players[goal["player_id"]].goals == 1
    assert final.players[goal["details"]["assist_player_id"]].assists == 1


def test_unassisted_goal_is_not_inferred(scripted):
    scripted[1][13]["details"]["assist_player_id"] = None
    snapshot = replay_script(scripted)
    assert snapshot.home.assists == 0
    assert sum(p.assists for p in snapshot.players.values()) == 0


def test_shots_and_saves_no_double_count(scripted):
    before = replay_script(scripted, 8)
    assert before.away.shots_on_target == 1 and before.home.saves == 0
    snapshot = replay_script(scripted)
    assert (snapshot.home.shots, snapshot.home.shots_on_target, snapshot.home.shots_off_target, snapshot.home.shots_blocked) == (3, 1, 1, 1)
    assert (snapshot.away.shots, snapshot.away.shots_on_target, snapshot.home.saves) == (1, 1, 1)
    assert snapshot.players[scripted[1][8]["player_id"]].saves == 1


def test_pass_attempts_completions_accuracy(scripted):
    snapshot = replay_script(scripted)
    assert (snapshot.home.passes_attempted, snapshot.home.passes_completed, snapshot.home.pass_completion_percentage) == (2, 1, 50.0)
    assert snapshot.away.pass_completion_percentage == 0
    complete, incomplete = scripted[1][1:3]
    assert snapshot.players[complete["player_id"]].pass_completion_percentage == 100
    assert snapshot.players[incomplete["player_id"]].pass_completion_percentage == 0


def test_possession_intervals_added_time_half_time_and_equal_timestamps(scripted):
    assert replay_script(scripted, 1).home.possession_estimate_percentage is None
    assert replay_script(scripted, 2).home.possession_estimate_percentage == 100
    snapshot = replay_script(scripted)
    assert snapshot.home.possession_estimated_seconds == 40
    assert snapshot.away.possession_estimated_seconds == 5480
    assert snapshot.home.possession_estimate_percentage == 0.72
    assert snapshot.away.possession_estimate_percentage == 99.28
    halftime, sub = replay_script(scripted, 17), replay_script(scripted, 18)
    assert halftime.home.possession_estimated_seconds == sub.home.possession_estimated_seconds
    assert halftime.away.possession_estimated_seconds == sub.away.possession_estimated_seconds


@pytest.mark.parametrize("outcome", ["won", "lost"])
def test_tackles_fouls_and_cards(scripted, outcome):
    scripted[1][4]["details"]["outcome"] = outcome
    snapshot = replay_script(scripted)
    player = snapshot.players[scripted[1][4]["player_id"]]
    assert snapshot.home.tackles == player.tackles == 1
    assert snapshot.home.fouls_committed == player.fouls_committed == 1
    assert snapshot.home.yellow_cards == player.yellow_cards == 1


def test_substitution_participation(scripted):
    snapshot = replay_script(scripted)
    assert snapshot.home.substitutions_made == snapshot.away.substitutions_made == 1
    for event in (scripted[1][15], scripted[1][17]):
        incoming = snapshot.players[event["details"]["player_in_id"]]
        outgoing = snapshot.players[event["details"]["player_out_id"]]
        assert incoming.entered_as_substitute and not incoming.started
        assert outgoing.started and outgoing.substituted_off
        assert not incoming.substituted_off


def test_rejected_and_duplicate_deliveries_do_not_change_analytics(scripted):
    meta, events = scripted
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for event in events[:2]:
        result = ingestor.ingest_event(event)
        engine.consume(result, ingestor.live_snapshot())
    before = engine.snapshot()
    duplicate = ingestor.ingest_event(events[1])
    assert duplicate.status == "duplicate"
    engine.consume(duplicate, ingestor.live_snapshot())
    engine.consume(result, ingestor.live_snapshot())  # repeated consumer notification
    assert engine.snapshot() == before
    bad = copy.deepcopy(events[2])
    bad["player_id"] = "unknown"
    for result in (ingestor.ingest_event(bad), ingestor.ingest_line("{broken")):
        assert result.status == "rejected"
        engine.consume(result, ingestor.live_snapshot())
        assert engine.snapshot() == before


def test_duplicate_shot_does_not_break_goal_chain(scripted):
    meta, events = scripted
    duplicates = [event for event in events for _ in range(2)]
    result = replay_events(meta, duplicates)
    assert result.clean and result.duplicates == len(events)
    assert result.analytics == replay_script(scripted)


def test_consumer_guards_and_snapshot_isolation(scripted):
    meta, events = scripted
    ingestor = MatchIngestor(meta)
    initial = ingestor.live_snapshot()
    engine = AnalyticsEngine(initial)
    before = engine.snapshot()
    initial.home.name = "tampered"
    result = ingestor.ingest_event(events[0])
    state = ingestor.live_snapshot()
    state_before = state.model_dump_json()
    result_before = result.model_dump_json()
    engine.consume(result, state)
    assert state.model_dump_json() == state_before
    assert result.model_dump_json() == result_before
    state.clock.minute = 99
    state.score.home = 99
    detached = engine.snapshot()
    detached.home.goals = 99
    detached.players.clear()
    detached.score.home = 99
    assert engine.snapshot().home.goals == engine.snapshot().score.home == 0
    assert engine.snapshot().players and engine.snapshot().clock.minute == 0
    assert before.processed_events == 0 and before.home.name != "tampered"
    with pytest.raises(ValueError, match="before the first"):
        AnalyticsEngine(ingestor.live_snapshot())
    ingestor.ingest_event(events[1])
    result = ingestor.ingest_event(events[2])
    with pytest.raises(ValueError, match="every applied"):
        engine.consume(result, ingestor.live_snapshot())


def test_incremental_replay_determinism_roundtrip(scripted, tmp_path):
    meta, events = scripted
    data = dict(schema_version="1.0", event_schema_version="1.0", metadata=meta.model_dump(mode="json"), events=events)
    path = tmp_path / "match.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for event in events:
        result = ingestor.ingest_line(json.dumps(event))
        engine.consume(result, ingestor.live_snapshot())
    assert not ingestor.finish()
    snapshot = engine.snapshot()
    assert snapshot == replay_match_file(path).analytics == replay_match_document(data).analytics == replay_script(scripted)
    assert MatchAnalyticsSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot


@pytest.mark.parametrize("seed_index", range(30))
def test_generated_matches_independent_counting_and_aggregates(sample_matches, seed_index):
    document = sample_matches[seed_index]
    result = replay_match_document(document)
    assert result.clean
    snapshot = result.analytics
    assert snapshot.processed_events == len(document.events)
    assert snapshot.score == document.metadata.final_score
    for team in (snapshot.home, snapshot.away):
        events = [e for e in document.events if e.team_id == team.team_id]
        expected = {
            "goals": sum(e.event_type == "goal" for e in events),
            "assists": sum(e.event_type == "goal" and e.details.assist_player_id is not None for e in events),
            "shots": sum(e.event_type == "shot" for e in events),
            "shots_on_target": sum(e.event_type == "shot" and e.details.on_target for e in events),
            "shots_off_target": sum(e.event_type == "shot" and e.details.outcome == "missed" for e in events),
            "shots_blocked": sum(e.event_type == "shot" and e.details.outcome == "blocked" for e in events),
            "passes_attempted": sum(e.event_type == "pass" for e in events),
            "passes_completed": sum(e.event_type == "pass" and e.details.outcome == "complete" for e in events),
            "tackles": sum(e.event_type == "tackle" for e in events),
            "fouls_committed": sum(e.event_type == "foul" for e in events),
            "saves": sum(e.event_type == "save" for e in events),
            "yellow_cards": sum(e.event_type == "yellow_card" for e in events),
        }
        players = [p for p in snapshot.players.values() if p.team_id == team.team_id]
        for field, count in expected.items():
            assert getattr(team, field) == count == sum(getattr(p, field) for p in players)
        assert team.substitutions_made == sum(p.entered_as_substitute for p in players)
        assert team.substitutions_made == sum(p.substituted_off for p in players)
        assert team.pass_completion_percentage == round(100 * team.passes_completed / team.passes_attempted, 2)
    assert snapshot.home.possession_estimate_percentage + snapshot.away.possession_estimate_percentage == pytest.approx(100, abs=.01)


def test_no_simulator_dependency_or_full_timeline_copy(one_match, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("analytics must not request a full historical snapshot")
    monkeypatch.setattr(MatchIngestor, "snapshot", forbidden)
    assert replay_match_document(one_match).clean
    root = Path(__file__).parents[1] / "app" / "analytics"
    for path in root.glob("*.py"):
        assert "app.simulator" not in path.read_text(encoding="utf-8")


def test_cli_modes_errors_and_help(scripted, tmp_path, capsys):
    meta, events = scripted
    path = tmp_path / "match.json"
    data = dict(schema_version="1.0", event_schema_version="1.0", metadata=meta.model_dump(mode="json"), events=events)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert main(["replay", str(path)]) == 0
    output = capsys.readouterr()
    assert "Possession estimate" in output.out and "Notable contributors" in output.out
    assert main(["replay", str(path), "--json", "--until", "3"]) == 0
    snapshot = json.loads(capsys.readouterr().out)
    assert snapshot["processed_events"] == 3 and snapshot["home"]["passes_attempted"] == 2
    assert main(["replay", str(path), "--until", "0", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["processed_events"] == 0
    assert main(["replay", str(path), "--until", "-1"]) == 2
    assert main(["replay", str(tmp_path / "missing")]) == 2
    capsys.readouterr()
    data["events"][1]["player_id"] = "missing"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert main(["replay", str(path), "--json"]) == 1
    output = capsys.readouterr()
    assert "REJECTED" in output.err and json.loads(output.out)
    path.write_text("{", encoding="utf-8")
    assert main(["replay", str(path)]) == 2
    with pytest.raises(SystemExit) as error:
        main(["--help"])
    assert error.value.code == 0


def test_document_validation_and_incomplete_stream(scripted):
    meta, events = scripted
    data = dict(schema_version="9.0", event_schema_version="1.0", metadata=meta.model_dump(mode="json"), events=events)
    result = replay_match_document(data)
    assert not result.clean and result.document_issues
    with pytest.raises(ValueError):
        replay_match_document({"events": []})
    result = replay_events(meta, events[:-1])
    assert not result.clean and any(i.code == "match_incomplete" for i in result.end_issues)


@pytest.mark.parametrize("index, field", [(8, "saves"), (13, "goals")])
def test_rejected_followup_does_not_invent_statistics(scripted, index, field):
    meta, events = scripted
    events[index]["details"]["shot_event_id"] = "missing-shot"
    result = replay_events(meta, events[:index + 1], until_sequence=index + 1)
    assert len(result.rejected) == 1
    assert getattr(result.analytics.home, field) == 0
    assert result.analytics.home.shots + result.analytics.away.shots > 0
    assert result.analytics.score.home == 0


def test_changed_duplicate_and_mismatched_snapshot(scripted):
    meta, events = scripted
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    result = ingestor.ingest_event(events[0])
    state = ingestor.live_snapshot()
    wrong = state.model_copy(deep=True)
    wrong.match_id = "other-match"
    with pytest.raises(ValueError, match="belong"):
        engine.consume(result, wrong)
    wrong = state.model_copy(deep=True)
    wrong.last_event_id = "other-event"
    with pytest.raises(ValueError, match="immediately"):
        engine.consume(result, wrong)
    engine.consume(result, state)
    before = engine.snapshot()
    changed = copy.deepcopy(events[0])
    changed["coordinates"] = dict(x=45, y=50)
    result = ingestor.ingest_event(changed)
    assert result.status == "rejected"
    engine.consume(result, ingestor.live_snapshot())
    assert before == engine.snapshot()


def test_every_incremental_snapshot_matches_prefix_replay(scripted):
    meta, events = scripted
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for event in events:
        result = ingestor.ingest_event(event)
        engine.consume(result, ingestor.live_snapshot())
        assert engine.snapshot() == replay_script(scripted, event["sequence_number"])
