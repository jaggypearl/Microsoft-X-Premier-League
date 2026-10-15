"""Equal-strength independent Poisson baseline; illustrative, uncalibrated."""

import math
from functools import lru_cache

from app.analytics.models import WinProbabilityEstimate
from app.state.models import LiveMatchState

GOALS_PER_TEAM_PER_90 = 1.35
LIVE_REMAINING_FLOOR_SECONDS = 60
TAIL_TOLERANCE = 1e-14


def remaining_seconds(state: LiveMatchState) -> int:
    """No future metadata. Added-time announcements do not exist in contract 1.0."""
    if state.status == "full_time":
        return 0
    if state.status == "not_started":
        return 5400
    if state.status == "halftime":
        return 2700
    now = state.clock.minute * 60 + state.clock.second
    if state.clock.period == 1:
        return max(2700 - now, 0) + 2700
    return max(5400 - now, LIVE_REMAINING_FLOOR_SECONDS)


def poisson_probabilities(mean: float) -> tuple[float, ...]:
    """Bounded model domain prevents exp underflow; tail bound avoids fixed cutoff.

    Once successive ratios are below 1, the omitted tail is bounded by the
    next term's geometric series. Each marginal discards at most 1e-14.
    """
    if not math.isfinite(mean) or not 0 <= mean <= GOALS_PER_TEAM_PER_90:
        raise ValueError("mean must be finite and within the V1 model range [0, 1.35]")
    values = [math.exp(-mean)]
    while True:
        next_term = values[-1] * mean / len(values)
        ratio_bound = mean / (len(values) + 1)
        if ratio_bound < 1 and next_term / (1 - ratio_bound) <= TAIL_TOLERANCE:
            return tuple(values)
        values.append(next_term)


@lru_cache(maxsize=512)
def outcome_probabilities(score_difference: int, seconds: int) -> tuple[float, float, float]:
    """Enumerate remaining goals, then normalize retained joint probability mass."""
    if not 0 <= seconds <= 5400:
        raise ValueError("remaining seconds must be within [0, 5400]")
    if seconds == 0:
        return (float(score_difference > 0), float(score_difference == 0), float(score_difference < 0))
    marginal = poisson_probabilities(GOALS_PER_TEAM_PER_90 * seconds / 5400)
    outcomes: list[list[float]] = [[], [], []]
    for home_goals, home_p in enumerate(marginal):
        for away_goals, away_p in enumerate(marginal):
            difference = score_difference + home_goals - away_goals
            index = 0 if difference > 0 else 1 if difference == 0 else 2
            outcomes[index].append(home_p * away_p)
    totals = [math.fsum(values) for values in outcomes]
    mass = math.fsum(totals)
    return tuple(value / mass for value in totals)


def estimate_win_probability(state: LiveMatchState) -> WinProbabilityEstimate:
    seconds = remaining_seconds(state)
    home, draw, away = outcome_probabilities(state.score.home - state.score.away, seconds)
    return WinProbabilityEstimate(
        home_win=home, draw=draw, away_win=away, remaining_seconds_estimate=seconds,
    )
