"""Pure scoring rules: facts about one accepted event -> scored signals.

Nothing here keeps state or reads future events. The stateful parts
(momentum hysteresis, probability reference, cooldowns and shot follow-ups)
live in ``detector.py``, which calls these functions.

Scoring model (details and rationale: docs/DATA_CONTRACTS.md):

* A *signal* is one reason a moment may matter (a goal, a chance, a momentum
  shift, ...). Its score is the sum of its counted components, clamped to
  0-100 (goals are additionally floored at the "high" threshold).
* When one event produces several signals, the event's score is the
  **maximum** signal score, not the sum. Secondary signals keep their reason
  codes as evidence but add no points, so correlated signals (a goal and the
  win-probability swing it causes) cannot inflate each other.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.analytics.models import ChanceRecord, WinProbabilityEstimate
from app.importance.models import ImportanceConfig, Outcome, ScoreComponent, TriggerCategory
from app.models.events import GoalEvent, MatchEvent, Score, ShotEvent, SubstitutionEvent, YellowCardEvent
from app.state.models import LiveMatchState, MatchClock

# Tie-break when two signals have the same score: the first listed wins.
CATEGORY_RANK: dict[str, int] = {
    "goal": 0, "match_milestone": 1, "dangerous_chance": 2, "momentum_shift": 3,
    "win_probability_shift": 4, "discipline": 5, "substitution": 6,
}

MILESTONE_CODES = {
    "kickoff": "match_kickoff",
    "halftime": "halftime",
    "second_half_kickoff": "second_half_kickoff",
    "full_time": "full_time",
}


@dataclass(frozen=True)
class Signal:
    """One scored reason why an event may deserve commentary."""

    category: TriggerCategory
    components: tuple[ScoreComponent, ...]
    team_id: str | None = None
    minimum: int = 0  # goals: never below the "high" threshold

    @property
    def score(self) -> int:
        total = sum(component.points for component in self.components if component.counted)
        return max(self.minimum, min(100, total))


def component(code: str, category: str, config: ImportanceConfig, counted: bool = True, points: int | None = None) -> ScoreComponent:
    return ScoreComponent(
        code=code, category=category, counted=counted,
        points=config.points[code] if points is None else points,
    )


# ---------------------------------------------------------------------------
# Small match-context helpers
# ---------------------------------------------------------------------------


def goal_difference_for(team_id: str, score: Score, home_team_id: str) -> int:
    """Goals for minus goals against, from ``team_id``'s point of view."""
    difference = score.home - score.away
    return difference if team_id == home_team_id else -difference


def is_close_game(score: Score, config: ImportanceConfig) -> bool:
    return abs(score.home - score.away) <= config.close_game_margin


def is_late(clock: MatchClock, config: ImportanceConfig) -> bool:
    """Late = second half from ``late_minute`` (first-half added time never counts)."""
    return clock.period == 2 and clock.minute >= config.late_minute


def total_variation(first: WinProbabilityEstimate, second: WinProbabilityEstimate) -> float:
    """Total variation distance: how much probability mass moved between outcomes (0-1)."""
    value = 0.5 * math.fsum((
        abs(first.home_win - second.home_win),
        abs(first.draw - second.draw),
        abs(first.away_win - second.away_win),
    ))
    return min(1.0, value)  # guard the last float bit; the contract says <= 1


def most_likely(probability: WinProbabilityEstimate) -> Outcome | None:
    """The strictly most likely outcome, or None on a tie (e.g. home = away before kickoff)."""
    values = {"home_win": probability.home_win, "draw": probability.draw, "away_win": probability.away_win}
    best = max(values.values())
    leaders = [outcome for outcome, value in values.items() if value == best]
    return leaders[0] if len(leaders) == 1 else None


# ---------------------------------------------------------------------------
# Event signals
# ---------------------------------------------------------------------------


def goal_signal(
    event: GoalEvent, score_before: Score, home_team_id: str, previous_leader: str | None,
    chance: ChanceRecord | None, probability_change: float | None, config: ImportanceConfig,
) -> Signal:
    """Game state comes from the actual scores before and after the goal event."""
    category = "goal"
    team = event.team_id
    before = goal_difference_for(team, score_before, home_team_id)
    after = before + 1
    parts = [component("goal", category, config)]
    if score_before.home == score_before.away == 0:
        parts.append(component("opening_goal", category, config))
    # Exactly one game-state component.
    if after == 0:
        parts.append(component("equaliser", category, config))
    elif after == 1:
        lead_changed = previous_leader is not None and previous_leader != team
        parts.append(component("lead_change" if lead_changed else "go_ahead_goal", category, config))
    elif after == 2:
        parts.append(component("two_goal_lead", category, config))
    elif after > 2:
        parts.append(component("extends_lead", category, config))
    elif after == -1:
        parts.append(component("deficit_reduced_to_one", category, config))
    else:
        parts.append(component("deficit_reduced", category, config))
    # At most one timing component.
    if event.period == 2 and event.minute >= config.very_late_minute:
        parts.append(component("very_late_goal", category, config))
    elif event.period == 2 and event.minute >= config.late_minute:
        parts.append(component("late_goal", category, config))
    elif event.period == 1 and event.minute >= 45:
        parts.append(component("first_half_added_time_goal", category, config))
    # "Potential" only: the result is not known until full time.
    if after == 1 and event.period == 2 and event.minute >= config.potential_winner_minute:
        parts.append(component("potential_winning_goal", category, config))
    if probability_change is not None and probability_change >= config.probability_swing_threshold:
        parts.append(component("win_probability_swing", category, config))
    if chance is not None and chance.big_chance:
        parts.append(component("big_chance_scored", category, config))
    if chance is not None and chance.xg is not None and chance.xg < config.low_xg_goal_threshold:
        parts.append(component("low_xg_goal", category, config))
    return Signal(category, tuple(parts), team_id=team, minimum=config.high_min)


def chance_signal(
    shot: ShotEvent, chance: ChanceRecord | None, score_before: Score, config: ImportanceConfig,
    followup_missing: bool = False,
) -> Signal:
    """One shot = one opportunity. A later save or goal never adds a second chance.

    xG and the big-chance flag both come from shot location, so they are
    alternative measures of the same quality: only the larger one counts.
    """
    category = "dangerous_chance"
    parts = [component("shot_attempt", category, config)]
    xg = chance.xg if chance is not None else None
    big = chance.big_chance if chance is not None else None
    quality: list[ScoreComponent] = []
    if xg is not None:
        xg_points = min(config.xg_points_cap, round(xg * config.xg_points_per_unit))
        quality.append(component("chance_quality_xg", category, config, points=xg_points))
    if big:
        quality.append(component("big_chance", category, config))
    if quality:
        best = max(quality, key=lambda part: part.points)  # first wins a tie: xG
        parts.extend(part if part is best else part.model_copy(update={"counted": False}) for part in quality)
    if xg is None:
        parts.append(component("xg_unavailable", category, config))
    elif xg >= config.high_xg_threshold:
        parts.append(component("high_xg_chance", category, config))
    outcome = shot.details.outcome
    if outcome == "saved":
        parts.append(component("shot_saved", category, config))
    elif outcome in ("missed", "blocked") and big:
        parts.append(component("big_chance_missed", category, config))
    if is_late(event_clock(shot), config) and is_close_game(score_before, config):
        parts.append(component("late_chance_close_game", category, config))
    if followup_missing:
        parts.append(component("followup_not_received", category, config))
    return Signal(category, tuple(parts), team_id=shot.team_id)


def card_signal(event: YellowCardEvent, score_before: Score, config: ImportanceConfig) -> Signal:
    """A routine booking is medium at most; contract 1.0 has no second yellows or reds."""
    category = "discipline"
    parts = [component("yellow_card", category, config)]
    if is_late(event_clock(event), config) and is_close_game(score_before, config):
        parts.append(component("late_card_close_game", category, config))
    return Signal(category, tuple(parts), team_id=event.team_id)


def substitution_signal(event: SubstitutionEvent, state_before: LiveMatchState, config: ImportanceConfig) -> Signal:
    """Facts about the player leaving only; no claim about the manager's intention."""
    category = "substitution"
    player_out = event.details.player_out_id
    parts = [component("substitution", category, config)]
    involved = any(goal.scorer_id == player_out or goal.assist_player_id == player_out for goal in state_before.goals)
    if involved:
        parts.append(component("goal_involved_player_substituted", category, config))
    player = state_before.players.get(player_out)
    if player is not None and player.yellow_cards > 0:
        parts.append(component("booked_player_substituted", category, config))
    return Signal(category, tuple(parts), team_id=event.team_id)


def milestone_signal(event: MatchEvent, config: ImportanceConfig) -> Signal | None:
    code = MILESTONE_CODES.get(event.event_type)
    if code is None:
        return None
    team = event.team_id if event.event_type in ("kickoff", "second_half_kickoff") else None
    return Signal("match_milestone", (component(code, "match_milestone", config),), team_id=team)


def momentum_signal(team_id: str, swing: bool, quiet: bool, strong: bool, config: ImportanceConfig) -> Signal:
    category = "momentum_shift"
    parts = [component("momentum_shift", category, config)]
    if swing:
        parts.append(component("pressure_swing", category, config))
    elif quiet:
        parts.append(component("pressure_after_quiet_spell", category, config))
    if strong:
        parts.append(component("strong_pressure", category, config))
    return Signal(category, tuple(parts), team_id=team_id)


def probability_signal(most_likely_changed: bool, config: ImportanceConfig) -> Signal:
    category = "win_probability_shift"
    parts = [component("win_probability_shift", category, config)]
    if most_likely_changed:
        parts.append(component("most_likely_outcome_changed", category, config))
    return Signal(category, tuple(parts), team_id=None)


# ---------------------------------------------------------------------------
# Consolidation
# ---------------------------------------------------------------------------


def is_mandatory(signal: Signal) -> bool:
    """Goals and full time are always emitted and bypass cooldowns."""
    return signal.category == "goal" or any(part.code == "full_time" for part in signal.components)


def combine(signals: list[Signal]) -> tuple[Signal, list[ScoreComponent]]:
    """Primary signal = a goal or full time if present, else the highest score (ties: CATEGORY_RANK).

    Forcing goals first means a high-xG chance signal can never relabel its own
    goal as a "chance"; the chance stays as uncounted evidence under the goal.
    Every other signal becomes uncounted evidence.

    Returns the primary signal and the full breakdown: primary components
    first, then each secondary signal's components with ``counted=False``.
    A reason code appears at most once.
    """
    mandatory = [signal for signal in signals if is_mandatory(signal)]
    if mandatory:
        primary = min(mandatory, key=lambda signal: CATEGORY_RANK[signal.category])
    else:
        primary = min(signals, key=lambda signal: (-signal.score, CATEGORY_RANK[signal.category]))
    breakdown = list(primary.components)
    seen = {part.code for part in breakdown}
    for signal in signals:
        if signal is primary:
            continue
        for part in signal.components:
            if part.code not in seen:
                seen.add(part.code)
                breakdown.append(part.model_copy(update={"counted": False}))
    return primary, breakdown


def event_clock(event: MatchEvent) -> MatchClock:
    return MatchClock(period=event.period, minute=event.minute, second=event.second)
