"""Phase 2A event validator: valid matches pass, each kind of bad event is caught.

Most tests take a valid generated match, corrupt one thing, and check that the
validator reports the right issue code on the right event. When a rejected
event causes knock-on issues later, tests check the FIRST issue (the root cause).
"""

from __future__ import annotations

import json

import pytest

from app.models.match import MatchMetadata
from app.paths import REPO_ROOT
from app.validation import ISSUE_CODES, EventValidator, validate_match_document, validate_match_file

BAD_PLAYER = "pl_999999999"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def match_data(one_match) -> dict:
    """A fresh, mutable JSON-style copy of a valid match for each test."""
    return one_match.model_dump(mode="json")


def index_of(events: list[dict], predicate, start: int = 0) -> int:
    return next(i for i in range(start, len(events)) if predicate(events[i], i))


def complete_pass_followed_by_pass(events: list[dict]) -> int:
    """A completed pass whose next event is the recipient's pass (nothing else refers to it)."""
    return index_of(
        events,
        lambda e, i: e["event_type"] == "pass"
        and e["details"]["outcome"] == "complete"
        and events[i + 1]["event_type"] == "pass"
        and events[i - 1]["event_type"] == "pass",
        start=5,
    )


def renumber(events: list[dict]) -> None:
    """Make sequence numbers 1..N again after inserting/removing events."""
    for number, event in enumerate(events, start=1):
        event["sequence_number"] = number


def first_issue(report):
    assert report.issues, "expected at least one issue"
    return report.issues[0]


def validate_incrementally(data: dict) -> list:
    """Incremental mode over JSON Lines text, exactly like a live consumer."""
    validator = EventValidator(MatchMetadata.model_validate(data["metadata"]))
    issues = []
    for event in data["events"]:
        issues += validator.validate_line(json.dumps(event)).issues
    return issues + validator.finish()


def find_match(sample_matches, predicate) -> dict:
    document = next(d for d in sample_matches if predicate(d))
    return document.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Valid input
# ---------------------------------------------------------------------------


def test_generated_matches_have_no_issues(sample_matches):
    for document in sample_matches:
        report = validate_match_document(document)
        assert report.valid, [issue.describe() for issue in report.issues[:5]]
        assert report.events_checked == len(document.events)
        assert report.events_rejected == 0


def test_incremental_mode_accepts_every_event_of_a_valid_stream(one_match):
    validator = EventValidator(one_match.metadata)
    for event in one_match.events:
        line = event.model_dump_json()  # one JSONL line
        result = validator.validate_line(line)
        assert result.accepted and result.issues == []
        assert result.event == event
    assert validator.finish() == []


def test_full_mode_accepts_model_dict_json_text_and_file(one_match, match_data, tmp_path):
    path = tmp_path / "match.json"
    path.write_text(json.dumps(match_data), encoding="utf-8")
    for source in (one_match, match_data, json.dumps(match_data)):
        assert validate_match_document(source).valid
    report = validate_match_file(path)
    assert report.valid and report.match_id == one_match.metadata.match_id


# ---------------------------------------------------------------------------
# Schema errors (kind = "schema")
# ---------------------------------------------------------------------------


def test_malformed_json_line_is_rejected_without_knock_on_effects(one_match):
    validator = EventValidator(one_match.metadata)
    assert validator.validate_line(one_match.events[0].model_dump_json()).accepted
    result = validator.validate_line('{"event_id": "oops", "sequence_number": ')
    assert not result.accepted and result.event is None
    [issue] = result.issues
    assert (issue.kind, issue.code, issue.position, issue.event_id) == ("schema", "invalid_json", 2, None)
    # The stream continues normally after the bad line.
    for event in one_match.events[1:]:
        assert validator.validate_line(event.model_dump_json()).accepted
    assert validator.finish() == []


def test_schema_violation_names_the_event_and_field(match_data):
    validator = EventValidator(MatchMetadata.model_validate(match_data["metadata"]))
    bad = dict(match_data["events"][0], details={"surprise": 1})
    [issue] = validator.validate_event(bad).issues
    assert (issue.kind, issue.code, issue.field) == ("schema", "schema_violation", "details.surprise")
    assert issue.event_id == bad["event_id"] and issue.event_type == "kickoff"

    pass_event = next(e for e in match_data["events"] if e["event_type"] == "pass")
    wrong_outcome = {**pass_event, "details": {**pass_event["details"], "outcome": "maybe"}}
    [issue] = validator.validate_event(wrong_outcome).issues
    assert issue.field == "details.outcome" and "'maybe'" in issue.message

    [issue] = validator.validate_event({**pass_event, "event_type": "teleport"}).issues
    assert issue.field == "event_type"


def test_full_mode_reports_schema_and_rule_issues_together(match_data):
    events = match_data["events"]
    events[3]["coordinates"] = {"x": 150, "y": 50}  # schema: off the pitch
    i = complete_pass_followed_by_pass(events)
    events[i]["player_id"] = BAD_PLAYER  # rule: unknown player
    report = validate_match_document(match_data)
    kinds = {(issue.kind, issue.code) for issue in report.issues}
    assert ("schema", "schema_violation") in kinds
    assert ("rule", "unknown_player") in kinds
    assert report.events_checked == len(events)


def test_invalid_metadata_stops_before_the_events(match_data):
    match_data["metadata"]["home_team"]["starting_xi"] = []
    report = validate_match_document(match_data)
    assert report.events_checked == 0
    assert all(issue.kind == "schema" and issue.field.startswith("metadata.home_team") for issue in report.issues)


def test_document_that_is_not_json(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{ this is not json", encoding="utf-8")
    report = validate_match_file(path)
    assert report.codes() == ["invalid_json"]


# ---------------------------------------------------------------------------
# Identity, order and timestamps
# ---------------------------------------------------------------------------


def test_unknown_player_is_reported_once_with_its_field(match_data):
    events = match_data["events"]
    i = complete_pass_followed_by_pass(events)
    events[i]["details"]["recipient_id"] = BAD_PLAYER
    report = validate_match_document(match_data)
    [issue] = report.issues
    assert (issue.code, issue.field, issue.event_id) == ("unknown_player", "details.recipient_id", events[i]["event_id"])
    assert issue.sequence_number == i + 1 and issue.position == i + 1


def test_unknown_team_and_wrong_match_id(match_data):
    events = match_data["events"]
    i = complete_pass_followed_by_pass(events)
    events[i]["team_id"] = "XXX"
    events[i + 1]["match_id"] = "some_other_match"
    report = validate_match_document(match_data)
    assert report.codes()[:2] == ["unknown_team", "match_id_mismatch"]


def test_clock_going_backwards_is_rejected(match_data):
    events = match_data["events"]
    i = complete_pass_followed_by_pass(events)
    events[i]["minute"], events[i]["second"] = 0, 0
    [issue] = validate_match_document(match_data).issues
    assert (issue.code, issue.event_id) == ("clock_backwards", events[i]["event_id"])


def test_second_half_event_labelled_period_1(match_data):
    events = match_data["events"]
    i = index_of(events, lambda e, i: e["event_type"] == "pass" and e["period"] == 2)
    events[i]["period"] = 1
    assert "wrong_period" in validate_match_document(match_data).codes()


def test_exact_duplicate_delivery_is_rejected_once(match_data):
    events = match_data["events"]
    i = complete_pass_followed_by_pass(events)
    events.insert(i + 1, dict(events[i]))  # the same event delivered twice
    report = validate_match_document(match_data)
    assert {issue.position for issue in report.issues} == {i + 2}
    assert {"duplicate_event_id", "sequence_not_increasing"} <= set(report.codes())
    assert report.events_rejected == 1


def test_repeated_sequence_number(match_data):
    events = match_data["events"]
    i = complete_pass_followed_by_pass(events)
    events[i]["sequence_number"] = events[i - 1]["sequence_number"]
    issue = first_issue(validate_match_document(match_data))
    assert (issue.code, issue.event_id, issue.field) == ("sequence_not_increasing", events[i]["event_id"], "sequence_number")


def test_sequence_gap(match_data):
    events = match_data["events"]
    i = complete_pass_followed_by_pass(events)
    del events[i]  # a missing event (sequence numbers NOT renumbered)
    issue = first_issue(validate_match_document(match_data))
    assert (issue.code, issue.sequence_number) == ("sequence_gap", i + 2)


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


def test_events_after_full_time_are_rejected(match_data):
    events = match_data["events"]
    full_time = events[-1]
    extra = dict(events[-2], event_id="late_event", sequence_number=len(events) + 1, minute=full_time["minute"], second=full_time["second"])
    events.append(extra)
    [issue] = validate_match_document(match_data).issues
    assert (issue.code, issue.event_id) == ("event_not_allowed_in_phase", "late_event")


def test_second_kickoff_in_the_first_half_is_rejected(match_data):
    events = match_data["events"]
    i = complete_pass_followed_by_pass(events)
    kickoff = dict(events[0], event_id="extra_kickoff", minute=events[i]["minute"], second=events[i]["second"])
    events.insert(i + 1, kickoff)
    renumber(events)
    issue = first_issue(validate_match_document(match_data))
    assert (issue.code, issue.event_id) == ("event_not_allowed_in_phase", "extra_kickoff")


def test_stream_without_full_time_is_incomplete(match_data):
    match_data["events"].pop()  # drop full_time
    assert validate_match_document(match_data).codes() == ["match_incomplete"]


def test_wrong_kickoff_team(match_data):
    meta = match_data["metadata"]
    other = meta["away_team"]["team_id"] if meta["kickoff_team_id"] == meta["home_team"]["team_id"] else meta["home_team"]["team_id"]
    meta["kickoff_team_id"] = other
    issue = first_issue(validate_match_document(match_data))
    assert (issue.code, issue.position) == ("wrong_kickoff_team", 1)


def test_halftime_marker_must_carry_metadata_added_time(match_data):
    halftime = next(e for e in match_data["events"] if e["event_type"] == "halftime")
    halftime["details"]["added_time_minutes"] += 1
    issue = first_issue(validate_match_document(match_data))
    assert (issue.code, issue.field) == ("added_time_mismatch", "details.added_time_minutes")


# ---------------------------------------------------------------------------
# Players and substitutions
# ---------------------------------------------------------------------------


def substitution_index(events: list[dict]) -> int:
    return index_of(events, lambda e, i: e["event_type"] == "substitution")


def test_substitute_who_is_already_on_the_pitch_cannot_come_on(match_data):
    events = match_data["events"]
    i = substitution_index(events)
    sheet = match_data["metadata"]["home_team" if events[i]["team_id"] == match_data["metadata"]["home_team"]["team_id"] else "away_team"]
    goalkeeper = next(p["player_id"] for p in sheet["starting_xi"] if p["position"] == "GK")
    events[i]["details"]["player_in_id"] = goalkeeper
    issue = first_issue(validate_match_document(match_data))
    assert (issue.code, issue.field) == ("substitution_player_in_unavailable", "details.player_in_id")
    assert "already on the pitch" in issue.message


def test_unused_substitute_cannot_be_substituted_off(match_data):
    events = match_data["events"]
    i = substitution_index(events)
    team_key = "home_team" if events[i]["team_id"] == match_data["metadata"]["home_team"]["team_id"] else "away_team"
    used = {e["details"]["player_in_id"] for e in events if e["event_type"] == "substitution"}
    unused = next(p["player_id"] for p in match_data["metadata"][team_key]["bench"] if p["player_id"] not in used)
    events[i]["details"]["player_out_id"] = unused
    issue = first_issue(validate_match_document(match_data))
    assert (issue.code, issue.field) == ("substitution_player_out_not_on_pitch", "details.player_out_id")
    assert "unused substitute" in issue.message


def test_substitution_limit_comes_from_metadata(sample_matches):
    def team_with_two_subs(document):
        teams = [e.team_id for e in document.events if e.event_type == "substitution"]
        return any(teams.count(t) >= 2 for t in teams)

    data = find_match(sample_matches, team_with_two_subs)
    data["metadata"]["simulation"]["max_substitutions"] = 1
    assert first_issue(validate_match_document(data)).code == "substitution_limit_exceeded"


def test_substituted_off_player_cannot_return(match_data):
    events = match_data["events"]
    i = substitution_index(events)
    player_out, team = events[i]["details"]["player_out_id"], events[i]["team_id"]
    j = index_of(events, lambda e, k: e["event_type"] == "pass" and e["team_id"] == team, start=i + 1)
    events[j]["player_id"] = player_out
    issue = first_issue(validate_match_document(match_data))
    assert issue.code == "player_not_on_pitch" and "substituted off" in issue.message


def test_save_by_an_outfield_player(match_data):
    events = match_data["events"]
    i = index_of(events, lambda e, i: e["event_type"] == "save")
    team_key = "home_team" if events[i]["team_id"] == match_data["metadata"]["home_team"]["team_id"] else "away_team"
    subbed_off = {e["details"]["player_out_id"] for e in events if e["event_type"] == "substitution"}
    outfield = next(p["player_id"] for p in match_data["metadata"][team_key]["starting_xi"] if p["position"] != "GK" and p["player_id"] not in subbed_off)
    events[i]["player_id"] = outfield
    assert first_issue(validate_match_document(match_data)).code == "save_by_non_goalkeeper"


# ---------------------------------------------------------------------------
# Possession (hand-built incremental stream)
# ---------------------------------------------------------------------------


def test_tackle_by_the_team_in_possession_is_rejected(one_match):
    meta = one_match.metadata
    validator = EventValidator(meta)
    kickoff = one_match.events[0]
    assert validator.validate_event(kickoff).accepted
    attackers = meta.home_team if kickoff.team_id == meta.home_team.team_id else meta.away_team
    defenders = meta.away_team if attackers is meta.home_team else meta.home_team
    tackle = {
        "event_id": "hand_built_tackle",
        "match_id": meta.match_id,
        "sequence_number": 2,
        "period": 1,
        "minute": 0,
        "second": 5,
        "team_id": kickoff.team_id,  # wrong: this team has the ball
        "player_id": attackers.starting_xi[5].player_id,
        "coordinates": None,
        "event_type": "tackle",
        "details": {"tackled_player_id": defenders.starting_xi[5].player_id, "outcome": "won"},
    }
    result = validator.validate_event(tackle)
    assert not result.accepted
    assert [(i.kind, i.code, i.field) for i in result.issues] == [("rule", "possession_mismatch", "team_id")]


def test_completed_pass_must_be_followed_by_the_recipient(match_data):
    events = match_data["events"]
    i = index_of(
        events,
        lambda e, k: e["event_type"] == "pass"
        and e["details"]["outcome"] == "complete"
        and events[k + 1]["event_type"] == "pass"
        and events[k + 1]["details"]["recipient_id"] != e["player_id"],
        start=5,
    )
    events[i + 1]["player_id"] = events[i]["player_id"]  # the passer "receives" their own pass
    issue = first_issue(validate_match_document(match_data))
    assert (issue.code, issue.event_id) == ("ball_holder_mismatch", events[i + 1]["event_id"])


# ---------------------------------------------------------------------------
# Shots, goals, cards and score
# ---------------------------------------------------------------------------


@pytest.fixture
def match_with_goal(sample_matches) -> dict:
    return find_match(sample_matches, lambda d: d.metadata.final_score.home + d.metadata.final_score.away >= 1)


def goal_index(events: list[dict]) -> int:
    return index_of(events, lambda e, i: e["event_type"] == "goal")


def test_goal_referencing_the_wrong_shot(match_with_goal):
    events = match_with_goal["events"]
    g = goal_index(events)
    events[g]["details"]["shot_event_id"] = events[g - 5]["event_id"]
    issue = first_issue(validate_match_document(match_with_goal))
    assert (issue.code, issue.field, issue.event_id) == ("shot_reference_invalid", "details.shot_event_id", events[g]["event_id"])


def test_goal_scorer_must_be_the_shooter(match_with_goal):
    events = match_with_goal["events"]
    g = goal_index(events)
    team_key = "home_team" if events[g]["team_id"] == match_with_goal["metadata"]["home_team"]["team_id"] else "away_team"
    goalkeeper = next(p["player_id"] for p in match_with_goal["metadata"][team_key]["starting_xi"] if p["position"] == "GK")
    events[g]["player_id"] = events[g]["details"]["scorer_id"] = goalkeeper
    events[g]["details"]["assist_player_id"] = None
    issue = first_issue(validate_match_document(match_with_goal))
    assert (issue.code, issue.field) == ("shot_reference_invalid", "player_id")


def test_missing_goal_event_after_a_scoring_shot(match_with_goal):
    events = match_with_goal["events"]
    g = goal_index(events)
    del events[g]
    renumber(events)
    report = validate_match_document(match_with_goal)
    assert (report.issues[0].code, report.issues[0].position) == ("shot_followup_missing", g + 1)
    assert "final_score_mismatch" in report.codes()  # the goal never counted


def test_goal_with_wrong_score_after(match_with_goal):
    events = match_with_goal["events"]
    g = goal_index(events)
    events[g]["details"]["score_after"]["home"] += 5
    issue = first_issue(validate_match_document(match_with_goal))
    assert (issue.code, issue.field, issue.event_id) == ("score_mismatch", "details.score_after", events[g]["event_id"])


def test_wrong_halftime_score_rejects_the_marker_and_the_second_half(match_data):
    events = match_data["events"]
    h = index_of(events, lambda e, i: e["event_type"] == "halftime")
    events[h]["details"]["score"]["away"] += 1
    report = validate_match_document(match_data)
    assert (report.issues[0].code, report.issues[0].event_id) == ("score_mismatch", events[h]["event_id"])
    # Documented policy: a rejected event is not applied, so the match never
    # reaches half time and every later event is rejected as a knock-on.
    assert report.events_rejected == len(events) - h


def test_metadata_final_score_mismatch(match_data):
    match_data["metadata"]["final_score"]["home"] += 1
    [issue] = validate_match_document(match_data).issues
    assert (issue.code, issue.event_id, issue.field) == ("final_score_mismatch", None, "metadata.final_score")


def test_second_yellow_card_is_rejected(sample_matches):
    data = find_match(sample_matches, lambda d: any(e.event_type == "yellow_card" for e in d.events))
    events = data["events"]
    c = index_of(events, lambda e, i: e["event_type"] == "yellow_card")
    foul_again = dict(events[c - 1], event_id="foul_again")
    card_again = dict(events[c], event_id="card_again", details={**events[c]["details"], "related_event_id": "foul_again"})
    events[c + 1 : c + 1] = [foul_again, card_again]
    renumber(events)
    [issue] = validate_match_document(data).issues
    assert (issue.code, issue.event_id) == ("second_yellow_card", "card_again")


def test_yellow_card_must_follow_its_foul(sample_matches):
    data = find_match(sample_matches, lambda d: any(e.event_type == "yellow_card" for e in d.events))
    events = data["events"]
    c = index_of(events, lambda e, i: e["event_type"] == "yellow_card")
    events[c]["details"]["related_event_id"] = events[0]["event_id"]
    issue = first_issue(validate_match_document(data))
    assert (issue.code, issue.field) == ("card_without_foul", "details.related_event_id")


# ---------------------------------------------------------------------------
# Both modes, issue format and documentation
# ---------------------------------------------------------------------------


def corrupt_player(data):
    data["events"][complete_pass_followed_by_pass(data["events"])]["player_id"] = BAD_PLAYER


def corrupt_halftime_score(data):
    next(e for e in data["events"] if e["event_type"] == "halftime")["details"]["score"]["home"] += 1


def corrupt_with_bad_json(data):
    data["events"][10] = "not an event"


def corrupt_final_score(data):
    data["metadata"]["final_score"]["away"] += 2


@pytest.mark.parametrize("corrupt", [corrupt_player, corrupt_halftime_score, corrupt_with_bad_json, corrupt_final_score])
def test_full_and_incremental_modes_report_the_same_issues(match_data, corrupt):
    corrupt(match_data)
    full = validate_match_document(match_data).issues
    incremental = validate_incrementally(match_data)
    assert full and full == incremental


def test_issue_codes_and_kinds_are_consistent():
    for code, (kind, meaning) in ISSUE_CODES.items():
        assert kind in ("schema", "rule") and meaning
    assert {code for code, (kind, _) in ISSUE_CODES.items() if kind == "schema"} == {"invalid_json", "schema_violation"}


def test_every_issue_code_is_documented():
    contracts = (REPO_ROOT / "docs" / "DATA_CONTRACTS.md").read_text(encoding="utf-8")
    missing = [code for code in ISSUE_CODES if f"`{code}`" not in contracts]
    assert not missing, f"document these codes in docs/DATA_CONTRACTS.md: {missing}"


def test_issues_serialise_to_json(match_data):
    corrupt_player(match_data)
    report = validate_match_document(match_data)
    payload = json.loads(report.model_dump_json())
    assert set(payload["issues"][0]) == {"kind", "code", "message", "event_id", "sequence_number", "event_type", "position", "field"}
