"""Match rules applied to each schema-valid event.

Each check is a small function ``check_x(event, ctx) -> list[Violation]``. It
only *reads* the ValidationContext (what has happened so far); it never
changes it. The validator applies an event to the context only after every
check has passed.

The rules encode the contract in docs/DATA_CONTRACTS.md plus the football
simplifications of contract 1.0 (e.g. no second yellow cards).
"""

from __future__ import annotations

from typing import NamedTuple

from app.models.match import player_references
from app.models.roster import Position
from app.validation.context import ValidationContext

# Events that can happen while the ball is in play.
IN_PLAY_EVENTS = {"pass", "possession_change", "tackle", "foul", "shot", "save", "goal", "yellow_card", "substitution"}

ALLOWED_EVENTS_BY_PHASE: dict[str, set[str]] = {
    "not_started": {"kickoff"},
    "first_half": IN_PLAY_EVENTS | {"halftime"},
    "half_time": {"substitution", "second_half_kickoff"},  # half-time changes happen in the interval
    "second_half": IN_PLAY_EVENTS | {"full_time"},
    "finished": set(),
}
PHASE_DESCRIPTIONS = {
    "not_started": "before kickoff",
    "first_half": "during the first half",
    "half_time": "during the half-time interval",
    "second_half": "during the second half",
    "finished": "after full time",
}

# Events made by the team with the ball / by the team without it.
IN_POSSESSION_EVENTS = {"pass", "shot", "goal"}
OUT_OF_POSSESSION_EVENTS = {"tackle", "foul", "save"}
# Actions by the player on the ball (used for "the recipient acts next").
ON_BALL_EVENTS = {"pass", "shot"}

# Who each referenced player must play for, relative to the event's team_id.
TEAMMATE_FIELDS = {"player_id", "details.recipient_id", "details.assist_player_id", "details.scorer_id", "details.player_in_id", "details.player_out_id"}
OPPONENT_FIELDS = {"details.tackled_player_id", "details.fouled_player_id", "details.blocked_by_player_id", "details.shooter_id"}

PERIOD_LENGTH_MINUTES = 45


class Violation(NamedTuple):
    """A rule broken by one event (the validator adds the event's IDs)."""

    code: str
    message: str
    field: str | None = None


def clock_text(total_seconds: int) -> str:
    return f"{total_seconds // 60}:{total_seconds % 60:02d}"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def check_event(event, ctx: ValidationContext) -> list[Violation]:
    """Run every rule against one schema-valid event."""
    violations = check_stream(event, ctx)
    reference_problems = check_references(event, ctx)
    violations += reference_problems
    if reference_problems:
        # With an unknown team or player the football rules below cannot be
        # judged meaningfully; report the root cause only.
        return violations
    for check in (
        check_lifecycle,
        check_clock,
        check_participation,
        check_possession,
        check_shot_follow_ups,
        check_cards,
        check_related_event,
        check_score,
    ):
        violations += check(event, ctx)
    return violations


# ---------------------------------------------------------------------------
# Stream identity and order
# ---------------------------------------------------------------------------


def check_stream(event, ctx: ValidationContext) -> list[Violation]:
    violations = []
    if event.match_id != ctx.match_id:
        violations.append(Violation("match_id_mismatch", f"match_id {event.match_id!r} is not this match ({ctx.match_id!r})", "match_id"))
    if event.event_id in ctx.seen_event_ids:
        violations.append(Violation("duplicate_event_id", f"event_id {event.event_id!r} was already used by an earlier event", "event_id"))

    expected = ctx.last_sequence + 1
    if event.sequence_number < expected:
        violations.append(
            Violation(
                "sequence_not_increasing",
                f"sequence_number {event.sequence_number} is not after the previous event's {ctx.last_sequence} "
                "(duplicate or out-of-order delivery)",
                "sequence_number",
            )
        )
    elif event.sequence_number > expected:
        missing = event.sequence_number - expected
        violations.append(
            Violation(
                "sequence_gap",
                f"sequence_number {event.sequence_number}, expected {expected}: {missing} event(s) missing or rejected as malformed",
                "sequence_number",
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Teams and players exist and are on the right side
# ---------------------------------------------------------------------------


def check_references(event, ctx: ValidationContext) -> list[Violation]:
    violations = []
    known_team = event.team_id in ctx.team_ids
    if event.team_id is not None and not known_team:
        violations.append(Violation("unknown_team", f"team_id {event.team_id!r} is neither {ctx.home_team_id} nor {ctx.away_team_id}", "team_id"))
    if event.event_type == "possession_change" and event.details.losing_team_id not in ctx.team_ids:
        violations.append(Violation("unknown_team", f"losing_team_id {event.details.losing_team_id!r} is not in this match", "details.losing_team_id"))

    for field, player_id in player_references(event):
        player_team = ctx.team_of_player.get(player_id)
        if player_team is None:
            violations.append(Violation("unknown_player", f"{player_id!r} is not in either team's match squad", field))
        elif known_team and field in TEAMMATE_FIELDS and player_team != event.team_id:
            violations.append(Violation("player_wrong_team", f"{player_id!r} plays for {player_team}, but must be a {event.team_id} player here", field))
        elif known_team and field in OPPONENT_FIELDS and player_team == event.team_id:
            violations.append(Violation("player_wrong_team", f"{player_id!r} plays for {player_team}, but must be an opponent of {event.team_id} here", field))

    if event.event_type == "pass" and event.details.recipient_id == event.player_id:
        violations.append(Violation("pass_to_self", "a completed pass must go to a different player", "details.recipient_id"))
    return violations


def check_related_event(event, ctx: ValidationContext) -> list[Violation]:
    if event.event_type != "possession_change" or event.details.related_event_id is None:
        return []
    if event.details.related_event_id not in ctx.accepted_event_ids:
        return [
            Violation(
                "unknown_related_event",
                f"related_event_id {event.details.related_event_id!r} is not an earlier accepted event",
                "details.related_event_id",
            )
        ]
    return []


# ---------------------------------------------------------------------------
# Lifecycle: kickoff -> first half -> halftime -> second half -> full time
# ---------------------------------------------------------------------------


def check_lifecycle(event, ctx: ValidationContext) -> list[Violation]:
    violations = []
    meta = ctx.metadata
    allowed = ALLOWED_EVENTS_BY_PHASE[ctx.phase]
    if event.event_type not in allowed:
        hint = f" (allowed: {', '.join(sorted(allowed))})" if allowed else ""
        violations.append(
            Violation("event_not_allowed_in_phase", f"{event.event_type!r} cannot happen {PHASE_DESCRIPTIONS[ctx.phase]}{hint}", "event_type")
        )

    expected_period = 1 if ctx.phase in ("not_started", "first_half") else 2
    if ctx.phase != "finished" and event.period != expected_period:
        violations.append(Violation("wrong_period", f"period is {event.period}, expected {expected_period} {PHASE_DESCRIPTIONS[ctx.phase]}", "period"))

    clock = event.clock_seconds()
    if event.event_type == "kickoff":
        if event.team_id != meta.kickoff_team_id:
            violations.append(Violation("wrong_kickoff_team", f"metadata says {meta.kickoff_team_id} kicks off, not {event.team_id}", "team_id"))
        if clock != 0:
            violations.append(Violation("period_marker_clock", f"kickoff must be at 0:00, not {clock_text(clock)}", "minute"))

    if event.event_type == "second_half_kickoff":
        if event.team_id == meta.kickoff_team_id:
            violations.append(
                Violation("wrong_kickoff_team", f"{event.team_id} kicked off the first half, so the other team kicks off the second", "team_id")
            )
        if clock != PERIOD_LENGTH_MINUTES * 60:
            violations.append(Violation("period_marker_clock", f"second-half kickoff must be at 45:00, not {clock_text(clock)}", "minute"))

    if event.event_type in ("halftime", "full_time"):
        if event.event_type == "halftime":
            planned, period_end_minute = meta.added_time.first_half_minutes, PERIOD_LENGTH_MINUTES
        else:
            planned, period_end_minute = meta.added_time.second_half_minutes, 2 * PERIOD_LENGTH_MINUTES
        if event.details.added_time_minutes != planned:
            violations.append(
                Violation(
                    "added_time_mismatch",
                    f"added_time_minutes is {event.details.added_time_minutes}, metadata says {planned}",
                    "details.added_time_minutes",
                )
            )
        earliest = (period_end_minute + planned) * 60
        if clock < earliest:
            violations.append(
                Violation("period_marker_clock", f"{event.event_type} at {clock_text(clock)} is before the end of added time ({clock_text(earliest)})", "minute")
            )
    return violations


def check_clock(event, ctx: ValidationContext) -> list[Violation]:
    if ctx.last_clock is None:
        return []
    current = (event.period, event.clock_seconds())
    if current < ctx.last_clock:
        last_period, last_seconds = ctx.last_clock
        return [
            Violation(
                "clock_backwards",
                f"clock {clock_text(current[1])} (period {current[0]}) is before the previous accepted event "
                f"({clock_text(last_seconds)}, period {last_period})",
                "minute",
            )
        ]
    return []


# ---------------------------------------------------------------------------
# Who is on the pitch, substitutions, goalkeepers
# ---------------------------------------------------------------------------


def check_participation(event, ctx: ValidationContext) -> list[Violation]:
    if event.event_type == "substitution":
        return check_substitution(event, ctx)

    violations = []
    for field, player_id in player_references(event):
        if not ctx.is_on_pitch(player_id):
            violations.append(Violation("player_not_on_pitch", f"{player_id!r} {ctx.why_not_on_pitch(player_id)}", field))
    if event.event_type == "save" and ctx.position_of_player[event.player_id] != Position.GK:
        position = ctx.position_of_player[event.player_id].value
        violations.append(Violation("save_by_non_goalkeeper", f"{event.player_id!r} is listed as {position}, not GK", "player_id"))
    return violations


def check_substitution(event, ctx: ValidationContext) -> list[Violation]:
    violations = []
    team_id = event.team_id
    player_in, player_out = event.details.player_in_id, event.details.player_out_id
    if player_out not in ctx.on_pitch[team_id]:
        violations.append(
            Violation("substitution_player_out_not_on_pitch", f"{player_out!r} {ctx.why_not_on_pitch(player_out)}", "details.player_out_id")
        )
    if player_in not in ctx.unused_substitutes[team_id]:
        violations.append(
            Violation(
                "substitution_player_in_unavailable",
                f"{player_in!r} {ctx.why_not_on_pitch(player_in)}; only unused substitutes can come on",
                "details.player_in_id",
            )
        )
    limit = ctx.metadata.simulation.max_substitutions
    if ctx.substitutions_made[team_id] >= limit:
        violations.append(Violation("substitution_limit_exceeded", f"{team_id} has already made {limit} of {limit} substitutions", "team_id"))
    return violations


# ---------------------------------------------------------------------------
# Possession
# ---------------------------------------------------------------------------


def check_possession(event, ctx: ValidationContext) -> list[Violation]:
    violations = []
    has_ball = ctx.possession_team_id
    if has_ball is not None:
        if event.event_type == "possession_change" and event.details.losing_team_id != has_ball:
            violations.append(
                Violation("possession_mismatch", f"losing_team_id is {event.details.losing_team_id}, but {has_ball} has the ball", "details.losing_team_id")
            )
        elif event.event_type in IN_POSSESSION_EVENTS and event.team_id != has_ball:
            violations.append(Violation("possession_mismatch", f"a {event.event_type} must be by the team in possession ({has_ball})", "team_id"))
        elif event.event_type in OUT_OF_POSSESSION_EVENTS and event.team_id == has_ball:
            violations.append(Violation("possession_mismatch", f"a {event.event_type} must be by the team without the ball, not {has_ball}", "team_id"))

    previous = ctx.previous_event
    if (
        previous is not None
        and previous.event_type == "pass"
        and previous.details.outcome == "complete"
        and event.event_type in ON_BALL_EVENTS
        and event.player_id != previous.details.recipient_id
    ):
        violations.append(
            Violation(
                "ball_holder_mismatch",
                f"{previous.event_id} passed to {previous.details.recipient_id!r}, so the next {event.event_type} must be by them",
                "player_id",
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Shots -> goals / saves, and cards
# ---------------------------------------------------------------------------


def check_shot_follow_ups(event, ctx: ValidationContext) -> list[Violation]:
    """A goal/saved shot must be immediately followed by its goal/save event."""
    previous = ctx.previous_event
    awaiting = previous if previous is not None and previous.event_type == "shot" and previous.details.outcome in ("goal", "saved") else None

    if event.event_type in ("goal", "save"):
        expected_outcome = "goal" if event.event_type == "goal" else "saved"
        shot_id = event.details.shot_event_id
        if awaiting is None or awaiting.event_id != shot_id or awaiting.details.outcome != expected_outcome:
            return [
                Violation(
                    "shot_reference_invalid",
                    f"a {event.event_type} must immediately follow the shot it references (shot_event_id {shot_id!r}) "
                    f"and that shot's outcome must be {expected_outcome!r}",
                    "details.shot_event_id",
                )
            ]
        if event.event_type == "goal" and event.player_id != awaiting.player_id:
            return [Violation("shot_reference_invalid", f"the scorer must be the shooter of {shot_id} ({awaiting.player_id!r})", "player_id")]
        if event.event_type == "save" and event.details.shooter_id != awaiting.player_id:
            return [Violation("shot_reference_invalid", f"shooter_id must be the shooter of {shot_id} ({awaiting.player_id!r})", "details.shooter_id")]
        return []

    if awaiting is not None:
        follow_up = "goal" if awaiting.details.outcome == "goal" else "save"
        return [
            Violation(
                "shot_followup_missing",
                f"shot {awaiting.event_id} had outcome {awaiting.details.outcome!r}, so the next event must be its {follow_up}, not a {event.event_type}",
                "event_type",
            )
        ]
    return []


def check_cards(event, ctx: ValidationContext) -> list[Violation]:
    if event.event_type != "yellow_card":
        return []
    violations = []
    if event.player_id in ctx.booked:
        violations.append(
            Violation("second_yellow_card", f"{event.player_id!r} is already booked; second yellows/red cards are not in contract 1.0", "player_id")
        )
    previous = ctx.previous_event
    foul_id = event.details.related_event_id
    if not (previous is not None and previous.event_type == "foul" and previous.event_id == foul_id and previous.player_id == event.player_id):
        violations.append(
            Violation(
                "card_without_foul",
                f"a yellow card must immediately follow the foul it references ({foul_id!r}), committed by the booked player",
                "details.related_event_id",
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Score
# ---------------------------------------------------------------------------


def check_score(event, ctx: ValidationContext) -> list[Violation]:
    if event.event_type == "goal":
        home, away = ctx.score()
        expected = (home + 1, away) if event.team_id == ctx.home_team_id else (home, away + 1)
        actual = (event.details.score_after.home, event.details.score_after.away)
        if actual != expected:
            return [
                Violation(
                    "score_mismatch",
                    f"score_after is {actual[0]}-{actual[1]}, but accepted goals make it {expected[0]}-{expected[1]}",
                    "details.score_after",
                )
            ]
    if event.event_type in ("halftime", "full_time"):
        actual = (event.details.score.home, event.details.score.away)
        if actual != ctx.score():
            home, away = ctx.score()
            return [Violation("score_mismatch", f"score is {actual[0]}-{actual[1]}, but accepted goals make it {home}-{away}", "details.score")]
    return []
