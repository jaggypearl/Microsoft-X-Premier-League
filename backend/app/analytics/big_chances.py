"""Phase 3B big-chance heuristic: shot LOCATION only, never the shot's result.

A big chance is a high-quality scoring opportunity. Event contract 1.0 records
where a shot was taken but not how (body part, set piece, pressure, keeper
position), so this is a transparent, simulated heuristic, not an official
Premier League/Opta statistic. It is deliberately separate from the xG model
(Phase 3C): no probabilities, just two documented geometric thresholds. Both
share the geometry in ``app.analytics.geometry`` (pitch size assumptions there).
"""

from typing import NamedTuple

from app.analytics.geometry import GOAL_WIDTH_M, PITCH_LENGTH_M, PITCH_WIDTH_M, shot_geometry  # noqa: F401 (re-exported)
from app.models.events import Coordinates

# Rule: close to goal AND a wide view of the goal mouth.
MAX_DISTANCE_M = 11.0           # the penalty-spot distance
MIN_GOAL_ANGLE_DEGREES = 30.0   # the penalty spot itself sees ~36.8 degrees


class BigChanceAssessment(NamedTuple):
    big_chance: bool | None              # None = not enough information
    distance_to_goal_m: float | None
    goal_angle_degrees: float | None


def classify_big_chance(coordinates: Coordinates | None) -> BigChanceAssessment:
    """Classify a shot from its location; unknown (None) without one.

    The rounded published values are the ones compared, so anyone can re-check
    a decision from the output alone.
    """
    if coordinates is None:
        return BigChanceAssessment(None, None, None)
    distance, angle = shot_geometry(coordinates)
    return BigChanceAssessment(distance <= MAX_DISTANCE_M and angle >= MIN_GOAL_ANGLE_DEGREES, distance, angle)
