"""Match metadata and the complete-match document contract (schema 1.0).

A complete match file (``data/generated/<match_id>.json``) is a
``MatchDocument``: one ``metadata`` block (teams, lineups, settings, seed,
roster version, final score) plus the ordered ``events`` list.

The model-level checks here are *contract* checks that only need the document
itself: identifiers, ordering, references and score agreement. They fail fast
on the first problem, which is what loading a file needs. Stateful football
rules (who is on the pitch at a given moment, etc.) and full error reports
live in the validation layer, ``app.validation``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.models.common import StrictModel
from app.models.events import EVENT_SCHEMA_VERSION, MatchEvent, Score
from app.models.roster import Position

MATCH_SCHEMA_VERSION = "1.0"
SYNTHETIC_DISCLAIMER = (
    "Fictional simulated match. Clubs and player names come from the official 2026/27 "
    "Premier League squad lists, but every event, statistic and result in this file is "
    "randomly generated and did not happen."
)

Formation = Literal["4-3-3", "4-2-3-1"]


class LineupPlayer(StrictModel):
    player_id: str
    display_name: str
    shirt_number: int | None
    position: Position


class TeamSheet(StrictModel):
    team_id: str
    name: str
    short_name: str
    formation: Formation
    starting_xi: list[LineupPlayer] = Field(min_length=11, max_length=11)
    bench: list[LineupPlayer] = Field(max_length=9)

    @model_validator(mode="after")
    def check_lineup(self):
        goalkeepers = [p for p in self.starting_xi if p.position == Position.GK]
        if len(goalkeepers) != 1:
            raise ValueError(f"{self.team_id}: starting XI must contain exactly one goalkeeper")
        ids = [p.player_id for p in self.starting_xi + self.bench]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{self.team_id}: a player appears more than once in the XI/bench")
        return self

    def squad_ids(self) -> set[str]:
        return {p.player_id for p in self.starting_xi + self.bench}


class TeamStyle(StrictModel):
    """Invented, illustrative simulation knobs (1.0 = neutral). NOT real-world ratings."""

    attack: float = Field(default=1.0, ge=0.5, le=1.5)
    defence: float = Field(default=1.0, ge=0.5, le=1.5)
    passing: float = Field(default=1.0, ge=0.5, le=1.5)


class SimulationSettings(StrictModel):
    seed: int
    simulator_version: str
    home_advantage: float = Field(ge=0.8, le=1.2, description="Multiplier on home attacking chances.")
    team_styles: dict[str, TeamStyle] = Field(default_factory=dict)
    max_substitutions: int = Field(ge=0, le=5)
    team_selection: Literal["random", "manual"]


class AddedTime(StrictModel):
    first_half_minutes: int = Field(ge=0, le=15)
    second_half_minutes: int = Field(ge=0, le=15)


class MatchMetadata(StrictModel):
    match_id: str
    season: str
    competition: str
    data_origin: Literal["synthetic"] = "synthetic"
    disclaimer: str = SYNTHETIC_DISCLAIMER
    roster_version: str
    home_team: TeamSheet
    away_team: TeamSheet
    kickoff_team_id: str
    simulation: SimulationSettings
    added_time: AddedTime
    final_score: Score

    @model_validator(mode="after")
    def check_teams(self):
        if self.home_team.team_id == self.away_team.team_id:
            raise ValueError("home and away teams must be different clubs")
        if self.home_team.squad_ids() & self.away_team.squad_ids():
            raise ValueError("a player cannot be in both match squads")
        if self.kickoff_team_id not in (self.home_team.team_id, self.away_team.team_id):
            raise ValueError("kickoff_team_id must be the home or away team")
        return self


class MatchDocument(StrictModel):
    schema_version: Literal["1.0"] = MATCH_SCHEMA_VERSION
    event_schema_version: Literal["1.0"] = EVENT_SCHEMA_VERSION
    metadata: MatchMetadata
    events: list[MatchEvent]

    @model_validator(mode="after")
    def check_events_against_metadata(self):
        meta = self.metadata
        team_ids = {meta.home_team.team_id, meta.away_team.team_id}
        squad_ids = meta.home_team.squad_ids() | meta.away_team.squad_ids()
        seen_ids: set[str] = set()
        goals = {meta.home_team.team_id: 0, meta.away_team.team_id: 0}

        for index, event in enumerate(self.events, start=1):
            where = f"event {event.event_id}"
            if event.match_id != meta.match_id:
                raise ValueError(f"{where}: match_id does not match metadata")
            if event.sequence_number != index:
                raise ValueError(f"{where}: sequence_number {event.sequence_number}, expected {index}")
            if event.event_id in seen_ids:
                raise ValueError(f"{where}: duplicate event_id")
            seen_ids.add(event.event_id)
            if event.team_id is not None and event.team_id not in team_ids:
                raise ValueError(f"{where}: unknown team_id {event.team_id}")
            for player_id in referenced_player_ids(event):
                if player_id not in squad_ids:
                    raise ValueError(f"{where}: player {player_id} is not in either match squad")
            if event.event_type == "goal":
                goals[event.team_id] += 1

        final = (goals[meta.home_team.team_id], goals[meta.away_team.team_id])
        if final != (meta.final_score.home, meta.final_score.away):
            raise ValueError(f"final_score {meta.final_score} does not match goal events {final}")
        return self


# Every field inside ``details`` that holds a player ID (across all event types).
PLAYER_REFERENCE_FIELDS: tuple[str, ...] = (
    "recipient_id",
    "tackled_player_id",
    "fouled_player_id",
    "blocked_by_player_id",
    "shooter_id",
    "scorer_id",
    "assist_player_id",
    "player_in_id",
    "player_out_id",
)


def player_references(event) -> list[tuple[str, str]]:
    """Every player an event mentions, as ``(field path, player_id)`` pairs.

    Example: ``[("player_id", "pl_1"), ("details.recipient_id", "pl_2")]``.
    """
    references = [("player_id", event.player_id)] if event.player_id else []
    for field_name in PLAYER_REFERENCE_FIELDS:
        value = getattr(event.details, field_name, None)
        if value:
            references.append((f"details.{field_name}", value))
    return references


def referenced_player_ids(event) -> list[str]:
    """Every player ID an event mentions (envelope and details)."""
    return [player_id for _, player_id in player_references(event)]
