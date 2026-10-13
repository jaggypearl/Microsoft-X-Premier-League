"""Phase 2B Match State Engine: initial state, replay, invariants, rejection and duplicates.

The engine is checked against the *events and metadata* (the contract), never
against the simulator's internal state.
"""

from __future__ import annotations

import ast
import json

import pytest

from app.models.events import parse_event
from app.models.match import MatchMetadata
from app.paths import REPO_ROOT
from app.simulator.output import save_match
import app.state
from app.state import (
    LiveMatchState,
    MatchIngestor,
    MatchState,
    StateUpdateError,
    consistency_problems,
    initial_state,
    replay_match_document,
    replay_match_file,
)
from app.state import cli
from app.state.engine import MatchStateEngine  # low-level: white-box tests only

STATE_PACKAGE = REPO_ROOT / "backend" / "app" / "state"


def events_of_type(document, event_type: str) -> list:
    return [event for event in document.events if event.event_type == event_type]


def first_match_with(sample_matches, predicate):
    return next(document for document in sample_matches if predicate(document))


# ---------------------------------------------------------------------------
# Initial state (metadata only)
# ---------------------------------------------------------------------------


def test_initial_state_before_kickoff(one_match):
    meta = one_match.metadata
    state = initial_state(meta)
    assert state.status == "not_started"
    assert state.clock.period is None and (state.clock.minute, state.clock.second) == (0, 0)
    assert (state.score.home, state.score.away) == (0, 0)
    assert state.goals == [] and state.cards == [] and state.substitutions == [] and state.timeline == []
    assert state.events_applied == 0 and state.last_event_id is None and state.last_sequence_number is None
    assert state.possession.team_id is None and state.possession.player_id is None and state.possession.ball is None
    assert state.data_origin == "synthetic"

    for sheet, team in ((meta.home_team, state.home), (meta.away_team, state.away)):
        assert team.name == sheet.name and team.formation == sheet.formation
        assert team.starting_xi == sheet.starting_xi and team.bench == sheet.bench
        assert team.on_pitch == [p.player_id for p in sheet.starting_xi]
        assert team.unused_substitutes == [p.player_id for p in sheet.bench]
        assert team.goals == team.yellow_cards == team.substitutions_made == 0
        for player in sheet.starting_xi:
            assert state.players[player.player_id].status == "on_pitch" and state.players[player.player_id].started
        for player in sheet.bench:
            assert state.players[player.player_id].status == "unused_substitute" and not state.players[player.player_id].started
    assert consistency_problems(state) == []


def test_initial_state_does_not_copy_the_result_from_metadata(one_match):
    data = one_match.model_dump(mode="json")["metadata"]
    data["final_score"] = {"home": 7, "away": 3}
    state = initial_state(MatchMetadata.model_validate(data))
    assert (state.score.home, state.score.away) == (0, 0)
    assert "final_score" not in json.dumps(state.model_dump(mode="json"))


def test_state_does_not_share_objects_with_metadata(one_match):
    meta = one_match.metadata.model_copy(deep=True)
    state = initial_state(meta)
    state.home.starting_xi[0].display_name = "changed"
    assert meta.home_team.starting_xi[0].display_name != "changed"


# ---------------------------------------------------------------------------
# Full replay matches the metadata and the events (exit criterion)
# ---------------------------------------------------------------------------


def test_replay_of_every_sample_match_agrees_with_metadata_and_events(sample_matches):
    for document in sample_matches:
        result = replay_match_document(document)
        state, meta = result.state, document.metadata
        assert result.clean, (meta.match_id, result.rejected[:1], result.end_issues)
        assert result.applied == len(document.events) == state.events_applied

        # Scoreboard
        assert (state.score.home, state.score.away) == (meta.final_score.home, meta.final_score.away)
        full_time = events_of_type(document, "full_time")[0]
        assert state.score == full_time.details.score
        goal_events = events_of_type(document, "goal")
        assert [g.event_id for g in state.goals] == [e.event_id for e in goal_events]
        assert [g.score_after for g in state.goals] == [e.details.score_after for e in goal_events]

        # Status, clock, timeline
        assert state.status == "full_time"
        assert (state.clock.period, state.clock.minute, state.clock.second) == (full_time.period, full_time.minute, full_time.second)
        assert state.timeline == list(document.events)
        assert state.last_event_id == document.events[-1].event_id
        assert state.last_sequence_number == document.events[-1].sequence_number

        # Lineups: starting XI unchanged, substitutions reflected
        subs = events_of_type(document, "substitution")
        for sheet in (meta.home_team, meta.away_team):
            team = state.teams[sheet.team_id]
            team_subs = [s for s in subs if s.team_id == sheet.team_id]
            assert team.starting_xi == sheet.starting_xi
            assert team.substitutions_made == len(team_subs)
            assert team.substituted_off == [s.details.player_out_id for s in team_subs]
            assert team.substituted_on == [s.details.player_in_id for s in team_subs]

        # Discipline
        cards = events_of_type(document, "yellow_card")
        assert [c.event_id for c in state.cards] == [e.event_id for e in cards]
        for card in cards:
            assert state.players[card.player_id].yellow_cards == 1

        assert consistency_problems(state) == []


def test_state_is_consistent_after_every_event(sample_matches):
    for document in sample_matches[:5]:
        engine = MatchStateEngine(document.metadata)
        for event in document.events:
            engine.apply(event)
            problems = consistency_problems(engine.live_snapshot())
            assert problems == [], (event.event_id, problems)
        assert consistency_problems(engine.snapshot()) == []


def test_replay_is_deterministic_and_mode_independent(one_match, tmp_path):
    from_model = replay_match_document(one_match).state.model_dump(mode="json")
    again = replay_match_document(one_match).state.model_dump(mode="json")
    from_file = replay_match_file(save_match(one_match, tmp_path / "m.json")).state.model_dump(mode="json")

    ingestor = MatchIngestor(one_match.metadata)
    for event in one_match.events:
        assert ingestor.ingest_line(json.dumps(event.model_dump(mode="json"))).status == "applied"
    from_stream = ingestor.state.model_dump(mode="json")

    assert from_model == again == from_file == from_stream


def test_state_json_round_trip(one_match):
    state = replay_match_document(one_match).state
    text = state.model_dump_json()
    assert MatchState.model_validate_json(text) == state


# ---------------------------------------------------------------------------
# Status transitions and individual event types
# ---------------------------------------------------------------------------


def test_status_follows_period_markers(one_match):
    engine = MatchStateEngine(one_match.metadata)
    seen = []
    for event in one_match.events:
        engine.apply(event)
        state = engine.live_snapshot()
        if not seen or seen[-1] != state.status:
            seen.append(state.status)
        if event.event_type == "halftime":
            assert state.clock.period == 1
            assert state.possession.team_id is None
        if event.event_type == "second_half_kickoff":
            assert state.clock.period == 2
    assert seen == ["first_half", "halftime", "second_half", "full_time"]


def test_possession_and_ball_holder(one_match):
    engine = MatchStateEngine(one_match.metadata)
    checked = set()
    for event in one_match.events:
        engine.apply(event)
        possession = engine.live_snapshot().possession
        if event.event_type in ("kickoff", "second_half_kickoff", "possession_change"):
            assert (possession.team_id, possession.player_id) == (event.team_id, event.player_id)
            checked.add(event.event_type)
        elif event.event_type == "pass" and event.details.outcome == "complete":
            assert possession.player_id == event.details.recipient_id and possession.team_id == event.team_id
            assert possession.ball.coordinates == event.details.end_coordinates and possession.ball.frame_team_id == event.team_id
            checked.add("complete pass")
        elif event.event_type in ("shot", "goal", "foul") or (event.event_type == "pass" and event.details.outcome == "incomplete"):
            assert possession.player_id is None  # not known from the event
            checked.add(event.event_type)
        elif event.event_type == "full_time":
            assert possession.team_id is None and possession.ball is None
    assert {"kickoff", "possession_change", "complete pass", "shot", "foul"} <= checked


def test_lost_tackle_leaves_ball_with_tackled_player(sample_matches):
    document = first_match_with(sample_matches, lambda d: any(e.event_type == "tackle" and e.details.outcome == "lost" for e in d.events))
    engine = MatchStateEngine(document.metadata)
    for event in document.events:
        engine.apply(event)
        if event.event_type == "tackle" and event.details.outcome == "lost":
            possession = engine.live_snapshot().possession
            assert possession.player_id == event.details.tackled_player_id
            assert possession.team_id != event.team_id
            return
    pytest.fail("no lost tackle found")


def test_goal_updates_scoreboard_and_records_scorer(sample_matches):
    document = first_match_with(sample_matches, lambda d: len(events_of_type(d, "goal")) >= 2)
    engine = MatchStateEngine(document.metadata)
    for event in document.events:
        engine.apply(event)
        if event.event_type == "goal":
            state = engine.live_snapshot()
            assert state.score == event.details.score_after
            record = state.goals[-1]
            assert (record.event_id, record.scorer_id, record.team_id, record.assist_player_id, record.shot_event_id) == (
                event.event_id,
                event.player_id,
                event.team_id,
                event.details.assist_player_id,
                event.details.shot_event_id,
            )


def test_substitution_updates_eligibility(sample_matches):
    document = first_match_with(sample_matches, lambda d: bool(events_of_type(d, "substitution")))
    engine = MatchStateEngine(document.metadata)
    for event in document.events:
        before_index = None
        if event.event_type == "substitution":
            before_index = engine.live_snapshot().teams[event.team_id].on_pitch.index(event.details.player_out_id)
        engine.apply(event)
        if event.event_type == "substitution":
            state = engine.live_snapshot()
            team = state.teams[event.team_id]
            player_in, player_out = state.players[event.details.player_in_id], state.players[event.details.player_out_id]
            assert player_in.status == "on_pitch" and player_in.substituted_on_event_id == event.event_id
            assert player_out.status == "substituted_off" and player_out.substituted_off_event_id == event.event_id
            assert team.on_pitch[before_index] == player_in.player_id  # same place in the list
            assert player_in.player_id not in team.unused_substitutes
            assert state.substitutions[-1].event_id == event.event_id
            return
    pytest.fail("no substitution found")


def test_yellow_card_counts(sample_matches):
    document = first_match_with(sample_matches, lambda d: len(events_of_type(d, "yellow_card")) >= 2)
    state = replay_match_document(document).state
    for team_id, team in state.teams.items():
        expected = sum(1 for e in events_of_type(document, "yellow_card") if e.team_id == team_id)
        assert team.yellow_cards == expected
    card = state.cards[0]
    source = next(e for e in document.events if e.event_id == card.event_id)
    assert card.foul_event_id == source.details.related_event_id and card.player_id == source.player_id


def test_goalless_match(sample_matches):
    document = next((d for d in sample_matches if not events_of_type(d, "goal")), None)
    if document is None:
        pytest.skip("no 0-0 among the sample seeds")
    state = replay_match_document(document).state
    assert (state.score.home, state.score.away) == (0, 0) and state.goals == []


def test_mid_match_state_with_until(one_match):
    goal = events_of_type(one_match, "goal")[0]
    result = replay_match_document(one_match, until_sequence=goal.sequence_number)
    assert result.state.last_sequence_number == goal.sequence_number
    assert result.state.score == goal.details.score_after
    assert result.end_issues == []  # partial replays skip end-of-match checks


def test_snapshot_is_independent(one_match):
    engine = MatchStateEngine(one_match.metadata)
    engine.apply(one_match.events[0])
    snapshot = engine.snapshot()
    for event in one_match.events[1:50]:
        engine.apply(event)
    assert snapshot.events_applied == 1 and len(snapshot.timeline) == 1


# ---------------------------------------------------------------------------
# Rejected events are never applied; duplicates are ignored
# ---------------------------------------------------------------------------


def test_rejected_event_is_quarantined_and_not_applied(one_match):
    data = one_match.model_dump(mode="json")
    sub_index = next(i for i, e in enumerate(data["events"]) if e["event_type"] == "substitution")
    sub = data["events"][sub_index]
    bad = dict(sub, details=dict(sub["details"], player_in_id="pl_999999999"))

    ingestor = MatchIngestor(one_match.metadata)
    for event in data["events"][:sub_index]:
        assert ingestor.ingest_event(event).status == "applied"
    before = ingestor.snapshot()
    result = ingestor.ingest_event(bad)
    assert result.status == "rejected" and result.issues[0].code == "unknown_player"
    assert ingestor.rejected == [result]
    assert ingestor.state == before  # nothing changed


def test_corrupted_file_replays_with_rejections(one_match):
    data = one_match.model_dump(mode="json")
    goal_index = next(i for i, e in enumerate(data["events"]) if e["event_type"] == "goal")
    data["events"][goal_index]["details"]["score_after"] = {"home": 9, "away": 9}
    result = replay_match_document(data)
    assert not result.clean
    assert result.rejected[0].issues[0].code == "score_mismatch"
    assert data["events"][goal_index]["event_id"] not in [g.event_id for g in result.state.goals]
    assert consistency_problems(result.state) == []


def test_exact_duplicate_delivery_is_ignored(one_match):
    events = [e.model_dump(mode="json") for e in one_match.events]
    shot_index = next(i for i, e in enumerate(events) if e["event_type"] == "shot" and e["details"]["outcome"] == "goal")
    # Re-deliver the shot just before its goal: the goal must still be accepted.
    stream = events[: shot_index + 1] + [events[shot_index], events[shot_index - 3]] + events[shot_index + 1 :]

    ingestor = MatchIngestor(one_match.metadata)
    statuses = [ingestor.ingest_line(json.dumps(e)).status for e in stream]
    assert statuses.count("duplicate") == 2 and "rejected" not in statuses
    assert ingestor.finish() == []
    assert ingestor.state == replay_match_document(one_match).state


def test_same_event_id_with_different_content_is_rejected(one_match):
    events = [e.model_dump(mode="json") for e in one_match.events]
    ingestor = MatchIngestor(one_match.metadata)
    for event in events[:10]:
        ingestor.ingest_event(event)
    altered = dict(events[5], second=events[5]["second"] + 1 if events[5]["second"] < 59 else 0)
    result = ingestor.ingest_event(altered)
    assert result.status == "rejected" and "duplicate_event_id" in [i.code for i in result.issues]


# ---------------------------------------------------------------------------
# Engine guards (events that bypassed the validator)
# ---------------------------------------------------------------------------


def test_engine_refuses_out_of_order_or_foreign_events(one_match):
    engine = MatchStateEngine(one_match.metadata)
    engine.apply(one_match.events[0])
    with pytest.raises(StateUpdateError):
        engine.apply(one_match.events[0])  # same sequence again
    foreign = parse_event(dict(one_match.events[1].model_dump(mode="json"), match_id="other_match"))
    with pytest.raises(StateUpdateError):
        engine.apply(foreign)


def test_engine_refuses_impossible_substitution(one_match):
    """A substitution whose player going off is on the bench, applied without the validator."""
    engine = MatchStateEngine(one_match.metadata)
    sub = events_of_type(one_match, "substitution")[0]
    team = engine.live_snapshot().teams[sub.team_id]
    benched = next(player_id for player_id in team.unused_substitutes if player_id != sub.details.player_in_id)
    data = sub.model_dump(mode="json")
    data["details"]["player_out_id"] = benched
    with pytest.raises(StateUpdateError):
        engine.apply(parse_event(data))
    assert engine.live_snapshot().events_applied == 0


# ---------------------------------------------------------------------------
# Independence and CLI
# ---------------------------------------------------------------------------


def test_state_package_never_imports_the_simulator():
    for path in STATE_PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(name.startswith(("app.simulator", "app.viewer")) for name in names), f"{path.name} imports {names}"


def test_cli_replay_text_and_json(capsys, one_match, tmp_path):
    path = save_match(one_match, tmp_path / "m.json")
    assert cli.main(["replay", str(path)]) == 0
    out = capsys.readouterr().out
    meta = one_match.metadata
    assert f"{meta.home_team.name} {meta.final_score.home}-{meta.final_score.away} {meta.away_team.name}" in out
    assert "Full time" in out and "SYNTHETIC" in out

    assert cli.main(["replay", str(path), "--json"]) == 0
    state = MatchState.model_validate_json(capsys.readouterr().out)
    assert state.events_applied == len(one_match.events)


def test_cli_stream_reports_rejections(capsys, one_match, tmp_path):
    path = save_match(one_match, tmp_path / "m.json")
    lines = [json.dumps(e.model_dump(mode="json")) for e in one_match.events]
    lines.insert(5, "{not json")
    events_file = tmp_path / "events.jsonl"
    events_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert cli.main(["stream", "--metadata", str(path), "--input", str(events_file)]) == 1
    captured = capsys.readouterr()
    assert "REJECTED (not applied)" in captured.err and "invalid_json" in captured.err
    assert "Full time" in captured.out


def test_cli_missing_file(capsys, tmp_path):
    assert cli.main(["replay", str(tmp_path / "nope.json")]) == 2
    assert "Error" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Hardening: copies only, lightweight snapshots, duplicates, mode equivalence
# ---------------------------------------------------------------------------


def busy_match(sample_matches):
    """A sample match with at least two goals, a yellow card and a substitution."""
    return first_match_with(
        sample_matches,
        lambda d: len(events_of_type(d, "goal")) >= 2 and events_of_type(d, "yellow_card") and events_of_type(d, "substitution"),
    )


def test_ingestor_exposes_no_live_internals():
    assert not hasattr(app.state, "MatchStateEngine") and "MatchStateEngine" not in app.state.__all__
    public = {name for name in dir(MatchIngestor) if not name.startswith("_")}
    assert {"engine", "validator"}.isdisjoint(public)


def test_public_state_access_returns_independent_copies(one_match):
    ingestor = MatchIngestor(one_match.metadata)
    for event in one_match.events[:200]:
        ingestor.ingest_event(event)
    reference = ingestor.snapshot().model_dump_json()

    for copy_of_state in (ingestor.state, ingestor.snapshot(), ingestor.live_snapshot()):
        team_id = copy_of_state.home_team_id
        copy_of_state.score.home = 99
        copy_of_state.teams[team_id].on_pitch.clear()
        copy_of_state.players[next(iter(copy_of_state.players))].status = "substituted_off"
        copy_of_state.possession.team_id = "XXX"
        copy_of_state.substitutions.clear()
        if isinstance(copy_of_state, MatchState):
            copy_of_state.timeline.clear()
    assert ingestor.state is not ingestor.state
    assert ingestor.snapshot().model_dump_json() == reference

    rejected = ingestor.rejected
    rejected.append("not a result")
    assert "not a result" not in ingestor.rejected


def test_editing_events_after_ingestion_cannot_change_state(one_match):
    events = [event.model_copy(deep=True) for event in one_match.events[:50]]
    ingestor = MatchIngestor(one_match.metadata)
    results = [ingestor.ingest_event(event) for event in events]
    reference = ingestor.snapshot().model_dump_json()
    for event, result in zip(events, results):
        event.minute = 0
        event.event_id = "tampered"
        result.event.second = 0
    assert ingestor.snapshot().model_dump_json() == reference
    # and an untampered re-delivery is still recognised as a duplicate
    assert ingestor.ingest_event(one_match.events[10]).status == "duplicate"


def test_rejected_events_of_every_kind_leave_state_unchanged(one_match):
    events = [e.model_dump(mode="json") for e in one_match.events]
    ingestor = MatchIngestor(one_match.metadata)
    for event in events[:30]:
        ingestor.ingest_event(event)
    before = ingestor.snapshot().model_dump_json()
    bad_lines = {
        "invalid_json": "{not json",
        "schema_violation": json.dumps(dict(events[30], minute=-1)),
        "unknown_player": json.dumps(dict(events[30], player_id="pl_999999999")),
        "sequence_not_increasing": json.dumps(dict(events[5], event_id="new_id")),
    }
    for expected_code, line in bad_lines.items():
        result = ingestor.ingest_line(line)
        assert result.status == "rejected" and expected_code in [issue.code for issue in result.issues]
        assert ingestor.snapshot().model_dump_json() == before
    assert [r.issues[0].kind for r in ingestor.rejected] == ["schema", "schema", "rule", "rule"]


def test_duplicate_goals_cards_and_substitutions_are_not_applied_twice(sample_matches):
    document = busy_match(sample_matches)
    events = [e.model_dump(mode="json") for e in document.events]
    repeated_types = {"goal", "yellow_card", "substitution"}
    # Each goal/card/sub is delivered twice in a row, and all of them once more after full time.
    stream = []
    for event in events:
        stream.append(event)
        if event["event_type"] in repeated_types:
            stream.append(dict(event))
    stream += [e for e in events if e["event_type"] in repeated_types]

    ingestor = MatchIngestor(document.metadata)
    statuses = [ingestor.ingest_line(json.dumps(e)).status for e in stream]
    repeats = 2 * sum(1 for e in events if e["event_type"] in repeated_types)
    assert statuses.count("duplicate") == repeats and "rejected" not in statuses
    assert ingestor.finish() == []

    state, clean = ingestor.snapshot(), replay_match_document(document).state
    assert state == clean
    assert len(state.goals) == len(events_of_type(document, "goal"))
    assert len(state.cards) == len(events_of_type(document, "yellow_card"))
    assert len(state.substitutions) == len(events_of_type(document, "substitution"))
    assert len(state.timeline) == len(document.events)


def test_live_snapshot_matches_complete_snapshot(one_match):
    assert set(LiveMatchState.model_fields) == set(MatchState.model_fields) - {"timeline"}
    ingestor = MatchIngestor(one_match.metadata)
    checkpoints = {0, 1, 100, 400, len(one_match.events)}
    for count in range(len(one_match.events) + 1):
        if count in checkpoints:
            live, full = ingestor.live_snapshot(), ingestor.snapshot()
            assert isinstance(live, LiveMatchState) and not isinstance(live, MatchState)
            assert live.model_dump_json() == full.model_dump_json(exclude={"timeline"})
            assert consistency_problems(live) == []
        if count < len(one_match.events):
            ingestor.ingest_event(one_match.events[count])


def test_replay_and_stream_give_byte_identical_snapshots(sample_matches):
    document = busy_match(sample_matches)
    replayed = replay_match_document(document).state

    ingestor = MatchIngestor(document.metadata)
    for event in document.events:
        ingestor.ingest_line(json.dumps(event.model_dump(mode="json")))
    assert ingestor.snapshot().model_dump_json() == replayed.model_dump_json()
    assert ingestor.live_snapshot().model_dump_json() == replayed.model_dump_json(exclude={"timeline"})
