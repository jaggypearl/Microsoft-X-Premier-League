"""Commentary-trigger contract (trigger schema 1.0) and detector configuration.

The detector (``detector.py``) reads one accepted event at a time together
with the authoritative state and analytics snapshots taken immediately before
and after it (``EventBoundary``). It publishes:

* ``ImportanceEvaluation`` - one per processed event: score, level, reasons
  and what was decided (emitted, below threshold, suppressed, ...).
* ``CommentaryTrigger``    - only for evaluations that should be commented on.
  Structured facts only; there is never generated commentary text in here.

Field documentation: docs/DATA_CONTRACTS.md, section "Commentary triggers".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.analytics.models import (
    ChanceCreation, MatchAnalyticsSnapshot, MomentumEstimate, WinProbabilityEstimate,
)
from app.models.common import StrictModel
from app.models.events import MatchEvent, Score
from app.state.models import LiveMatchState, MatchClock, MatchStatus

TRIGGER_SCHEMA_VERSION = "1.0"
DETECTOR_VERSION = "importance_rules_v1"

ImportanceLevel = Literal["low", "medium", "high", "critical"]
# Lower number = more urgent. Lets a future delivery queue sort triggers simply.
PRIORITY_BY_LEVEL: dict[str, int] = {"critical": 1, "high": 2, "medium": 3, "low": 4}

TriggerCategory = Literal[
    "goal",
    "dangerous_chance",
    "momentum_shift",
    "win_probability_shift",
    "discipline",
    "substitution",
    "match_milestone",
]

ReasonCode = Literal[
    # Goals
    "goal", "opening_goal", "equaliser", "go_ahead_goal", "lead_change",
    "deficit_reduced_to_one", "deficit_reduced", "two_goal_lead", "extends_lead",
    "late_goal", "very_late_goal", "first_half_added_time_goal",
    "potential_winning_goal", "win_probability_swing", "big_chance_scored", "low_xg_goal",
    # Chances (one shot = one opportunity; its save/goal never adds another)
    "shot_attempt", "chance_quality_xg", "big_chance", "high_xg_chance",
    "shot_saved", "big_chance_missed", "late_chance_close_game",
    "xg_unavailable", "followup_not_received",
    # Momentum (recent attacking pressure)
    "momentum_shift", "pressure_swing", "pressure_after_quiet_spell", "strong_pressure",
    # Win probability (one distribution, one alert)
    "win_probability_shift", "most_likely_outcome_changed",
    # Discipline and substitutions
    "yellow_card", "late_card_close_game",
    "substitution", "goal_involved_player_substituted", "booked_player_substituted",
    # Milestones
    "match_kickoff", "halftime", "second_half_kickoff", "full_time",
]

# Points per reason code (illustrative, hand-chosen, documented in
# DATA_CONTRACTS.md). "chance_quality_xg" is not here: it is computed from the
# shot's xG (see ImportanceConfig.xg_points_per_unit / xg_points_cap).
DEFAULT_POINTS: dict[str, int] = {
    "goal": 55, "opening_goal": 0, "equaliser": 20, "go_ahead_goal": 20, "lead_change": 25,
    "deficit_reduced_to_one": 10, "deficit_reduced": 0, "two_goal_lead": 5, "extends_lead": 0,
    "late_goal": 10, "very_late_goal": 15, "first_half_added_time_goal": 5,
    "potential_winning_goal": 0, "win_probability_swing": 0, "big_chance_scored": 0, "low_xg_goal": 0,
    "shot_attempt": 10, "big_chance": 40, "high_xg_chance": 0,
    "shot_saved": 10, "big_chance_missed": 10, "late_chance_close_game": 10,
    "xg_unavailable": 0, "followup_not_received": 0,
    "momentum_shift": 50, "pressure_swing": 10, "pressure_after_quiet_spell": 5, "strong_pressure": 5,
    "win_probability_shift": 50, "most_likely_outcome_changed": 5,
    "yellow_card": 30, "late_card_close_game": 10,
    "substitution": 20, "goal_involved_player_substituted": 10, "booked_player_substituted": 5,
    "match_kickoff": 50, "halftime": 55, "second_half_kickoff": 35, "full_time": 80,
}

Decision = Literal[
    "emitted",                     # a CommentaryTrigger was published
    "below_threshold",             # scored, but under the emit threshold
    "suppressed_cooldown",         # would be emitted, but its category is cooling down
    "deferred_awaiting_followup",  # goal/saved shot held for its goal/save event (exactly one event)
    "no_signal",                   # routine event: nothing worth scoring
]

Outcome = Literal["home_win", "draw", "away_win"]

PlayerRole = Literal[
    "scorer", "assister", "shooter", "chance_creator", "goalkeeper", "blocker",
    "booked_player", "fouled_player", "player_on", "player_off", "kickoff_taker",
]

# Machine-readable reminders for the future AI layer about what each number is.
CaveatCode = Literal[
    "synthetic_match_data",                        # every event is simulated, not real football
    "xg_heuristic_uncalibrated",                   # location_logistic_v1
    "big_chance_location_heuristic",               # location_heuristic_v1, not Opta
    "momentum_recent_pressure_indicator",          # not tactical dominance or a probability
    "win_probability_equal_strength_uncalibrated", # equal_strength_poisson_v1
    "possession_clock_estimate",                   # elapsed_clock_last_known_team
]


class ImportanceConfig(StrictModel):
    """Every threshold, weight and cooldown in one place. Defaults are illustrative, not calibrated."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Level tiers: low < medium_min <= medium < high_min <= high < critical_min <= critical.
    medium_min: int = Field(default=25, ge=1, le=100)
    high_min: int = Field(default=50, ge=1, le=100)
    critical_min: int = Field(default=75, ge=1, le=100)
    emit_threshold: int = Field(default=50, ge=0, le=100, description="Minimum score for a trigger (goals and full time always emit).")
    # Match context (second-half elapsed minutes; first-half added time is never "late").
    late_minute: int = Field(default=80, ge=45, le=130)
    very_late_minute: int = Field(default=88, ge=45, le=130)
    potential_winner_minute: int = Field(default=85, ge=45, le=130)
    close_game_margin: int = Field(default=1, ge=0, description="|goal difference| <= this counts as a close game.")
    # Chance quality.
    xg_points_per_unit: int = Field(default=100, ge=0, description="chance_quality_xg = round(xG * this), capped.")
    xg_points_cap: int = Field(default=55, ge=0, le=100)
    high_xg_threshold: float = Field(default=0.25, gt=0, lt=1)
    low_xg_goal_threshold: float = Field(default=0.05, gt=0, lt=1)
    # Win probability (total variation distance between two distributions).
    probability_swing_threshold: float = Field(default=0.10, gt=0, le=1)
    probability_drift_threshold: float = Field(default=0.20, gt=0, le=1)
    # Momentum hysteresis.
    momentum_enter_score: float = Field(default=40.0, gt=0, le=100)
    momentum_exit_score: float = Field(default=20.0, ge=0, le=100)
    momentum_min_leader_pressure: float = Field(
        default=6.0, ge=0,
        description="One action weighs < 6 (1 + on_target + 4*xG with xG < 1), so 6.0 needs at least two actions.",
    )
    momentum_strong_score: float = Field(default=55.0, gt=0, le=100)
    momentum_swing_window_seconds: int = Field(default=300, ge=0)
    momentum_quiet_seconds: int = Field(default=600, ge=0)
    # Recurring alerts only; goals, full time and critical evaluations bypass cooldowns.
    cooldown_seconds: dict[str, int] = Field(
        default_factory=lambda: {"momentum_shift": 300, "win_probability_shift": 600},
    )
    max_suppressed_notes: int = Field(default=5, ge=0)
    points: dict[str, int] = Field(default_factory=lambda: dict(DEFAULT_POINTS))

    @model_validator(mode="after")
    def check_consistency(self):
        if not self.medium_min < self.high_min < self.critical_min:
            raise ValueError("level thresholds must satisfy medium_min < high_min < critical_min")
        if self.momentum_exit_score >= self.momentum_enter_score:
            raise ValueError("momentum_exit_score must be below momentum_enter_score (hysteresis)")
        if not self.late_minute <= self.very_late_minute:
            raise ValueError("late_minute must not exceed very_late_minute")
        unknown_categories = set(self.cooldown_seconds) - {"momentum_shift", "win_probability_shift"}
        if unknown_categories:
            raise ValueError(f"cooldowns apply only to momentum_shift/win_probability_shift, not {sorted(unknown_categories)}")
        return self

    @field_validator("points")
    @classmethod
    def merge_points(cls, points: dict[str, int]) -> dict[str, int]:
        """A partial override keeps the default points for every other reason code."""
        unknown = set(points) - set(DEFAULT_POINTS)
        if unknown:
            raise ValueError(f"unknown reason codes in points: {sorted(unknown)}")
        if any(not 0 <= value <= 100 for value in points.values()):
            raise ValueError("points must be between 0 and 100")
        return {**DEFAULT_POINTS, **points}

    def level(self, score: int) -> ImportanceLevel:
        if score >= self.critical_min:
            return "critical"
        if score >= self.high_min:
            return "high"
        if score >= self.medium_min:
            return "medium"
        return "low"


# ---------------------------------------------------------------------------
# Detector input
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EventBoundary:
    """One accepted event with the snapshots taken immediately before and after it.

    The detector only reads these objects. ``analytics_before``/``analytics_after``
    may both be ``None`` (state-only mode): goals, cards, substitutions and
    milestones still work; chance quality, momentum and probability do not.
    """

    event: MatchEvent
    state_before: LiveMatchState
    state_after: LiveMatchState
    analytics_before: MatchAnalyticsSnapshot | None
    analytics_after: MatchAnalyticsSnapshot | None


# ---------------------------------------------------------------------------
# Trigger contract
# ---------------------------------------------------------------------------


class ScoreComponent(StrictModel):
    """One line of the score breakdown. Counted components of the primary signal add up to the score."""

    code: ReasonCode
    points: int = Field(ge=0, le=100)
    category: TriggerCategory
    counted: bool = Field(description="False for secondary signals and the weaker of two correlated quality measures.")


class PlayerReference(StrictModel):
    player_id: str
    team_id: str
    name: str = Field(description="Display name from the match squads.")
    role: PlayerRole


class ChanceFacts(StrictModel):
    """The shot behind a goal or chance trigger, copied from the Phase 3B/3C chance record."""

    shot_event_id: str
    team_id: str
    shooter_id: str
    outcome: Literal["goal", "saved", "missed", "blocked"]
    on_target: bool
    blocked_by_player_id: str | None
    xg: float | None = Field(description="Heuristic xG; null = unavailable (never 0).")
    xg_model: Literal["location_logistic_v1"] | None
    big_chance: bool | None = Field(description="null = not classified.")
    big_chance_method: Literal["location_heuristic_v1"] | None
    distance_to_goal_m: float | None
    goal_angle_degrees: float | None
    creation: ChanceCreation | None = Field(description="null when no chance record was available.")
    creator_id: str | None
    linked_pass_event_id: str | None
    save_event_id: str | None = None
    save_result: Literal["caught", "parried"] | None = None
    goal_event_id: str | None = None


class ProbabilityChange(StrictModel):
    """The home/draw/away distribution across the trigger's boundary, treated as one object."""

    before: WinProbabilityEstimate
    after: WinProbabilityEstimate
    total_variation_distance: float = Field(ge=0, le=1, description="0.5 * sum |after - before| over the three outcomes.")
    most_likely_before: Outcome | None = Field(description="Strictly most likely outcome; null on a tie.")
    most_likely_after: Outcome | None
    # Only for win_probability_shift (cumulative drift) evidence:
    reference: WinProbabilityEstimate | None = None
    reference_event_id: str | None = Field(default=None, description="Where the reference was taken; null = before kickoff.")
    drift_from_reference: float | None = Field(default=None, ge=0, le=1)


class MomentumChange(StrictModel):
    before: MomentumEstimate
    after: MomentumEstimate
    pressure_team_id_before: str | None = Field(description="Team in a sustained-pressure state before; null = balanced.")
    pressure_team_id_after: str | None
    previous_pressure_team_id: str | None = Field(default=None, description="For a swing: the team that held pressure before.")
    quiet_seconds_before: int | None = Field(default=None, ge=0, description="Balanced match-clock seconds before entering pressure.")


class TeamSummary(StrictModel):
    """Selected Phase 3 team statistics at the trigger (halftime / full time)."""

    team_id: str
    name: str
    side: Literal["home", "away"]
    goals: int = Field(ge=0)
    shots: int = Field(ge=0)
    shots_on_target: int = Field(ge=0)
    big_chances: int = Field(ge=0)
    xg: float = Field(ge=0)
    yellow_cards: int = Field(ge=0)
    substitutions_made: int = Field(ge=0)
    possession_estimate_percentage: float | None


class SupportingFacts(StrictModel):
    """Evidence a fact-checker can compare commentary against. Every value comes from accepted events or snapshots."""

    status_after: MatchStatus
    score_before: Score
    score_after: Score
    players: list[PlayerReference] = Field(default_factory=list)
    chance: ChanceFacts | None = None
    win_probability: ProbabilityChange | None = Field(default=None, description="null only without analytics.")
    momentum: MomentumChange | None = Field(default=None, description="null only without analytics.")
    team_summaries: list[TeamSummary] = Field(default_factory=list)
    final_result: Outcome | None = Field(default=None, description="Full time only.")
    decisive_goal_event_id: str | None = Field(
        default=None, description="Full time only: the winner's goal that gave them the lead for the last time.",
    )


class SuppressedNote(StrictModel):
    """A cooldown-suppressed evaluation, preserved on the next emitted trigger."""

    source_event_id: str
    source_sequence: int = Field(ge=1)
    category: TriggerCategory
    importance_score: int = Field(ge=0, le=100)
    reason_codes: list[ReasonCode]


class CommentaryTrigger(StrictModel):
    """A match moment that deserves commentary. Structured facts only, no prose."""

    trigger_schema_version: Literal["1.0"] = TRIGGER_SCHEMA_VERSION
    detector_version: Literal["importance_rules_v1"] = DETECTOR_VERSION
    trigger_id: str = Field(description="<match_id>_trg<source sequence, 4 digits>; deterministic.")
    match_id: str
    data_origin: Literal["synthetic"]
    category: TriggerCategory
    importance_score: int = Field(ge=0, le=100)
    importance_level: ImportanceLevel
    priority: int = Field(ge=1, le=4, description="1 = critical ... 4 = low.")
    team_id: str | None = Field(description="Team the moment is about; null for match-wide moments.")
    source_event_id: str
    source_sequence: int = Field(ge=1)
    source_event_type: str
    source_clock: MatchClock
    detected_at_event_id: str = Field(description="Accepted event whose processing emitted this trigger.")
    detected_at_sequence: int = Field(ge=1)
    detected_at_clock: MatchClock
    reason_codes: list[ReasonCode] = Field(description="Primary signal first, then secondary signals.")
    score_breakdown: list[ScoreComponent]
    related_event_ids: list[str] = Field(default_factory=list)
    supporting_facts: SupportingFacts
    caveats: list[CaveatCode]
    suppressed_since_previous: list[SuppressedNote] = Field(default_factory=list)


class ImportanceEvaluation(StrictModel):
    """What the detector decided for one source event (emitted or not)."""

    source_event_id: str
    source_sequence: int = Field(ge=1)
    source_event_type: str
    source_clock: MatchClock
    detected_at_sequence: int = Field(ge=1)
    category: TriggerCategory | None
    importance_score: int = Field(ge=0, le=100)
    importance_level: ImportanceLevel
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    score_breakdown: list[ScoreComponent] = Field(default_factory=list)
    related_event_ids: list[str] = Field(default_factory=list)
    decision: Decision
    should_comment: bool
    trigger_id: str | None = None


class DetectionResult(StrictModel):
    """Output of one ``ImportanceDetector.process`` (or ``finish``) call."""

    duplicate: bool = Field(default=False, description="The boundary's event was already processed; nothing changed.")
    evaluations: list[ImportanceEvaluation] = Field(default_factory=list)
    triggers: list[CommentaryTrigger] = Field(default_factory=list)
