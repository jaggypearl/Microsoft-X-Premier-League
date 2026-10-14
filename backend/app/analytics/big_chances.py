"""Phase 3B big-chance heuristic: shot LOCATION only, never the shot's result.

A big chance is a high-quality scoring opportunity. Event contract 1.0 records
where a shot was taken but not how (body part, set piece, pressure, keeper
position), so this is a transparent, simulated heuristic, not an official
Premier League/Opta statistic. It is deliberately separate from the future xG
model (Phase 3C): no probabilities, just two documented geometric thresholds.
"""

import math
from typing import NamedTuple

from app.models.events import Coordinates

# Event coordinates are percentages of pitch length/width (x = 100 is the
# opponent's goal line, y = 50 the centre). Converting them to metres needs an
# ASSUMED pitch size; 105 x 68 m is the common recommended size.
PITCH_LENGTH_M = 105.0
PITCH_WIDTH_M = 68.0
GOAL_WIDTH_M = 7.32

# Rule: close to goal AND a wide view of the goal mouth.
MAX_DISTANCE_M = 11.0           # the penalty-spot distance
MIN_GOAL_ANGLE_DEGREES = 30.0   # the penalty spot itself sees ~36.8 degrees


class BigChanceAssessment(NamedTuple):
    big_chance: bool | None              # None = not enough information
    distance_to_goal_m: float | None
    goal_angle_degrees: float | None


def shot_geometry(coordinates: Coordinates) -> tuple[float, float]:
    """Distance (m) to the goal centre and the angle (degrees) between the posts.

    Rounded to two decimals; the rounded values are the ones classified and
    published, so anyone can re-check a decision from the output alone.
    """
    along = (100 - coordinates.x) / 100 * PITCH_LENGTH_M   # metres in front of the goal line
    across = (coordinates.y - 50) / 100 * PITCH_WIDTH_M    # metres from the centre line of the goal
    distance = math.hypot(along, across)
    half_goal = GOAL_WIDTH_M / 2
    # Directions to each post; the difference is the visible goal-mouth angle.
    angle = abs(math.atan2(across + half_goal, along) - math.atan2(across - half_goal, along))
    return round(distance, 2), round(math.degrees(angle), 2)


def classify_big_chance(coordinates: Coordinates | None) -> BigChanceAssessment:
    """Classify a shot from its location; unknown (None) without one."""
    if coordinates is None:
        return BigChanceAssessment(None, None, None)
    distance, angle = shot_geometry(coordinates)
    return BigChanceAssessment(distance <= MAX_DISTANCE_M and angle >= MIN_GOAL_ANGLE_DEGREES, distance, angle)
