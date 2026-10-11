"""Match event contract (schema version 1.0).

Every event shares a common envelope (``EventBase``) plus an event-specific,
typed ``details`` object. The ``event_type`` field selects which model is used
(a Pydantic "discriminated union"), so invalid combinations such as a pass
without an outcome are rejected at validation time.

Full field documentation, examples and invariants: docs/DATA_CONTRACTS.md.

Conventions (summary):
* ``sequence_number`` is the authoritative order. Several events can share the
  same clock time; the sequence number breaks ties.
* Clock: ``minute``/``second`` are elapsed match time. Period 1 runs from 0:00,
  period 2 from 45:00. First-half added time is period 1 with minute >= 45
  (e.g. "45+2" is period 1, minute 47).
* Coordinates are 0-100 on both axes in the frame of the event's ``team_id``:
  x=0 is that team's own goal line, x=100 the opponent's goal line, y=50 is
  the centre of the pitch width.
* ``team_id``/``player_id`` are always present; they are ``null`` only for
  event types that have no acting team/player (see each class).
"""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal, Union

from pydantic import Field, TypeAdapter, model_validator

from app.models.common import StrictModel

EVENT_SCHEMA_VERSION = "1.0"


# ---------------------------------------------------------------------------
# Shared value objects
# ---------------------------------------------------------------------------


class Coordinates(StrictModel):
    x: float = Field(ge=0, le=100, description="0 = own goal line, 100 = opponent goal line.")
    y: float = Field(ge=0, le=100, description="Across the pitch width; 50 = centre.")


class Score(StrictModel):
    home: int = Field(ge=0)
    away: int = Field(ge=0)


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------


class EventBase(StrictModel):
    """Fields shared by every event."""

    # Subclasses declare whether team_id / player_id must be set or must be null.
    team_rule: ClassVar[Literal["required", "null"]] = "required"
    player_rule: ClassVar[Literal["required", "null"]] = "required"

    schema_version: Literal["1.0"] = EVENT_SCHEMA_VERSION
    event_id: str = Field(min_length=1)
    match_id: str = Field(min_length=1)
    sequence_number: int = Field(ge=1)
    period: Literal[1, 2]
    minute: int = Field(ge=0, le=130)
    second: int = Field(ge=0, le=59)
    team_id: str | None
    player_id: str | None
    coordinates: Coordinates | None = None

    @model_validator(mode="after")
    def check_envelope(self):
        if self.period == 2 and self.minute < 45:
            raise ValueError("period 2 events must have minute >= 45")
        for field_name, rule in (("team_id", self.team_rule), ("player_id", self.player_rule)):
            value = getattr(self, field_name)
            if rule == "required" and value is None:
                raise ValueError(f"{field_name} is required for {self.event_type!r} events")
            if rule == "null" and value is not None:
                raise ValueError(f"{field_name} must be null for {self.event_type!r} events")
        return self

    def clock_seconds(self) -> int:
        """Elapsed match time in seconds (useful for ordering checks and playback)."""
        return self.minute * 60 + self.second


# ---------------------------------------------------------------------------
# Event-specific details
# ---------------------------------------------------------------------------


class EmptyDetails(StrictModel):
    """Used by events that carry no extra information."""


class PassDetails(StrictModel):
    outcome: Literal["complete", "incomplete"]
    recipient_id: str | None = Field(description="Receiving teammate; null when incomplete.")
    end_coordinates: Coordinates

    @model_validator(mode="after")
    def check_recipient(self):
        if self.outcome == "complete" and self.recipient_id is None:
            raise ValueError("a complete pass needs recipient_id")
        if self.outcome == "incomplete" and self.recipient_id is not None:
            raise ValueError("an incomplete pass must have recipient_id = null")
        return self


PossessionCause = Literal[
    "interception",        # opponent intercepts an incomplete pass
    "out_of_play",         # ball goes out; opponent restarts (throw-in)
    "tackle",              # won tackle (see the preceding tackle event)
    "goalkeeper_save",     # goalkeeper catches a shot
    "goal_kick",           # shot missed the target
    "loose_ball",          # recovery after a blocked shot or parried save
    "kickoff_after_goal",  # conceding team restarts after a goal
]


class PossessionChangeDetails(StrictModel):
    gaining_team_id: str
    losing_team_id: str
    cause: PossessionCause
    related_event_id: str | None = Field(default=None, description="Event that caused the change.")


class TackleDetails(StrictModel):
    tackled_player_id: str
    outcome: Literal["won", "lost"]


class FoulDetails(StrictModel):
    fouled_player_id: str


class ShotDetails(StrictModel):
    outcome: Literal["goal", "saved", "missed", "blocked"]
    on_target: bool = Field(description="True exactly when outcome is 'goal' or 'saved'.")
    blocked_by_player_id: str | None = None

    @model_validator(mode="after")
    def check_consistency(self):
        if self.on_target != (self.outcome in ("goal", "saved")):
            raise ValueError("on_target must be true exactly for 'goal' and 'saved' outcomes")
        if (self.outcome == "blocked") != (self.blocked_by_player_id is not None):
            raise ValueError("blocked_by_player_id is required for, and only for, blocked shots")
        return self


class SaveDetails(StrictModel):
    shot_event_id: str
    shooter_id: str
    result: Literal["caught", "parried"]


class GoalDetails(StrictModel):
    shot_event_id: str
    scorer_id: str
    assist_player_id: str | None = None
    scoring_team_id: str
    score_after: Score


class CardDetails(StrictModel):
    card_type: Literal["yellow"]
    reason: Literal["foul"]
    related_event_id: str = Field(description="The foul that led to the card.")


class SubstitutionDetails(StrictModel):
    player_in_id: str
    player_out_id: str

    @model_validator(mode="after")
    def check_players(self):
        if self.player_in_id == self.player_out_id:
            raise ValueError("player_in_id and player_out_id must differ")
        return self


class PeriodEndDetails(StrictModel):
    score: Score
    added_time_minutes: int = Field(ge=0, le=15)


# ---------------------------------------------------------------------------
# Concrete event types
# ---------------------------------------------------------------------------


class KickoffEvent(EventBase):
    """Start of the match. team_id = team kicking off, player_id = taker."""

    event_type: Literal["kickoff"]
    details: EmptyDetails = Field(default_factory=EmptyDetails)


class SecondHalfKickoffEvent(EventBase):
    """Start of the second half. team_id = team kicking off, player_id = taker."""

    event_type: Literal["second_half_kickoff"]
    details: EmptyDetails = Field(default_factory=EmptyDetails)


class PassEvent(EventBase):
    """team_id/player_id = passer. coordinates = start, details.end_coordinates = target."""

    event_type: Literal["pass"]
    details: PassDetails


class PossessionChangeEvent(EventBase):
    """team_id = gaining team, player_id = player who now has the ball."""

    event_type: Literal["possession_change"]
    details: PossessionChangeDetails

    @model_validator(mode="after")
    def check_teams(self):
        if self.details.gaining_team_id != self.team_id:
            raise ValueError("details.gaining_team_id must equal team_id")
        if self.details.losing_team_id == self.details.gaining_team_id:
            raise ValueError("gaining and losing team must differ")
        return self


class TackleEvent(EventBase):
    """team_id/player_id = tackler."""

    event_type: Literal["tackle"]
    details: TackleDetails


class FoulEvent(EventBase):
    """team_id/player_id = player who committed the foul."""

    event_type: Literal["foul"]
    details: FoulDetails


class ShotEvent(EventBase):
    """team_id/player_id = shooter; coordinates (required) = shot location.

    There is exactly ONE shot event per attempt. "Shot on target" is
    ``details.on_target = true`` rather than a separate event type, so shot
    counts can never be double-counted.
    """

    event_type: Literal["shot"]
    details: ShotDetails

    @model_validator(mode="after")
    def check_location(self):
        if self.coordinates is None:
            raise ValueError("shot events require coordinates")
        return self


class SaveEvent(EventBase):
    """team_id/player_id = goalkeeper. Always follows the saved shot."""

    event_type: Literal["save"]
    details: SaveDetails


class GoalEvent(EventBase):
    """team_id = scoring team, player_id = scorer. Always follows the shot."""

    event_type: Literal["goal"]
    details: GoalDetails

    @model_validator(mode="after")
    def check_redundant_fields(self):
        if self.details.scorer_id != self.player_id:
            raise ValueError("details.scorer_id must equal player_id")
        if self.details.scoring_team_id != self.team_id:
            raise ValueError("details.scoring_team_id must equal team_id")
        if self.details.assist_player_id == self.player_id:
            raise ValueError("a player cannot assist their own goal")
        return self


class YellowCardEvent(EventBase):
    """team_id/player_id = player booked."""

    event_type: Literal["yellow_card"]
    details: CardDetails


class SubstitutionEvent(EventBase):
    """team_id = team making the change; player_id is null (see details)."""

    player_rule: ClassVar[Literal["required", "null"]] = "null"

    event_type: Literal["substitution"]
    details: SubstitutionDetails


class HalftimeEvent(EventBase):
    """End of period 1. No acting team or player."""

    team_rule: ClassVar[Literal["required", "null"]] = "null"
    player_rule: ClassVar[Literal["required", "null"]] = "null"

    event_type: Literal["halftime"]
    details: PeriodEndDetails


class FullTimeEvent(EventBase):
    """End of the match. No acting team or player."""

    team_rule: ClassVar[Literal["required", "null"]] = "null"
    player_rule: ClassVar[Literal["required", "null"]] = "null"

    event_type: Literal["full_time"]
    details: PeriodEndDetails


MatchEvent = Annotated[
    Union[
        KickoffEvent,
        SecondHalfKickoffEvent,
        PassEvent,
        PossessionChangeEvent,
        TackleEvent,
        FoulEvent,
        ShotEvent,
        SaveEvent,
        GoalEvent,
        YellowCardEvent,
        SubstitutionEvent,
        HalftimeEvent,
        FullTimeEvent,
    ],
    Field(discriminator="event_type"),
]

EVENT_TYPES: tuple[str, ...] = (
    "kickoff",
    "second_half_kickoff",
    "pass",
    "possession_change",
    "tackle",
    "foul",
    "shot",
    "save",
    "goal",
    "yellow_card",
    "substitution",
    "halftime",
    "full_time",
)

# Validates a single event dict/JSON string, e.g. one line of a JSONL stream.
match_event_adapter: TypeAdapter[MatchEvent] = TypeAdapter(MatchEvent)


def parse_event(data: dict | str | bytes) -> MatchEvent:
    """Validate one event (dict or JSON text) and return the typed model."""
    if isinstance(data, (str, bytes)):
        return match_event_adapter.validate_json(data)
    return match_event_adapter.validate_python(data)
