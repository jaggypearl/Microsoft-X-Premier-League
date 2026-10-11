"""Stateful football-rule checks for generated matches (test helper).

These replay a match event by event and assert rules that need running state:
who is on the pitch, possession, substitutions and the score. They are a test
oracle for the simulator, not the Phase 2 validation/state engine.
"""

from __future__ import annotations

from app.models.match import MatchDocument, referenced_player_ids
from app.models.roster import Position

# Events performed by the team in possession / by the team without the ball.
IN_POSSESSION_EVENTS = {"pass", "shot", "goal"}
OUT_OF_POSSESSION_EVENTS = {"tackle", "foul", "save"}


def check_match(document: MatchDocument) -> None:
    meta = document.metadata
    sheets = {meta.home_team.team_id: meta.home_team, meta.away_team.team_id: meta.away_team}
    squad_of = {p.player_id: team_id for team_id, sheet in sheets.items() for p in sheet.starting_xi + sheet.bench}
    position_of = {p.player_id: p.position for sheet in sheets.values() for p in sheet.starting_xi + sheet.bench}
    on_pitch = {team_id: {p.player_id for p in sheet.starting_xi} for team_id, sheet in sheets.items()}
    bench = {team_id: {p.player_id for p in sheet.bench} for team_id, sheet in sheets.items()}
    subbed_off: set[str] = set()
    subs_made = {team_id: 0 for team_id in sheets}
    score = {team_id: 0 for team_id in sheets}
    booked: set[str] = set()
    possession: str | None = None
    previous = None
    shots_awaiting_followup: dict[str, str] = {}  # shot_event_id -> "goal" | "saved"

    for event in document.events:
        tag = f"{event.event_id} ({event.event_type})"
        everyone_on_pitch = on_pitch[meta.home_team.team_id] | on_pitch[meta.away_team.team_id]

        # Chronology: (period, clock) never goes backwards.
        if previous is not None:
            assert (event.period, event.clock_seconds()) >= (previous.period, previous.clock_seconds()), f"{tag}: clock went backwards"

        # The acting player belongs to the acting team.
        if event.player_id is not None:
            assert squad_of[event.player_id] == event.team_id, f"{tag}: player is not in {event.team_id}'s squad"

        if event.event_type == "substitution":
            team = event.team_id
            player_in, player_out = event.details.player_in_id, event.details.player_out_id
            assert player_out in on_pitch[team], f"{tag}: player going off is not on the pitch"
            assert player_in in bench[team], f"{tag}: player coming on is not an unused substitute"
            assert player_in not in subbed_off, f"{tag}: substituted-off player re-entering"
            on_pitch[team].remove(player_out)
            on_pitch[team].add(player_in)
            bench[team].remove(player_in)
            subbed_off.add(player_out)
            subs_made[team] += 1
            assert subs_made[team] <= meta.simulation.max_substitutions, f"{tag}: too many substitutions"
        else:
            # Only active players take part; substituted-off players never return.
            for player_id in referenced_player_ids(event):
                assert player_id in everyone_on_pitch, f"{tag}: {player_id} is not on the pitch"
                assert player_id not in subbed_off, f"{tag}: substituted-off player {player_id} participates"

        # Possession logic.
        if event.event_type in ("kickoff", "second_half_kickoff"):
            possession = event.team_id
        elif event.event_type == "possession_change":
            assert event.details.losing_team_id == possession, f"{tag}: losing team did not have the ball"
            possession = event.team_id
        elif event.event_type in IN_POSSESSION_EVENTS:
            assert event.team_id == possession, f"{tag}: performed by the team without the ball"
        elif event.event_type in OUT_OF_POSSESSION_EVENTS:
            assert event.team_id != possession, f"{tag}: performed by the team in possession"

        # A completed pass is followed (if the next event is on-ball) by the recipient.
        if previous is not None and previous.event_type == "pass" and previous.details.outcome == "complete":
            if event.event_type in ("pass", "shot"):
                assert event.player_id == previous.details.recipient_id, f"{tag}: ball jumped to a different player"

        if event.event_type == "pass" and event.details.recipient_id:
            assert squad_of[event.details.recipient_id] == event.team_id, f"{tag}: pass to an opponent marked complete"
            assert event.details.recipient_id != event.player_id, f"{tag}: pass to self"

        # Shots: every goal/saved shot gets exactly one matching follow-up.
        if event.event_type == "shot" and event.details.outcome in ("goal", "saved"):
            shots_awaiting_followup[event.event_id] = event.details.outcome
        if event.event_type in ("goal", "save"):
            expected = "goal" if event.event_type == "goal" else "saved"
            assert shots_awaiting_followup.pop(event.details.shot_event_id, None) == expected, f"{tag}: no matching shot"
            assert previous is not None and previous.event_id == event.details.shot_event_id, f"{tag}: must directly follow its shot"
        if event.event_type == "save":
            assert position_of[event.player_id] == Position.GK, f"{tag}: save by a non-goalkeeper"

        if event.event_type == "goal":
            score[event.team_id] += 1
            expected_score = (score[meta.home_team.team_id], score[meta.away_team.team_id])
            actual = (event.details.score_after.home, event.details.score_after.away)
            assert actual == expected_score, f"{tag}: score_after {actual} != running score {expected_score}"
            if event.details.assist_player_id:
                assert squad_of[event.details.assist_player_id] == event.team_id, f"{tag}: assist by opponent"

        if event.event_type == "yellow_card":
            assert event.player_id not in booked, f"{tag}: second yellow card (not supported in V1)"
            booked.add(event.player_id)
            assert previous.event_type == "foul" and previous.event_id == event.details.related_event_id

        if event.event_type in ("halftime", "full_time"):
            period_score = (score[meta.home_team.team_id], score[meta.away_team.team_id])
            assert (event.details.score.home, event.details.score.away) == period_score, f"{tag}: wrong score"

        previous = event

    assert not shots_awaiting_followup, "some goal/saved shots have no follow-up event"
    assert (score[meta.home_team.team_id], score[meta.away_team.team_id]) == (
        meta.final_score.home,
        meta.final_score.away,
    ), "goals do not add up to the final score"
