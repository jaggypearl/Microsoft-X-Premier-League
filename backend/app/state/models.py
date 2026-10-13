"""Match state contract (state schema version 1.0).

``MatchState`` is the authoritative picture of a match *so far*, rebuilt only
from the match metadata (who is playing) and the accepted events (what has
happened). The Match State Engine (``engine.py``) is the only code that
changes it. Consumers only ever receive copies (snapshots): ``MatchState``
(complete, with the event timeline) or ``LiveMatchState`` (the same without
the timeline, cheap to copy).

Reuses the existing contracts wherever possible: events are stored as the
original ``MatchEvent`` models, scores as ``Score``, positions as
``Coordinates``, lineups as ``LineupPlayer``.

Full field documentation: docs/DATA_CONTRACTS.md, section "Match state".
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.models.common import StrictModel
from app.models.events import Coordinates, MatchEvent, Score
from app.models.match import Formation, LineupPlayer

STATE_SCHEMA_VERSION = "1.0"

MatchStatus = Literal["not_started", "first_half", "halftime", "second_half", "full_time"]

# Where a player stands right now. This IS their eligibility:
# * on_pitch          - may take part in play; may be substituted off
# * unused_substitute - may come on (if the team has substitutions left)
# * substituted_off   - may not take part again
PlayerStatus = Literal["on_pitch", "unused_substitute", "substituted_off"]


class MatchClock(StrictModel):
    """Clock of the most recent accepted event (elapsed match time, like the events)."""

    period: Literal[1, 2] | None = Field(description="Null before kickoff.")
    minute: int = Field(ge=0)
    second: int = Field(ge=0, le=59)


class PlayerState(StrictModel):
    player_id: str
    team_id: str
    started: bool = Field(description="True if the player was in the starting XI.")
    status: PlayerStatus
    yellow_cards: int = Field(ge=0)
    substituted_on_event_id: str | None = None
    substituted_off_event_id: str | None = None


class TeamState(StrictModel):
    team_id: str
    name: str
    short_name: str
    side: Literal["home", "away"]
    formation: Formation
    # Fixed facts from the match metadata (who was named to play).
    starting_xi: list[LineupPlayer]
    bench: list[LineupPlayer]
    # Live facts, changed only by accepted events. Player IDs.
    # on_pitch keeps the starting order; a substitute takes the place of the player they replaced.
    on_pitch: list[str]
    unused_substitutes: list[str]
    substituted_on: list[str]
    substituted_off: list[str]
    substitutions_made: int = Field(ge=0)
    goals: int = Field(ge=0)
    yellow_cards: int = Field(ge=0)


class GoalRecord(StrictModel):
    event_id: str
    shot_event_id: str
    team_id: str
    scorer_id: str
    assist_player_id: str | None
    period: Literal[1, 2]
    minute: int
    second: int
    score_after: Score


class CardRecord(StrictModel):
    event_id: str
    team_id: str
    player_id: str
    card_type: Literal["yellow"]
    foul_event_id: str
    period: Literal[1, 2]
    minute: int
    second: int


class SubstitutionRecord(StrictModel):
    event_id: str
    team_id: str
    player_in_id: str
    player_out_id: str
    period: Literal[1, 2]
    minute: int
    second: int


class BallPosition(StrictModel):
    """Last known ball location.

    Coordinates follow the event contract: 0-100 in the frame of
    ``frame_team_id`` (x=100 is that team's attacking goal line). To draw it in
    the other team's frame use (100 - x, 100 - y).
    """

    coordinates: Coordinates
    frame_team_id: str
    source_event_id: str


class PossessionState(StrictModel):
    """Who has the ball. Null fields mean "not known from the events", never a guess."""

    team_id: str | None = Field(description="Team in possession; null before kickoff and at half-time/full-time.")
    player_id: str | None = Field(description="Player on the ball, only when an event says so.")
    ball: BallPosition | None = Field(description="Last known ball location, when an event gives one.")


class LiveMatchState(StrictModel):
    """Everything in the match state except the event timeline.

    A lightweight snapshot for live consumers (scoreboard, pitch view, future
    analytics): copying it does not copy hundreds of past events. Its fields
    are exactly the fields of ``MatchState`` other than ``timeline``.
    """

    state_schema_version: Literal["1.0"] = STATE_SCHEMA_VERSION
    # Identity
    match_id: str
    data_origin: Literal["synthetic"] = Field(description="Copied from metadata so consumers never mistake it for real data.")
    home_team_id: str
    away_team_id: str
    max_substitutions: int = Field(ge=0, description="Per-team limit from metadata.simulation.")
    status: MatchStatus
    clock: MatchClock
    # Scoreboard
    score: Score
    goals: list[GoalRecord]
    # Teams and players (players: both squads, keyed by player_id)
    teams: dict[str, TeamState]
    players: dict[str, PlayerState]
    # Possession
    possession: PossessionState
    # Discipline and changes
    cards: list[CardRecord]
    substitutions: list[SubstitutionRecord]
    # History (counters; the events themselves are in MatchState.timeline)
    events_applied: int = Field(ge=0)
    last_event_id: str | None
    last_sequence_number: int | None

    # --- read helpers (not part of the JSON) ---------------------------------

    @property
    def home(self) -> TeamState:
        return self.teams[self.home_team_id]

    @property
    def away(self) -> TeamState:
        return self.teams[self.away_team_id]

    def lineup_entry(self, player_id: str) -> LineupPlayer | None:
        """Name, shirt number and position of a player from the match squads."""
        for team in self.teams.values():
            for player in team.starting_xi + team.bench:
                if player.player_id == player_id:
                    return player
        return None

    def player_name(self, player_id: str | None) -> str:
        if player_id is None:
            return "-"
        entry = self.lineup_entry(player_id)
        return entry.display_name if entry else player_id


class MatchState(LiveMatchState):
    """The complete match state: every ``LiveMatchState`` field plus the full timeline."""

    timeline: list[MatchEvent] = Field(description="Every accepted event, in sequence order.")
