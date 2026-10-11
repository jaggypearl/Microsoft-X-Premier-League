"""Pydantic models for the club roster files in ``data/teams/``.

These describe *real-world reference data* (verified from official sources),
which is deliberately kept separate from anything the simulator invents.
See docs/DATA_CONTRACTS.md, section "Roster files".
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import Field

from app.models.common import StrictModel

ROSTER_SCHEMA_VERSION = "1.0"


class Position(str, Enum):
    """Simplified playing position used throughout the project."""

    GK = "GK"
    DEF = "DEF"
    MID = "MID"
    FWD = "FWD"


class Registration(str, Enum):
    """Which official Premier League list the player appears on."""

    # Named on the club's 25-man squad list (senior squad).
    SQUAD_25 = "squad_25"
    # Named on the club's registered Under-21 list (eligible above the 25 limit).
    U21 = "u21"


class Club(StrictModel):
    team_id: str = Field(pattern=r"^[A-Z]{3}$", description="Project team ID (PL abbreviation).")
    name: str
    short_name: str
    file_slug: str = Field(pattern=r"^[a-z0-9_]+$")
    pl_team_id: str = Field(description="Team ID in the official Premier League data API.")
    stadium: str | None = None
    city: str | None = None


class Player(StrictModel):
    player_id: str = Field(pattern=r"^pl_[0-9]+$", description="Stable project player ID.")
    pl_player_id: str = Field(description="Player ID in the official Premier League data API.")
    team_id: str = Field(pattern=r"^[A-Z]{3}$")
    display_name: str = Field(min_length=1, description="Common name, e.g. 'Gabriel Magalhães'.")
    full_name: str = Field(min_length=1, description="Registered legal name in first-last order.")
    registered_name: str = Field(min_length=1, description="Name exactly as on the squad list.")
    shirt_number: int | None = Field(default=None, ge=1, le=99)
    shirt_number_source: Literal["squad_numbers_article", "pl_api"] | None = None
    position: Position
    position_source: Literal["pl_api", "manual"] = "pl_api"
    registration: Registration
    home_grown: bool
    on_loan_at_club: bool = Field(
        description="True when the PL API marks the player as on loan *at* this club."
    )
    available_for_selection: bool = Field(
        default=True,
        description="False when the simulator should not pick this player (see notes).",
    )
    notes: list[str] = Field(default_factory=list)


class ExcludedEntry(StrictModel):
    """A name that appeared in a source but was NOT added as a selectable player."""

    name: str
    source: str
    reason: str


class SourceReference(StrictModel):
    title: str
    url: str
    retrieved_at: str
    used_for: str


class TeamRoster(StrictModel):
    schema_version: Literal["1.0"] = ROSTER_SCHEMA_VERSION
    roster_version: str
    season: str
    club: Club
    players: list[Player]
    excluded: list[ExcludedEntry] = Field(default_factory=list)
    sources: list[SourceReference]


class ManifestEntry(StrictModel):
    team_id: str
    name: str
    file: str


class RosterManifest(StrictModel):
    """``data/teams/manifest.json``: the authoritative list of club files."""

    schema_version: Literal["1.0"] = ROSTER_SCHEMA_VERSION
    roster_version: str
    season: str
    competition: str
    teams: list[ManifestEntry]
