"""Incremental analytics consuming MatchIngestor results and live snapshots."""

from app.analytics.chance_creation import ChanceTracker, calculate_chance_totals
from app.analytics.expected_metrics import apply_expected_metrics, calculate_expected_totals
from app.analytics.models import MatchAnalyticsSnapshot, PlayerStatistics, TeamStatistics
from app.analytics.statistics import calculate_percentages, count_event
from app.analytics.momentum import MomentumTracker
from app.analytics.win_probability import estimate_win_probability
from app.state.ingestion import IngestResult
from app.state.models import LiveMatchState


class AnalyticsEngine:
    """Attach before kickoff; consume each ingestion result immediately, in order.

    Football validity and delivery deduplication belong to MatchIngestor.
    Guards here detect a missed/mismatched consumer update, not football rules.
    """

    def __init__(self, initial: LiveMatchState):
        if initial.events_applied != 0:
            raise ValueError("analytics must start before the first event; replay to rebuild")
        self._snapshot = MatchAnalyticsSnapshot(
            match_id=initial.match_id, data_origin=initial.data_origin,
            status=initial.status, clock=initial.clock.model_copy(deep=True),
            score=initial.score.model_copy(deep=True),
            win_probability=estimate_win_probability(initial),
            home=TeamStatistics(team_id=initial.home.team_id, name=initial.home.name),
            away=TeamStatistics(team_id=initial.away.team_id, name=initial.away.name),
            players={
                player.player_id: PlayerStatistics(
                    player_id=player.player_id, team_id=player.team_id,
                    name=initial.player_name(player.player_id), started=player.started,
                ) for player in initial.players.values()
            },
        )
        self._possession_team_id: str | None = None
        self._chances = ChanceTracker()
        self._momentum = MomentumTracker()

    def consume(self, result: IngestResult, state: LiveMatchState) -> None:
        """Consume an unmodified result and its post-ingestion state snapshot.

        Rejected/duplicate deliveries do nothing. Repeating the latest applied
        result is also harmless. Missing or out-of-order updates raise ValueError.
        Neither argument is mutated or retained.
        """
        if result.status != "applied":
            return
        event = result.event
        current = self._snapshot
        if event is None or state.match_id != current.match_id or event.match_id != current.match_id:
            raise ValueError("analytics result and snapshot must belong to this match")
        if state.last_event_id != event.event_id or state.last_sequence_number != event.sequence_number:
            raise ValueError("supply the state snapshot immediately after this event")
        if state.events_applied == current.processed_events and event.event_id == current.last_event_id:
            return
        if state.events_applied != current.processed_events + 1:
            raise ValueError("analytics must consume every applied event exactly once, in order")

        # Credit the interval BEFORE this event to the previous authoritative
        # owner. Period changes reset the clock; interval/unknown time is omitted.
        if current.clock.period == state.clock.period and self._possession_team_id is not None:
            elapsed = (state.clock.minute - current.clock.minute) * 60 + state.clock.second - current.clock.second
            team = current.home if self._possession_team_id == current.home.team_id else current.away
            team.possession_estimated_seconds += elapsed
        count_event(current, event)
        self._chances.apply(current, event)
        apply_expected_metrics(current, event)
        xg = current.chances[-1].xg if event.event_type == "shot" else None
        current.momentum = self._momentum.update(event, state, xg)
        current.win_probability = estimate_win_probability(state)
        current.clock = state.clock.model_copy(deep=True)
        current.score = state.score.model_copy(deep=True)
        current.status = state.status
        current.home.goals = state.score.home
        current.away.goals = state.score.away
        current.processed_events = state.events_applied
        current.last_event_id = state.last_event_id
        current.last_sequence_number = state.last_sequence_number
        self._possession_team_id = state.possession.team_id

    def snapshot(self) -> MatchAnalyticsSnapshot:
        """Return a detached deep copy; later events or caller edits cannot alter it."""
        snapshot = self._snapshot.model_copy(deep=True)
        calculate_percentages(snapshot)
        calculate_chance_totals(snapshot)
        calculate_expected_totals(snapshot)
        return snapshot
