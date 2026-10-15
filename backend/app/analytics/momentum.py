"""Recent attacking pressure, not a probability. See DATA_CONTRACTS.md."""

from collections import deque
from math import fsum

from app.analytics.models import MomentumEstimate
from app.models.events import MatchEvent
from app.state.models import LiveMatchState

WINDOW_SECONDS = 300
NORMALIZATION_PRESSURE = 5.0


def action_weight(event: MatchEvent, xg: float | None) -> float:
    """Count a shot once; goal/save/recovery follow-ups have zero weight."""
    if event.event_type == "shot":
        return 1.0 + float(event.details.on_target) + 4.0 * (xg if xg is not None else 0.0)
    if event.event_type == "pass":
        start, end = event.coordinates, event.details.end_coordinates
        if (event.details.outcome == "complete" and start is not None
                and end is not None and end.x >= 200 / 3 and end.x > start.x):
            return 0.25
    if event.event_type == "tackle" and event.details.outcome == "won":
        if event.coordinates is not None and event.coordinates.x >= 200 / 3:
            return 0.5
    return 0.0


class MomentumTracker:
    """Retain only weighted actions in this period's last five clock minutes.

    Half-time/full-time preserve pressure at their clock; second-half kickoff
    starts a fresh window. No wall-clock updates or invented interval duration.
    """

    def __init__(self) -> None:
        self._period: int | None = None
        self._actions: deque[tuple[int, str, float]] = deque()

    def update(self, event: MatchEvent, state: LiveMatchState, xg: float | None = None) -> MomentumEstimate:
        clock = state.clock
        if clock.period != self._period:
            self._actions.clear()
            self._period = clock.period
        now = clock.minute * 60 + clock.second
        while self._actions and now - self._actions[0][0] >= WINDOW_SECONDS:
            self._actions.popleft()
        weight = action_weight(event, xg)
        if weight and event.team_id is not None:
            self._actions.append((now, event.team_id, weight))
        home, away = [], []
        for timestamp, team_id, value in self._actions:
            pressure = value * (1 - (now - timestamp) / WINDOW_SECONDS)
            (home if team_id == state.home_team_id else away).append(pressure)
        h, a = fsum(home), fsum(away)
        return MomentumEstimate(
            score=100 * (h - a) / (h + a + NORMALIZATION_PRESSURE),
            home_pressure=h, away_pressure=a,
        )
