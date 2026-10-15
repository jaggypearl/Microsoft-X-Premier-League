"""Analytics output contract, independent of event and state schema versions."""

from typing import Literal

from pydantic import Field

from app.models.common import StrictModel
from app.models.events import Coordinates, Score
from app.state.models import MatchClock, MatchStatus

# Context that football providers use for chance analysis but event contract 1.0
# does not record. Published so consumers (and later AI layers) never claim it.
UNAVAILABLE_CHANCE_CONTEXT = [
    "shot_body_part",        # header / foot
    "shot_situation",        # open play / set piece / penalty / counter-attack
    "pass_type",             # cross / through ball / cut-back
    "defensive_pressure",
    "goalkeeper_position",
    "attacking_sequences",   # attacking-team recoveries after blocks/parries are not emitted
]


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
    # Phase 3B (analytics schema 1.1). Definitions: docs/DATA_CONTRACTS.md.
    key_passes: int = Field(default=0, ge=0, description="Linked completed passes before shots that did not become goals.")
    chances_created: int = Field(default=0, ge=0, description="key_passes + recorded assists.")
    big_chances: int = Field(default=0, ge=0, description="Shots taken that the location heuristic classes as big chances.")
    big_chances_scored: int = Field(default=0, ge=0)
    big_chances_missed: int = Field(default=0, ge=0)
    big_chances_created: int = Field(default=0, ge=0, description="Big chances credited to this creator (key pass or assist).")
    # Phase 3C (analytics schema 1.2): heuristic estimates, derived from `chances` on publish.
    xg: float = Field(default=0.0, ge=0, description="Sum of xG over shots taken that have an estimate (unrounded).")
    shots_with_xg: int = Field(default=0, ge=0)
    shots_xg_unavailable: int = Field(default=0, ge=0, description="Shots without an xG estimate; xg excludes them.")
    xa: float = Field(default=0.0, ge=0, description="Sum of xG over shots created by this player's linked passes.")
    xa_unavailable: int = Field(default=0, ge=0, description="Linked-pass shots credited here whose xG is unavailable; xa excludes them.")


class TeamStatistics(ContributionStatistics):
    team_id: str
    name: str
    shot_conversion_percentage: float = Field(default=0.0, ge=0, le=100)
    substitutions_made: int = Field(default=0, ge=0)
    possession_estimated_seconds: int = Field(default=0, ge=0)
    possession_estimate_percentage: float | None = Field(default=None, ge=0, le=100)
    shots_creator_unknown: int = Field(
        default=0, ge=0,
        description="Non-goal shots whose creator cannot be determined (missing/rejected events); chances_created may be undercounted by this many.",
    )
    shots_big_chance_unknown: int = Field(default=0, ge=0, description="Shots without a location, so not classified.")
    xg_per_shot: float | None = Field(default=None, ge=0, le=1, description="xg / shots_with_xg; null with no estimated shots.")


class PlayerStatistics(ContributionStatistics):
    player_id: str
    team_id: str
    name: str
    started: bool
    entered_as_substitute: bool = False
    substituted_off: bool = False


ChanceCreation = Literal["key_pass", "assist", "none", "unknown", "awaiting_goal_event"]
# linked_pass: a pass event in the validated chain created the shot.
# recorded_assist_only: the goal names an assister, but no pass by them is linked
# (in simulator output: direct free-kick goals after a foul).
CreatorBasis = Literal["linked_pass", "recorded_assist_only"]


class ChanceRecord(StrictModel):
    """One accepted shot: who created it and whether it was a big chance."""

    shot_event_id: str
    sequence_number: int = Field(ge=1)
    period: Literal[1, 2]
    minute: int = Field(ge=0)
    second: int = Field(ge=0, le=59)
    team_id: str
    shooter_id: str
    coordinates: Coordinates | None
    outcome: Literal["goal", "saved", "missed", "blocked"]
    goal_event_id: str | None = Field(default=None, description="Set once the shot's goal event is accepted.")
    creation: ChanceCreation
    creator_id: str | None = Field(default=None, description="Key passer or recorded assister; null otherwise.")
    creating_pass_event_id: str | None = Field(default=None, description="The linked pass, when the event chain identifies it.")
    creator_basis: CreatorBasis | None = Field(
        default=None,
        description="Evidence for creator_id: a linked pass event, or only the goal's recorded assist.",
    )
    linked_pass_event_id: str | None = Field(
        default=None,
        description="The verified pass->shot link (3B rule), set at the shot for any outcome, whatever the recorded assist. Basis for xA.",
    )
    linked_passer_id: str | None = Field(default=None, description="Player who made linked_pass_event_id.")
    big_chance: bool | None = Field(description="null = not enough information to classify.")
    distance_to_goal_m: float | None = None
    goal_angle_degrees: float | None = None
    xg: float | None = Field(default=None, gt=0, lt=1, description="Heuristic xG from location only; null = unavailable.")
    xa_player_id: str | None = Field(default=None, description="xA recipient: linked_passer_id, only when a verified link exists.")
    xa: float | None = Field(default=None, gt=0, lt=1, description="xA credited to xa_player_id (= xg); null when none or unavailable.")


class MomentumEstimate(StrictModel):
    score: float = Field(default=0.0, ge=-100, le=100)
    home_pressure: float = Field(default=0.0, ge=0)
    away_pressure: float = Field(default=0.0, ge=0)
    window_seconds: Literal[300] = 300
    method: Literal["attacking_pressure_linear_v1"] = "attacking_pressure_linear_v1"
    designation: Literal["heuristic_pressure_indicator"] = "heuristic_pressure_indicator"


class WinProbabilityEstimate(StrictModel):
    home_win: float = Field(ge=0, le=1)
    draw: float = Field(ge=0, le=1)
    away_win: float = Field(ge=0, le=1)
    remaining_seconds_estimate: float = Field(ge=0)
    model: Literal["equal_strength_poisson_v1"] = "equal_strength_poisson_v1"
    designation: Literal["heuristic_uncalibrated"] = "heuristic_uncalibrated"


class MatchAnalyticsSnapshot(StrictModel):
    analytics_schema_version: Literal["1.3"] = "1.3"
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
    chance_link_method: Literal["completed_pass_to_shooter"] = "completed_pass_to_shooter"
    big_chance_method: Literal["location_heuristic_v1"] = "location_heuristic_v1"
    xg_model: Literal["location_logistic_v1"] = "location_logistic_v1"
    xa_method: Literal["linked_pass_shot_xg_sum"] = "linked_pass_shot_xg_sum"
    match_xg: float = Field(default=0.0, ge=0, description="Home + away xG (unrounded).")
    unavailable_context: list[str] = Field(default_factory=lambda: list(UNAVAILABLE_CHANCE_CONTEXT))
    chances: list[ChanceRecord] = Field(default_factory=list, description="One record per accepted shot, in sequence order.")
    momentum: MomentumEstimate = Field(default_factory=MomentumEstimate)
    win_probability: WinProbabilityEstimate
