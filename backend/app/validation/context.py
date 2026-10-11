"""The small amount of running context the validator needs between events.

This is deliberately NOT the Match State Engine (Phase 2B). It keeps only what
is required to decide whether the *next* event is possible: who is on the
pitch, who has the ball, bookings, substitutions, the running score, the clock
and the stage of the match. It holds no statistics or timeline.

Two kinds of field, updated at different times (see ``EventValidator``):

* Stream position - updated for every schema-valid event, even a rejected one,
  because the event still arrived: ``last_sequence``, ``seen_event_ids``.
* Match facts - updated ONLY when an event is accepted, via ``apply``. A
  rejected event therefore never changes who is on the pitch, the score, etc.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.models.events import MatchEvent
from app.models.match import MatchMetadata
from app.models.roster import Position

MatchPhase = Literal["not_started", "first_half", "half_time", "second_half", "finished"]

# Which event moves the match into which phase.
PHASE_AFTER_EVENT: dict[str, MatchPhase] = {
    "kickoff": "first_half",
    "halftime": "half_time",
    "second_half_kickoff": "second_half",
    "full_time": "finished",
}


@dataclass
class ValidationContext:
    metadata: MatchMetadata
    # Fixed lookups built from the metadata.
    team_of_player: dict[str, str]
    position_of_player: dict[str, Position]
    # Match facts (changed only by accepted events).
    on_pitch: dict[str, set[str]]
    unused_substitutes: dict[str, set[str]]
    substituted_off: set[str] = field(default_factory=set)
    substitutions_made: dict[str, int] = field(default_factory=dict)
    booked: set[str] = field(default_factory=set)
    goals: dict[str, int] = field(default_factory=dict)
    phase: MatchPhase = "not_started"
    possession_team_id: str | None = None
    last_clock: tuple[int, int] | None = None  # (period, elapsed seconds) of the last accepted event
    accepted_event_ids: set[str] = field(default_factory=set)
    # The event immediately before the current one, if it was accepted (None
    # if it was rejected). Used by "must immediately follow" rules.
    previous_event: MatchEvent | None = None
    # Stream position (changed by every schema-valid event).
    last_sequence: int = 0
    seen_event_ids: set[str] = field(default_factory=set)
    events_received: int = 0  # every submission, including malformed ones

    @classmethod
    def from_metadata(cls, metadata: MatchMetadata) -> ValidationContext:
        sheets = (metadata.home_team, metadata.away_team)
        return cls(
            metadata=metadata,
            team_of_player={p.player_id: s.team_id for s in sheets for p in s.starting_xi + s.bench},
            position_of_player={p.player_id: p.position for s in sheets for p in s.starting_xi + s.bench},
            on_pitch={s.team_id: {p.player_id for p in s.starting_xi} for s in sheets},
            unused_substitutes={s.team_id: {p.player_id for p in s.bench} for s in sheets},
            substitutions_made={s.team_id: 0 for s in sheets},
            goals={s.team_id: 0 for s in sheets},
        )

    # --- lookups ----------------------------------------------------------

    @property
    def match_id(self) -> str:
        return self.metadata.match_id

    @property
    def home_team_id(self) -> str:
        return self.metadata.home_team.team_id

    @property
    def away_team_id(self) -> str:
        return self.metadata.away_team.team_id

    @property
    def team_ids(self) -> tuple[str, str]:
        return (self.home_team_id, self.away_team_id)

    def score(self) -> tuple[int, int]:
        """(home, away) from the accepted goal events."""
        return (self.goals[self.home_team_id], self.goals[self.away_team_id])

    def is_on_pitch(self, player_id: str) -> bool:
        team_id = self.team_of_player.get(player_id)
        return team_id is not None and player_id in self.on_pitch[team_id]

    def why_not_on_pitch(self, player_id: str) -> str:
        """Short reason used in error messages."""
        if player_id in self.substituted_off:
            return "was substituted off earlier"
        team_id = self.team_of_player.get(player_id)
        if team_id is not None and player_id in self.unused_substitutes[team_id]:
            return "is an unused substitute"
        if self.is_on_pitch(player_id):
            return "is already on the pitch"
        return "is not on the pitch"

    # --- updates ----------------------------------------------------------

    def record_arrival(self, event) -> None:
        """Stream position: called for every schema-valid event, accepted or not."""
        self.seen_event_ids.add(event.event_id)
        # Only move forward: a duplicate/out-of-order number must not rewind
        # the stream, and after a gap we continue from the new number.
        self.last_sequence = max(self.last_sequence, event.sequence_number)

    def apply(self, event) -> None:
        """Match facts: called only for accepted events."""
        self.accepted_event_ids.add(event.event_id)
        self.last_clock = (event.period, event.clock_seconds())
        self.previous_event = event

        if event.event_type in PHASE_AFTER_EVENT:
            self.phase = PHASE_AFTER_EVENT[event.event_type]

        if event.event_type in ("kickoff", "second_half_kickoff", "possession_change"):
            self.possession_team_id = event.team_id
        elif event.event_type in ("halftime", "full_time"):
            self.possession_team_id = None
        elif event.event_type == "goal":
            self.goals[event.team_id] += 1
        elif event.event_type == "yellow_card":
            self.booked.add(event.player_id)
        elif event.event_type == "substitution":
            team_id = event.team_id
            player_in, player_out = event.details.player_in_id, event.details.player_out_id
            self.on_pitch[team_id].remove(player_out)
            self.on_pitch[team_id].add(player_in)
            self.unused_substitutes[team_id].remove(player_in)
            self.substituted_off.add(player_out)
            self.substitutions_made[team_id] += 1
