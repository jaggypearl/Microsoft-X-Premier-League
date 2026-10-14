"""Phase 3C expected goals (xG) and expected assists (xA).

xG model ``location_logistic_v1`` (illustrative baseline, NOT trained or calibrated):

    z  = INTERCEPT + DISTANCE_COEFFICIENT * distance_m + ANGLE_COEFFICIENT * angle_radians
    xG = 1 / (1 + exp(-z))

``distance_m`` and ``angle_radians`` come unrounded from ``app.analytics.geometry``.
Only the shot's location is used. Its outcome (goal/saved/missed/blocked) is
never an input, so a goal does not get xG = 1 and a later goal/save event cannot
change a shot's xG. A shot without a location has xG ``None`` (unavailable).

xA (``linked_pass_shot_xg_sum``): the xG of each shot with a verified pass->shot
link (Phase 3B ``linked_pass_event_id``) is credited, once, when the shot is
accepted, to that pass's player, whether or not the shot scores and whether or
not an assist is recorded. Recorded assists without a linked pass, unknown
creators and shots with no creating pass carry no xA.

Totals are not kept as running sums: ``calculate_expected_totals`` derives them
from the shot records when a snapshot is published, so each shot's xG is
counted exactly once by construction. Definitions: docs/DATA_CONTRACTS.md.
"""

import math
from collections import defaultdict

from app.analytics.geometry import measure_shot
from app.analytics.models import ChanceRecord, MatchAnalyticsSnapshot
from app.models.events import Coordinates, MatchEvent

# Hand-chosen coefficients (see DATA_CONTRACTS.md for the reference shots they give).
INTERCEPT = -1.75
DISTANCE_COEFFICIENT = -0.10   # per metre: each extra metre multiplies the odds by ~0.90
ANGLE_COEFFICIENT = 2.0        # per radian: each extra 10 degrees of goal mouth multiplies the odds by ~1.42


def logistic(z: float) -> float:
    """1 / (1 + e^-z) without overflow for large |z|; result is in (0, 1) for finite z."""
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    exp_z = math.exp(z)  # z < 0, so this cannot overflow
    return exp_z / (1.0 + exp_z)


def xg_from_geometry(distance_m: float, angle_radians: float) -> float:
    """The model itself, on unrounded geometry."""
    if not (math.isfinite(distance_m) and math.isfinite(angle_radians)) or distance_m < 0 or not 0 <= angle_radians <= math.pi:
        raise ValueError(f"invalid shot geometry: distance={distance_m!r}, angle={angle_radians!r}")
    return logistic(INTERCEPT + DISTANCE_COEFFICIENT * distance_m + ANGLE_COEFFICIENT * angle_radians)


def estimate_xg(coordinates: Coordinates | None) -> float | None:
    """xG for a shot location; None (unavailable) without one. Never uses the outcome."""
    if coordinates is None:
        return None
    return xg_from_geometry(*measure_shot(coordinates))


def apply_expected_metrics(snapshot: MatchAnalyticsSnapshot, event: MatchEvent) -> None:
    """Call right after ChanceTracker.apply for the same accepted event.

    Only shots matter: the shot's xG and, when its creating pass is verified,
    xA are set once, here. Goal/save follow-ups never change either.
    """
    if event.event_type != "shot":
        return
    record: ChanceRecord = snapshot.chances[-1]  # just appended by ChanceTracker
    record.xg = estimate_xg(record.coordinates)
    if record.linked_pass_event_id is not None:
        record.xa_player_id = record.linked_passer_id
        record.xa = record.xg  # None when the shot's xG is unavailable


def calculate_expected_totals(snapshot: MatchAnalyticsSnapshot) -> None:
    """Derive team/player/match totals from the shot records (unrounded, math.fsum)."""
    xg_values: dict[str, list[float]] = defaultdict(list)
    xa_values: dict[str, list[float]] = defaultdict(list)
    stats_by_id = {snapshot.home.team_id: snapshot.home, snapshot.away.team_id: snapshot.away, **snapshot.players}
    for stats in stats_by_id.values():
        stats.shots_with_xg = stats.shots_xg_unavailable = stats.xa_unavailable = 0
    for record in snapshot.chances:
        for owner in (record.team_id, record.shooter_id):
            if record.xg is None:
                stats_by_id[owner].shots_xg_unavailable += 1
            else:
                stats_by_id[owner].shots_with_xg += 1
                xg_values[owner].append(record.xg)
        if record.xa_player_id is not None:
            for owner in (record.team_id, record.xa_player_id):
                if record.xa is None:
                    stats_by_id[owner].xa_unavailable += 1
                else:
                    xa_values[owner].append(record.xa)
    for owner, stats in stats_by_id.items():
        stats.xg = math.fsum(xg_values[owner])
        stats.xa = math.fsum(xa_values[owner])
    for team in (snapshot.home, snapshot.away):
        team.xg_per_shot = team.xg / team.shots_with_xg if team.shots_with_xg else None
    snapshot.match_xg = math.fsum(xg_values[snapshot.home.team_id] + xg_values[snapshot.away.team_id])
