"""The Pydantic event / match contracts accept valid data and reject invalid data."""

import copy

import pytest
from pydantic import ValidationError

from app.models.events import EVENT_TYPES, parse_event
from app.models.match import MatchDocument


def base_event(**overrides) -> dict:
    event = {
        "event_id": "m1_e0001",
        "match_id": "m1",
        "sequence_number": 1,
        "period": 1,
        "minute": 10,
        "second": 5,
        "team_id": "ARS",
        "player_id": "pl_1",
        "coordinates": {"x": 60.0, "y": 40.0},
        "event_type": "pass",
        "details": {"outcome": "complete", "recipient_id": "pl_2", "end_coordinates": {"x": 70.0, "y": 45.0}},
    }
    event.update(overrides)
    return event


def test_all_generated_events_conform_to_the_contract(sample_matches):
    for document in sample_matches:
        for event in document.events:
            # Round-trip each event through JSON and re-validate it on its own.
            reparsed = parse_event(event.model_dump_json())
            assert reparsed == event
            assert event.event_type in EVENT_TYPES


def test_every_event_type_is_generated(sample_matches):
    generated = {e.event_type for doc in sample_matches for e in doc.events}
    assert generated == set(EVENT_TYPES)


def test_valid_pass_is_accepted():
    assert parse_event(base_event()).details.recipient_id == "pl_2"


@pytest.mark.parametrize(
    "overrides",
    [
        {"event_type": "teleport"},  # unknown event type
        {"details": {"outcome": "complete", "recipient_id": None, "end_coordinates": {"x": 1, "y": 1}}},
        {"details": {"outcome": "incomplete", "recipient_id": "pl_2", "end_coordinates": {"x": 1, "y": 1}}},
        {"coordinates": {"x": 120.0, "y": 40.0}},  # off the pitch
        {"period": 2, "minute": 10},  # second half starts at 45:00
        {"second": 60},
        {"player_id": None},  # passes need a passer
        {"surprise": "field"},  # unknown fields are rejected
    ],
)
def test_invalid_events_are_rejected(overrides):
    with pytest.raises(ValidationError):
        parse_event(base_event(**overrides))


def test_shot_consistency_rules():
    shot = base_event(event_type="shot", details={"outcome": "saved", "on_target": True})
    assert parse_event(shot).details.on_target
    with pytest.raises(ValidationError):
        parse_event(base_event(event_type="shot", details={"outcome": "missed", "on_target": True}))
    with pytest.raises(ValidationError):
        parse_event(base_event(event_type="shot", details={"outcome": "blocked", "on_target": False}))
    with pytest.raises(ValidationError):
        parse_event(base_event(event_type="shot", coordinates=None, details={"outcome": "missed", "on_target": False}))


def test_goal_redundant_fields_must_agree():
    goal = base_event(
        event_type="goal",
        details={
            "shot_event_id": "m1_e0000",
            "scorer_id": "pl_9",
            "assist_player_id": None,
            "scoring_team_id": "ARS",
            "score_after": {"home": 1, "away": 0},
        },
    )
    with pytest.raises(ValidationError):  # scorer_id differs from player_id
        parse_event(goal)


def test_period_markers_have_no_team_or_player():
    halftime = base_event(event_type="halftime", details={"score": {"home": 0, "away": 0}, "added_time_minutes": 2})
    with pytest.raises(ValidationError):
        parse_event(halftime)
    halftime.update(team_id=None, player_id=None, coordinates=None)
    assert parse_event(halftime).event_type == "halftime"


def test_match_document_rejects_inconsistent_final_score(one_match):
    data = one_match.model_dump(mode="json")
    data["metadata"]["final_score"]["home"] += 1
    with pytest.raises(ValidationError, match="final_score"):
        MatchDocument.model_validate(data)


def test_match_document_rejects_foreign_players_and_bad_sequence(one_match):
    data = one_match.model_dump(mode="json")
    bad_player = copy.deepcopy(data)
    bad_player["events"][1]["player_id"] = "pl_999999999"
    with pytest.raises(ValidationError, match="not in either match squad"):
        MatchDocument.model_validate(bad_player)
    bad_sequence = copy.deepcopy(data)
    bad_sequence["events"][1]["sequence_number"] = 5
    with pytest.raises(ValidationError, match="sequence_number"):
        MatchDocument.model_validate(bad_sequence)
