"""Simulation parameters.

IMPORTANT: every number in this file is an INVENTED, ILLUSTRATIVE value chosen
so that generated matches look broadly plausible (roughly 2-4 goals, ~20-30
shots, ~20 fouls). None of them is fitted to real Premier League data, and none
describes a real club or player. Changing them changes the "feel" of the
simulation, not any real-world fact.
"""

from __future__ import annotations

from app.models.roster import Position

SIMULATOR_VERSION = "1.0.0"
SEASON = "2026/27"
COMPETITION = "Premier League (synthetic fixture)"

# --- Match structure -------------------------------------------------------
PERIOD_LENGTH_SECONDS = 45 * 60
FIRST_HALF_ADDED_MINUTES_CHOICES = [1, 2, 2, 3, 3, 4]
SECOND_HALF_ADDED_MINUTES_CHOICES = [3, 4, 4, 5, 5, 6, 7]

# --- Squad selection -------------------------------------------------------
BENCH_SIZE = 9  # Premier League match squads name up to 9 substitutes.
MAX_SUBSTITUTIONS = 5
MAX_IN_PLAY_SUB_WINDOWS = 3  # Half-time changes do not use a window.
# 25-man-squad players are favoured over Under-21 players when picking squads.
REGISTRATION_SELECTION_WEIGHT = {"squad_25": 4.0, "u21": 1.0}
# How many substitutions a team plans to make (weights for 2, 3, 4, 5).
SUBSTITUTION_COUNT_WEIGHTS = {2: 1, 3: 3, 4: 4, 5: 4}
HALFTIME_SUBSTITUTION_PROBABILITY = 0.25
SUBSTITUTION_MINUTE_RANGE = (55, 85)
# Who gets taken off (booked players are more likely to be replaced).
SUB_OFF_POSITION_WEIGHT = {Position.DEF: 0.8, Position.MID: 1.3, Position.FWD: 1.5}
SUB_OFF_BOOKED_MULTIPLIER = 1.8

# --- Pitch zones (x in the attacking team's frame, 0-100) ------------------
DEFENSIVE_THIRD_END = 35.0
ATTACKING_THIRD_START = 70.0

# --- Defensive actions, checked before each on-ball action -----------------
TACKLE_ATTEMPT_PROBABILITY = 0.055
TACKLE_WIN_PROBABILITY = 0.6
FOUL_PROBABILITY = 0.027
YELLOW_CARD_PER_FOUL_PROBABILITY = 0.17

# Which defenders get involved, by zone *in the defending team's own frame*.
DEFENDER_WEIGHTS_BY_ZONE = {
    "defensive": {Position.GK: 0.0, Position.DEF: 3.0, Position.MID: 1.5, Position.FWD: 0.3},
    "middle": {Position.GK: 0.0, Position.DEF: 1.2, Position.MID: 3.0, Position.FWD: 0.8},
    "attacking": {Position.GK: 0.0, Position.DEF: 0.3, Position.MID: 1.5, Position.FWD: 2.0},
}

# --- Passing ---------------------------------------------------------------
PASS_COMPLETION_BY_ZONE = {"defensive": 0.90, "middle": 0.84, "attacking": 0.70}
# Recipient weights by zone (attacking team's frame): midfielders see the most
# of the ball, forwards receive more in the final third.
RECIPIENT_WEIGHTS_BY_ZONE = {
    "defensive": {Position.GK: 0.3, Position.DEF: 3.0, Position.MID: 3.0, Position.FWD: 0.7},
    "middle": {Position.GK: 0.05, Position.DEF: 1.5, Position.MID: 3.5, Position.FWD: 1.5},
    "attacking": {Position.GK: 0.0, Position.DEF: 0.8, Position.MID: 3.0, Position.FWD: 3.0},
}
PASS_FORWARD_MEAN = 6.0  # Mean change in x per pass.
PASS_FORWARD_SD = 12.0
GOALKEEPER_PASS_RANGE = (25.0, 45.0)  # Goalkeepers mostly play longer passes.
MIN_PASS_END_X = 3.0  # Back passes do not end on the team's own goal line.
MAX_PASS_END_X = 95.0  # Passes do not end on the opponent's goal line.
TOUCHLINE_MARGIN = 3.0  # Passes end at least this far inside the touchlines.
ATTACKING_WIDTH_SQUEEZE = 0.8  # In the final third, play is pulled towards the centre.
INTERCEPTION_SHARE_OF_INCOMPLETE = 0.7  # Remainder go out of play.

# --- Shooting --------------------------------------------------------------
# Base chance that the player on the ball shoots instead of passing.
SHOT_PROBABILITY_BY_X = [(88.0, 0.42), (80.0, 0.21), (70.0, 0.08), (60.0, 0.01)]
SHOOTER_POSITION_MULTIPLIER = {Position.GK: 0.0, Position.DEF: 0.35, Position.MID: 0.8, Position.FWD: 1.6}
WIDE_SHOT_Y_OFFSET = 25.0  # |y - 50| beyond this counts as a tight angle.
WIDE_SHOT_MULTIPLIER = 0.25
NO_SHOT_X = 97.0  # No shots from (almost) on the goal line...
NO_SHOT_Y_OFFSET = 40.0  # ...or from (almost) on the touchline.
SHOT_BLOCK_PROBABILITY = 0.24
SHOT_ON_TARGET_BASE = 0.46  # Reduced with distance from goal.
SHOT_ON_TARGET_DISTANCE_PENALTY = 0.006
GOAL_GIVEN_ON_TARGET_BASE = 0.68  # Reduced with distance from goal.
GOAL_GIVEN_ON_TARGET_DISTANCE_PENALTY = 0.018
SAVE_CAUGHT_PROBABILITY = 0.6  # Otherwise the save is parried.
DEFENDING_TEAM_WINS_LOOSE_BALL = 0.6

# --- Default home advantage (multiplier on home shooting/scoring chances) --
DEFAULT_HOME_ADVANTAGE = 1.05

# --- Clock: seconds consumed by each kind of action ------------------------
SECONDS_BEFORE_ACTION = (1, 4)
SECONDS_PASS = (2, 5)
SECONDS_TACKLE = (1, 3)
SECONDS_FREE_KICK_RESTART = (15, 40)
SECONDS_THROW_IN = (8, 20)
SECONDS_GOAL_KICK = (15, 30)
SECONDS_GOAL_CELEBRATION = (45, 80)
SECONDS_SUBSTITUTION = (20, 40)
