"""Phase 3B: key passes, chances created and big chances.

The hand-authored match below has known answers; generated matches are checked
against an independent re-implementation of the documented link rule.
"""

import copy
import json

import pytest

from app.analytics import AnalyticsEngine, MatchAnalyticsSnapshot, replay_events, replay_match_document, replay_match_file
from app.analytics.big_chances import classify_big_chance, shot_geometry
from app.analytics.chance_creation import ChanceTracker
from app.analytics.cli import main
from app.models.events import Coordinates, parse_event
from app.simulator.engine import generate_match
from app.state import MatchIngestor

# Sequence numbers of the important events in the scripted match.
KEY_PASS, BIG_SAVED_SHOT = 2, 3
LONG_SHOT = 9
FIRST_A_PASS, KEY_PASS_A, LOST_TACKLE, BLOCKED_BIG_SHOT = 11, 12, 13, 14
ASSIST_PASS, GOAL_SHOT, GOAL = 16, 17, 18
FREE_KICK_SHOT, FREE_KICK_GOAL = 22, 23


@pytest.fixture
def chance_match(one_match):
    """A valid match with every Phase 3B situation and known answers."""
    meta = one_match.metadata.model_copy(deep=True)
    h, a = meta.home_team, meta.away_team
    hp = [p.player_id for p in h.starting_xi if p.position != "GK"]
    ap = [p.player_id for p in a.starting_xi if p.position != "GK"]
    ak = next(p.player_id for p in a.starting_xi if p.position == "GK")
    meta.kickoff_team_id = h.team_id
    meta.added_time.first_half_minutes = meta.added_time.second_half_minutes = 0
    meta.final_score.home, meta.final_score.away = 1, 1
    H, A = h.team_id, a.team_id
    events = []

    def emit(kind, seconds, team=None, player=None, details=None, period=1, at=None):
        events.append(dict(
            schema_version="1.0", event_id=f"chance_e{len(events) + 1:04d}", match_id=meta.match_id,
            sequence_number=len(events) + 1, period=period, minute=seconds // 60, second=seconds % 60,
            event_type=kind, team_id=team, player_id=player,
            coordinates=None if at is None else dict(x=at[0], y=at[1]), details=details or {},
        ))
        return events[-1]["event_id"]

    def complete(seconds, team, passer, recipient):
        emit("pass", seconds, team, passer, dict(outcome="complete", recipient_id=recipient, end_coordinates=dict(x=80, y=50)))

    def change(seconds, gaining, losing, player, cause):
        emit("possession_change", seconds, gaining, player, dict(gaining_team_id=gaining, losing_team_id=losing, cause=cause))

    def shot(seconds, team, player, at, outcome, blocked_by=None):
        return emit("shot", seconds, team, player, dict(outcome=outcome, on_target=outcome in ("goal", "saved"), blocked_by_player_id=blocked_by), at=at)

    emit("kickoff", 0, H, hp[0])                                                    # 1
    complete(5, H, hp[0], hp[1])                                                    # 2 key pass
    saved = shot(8, H, hp[1], (95, 50), "saved")                                    # 3 big chance, saved
    emit("save", 9, A, ak, dict(shot_event_id=saved, shooter_id=hp[1], result="caught"))  # 4
    change(10, A, H, ak, "goalkeeper_save")                                         # 5
    complete(15, A, ak, ap[0])                                                      # 6
    emit("pass", 20, A, ap[0], dict(outcome="incomplete", recipient_id=None, end_coordinates=dict(x=60, y=40)))  # 7
    change(21, H, A, hp[2], "interception")                                         # 8
    shot(25, H, hp[2], (70, 50), "missed")                                          # 9 long shot, no creator
    change(40, A, H, ak, "goal_kick")                                               # 10
    complete(45, A, ak, ap[0])                                                      # 11 earlier pass in the move
    complete(50, A, ap[0], ap[1])                                                   # 12 key pass
    emit("tackle", 52, H, hp[3], dict(tackled_player_id=ap[1], outcome="lost"))     # 13 ap[1] keeps the ball
    shot(54, A, ap[1], (90, 50), "blocked", blocked_by=hp[3])                       # 14 big chance, blocked
    change(56, H, A, hp[3], "loose_ball")                                           # 15
    complete(60, H, hp[3], hp[1])                                                   # 16 assist pass
    goal_shot = shot(63, H, hp[1], (82, 50), "goal")                                # 17 goal, NOT a big chance
    emit("goal", 64, H, hp[1], dict(shot_event_id=goal_shot, scorer_id=hp[1], assist_player_id=hp[3],
                                    scoring_team_id=H, score_after=dict(home=1, away=0)))  # 18
    change(120, A, H, ap[2], "kickoff_after_goal")                                  # 19
    complete(125, A, ap[2], ap[1])                                                  # 20
    emit("foul", 128, H, hp[4], dict(fouled_player_id=ap[1]))                       # 21 free kick breaks the link
    free_kick = shot(150, A, ap[1], (94, 45), "goal")                               # 22 big chance, scored
    emit("goal", 151, A, ap[1], dict(shot_event_id=free_kick, scorer_id=ap[1], assist_player_id=ap[2],
                                     scoring_team_id=A, score_after=dict(home=1, away=1)))  # 23 recorded assist
    change(210, H, A, hp[0], "kickoff_after_goal")                                  # 24
    emit("halftime", 2700, details=dict(score=dict(home=1, away=1), added_time_minutes=0))  # 25
    emit("second_half_kickoff", 2700, A, ap[0], period=2)                           # 26
    emit("full_time", 5400, details=dict(score=dict(home=1, away=1), added_time_minutes=0), period=2)  # 27
    return meta, events


def replay(match, until=None, clean=True):
    result = replay_events(*match, until_sequence=until)
    if clean:
        assert result.clean, (result.rejected, result.end_issues)
    return result.analytics


def chance(snapshot, sequence):
    return next(c for c in snapshot.chances if c.sequence_number == sequence)


def event_id(match, sequence):
    return match[1][sequence - 1]["event_id"]


def actor(match, sequence):
    return match[1][sequence - 1]["player_id"]


def as_document(match):
    meta, events = match
    return dict(schema_version="1.0", event_schema_version="1.0", metadata=meta.model_dump(mode="json"), events=events)


# --- key passes and links ---------------------------------------------------


def test_key_pass_identified_and_traceable(chance_match):
    snapshot = replay(chance_match)
    record = chance(snapshot, BIG_SAVED_SHOT)
    assert record.creation == "key_pass"
    assert record.creator_id == actor(chance_match, KEY_PASS)
    assert record.creating_pass_event_id == event_id(chance_match, KEY_PASS)
    assert record.creator_basis == "linked_pass"
    assert snapshot.players[record.creator_id].key_passes == 1
    assert snapshot.home.key_passes == snapshot.away.key_passes == 1


def test_link_survives_lost_tackle_and_credits_last_passer_only(chance_match):
    snapshot = replay(chance_match)
    record = chance(snapshot, BLOCKED_BIG_SHOT)
    assert record.creation == "key_pass"
    assert record.creating_pass_event_id == event_id(chance_match, KEY_PASS_A)
    assert snapshot.players[actor(chance_match, KEY_PASS_A)].key_passes == 1
    assert snapshot.players[actor(chance_match, FIRST_A_PASS)].key_passes == 0  # earlier pass in the move


def test_lost_tackle_on_another_player_makes_creator_unknown(chance_match):
    events = chance_match[1]
    events[LOST_TACKLE - 1]["details"]["tackled_player_id"] = actor(chance_match, KEY_PASS_A)
    snapshot = replay(chance_match)
    record = chance(snapshot, BLOCKED_BIG_SHOT)
    assert record.creation == "unknown" and record.creator_id is None and record.creator_basis is None
    assert snapshot.away.key_passes == 0 and snapshot.away.shots_creator_unknown == 1


def test_key_pass_precedes_shot_on_same_team(chance_match):
    meta, events = chance_match
    snapshot = replay(chance_match)
    by_id = {event["event_id"]: event for event in events}
    linked = [c for c in snapshot.chances if c.creating_pass_event_id]
    assert len(linked) == 3
    for record in linked:
        pass_event = by_id[record.creating_pass_event_id]
        assert pass_event["sequence_number"] < record.sequence_number
        assert pass_event["details"]["recipient_id"] == record.shooter_id
        assert pass_event["team_id"] == record.team_id
        assert pass_event["player_id"] == record.creator_id


def test_goal_with_recorded_assist(chance_match):
    snapshot = replay(chance_match)
    record = chance(snapshot, GOAL_SHOT)
    assister = actor(chance_match, ASSIST_PASS)
    assert record.creation == "assist" and record.creator_id == assister
    assert record.creating_pass_event_id == event_id(chance_match, ASSIST_PASS)
    assert record.creator_basis == "linked_pass"
    assert record.goal_event_id == event_id(chance_match, GOAL)
    player = snapshot.players[assister]
    assert (player.key_passes, player.assists, player.chances_created) == (0, 1, 1)


def test_recorded_assist_after_free_kick_is_honoured_without_pass_link(chance_match):
    snapshot = replay(chance_match)
    record = chance(snapshot, FREE_KICK_SHOT)
    assert record.creation == "assist" and record.creator_id == actor(chance_match, 20)
    assert record.creating_pass_event_id is None  # the foul broke the event chain
    assert record.creator_basis == "recorded_assist_only"  # counted as an assist, never as xA evidence
    assert snapshot.players[record.creator_id].assists == snapshot.players[record.creator_id].chances_created == 1


def test_unassisted_goal_credits_nobody(chance_match):
    chance_match[1][GOAL - 1]["details"]["assist_player_id"] = None
    snapshot = replay(chance_match)
    record = chance(snapshot, GOAL_SHOT)
    assert record.creation == "none" and record.creator_id is None and record.creating_pass_event_id is None
    assert record.creator_basis is None
    passer = snapshot.players[actor(chance_match, ASSIST_PASS)]
    assert passer.key_passes == passer.assists == passer.chances_created == 0  # a goal is never a key pass
    assert snapshot.home.chances_created == 1


def test_unsuccessful_pass_is_never_credited(chance_match):
    events = chance_match[1]
    events[KEY_PASS - 1]["details"].update(outcome="incomplete", recipient_id=None)
    snapshot = replay(chance_match)
    assert chance(snapshot, BIG_SAVED_SHOT).creation == "none"
    assert snapshot.players[actor(chance_match, KEY_PASS)].key_passes == 0
    assert snapshot.home.key_passes == 0
    assert snapshot.away.key_passes == 1  # seq 7's incomplete pass earns nothing; seq 12 is that player's key pass


def test_unrelated_earlier_pass_is_not_credited(chance_match):
    snapshot = replay(chance_match)
    record = chance(snapshot, LONG_SHOT)  # after an interception; team-mates passed earlier
    assert record.creation == "none" and record.creator_id is None
    assert snapshot.players[actor(chance_match, KEY_PASS)].key_passes == 1


def test_pass_creates_at_most_one_shot_and_shot_at_most_one_creator(chance_match):
    """A rebound shot (attackers recover; no event emitted) is not credited again."""
    meta, events = chance_match
    snapshot = AnalyticsEngine(MatchIngestor(meta).live_snapshot()).snapshot()
    tracker = ChanceTracker()
    first_shot = dict(events[BIG_SAVED_SHOT - 1], details=dict(outcome="blocked", on_target=False, blocked_by_player_id="x"))
    rebound = dict(first_shot, event_id="rebound", sequence_number=4)
    for raw in (events[0], events[KEY_PASS - 1], first_shot, rebound):
        tracker.apply(snapshot, parse_event(raw))
    assert [c.creation for c in snapshot.chances] == ["key_pass", "none"]
    assert snapshot.players[actor(chance_match, KEY_PASS)].key_passes == 1


def test_chances_created_is_key_passes_plus_assists_without_double_counting(chance_match):
    snapshot = replay(chance_match)
    for team in (snapshot.home, snapshot.away):
        players = [p for p in snapshot.players.values() if p.team_id == team.team_id]
        assert team.chances_created == team.key_passes + team.assists == 2
        for field in ("key_passes", "chances_created", "big_chances", "big_chances_scored", "big_chances_missed", "big_chances_created"):
            assert getattr(team, field) == sum(getattr(p, field) for p in players)
        credited = [c for c in snapshot.chances if c.team_id == team.team_id and c.creation in ("key_pass", "assist")]
        assert len(credited) == team.chances_created
    assert len(snapshot.chances) == len({c.shot_event_id for c in snapshot.chances}) == 5


# --- big chances --------------------------------------------------------------


@pytest.mark.parametrize("x, y, expected", [
    (95, 50, True),                  # six-yard area, central
    (100 - 11 / 1.05, 50, True),     # penalty spot: 11 m, ~36.8 degrees
    (92, 44, True),                  # inside the box, slightly off-centre (9.3 m)
    (70, 50, False),                 # long range
    (96, 37, False),                 # within 11 m but a tight angle (~20 degrees)
    (89, 50, False),                 # just beyond the distance threshold
])
def test_big_chance_geometry(x, y, expected):
    assert classify_big_chance(Coordinates(x=x, y=y)).big_chance is expected


def test_geometry_values_are_published_and_rounded():
    distance, angle = shot_geometry(Coordinates(x=100 - 11 / 1.05, y=50))
    assert distance == 11.0 and angle == 36.81
    assert shot_geometry(Coordinates(x=100, y=50)) == (0.0, 180.0)


def test_missing_shot_location_is_unknown_not_guessed(chance_match):
    assert classify_big_chance(None) == (None, None, None)
    meta, events = chance_match
    snapshot = AnalyticsEngine(MatchIngestor(meta).live_snapshot()).snapshot()
    tracker = ChanceTracker()
    shot = parse_event(events[BIG_SAVED_SHOT - 1])
    shot.coordinates = None  # contract 1.0 forbids this; future feeds might not
    for event in (parse_event(events[0]), parse_event(events[1]), shot):
        tracker.apply(snapshot, event)
    record = snapshot.chances[0]
    assert record.big_chance is None and record.distance_to_goal_m is None
    assert snapshot.home.shots_big_chance_unknown == 1 and snapshot.home.big_chances == 0
    # Through the real pipeline a location-less shot is rejected and never analysed.
    events[BIG_SAVED_SHOT - 1]["coordinates"] = None
    result = replay_events(meta, events[:BIG_SAVED_SHOT], until_sequence=BIG_SAVED_SHOT)
    assert len(result.rejected) == 1 and result.analytics.chances == []


def test_big_chances_scored_missed_and_created(chance_match):
    snapshot = replay(chance_match)
    assert [c.big_chance for c in snapshot.chances] == [True, False, True, False, True]
    home, away = snapshot.home, snapshot.away
    assert (home.big_chances, home.big_chances_scored, home.big_chances_missed, home.big_chances_created) == (1, 0, 1, 1)
    assert (away.big_chances, away.big_chances_scored, away.big_chances_missed, away.big_chances_created) == (2, 1, 1, 2)
    assert snapshot.players[actor(chance_match, KEY_PASS)].big_chances_created == 1
    assert snapshot.players[actor(chance_match, 20)].big_chances_created == 1  # recorded assist
    assert snapshot.players[actor(chance_match, BLOCKED_BIG_SHOT)].big_chances == 2


def test_goal_is_not_automatically_a_big_chance(chance_match):
    snapshot = replay(chance_match)
    goal = chance(snapshot, GOAL_SHOT)
    assert goal.outcome == "goal" and goal.big_chance is False
    assert snapshot.home.big_chances_scored == 0 and snapshot.home.goals == 1


def test_shot_result_never_changes_classification(chance_match):
    """Same location, every outcome: the classification is identical."""
    location = Coordinates(x=95, y=50)
    assert classify_big_chance(location).big_chance is True
    events = chance_match[1]
    events[GOAL_SHOT - 1]["coordinates"] = dict(x=95, y=50)
    scored = chance(replay(chance_match), GOAL_SHOT)
    assert scored.big_chance is True
    assert (scored.distance_to_goal_m, scored.goal_angle_degrees) == tuple(classify_big_chance(location)[1:])


def test_big_chance_pending_goal_event_is_neither_scored_nor_missed(chance_match):
    snapshot = replay(chance_match, until=FREE_KICK_SHOT)
    record = chance(snapshot, FREE_KICK_SHOT)
    assert record.creation == "awaiting_goal_event" and record.goal_event_id is None
    assert (snapshot.away.big_chances, snapshot.away.big_chances_scored, snapshot.away.big_chances_missed) == (2, 0, 1)
    assert snapshot.away.assists == snapshot.players[actor(chance_match, 20)].chances_created == 0


# --- pipeline guarantees --------------------------------------------------------


def test_rejected_event_in_chain_makes_creator_unknown(chance_match):
    meta, events = chance_match
    events[LOST_TACKLE - 1]["player_id"] = "unknown-player"
    analytics = replay(chance_match, clean=False)
    record = chance(analytics, BLOCKED_BIG_SHOT)
    assert record.creation == "unknown" and record.creator_id is None
    assert analytics.away.shots_creator_unknown == 1 and analytics.away.key_passes == 0
    assert record.big_chance is True and analytics.away.big_chances_missed == 1  # location is still known


def test_rejected_assist_pass_keeps_recorded_assist_without_link(chance_match):
    meta, events = chance_match
    events[ASSIST_PASS - 1]["details"]["recipient_id"] = "unknown-player"
    result = replay_events(meta, events)
    assert len(result.rejected) == 1
    record = chance(result.analytics, GOAL_SHOT)
    assert record.creation == "assist" and record.creating_pass_event_id is None
    assert record.creator_basis == "recorded_assist_only"
    assert result.analytics.home.chances_created == 2


def test_rejected_shot_creates_no_chance(chance_match):
    meta, events = chance_match
    events[BIG_SAVED_SHOT - 1]["player_id"] = "unknown-player"
    result = replay_events(meta, events[:BIG_SAVED_SHOT], until_sequence=BIG_SAVED_SHOT)
    assert len(result.rejected) == 1
    assert result.analytics.chances == [] and result.analytics.home.key_passes == 0


def test_duplicate_deliveries_do_not_double_count(chance_match):
    meta, events = chance_match
    result = replay_events(meta, [event for event in events for _ in range(3)])
    assert result.clean and result.duplicates == 2 * len(events)
    assert result.analytics == replay(chance_match)


def test_incremental_snapshots_match_prefix_replays(chance_match):
    meta, events = chance_match
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for event in events:
        result = ingestor.ingest_line(json.dumps(event))
        engine.consume(result, ingestor.live_snapshot())
        engine.consume(result, ingestor.live_snapshot())  # repeated notification is harmless
        assert engine.snapshot() == replay(chance_match, event["sequence_number"])


def test_full_replay_paths_agree_and_round_trip(chance_match, tmp_path):
    path = tmp_path / "match.json"
    data = as_document(chance_match)
    path.write_text(json.dumps(data), encoding="utf-8")
    snapshot = replay(chance_match)
    assert snapshot == replay_match_file(path).analytics == replay_match_document(data).analytics
    assert MatchAnalyticsSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
    assert snapshot.analytics_schema_version == "1.2"


def test_deterministic_for_regenerated_match(rosters):
    first = replay_match_document(generate_match(seed=777, rosters=rosters)).analytics
    second = replay_match_document(generate_match(seed=777, rosters=rosters)).analytics
    assert first.model_dump_json() == second.model_dump_json()


def test_snapshots_are_isolated(chance_match):
    meta, events = chance_match
    ingestor = MatchIngestor(meta)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for event in events:
        result = ingestor.ingest_event(event)
        state = ingestor.live_snapshot()
        before = state.model_dump_json()
        engine.consume(result, state)
        assert state.model_dump_json() == before  # analytics never mutates state
    published = engine.snapshot()
    expected = published.model_copy(deep=True)
    published.chances[0].creator_id = "tampered"
    published.chances[0].coordinates.x = 1
    published.chances.clear()
    published.home.key_passes = 99
    assert engine.snapshot() == expected
    events[KEY_PASS - 1]["player_id"] = "tampered"  # caller edits its own event later
    assert engine.snapshot() == expected


# --- generated matches -----------------------------------------------------------


def reference_links(events):
    """Independent oracle: walk back from each shot over lost tackles on the shooter."""
    links = {}
    for index, event in enumerate(events):
        if event.event_type != "shot":
            continue
        previous = index - 1
        while (events[previous].event_type == "tackle" and events[previous].details.outcome == "lost"
               and events[previous].details.tackled_player_id == event.player_id):
            previous -= 1
        candidate = events[previous]
        linked = (candidate.event_type == "pass" and candidate.details.outcome == "complete"
                  and candidate.details.recipient_id == event.player_id)
        links[event.event_id] = candidate if linked else None
    return links


@pytest.mark.parametrize("seed_index", range(30))
def test_generated_matches_against_independent_oracle(sample_matches, seed_index):
    document = sample_matches[seed_index]
    result = replay_match_document(document)
    assert result.clean
    snapshot = result.analytics
    events = document.events
    links = reference_links(events)
    goals = {e.details.shot_event_id: e for e in events if e.event_type == "goal"}
    shots = [e for e in events if e.event_type == "shot"]
    assert [c.shot_event_id for c in snapshot.chances] == [s.event_id for s in shots]

    expected_key_passes = {}
    for shot, record in zip(shots, snapshot.chances):
        link = links[shot.event_id]
        assert record.big_chance == classify_big_chance(shot.coordinates).big_chance
        if shot.details.outcome == "goal":
            assister = goals[shot.event_id].details.assist_player_id
            assert record.creation == ("assist" if assister else "none") and record.creator_id == assister
            assert record.goal_event_id == goals[shot.event_id].event_id
            if record.creating_pass_event_id:
                assert link is not None and link.event_id == record.creating_pass_event_id
            if assister:
                assert record.creator_basis == ("linked_pass" if link is not None and link.player_id == assister else "recorded_assist_only")
        elif link is not None:
            assert (record.creation, record.creator_id, record.creating_pass_event_id) == ("key_pass", link.player_id, link.event_id)
            assert record.creator_basis == "linked_pass"
            expected_key_passes[link.player_id] = expected_key_passes.get(link.player_id, 0) + 1
        else:
            assert record.creation == "none" and record.creator_id is None

    for player in snapshot.players.values():
        assert player.key_passes == expected_key_passes.get(player.player_id, 0)
        assert player.chances_created == player.key_passes + player.assists
        assert player.big_chances == player.big_chances_scored + player.big_chances_missed
        assert player.big_chances_scored <= player.goals
    for team in (snapshot.home, snapshot.away):
        players = [p for p in snapshot.players.values() if p.team_id == team.team_id]
        for field in ("key_passes", "chances_created", "big_chances", "big_chances_scored", "big_chances_missed", "big_chances_created"):
            assert getattr(team, field) == sum(getattr(p, field) for p in players)
        assert team.big_chances == team.big_chances_scored + team.big_chances_missed
        assert team.big_chances_created <= min(team.big_chances, team.chances_created)
        assert team.shots_creator_unknown == team.shots_big_chance_unknown == 0
        team_chances = [c for c in snapshot.chances if c.team_id == team.team_id]
        assert team.big_chances == sum(bool(c.big_chance) for c in team_chances)
        assert all(snapshot.players[c.creator_id].team_id == team.team_id for c in team_chances if c.creator_id)


def test_analytics_package_does_not_import_simulator():
    from pathlib import Path
    root = Path(__file__).parents[1] / "app" / "analytics"
    for path in root.glob("*.py"):
        assert "app.simulator" not in path.read_text(encoding="utf-8")


# --- CLI -------------------------------------------------------------------------


def test_cli_text_json_and_until(chance_match, tmp_path, capsys):
    path = tmp_path / "match.json"
    path.write_text(json.dumps(as_document(chance_match)), encoding="utf-8")
    assert main(["replay", str(path)]) == 0
    out = capsys.readouterr().out
    for text in ("Possession estimate", "Notable contributors", "Key passes", "Chances created (KP + assists)",
                 "Big chances (scored / missed)", "Big chances created", "not an official Premier League/Opta statistic",
                 "Chance creators:", "Unavailable (not in event contract 1.0): shot_body_part"):
        assert text in out
    assert f"pass {event_id(chance_match, KEY_PASS)}" in out and "no linked pass event" in out
    assert main(["replay", str(path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["away"]["big_chances"] == 2 and len(data["chances"]) == 5
    assert data["big_chance_method"] == "location_heuristic_v1" and "pass_type" in data["unavailable_context"]
    assert main(["replay", str(path), "--json", "--until", str(BIG_SAVED_SHOT)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["home"]["key_passes"] == 1 and len(data["chances"]) == 1
    assert main(["replay", str(path), "--until", "0"]) == 0
    out = capsys.readouterr().out
    assert "Chance creators: none yet" in out and "Big chances: none yet" in out


def test_cli_warns_about_unknown_creators(chance_match, tmp_path, capsys):
    events = copy.deepcopy(chance_match[1])
    events[LOST_TACKLE - 1]["player_id"] = "unknown-player"
    path = tmp_path / "match.json"
    path.write_text(json.dumps(as_document((chance_match[0], events))), encoding="utf-8")
    assert main(["replay", str(path)]) == 1
    output = capsys.readouterr()
    assert "creator unknown" in output.out and "WARNING: some shots have an unknown creator" in output.out
    assert "REJECTED" in output.err
