"""Shot geometry shared by the big-chance heuristic (3B) and the xG model (3C).

Event coordinates are percentages of pitch length/width in the shooting team's
frame (x = 100 is the opponent's goal line, y = 50 the centre). Converting them
to metres needs an ASSUMED pitch size; 105 x 68 m is the common recommended size.
"""

import math

from app.models.events import Coordinates

PITCH_LENGTH_M = 105.0
PITCH_WIDTH_M = 68.0
GOAL_WIDTH_M = 7.32


def measure_shot(coordinates: Coordinates) -> tuple[float, float]:
    """Unrounded distance (m) to the goal centre and goal-mouth angle (radians).

    The angle is the one between the directions to the two posts: pi on the
    goal line between the posts, 0 on the goal line outside them. Contract
    coordinates are bounded (0-100), so both values are always finite.
    """
    along = (100 - coordinates.x) / 100 * PITCH_LENGTH_M   # metres in front of the goal line (>= 0)
    across = (coordinates.y - 50) / 100 * PITCH_WIDTH_M    # metres from the centre line of the goal
    half_goal = GOAL_WIDTH_M / 2
    angle = abs(math.atan2(across + half_goal, along) - math.atan2(across - half_goal, along))
    return math.hypot(along, across), angle


def shot_geometry(coordinates: Coordinates) -> tuple[float, float]:
    """Distance (m) and angle (degrees) rounded to two decimals, as published by 3B."""
    distance, angle = measure_shot(coordinates)
    return round(distance, 2), round(math.degrees(angle), 2)
