"""Internal bookkeeping the simulator uses to keep generated events consistent.

This is NOT the downstream authoritative Match State Engine (Phase 2). It only
tracks what the generator needs: who is on the pitch, who has the ball, the
clock, the score, bookings and substitutions.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models.events import Coordinates, Score
from app.models.match import LineupPlayer, TeamSheet, TeamStyle
from app.models.roster import Position


@dataclass
class SubstitutionWindow:
    """A planned moment to make `count` substitutions (executed at a dead ball)."""

    earliest_clock_seconds: int
    count: int
    is_halftime: bool = False
    done: bool = False


@dataclass
class TeamState:
    sheet: TeamSheet
    style: TeamStyle
    attack_multiplier: float  # style.attack x home advantage (if home)
    on_pitch: list[LineupPlayer] = field(default_factory=list)
    bench: list[LineupPlayer] = field(default_factory=list)
    subbed_off: set[str] = field(default_factory=set)
    came_on: set[str] = field(default_factory=set)
    booked: set[str] = field(default_factory=set)
    substitutions_made: int = 0
    sub_windows: list[SubstitutionWindow] = field(default_factory=list)
    goals: int = 0

    @property
    def team_id(self) -> str:
        return self.sheet.team_id

    def goalkeeper(self) -> LineupPlayer:
        return next(p for p in self.on_pitch if p.position == Position.GK)

    def outfield(self) -> list[LineupPlayer]:
        return [p for p in self.on_pitch if p.position != Position.GK]

    def is_on_pitch(self, player_id: str) -> bool:
        return any(p.player_id == player_id for p in self.on_pitch)


@dataclass
class SimulationState:
    match_id: str
    home: TeamState
    away: TeamState
    period: int = 1
    clock_seconds: int = 0  # Elapsed match time (period 2 starts at 45:00).
    possession_team_id: str = ""
    holder_id: str = ""
    ball: Coordinates = field(default_factory=lambda: Coordinates(x=50, y=50))
    # (passer_id, recipient_id) of the last completed pass in this possession,
    # used to credit assists.
    last_completed_pass: tuple[str, str] | None = None
    events: list = field(default_factory=list)

    # --- lookups ----------------------------------------------------------
    def team(self, team_id: str) -> TeamState:
        return self.home if team_id == self.home.team_id else self.away

    def opponent(self, team_id: str) -> TeamState:
        return self.away if team_id == self.home.team_id else self.home

    def attacking(self) -> TeamState:
        return self.team(self.possession_team_id)

    def defending(self) -> TeamState:
        return self.opponent(self.possession_team_id)

    def holder(self) -> LineupPlayer:
        return next(p for p in self.attacking().on_pitch if p.player_id == self.holder_id)

    def score(self) -> Score:
        return Score(home=self.home.goals, away=self.away.goals)

    # --- mutations --------------------------------------------------------
    def advance(self, seconds: int) -> None:
        self.clock_seconds += seconds

    def give_ball(self, team_id: str, player_id: str, ball: Coordinates) -> None:
        """Hand possession to a player. `ball` is in that team's frame."""
        if team_id != self.possession_team_id:
            self.last_completed_pass = None
        self.possession_team_id = team_id
        self.holder_id = player_id
        self.ball = ball

    def next_event_fields(self) -> dict:
        """Envelope fields (ids, sequence, clock) for the next event."""
        sequence = len(self.events) + 1
        return {
            "event_id": f"{self.match_id}_e{sequence:04d}",
            "match_id": self.match_id,
            "sequence_number": sequence,
            "period": self.period,
            "minute": self.clock_seconds // 60,
            "second": self.clock_seconds % 60,
        }
