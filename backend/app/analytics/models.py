"""Analytics output contract, independent of event and state schema versions."""

from typing import Literal

from pydantic import Field

from app.models.common import StrictModel
from app.models.events import Score
from app.state.models import MatchClock, MatchStatus


class ContributionStatistics(StrictModel):
    goals: int = Field(default=0, ge=0)
    assists: int = Field(default=0, ge=0)
    shots: int = Field(default=0, ge=0)
    shots_on_target: int = Field(default=0, ge=0)
    shots_off_target: int = Field(default=0, ge=0)
    shots_blocked: int = Field(default=0, ge=0)
    passes_attempted: int = Field(default=0, ge=0)
    passes_completed: int = Field(default=0, ge=0)
    pass_completion_percentage: float = Field(default=0.0, ge=0, le=100)
    tackles: int = Field(default=0, ge=0, description="All recorded tackle attempts, won or lost.")
    fouls_committed: int = Field(default=0, ge=0)
    saves: int = Field(default=0, ge=0)
    yellow_cards: int = Field(default=0, ge=0)


class TeamStatistics(ContributionStatistics):
    team_id: str
    name: str
    shot_conversion_percentage: float = Field(default=0.0, ge=0, le=100)
    substitutions_made: int = Field(default=0, ge=0)
    possession_estimated_seconds: int = Field(default=0, ge=0)
    possession_estimate_percentage: float | None = Field(default=None, ge=0, le=100)


class PlayerStatistics(ContributionStatistics):
    player_id: str
    team_id: str
    name: str
    started: bool
    entered_as_substitute: bool = False
    substituted_off: bool = False


class MatchAnalyticsSnapshot(StrictModel):
    analytics_schema_version: Literal["1.0"] = "1.0"
    match_id: str
    data_origin: Literal["synthetic"]
    status: MatchStatus
    clock: MatchClock
    score: Score
    home: TeamStatistics
    away: TeamStatistics
    players: dict[str, PlayerStatistics]
    processed_events: int = Field(default=0, ge=0)
    last_event_id: str | None = None
    last_sequence_number: int | None = None
    possession_method: Literal["elapsed_clock_last_known_team"] = "elapsed_clock_last_known_team"
