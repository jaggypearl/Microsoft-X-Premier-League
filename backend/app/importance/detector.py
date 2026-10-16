"""Stateful importance detection: one EventBoundary at a time -> evaluations + triggers.

``ImportanceDetector`` keeps only small, bounded state between events:

* the previous boundary's event ID (to insist on contiguous snapshots),
* processed event IDs (duplicate deliveries change nothing),
* a momentum hysteresis state (``PressureMonitor``),
* a win-probability reference distribution (cumulative drift),
* the last emission time per cooldown category,
* at most one goal/saved shot awaiting its follow-up event,
* who led last and each team's last go-ahead goal (lead changes, decisive goal).

It never scans the match history, never looks at later events and never
mutates the snapshots it is given. Scoring rules are in ``rules.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.analytics.models import ChanceRecord, MatchAnalyticsSnapshot, MomentumEstimate, WinProbabilityEstimate
from app.importance import rules
from app.importance.models import (
    PRIORITY_BY_LEVEL, ChanceFacts, CommentaryTrigger, DetectionResult, EventBoundary,
    ImportanceConfig, ImportanceEvaluation, MomentumChange, PlayerReference, ProbabilityChange,
    ScoreComponent, SupportingFacts, SuppressedNote, TeamSummary,
)
from app.models.events import MatchEvent
from app.state.models import LiveMatchState, MatchClock

FOLLOWUP_OUTCOMES = {"goal": "goal", "saved": "save"}  # shot outcome -> follow-up event type
PERIOD_END_MARKERS = {"halftime", "full_time"}


# ---------------------------------------------------------------------------
# Momentum hysteresis
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PressureObservation:
    """The pressure state around one boundary. ``entered`` is set only when a team newly takes control."""

    team_before: str | None
    team_after: str | None
    entered: str | None = None
    swing_from: str | None = None
    quiet_seconds: int | None = None
    strong: bool = False


class PressureMonitor:
    """Turns the Phase 3D momentum score into "which team holds sustained pressure".

    * Enter a team's pressure state when ``|score| >= enter`` in its favour AND
      its decayed pressure is at least ``min_leader_pressure`` (more than one action).
    * Leave it only when its score falls below ``exit`` (hysteresis: no flicker
      around one threshold).
    * Period-end markers can end a state but never start one (they are not play).
    * A new period starts balanced with no history: Phase 3D resets momentum at
      the first second-half event, and that reset is not a tactical shift.
    """

    def __init__(self, config: ImportanceConfig, home_team_id: str, away_team_id: str):
        self._config = config
        self._home, self._away = home_team_id, away_team_id
        self._period: int | None = None
        self._team: str | None = None          # team currently in a pressure state
        self._last_team: str | None = None     # team that most recently left one (this period)
        self._last_team_ended = 0
        self._balanced_since = 0

    def observe(self, period: int, seconds: int, momentum: MomentumEstimate, is_marker: bool) -> PressureObservation:
        config = self._config
        if period != self._period:
            self._period, self._team, self._last_team = period, None, None
            self._balanced_since = seconds
        before = self._team
        if self._team is not None:
            directed = momentum.score if self._team == self._home else -momentum.score
            if directed < config.momentum_exit_score:
                self._last_team, self._last_team_ended = self._team, seconds
                self._team, self._balanced_since = None, seconds
        strong = abs(momentum.score) >= config.momentum_strong_score
        if self._team is not None or is_marker or momentum.score == 0:
            return PressureObservation(before, self._team, strong=strong)
        leader = self._home if momentum.score > 0 else self._away
        leader_pressure = momentum.home_pressure if leader == self._home else momentum.away_pressure
        if abs(momentum.score) < config.momentum_enter_score or leader_pressure < config.momentum_min_leader_pressure:
            return PressureObservation(before, None, strong=strong)
        swing = (
            self._last_team is not None and self._last_team != leader
            and seconds - self._last_team_ended <= config.momentum_swing_window_seconds
        )
        quiet = seconds - self._balanced_since
        self._team = leader
        return PressureObservation(
            before, leader, entered=leader, swing_from=self._last_team if swing else None,
            quiet_seconds=quiet, strong=strong,
        )


# ---------------------------------------------------------------------------
# Detector
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DetectionPoint:
    """The accepted event during whose processing something was decided."""

    event_id: str
    sequence: int
    clock: MatchClock


@dataclass(frozen=True)
class ProbabilityDrift:
    signal: rules.Signal
    reference: WinProbabilityEstimate
    reference_event_id: str | None
    drift: float


@dataclass
class PendingShot:
    """A goal/saved shot waiting (for exactly one accepted event) for its goal/save."""

    boundary: EventBoundary
    signals: list[rules.Signal]
    observation: PressureObservation | None
    drift: ProbabilityDrift | None


@dataclass
class EvaluationInput:
    """Everything needed to evaluate one source event (possibly spanning a shot and its follow-up)."""

    source: MatchEvent
    events: list[MatchEvent]               # every event the evaluation is about, in order
    first: EventBoundary                   # earliest boundary (its *_before snapshots are used)
    last: EventBoundary                    # latest boundary (its *_after snapshots are used)
    signals: list[rules.Signal]
    observations: list[PressureObservation]
    drift: ProbabilityDrift | None
    related: list[str]


class ImportanceDetector:
    """Attach before kickoff; process every accepted event's boundary in order.

    ``process`` returns the evaluations decided at that event (usually one;
    two when a held shot is flushed) and any triggers emitted. Re-delivering an
    already-processed event returns ``duplicate=True`` and changes nothing.
    Missing, out-of-order or mismatched boundaries raise ``ValueError``:
    they are integration errors, not football rules.
    """

    def __init__(self, initial: LiveMatchState, config: ImportanceConfig | None = None):
        if initial.events_applied != 0:
            raise ValueError("the detector must start before the first event; replay to rebuild")
        self.config = config or ImportanceConfig()
        self._match_id = initial.match_id
        self._data_origin = initial.data_origin
        self._home, self._away = initial.home_team_id, initial.away_team_id
        self._last_event_id: str | None = None
        self._last_point: DetectionPoint | None = None
        self._processed: set[str] = set()
        self._emitted_ids: set[str] = set()
        self._pressure = PressureMonitor(self.config, self._home, self._away)
        self._probability_reference: WinProbabilityEstimate | None = None
        self._probability_reference_event_id: str | None = None
        self._last_emitted: dict[str, tuple[int, int]] = {}  # cooldown category -> (period, clock seconds)
        self._pending: PendingShot | None = None
        self._suppressed: list[SuppressedNote] = []
        self._previous_leader: str | None = None
        self._go_ahead_goal: dict[str, str] = {}
        self._previous_foul: tuple[str, str] | None = None  # (foul event ID, fouled player ID)

    @property
    def pending_shot_event_id(self) -> str | None:
        """The goal/saved shot currently held for its follow-up, if any."""
        return self._pending.boundary.event.event_id if self._pending else None

    # --- public API ------------------------------------------------------------------

    def process(self, boundary: EventBoundary) -> DetectionResult:
        event = boundary.event
        if event.event_id in self._processed:
            return DetectionResult(duplicate=True)
        self._check_boundary(boundary)
        self._processed.add(event.event_id)
        self._last_event_id = event.event_id
        point = DetectionPoint(event.event_id, event.sequence_number, rules.event_clock(event))
        self._last_point = point
        result = DetectionResult()

        pending, self._pending = self._pending, None
        merge = pending is not None and self._is_followup(event, pending.boundary.event)
        if pending is not None and not merge:
            self._decide(self._flushed(pending), point, result)

        observation = self._observe_pressure(boundary)
        state_signals: list[rules.Signal] = []
        if observation is not None and observation.entered is not None:
            state_signals.append(rules.momentum_signal(
                observation.entered, swing=observation.swing_from is not None,
                quiet=observation.quiet_seconds is not None and observation.quiet_seconds >= self.config.momentum_quiet_seconds,
                strong=observation.strong, config=self.config,
            ))
        drift = self._probability_drift(boundary)
        if drift is not None:
            state_signals.append(drift.signal)

        if event.event_type == "shot" and event.details.outcome in FOLLOWUP_OUTCOMES:
            chance = find_chance(boundary.analytics_after, event.event_id)
            signals = [rules.chance_signal(event, chance, boundary.state_before.score, self.config), *state_signals]
            self._pending = PendingShot(boundary, signals, observation, drift)
            result.evaluations.append(self._evaluation(event, point, signals, "deferred_awaiting_followup", related=[]))
            self._remember(event)
            return result

        if merge:
            outcome = self._merged(pending, boundary, state_signals, observation, drift)
        else:
            event_signal = self._event_signal(boundary)
            outcome = EvaluationInput(
                source=event, events=[event], first=boundary, last=boundary,
                signals=([event_signal] if event_signal else []) + state_signals,
                observations=[observation] if observation else [], drift=drift,
                related=self._related_for(event),
            )
        self._decide(outcome, point, result)
        if event.event_type == "goal":
            self._record_goal(event, boundary.state_before, boundary.state_after)
        self._remember(event)
        return result

    def finish(self) -> DetectionResult:
        """End of stream: flush a shot still waiting for its follow-up (only possible after rejections)."""
        result = DetectionResult()
        pending, self._pending = self._pending, None
        if pending is not None:
            self._decide(self._flushed(pending), self._last_point, result)
        return result

    # --- boundary checks -------------------------------------------------------------

    def _check_boundary(self, boundary: EventBoundary) -> None:
        event, before, after = boundary.event, boundary.state_before, boundary.state_after
        if event.match_id != self._match_id or after.match_id != self._match_id or before.match_id != self._match_id:
            raise ValueError("boundary does not belong to this match")
        if after.last_event_id != event.event_id or after.last_sequence_number != event.sequence_number:
            raise ValueError("state_after must be the snapshot taken immediately after this event")
        if before.last_event_id != self._last_event_id or before.events_applied + 1 != after.events_applied:
            raise ValueError("state_before must be the snapshot taken immediately after the previous processed event")
        if (boundary.analytics_before is None) != (boundary.analytics_after is None):
            raise ValueError("supply both analytics snapshots or neither")
        if boundary.analytics_after is not None and (
            boundary.analytics_before.processed_events != before.events_applied
            or boundary.analytics_after.processed_events != after.events_applied
            or boundary.analytics_after.last_event_id != event.event_id
        ):
            raise ValueError("analytics snapshots must match the state snapshots around this event")

    # --- signals -------------------------------------------------------------------

    def _event_signal(self, boundary: EventBoundary) -> rules.Signal | None:
        event, config = boundary.event, self.config
        if event.event_type == "goal":
            chance = find_chance(boundary.analytics_after, event.details.shot_event_id)
            return rules.goal_signal(
                event, boundary.state_before.score, self._home, self._previous_leader, chance,
                probability_distance(boundary.analytics_before, boundary.analytics_after), config,
            )
        if event.event_type == "shot":  # missed or blocked: no follow-up event exists
            chance = find_chance(boundary.analytics_after, event.event_id)
            return rules.chance_signal(event, chance, boundary.state_before.score, config)
        if event.event_type == "yellow_card":
            return rules.card_signal(event, boundary.state_before.score, config)
        if event.event_type == "substitution":
            return rules.substitution_signal(event, boundary.state_before, config)
        # A save always arrives as a held shot's follow-up; on its own it is not a new chance.
        return rules.milestone_signal(event, config)

    def _observe_pressure(self, boundary: EventBoundary) -> PressureObservation | None:
        if boundary.analytics_after is None:
            return None
        clock = boundary.state_after.clock
        return self._pressure.observe(
            clock.period, clock.minute * 60 + clock.second, boundary.analytics_after.momentum,
            is_marker=boundary.event.event_type in PERIOD_END_MARKERS,
        )

    def _probability_drift(self, boundary: EventBoundary) -> ProbabilityDrift | None:
        """Cumulative drift since the last reference. Goals and full time carry their own probability facts."""
        if boundary.analytics_after is None:
            return None
        if self._probability_reference is None:  # first boundary: the pre-kickoff distribution
            self._probability_reference = boundary.analytics_before.win_probability.model_copy()
        if boundary.event.event_type in ("goal", "full_time"):
            return None
        after = boundary.analytics_after.win_probability
        drift = rules.total_variation(self._probability_reference, after)
        if drift < self.config.probability_drift_threshold:
            return None
        changed = rules.most_likely(self._probability_reference) != rules.most_likely(after)
        return ProbabilityDrift(
            rules.probability_signal(changed, self.config), self._probability_reference.model_copy(),
            self._probability_reference_event_id, drift,
        )

    # --- shot follow-ups -----------------------------------------------------------

    @staticmethod
    def _is_followup(event: MatchEvent, shot: MatchEvent) -> bool:
        return (
            event.event_type == FOLLOWUP_OUTCOMES[shot.details.outcome]
            and event.details.shot_event_id == shot.event_id
        )

    def _merged(self, pending: PendingShot, boundary: EventBoundary, state_signals, observation, drift) -> EvaluationInput:
        shot, follow_up = pending.boundary.event, boundary.event
        observations = [obs for obs in (pending.observation, observation) if obs is not None]
        signals = list(pending.signals)
        source, related = shot, [follow_up.event_id]
        if follow_up.event_type == "goal":
            goal = self._event_signal(boundary)
            # The chance stays as evidence (xG, big chance) under the goal; it is the same opportunity.
            signals = [goal, *signals]
            source, related = follow_up, [shot.event_id]
        chance = find_chance(boundary.analytics_after, shot.event_id)
        if chance is not None and chance.linked_pass_event_id:
            related.append(chance.linked_pass_event_id)
        return EvaluationInput(
            source=source, events=[shot, follow_up], first=pending.boundary, last=boundary,
            signals=signals + state_signals, observations=observations,
            drift=drift or pending.drift, related=related,
        )

    def _flushed(self, pending: PendingShot) -> EvaluationInput:
        """The follow-up never arrived (it was rejected): evaluate the shot on its own facts."""
        boundary = pending.boundary
        shot = boundary.event
        chance = find_chance(boundary.analytics_after, shot.event_id)
        signals = [rules.chance_signal(shot, chance, boundary.state_before.score, self.config, followup_missing=True)]
        related = [chance.linked_pass_event_id] if chance is not None and chance.linked_pass_event_id else []
        return EvaluationInput(
            source=shot, events=[shot], first=boundary, last=boundary,
            signals=signals + pending.signals[1:],
            observations=[pending.observation] if pending.observation else [],
            drift=pending.drift, related=related,
        )

    # --- decisions -------------------------------------------------------------------

    def _decide(self, outcome: EvaluationInput, point: DetectionPoint, result: DetectionResult) -> None:
        config = self.config
        if not outcome.signals:
            result.evaluations.append(self._evaluation(outcome.source, point, [], "no_signal", outcome.related))
            return
        primary, breakdown = rules.combine(outcome.signals)
        score = primary.score
        codes = [part.code for part in breakdown]
        mandatory = rules.is_mandatory(primary)
        if not mandatory and score < config.emit_threshold:
            decision = "below_threshold"
        elif not mandatory and config.level(score) != "critical" and self._cooling_down(primary.category, point.clock):
            decision = "suppressed_cooldown"
        else:
            decision = "emitted"
        trigger_id = f"{self._match_id}_trg{outcome.source.sequence_number:04d}"
        if decision == "emitted" and trigger_id in self._emitted_ids:
            decision = "below_threshold"  # defensive: one trigger per source event, never twice
            trigger_id = None
        evaluation = self._evaluation(
            outcome.source, point, outcome.signals, decision, outcome.related,
            trigger_id=trigger_id if decision == "emitted" else None, combined=(primary, breakdown),
        )
        result.evaluations.append(evaluation)
        if decision == "suppressed_cooldown":
            self._suppressed.append(SuppressedNote(
                source_event_id=outcome.source.event_id, source_sequence=outcome.source.sequence_number,
                category=primary.category, importance_score=score, reason_codes=codes,
            ))
            overflow = len(self._suppressed) - config.max_suppressed_notes
            if overflow > 0:  # keep only the most recent notes
                del self._suppressed[:overflow]
        if decision != "emitted":
            return
        trigger = self._build_trigger(outcome, point, primary, breakdown, trigger_id)
        self._emitted_ids.add(trigger_id)
        self._suppressed = []
        categories = {signal.category for signal in outcome.signals}
        for category in categories & set(config.cooldown_seconds):
            self._last_emitted[category] = (point.clock.period, clock_seconds(point.clock))
        probability_reported = "win_probability_shift" in categories or "goal" in categories
        if probability_reported and outcome.last.analytics_after is not None:
            self._probability_reference = outcome.last.analytics_after.win_probability.model_copy()
            self._probability_reference_event_id = point.event_id
        result.triggers.append(trigger)

    def _cooling_down(self, category: str, clock: MatchClock) -> bool:
        """Cooldowns are period-local: the clock restarts at 45:00, so a new period ends every cooldown."""
        last = self._last_emitted.get(category)
        if category not in self.config.cooldown_seconds or last is None or last[0] != clock.period:
            return False
        return clock_seconds(clock) - last[1] < self.config.cooldown_seconds[category]

    def _evaluation(self, source, point, signals, decision, related, trigger_id=None, combined=None) -> ImportanceEvaluation:
        if signals:
            primary, breakdown = combined or rules.combine(signals)
            score, category = primary.score, primary.category
        else:
            breakdown, score, category = [], 0, None
        should_comment = decision == "emitted"
        return ImportanceEvaluation(
            source_event_id=source.event_id, source_sequence=source.sequence_number,
            source_event_type=source.event_type, source_clock=rules.event_clock(source),
            detected_at_sequence=point.sequence, category=category, importance_score=score,
            importance_level=self.config.level(score), reason_codes=[part.code for part in breakdown],
            score_breakdown=breakdown, related_event_ids=list(related), decision=decision,
            should_comment=should_comment, trigger_id=trigger_id,
        )

    # --- trigger construction --------------------------------------------------------

    def _build_trigger(self, outcome: EvaluationInput, point: DetectionPoint, primary, breakdown: list[ScoreComponent], trigger_id: str) -> CommentaryTrigger:
        first, last = outcome.first, outcome.last
        state_before, state_after = first.state_before, last.state_after
        analytics_before, analytics_after = first.analytics_before, last.analytics_after
        shot = next((event for event in outcome.events if event.event_type == "shot"), None)
        if shot is None and outcome.source.event_type == "goal":
            shot_id = outcome.source.details.shot_event_id
        else:
            shot_id = shot.event_id if shot is not None else None
        chance = find_chance(analytics_after, shot_id) if shot_id else None
        facts = SupportingFacts(
            status_after=state_after.status,
            score_before=state_before.score.model_copy(),
            score_after=state_after.score.model_copy(),
            players=self._players(outcome.events, chance, state_after),
            chance=chance_facts(outcome.events, shot, chance, analytics_after) if shot_id else None,
            win_probability=self._probability_facts(analytics_before, analytics_after, outcome),
            momentum=momentum_facts(analytics_before, analytics_after, outcome.observations),
        )
        if outcome.source.event_type in PERIOD_END_MARKERS and analytics_after is not None:
            facts.team_summaries = team_summaries(state_after, analytics_after)
        if outcome.source.event_type == "full_time":
            score = state_after.score
            facts.final_result = "home_win" if score.home > score.away else "away_win" if score.away > score.home else "draw"
            winner = self._home if score.home > score.away else self._away if score.away > score.home else None
            facts.decisive_goal_event_id = self._go_ahead_goal.get(winner) if winner else None
        level = self.config.level(primary.score)
        return CommentaryTrigger(
            trigger_id=trigger_id, match_id=self._match_id, data_origin=self._data_origin,
            category=primary.category, importance_score=primary.score, importance_level=level,
            priority=PRIORITY_BY_LEVEL[level], team_id=primary.team_id,
            source_event_id=outcome.source.event_id, source_sequence=outcome.source.sequence_number,
            source_event_type=outcome.source.event_type, source_clock=rules.event_clock(outcome.source),
            detected_at_event_id=point.event_id, detected_at_sequence=point.sequence,
            detected_at_clock=point.clock.model_copy(),
            reason_codes=[part.code for part in breakdown], score_breakdown=breakdown,
            related_event_ids=list(dict.fromkeys(outcome.related)), supporting_facts=facts,
            caveats=caveats_for(facts), suppressed_since_previous=list(self._suppressed),
        )

    def _players(self, events: list[MatchEvent], chance: ChanceRecord | None, state: LiveMatchState) -> list[PlayerReference]:
        has_goal = any(event.event_type == "goal" for event in events)
        roles: list[tuple[str | None, str]] = []
        for event in events:
            kind = event.event_type
            if kind == "goal":
                roles += [(event.player_id, "scorer"), (event.details.assist_player_id, "assister")]
            elif kind == "shot":
                if not has_goal:
                    roles.append((event.player_id, "shooter"))
                    if chance is not None and chance.creation == "key_pass":
                        roles.append((chance.creator_id, "chance_creator"))
                roles.append((event.details.blocked_by_player_id, "blocker"))
            elif kind == "save":
                roles.append((event.player_id, "goalkeeper"))
            elif kind == "yellow_card":
                roles.append((event.player_id, "booked_player"))
                if self._previous_foul and self._previous_foul[0] == event.details.related_event_id:
                    roles.append((self._previous_foul[1], "fouled_player"))
            elif kind == "substitution":
                roles += [(event.details.player_in_id, "player_on"), (event.details.player_out_id, "player_off")]
            elif kind in ("kickoff", "second_half_kickoff"):
                roles.append((event.player_id, "kickoff_taker"))
        references, seen = [], set()
        for player_id, role in roles:
            if player_id is None or (player_id, role) in seen or player_id not in state.players:
                continue
            seen.add((player_id, role))
            references.append(PlayerReference(
                player_id=player_id, team_id=state.players[player_id].team_id,
                name=state.player_name(player_id), role=role,
            ))
        return references

    def _probability_facts(self, before: MatchAnalyticsSnapshot | None, after: MatchAnalyticsSnapshot | None, outcome: EvaluationInput) -> ProbabilityChange | None:
        if before is None or after is None:
            return None
        start, end = before.win_probability, after.win_probability
        facts = ProbabilityChange(
            before=start.model_copy(), after=end.model_copy(),
            total_variation_distance=rules.total_variation(start, end),
            most_likely_before=rules.most_likely(start), most_likely_after=rules.most_likely(end),
        )
        if outcome.drift is not None and any(s.category == "win_probability_shift" for s in outcome.signals):
            facts.reference = outcome.drift.reference.model_copy()
            facts.reference_event_id = outcome.drift.reference_event_id
            facts.drift_from_reference = outcome.drift.drift
        return facts

    # --- bookkeeping -------------------------------------------------------------------

    def _related_for(self, event: MatchEvent) -> list[str]:
        if event.event_type == "yellow_card":
            return [event.details.related_event_id]
        return []

    def _record_goal(self, goal: MatchEvent, before: LiveMatchState, after: LiveMatchState) -> None:
        """Run after scoring the goal, so the rules saw the leader *before* it."""
        if rules.goal_difference_for(goal.team_id, before.score, self._home) == 0:
            self._go_ahead_goal[goal.team_id] = goal.event_id
        if after.score.home != after.score.away:
            self._previous_leader = self._home if after.score.home > after.score.away else self._away

    def _remember(self, event: MatchEvent) -> None:
        """Only the fouled player is kept (a yellow card's foul is always the previous event)."""
        self._previous_foul = (event.event_id, event.details.fouled_player_id) if event.event_type == "foul" else None


# ---------------------------------------------------------------------------
# Fact builders (pure)
# ---------------------------------------------------------------------------


def clock_seconds(clock: MatchClock) -> int:
    return clock.minute * 60 + clock.second


def find_chance(analytics: MatchAnalyticsSnapshot | None, shot_event_id: str) -> ChanceRecord | None:
    """The shot's chance record. It is the newest record whenever its follow-up is processed."""
    if analytics is None:
        return None
    for record in reversed(analytics.chances):
        if record.shot_event_id == shot_event_id:
            return record
    return None


def probability_distance(before: MatchAnalyticsSnapshot | None, after: MatchAnalyticsSnapshot | None) -> float | None:
    if before is None or after is None:
        return None
    return rules.total_variation(before.win_probability, after.win_probability)


def chance_facts(events: list[MatchEvent], shot: MatchEvent | None, chance: ChanceRecord | None,
                 analytics: MatchAnalyticsSnapshot | None) -> ChanceFacts | None:
    save = next((event for event in events if event.event_type == "save"), None)
    goal = next((event for event in events if event.event_type == "goal"), None)
    if shot is None and chance is None:
        return None
    if shot is not None:
        team_id, shooter_id, outcome = shot.team_id, shot.player_id, shot.details.outcome
        on_target, blocked_by = shot.details.on_target, shot.details.blocked_by_player_id
    else:  # goal processed without its shot boundary (direct detector use)
        team_id, shooter_id, outcome = chance.team_id, chance.shooter_id, chance.outcome
        on_target, blocked_by = chance.outcome in ("goal", "saved"), None
    return ChanceFacts(
        shot_event_id=shot.event_id if shot is not None else chance.shot_event_id,
        team_id=team_id, shooter_id=shooter_id, outcome=outcome, on_target=on_target,
        blocked_by_player_id=blocked_by,
        xg=chance.xg if chance else None,
        xg_model=analytics.xg_model if chance and analytics else None,
        big_chance=chance.big_chance if chance else None,
        big_chance_method=analytics.big_chance_method if chance and analytics else None,
        distance_to_goal_m=chance.distance_to_goal_m if chance else None,
        goal_angle_degrees=chance.goal_angle_degrees if chance else None,
        creation=chance.creation if chance else None,
        creator_id=chance.creator_id if chance else None,
        linked_pass_event_id=chance.linked_pass_event_id if chance else None,
        save_event_id=save.event_id if save else None,
        save_result=save.details.result if save else None,
        goal_event_id=goal.event_id if goal else None,
    )


def momentum_facts(before: MatchAnalyticsSnapshot | None, after: MatchAnalyticsSnapshot | None,
                   observations: list[PressureObservation]) -> MomentumChange | None:
    if before is None or after is None:
        return None
    entered = next((obs for obs in observations if obs.entered is not None), None)
    return MomentumChange(
        before=before.momentum.model_copy(), after=after.momentum.model_copy(),
        pressure_team_id_before=observations[0].team_before if observations else None,
        pressure_team_id_after=observations[-1].team_after if observations else None,
        previous_pressure_team_id=entered.swing_from if entered else None,
        quiet_seconds_before=entered.quiet_seconds if entered else None,
    )


def team_summaries(state: LiveMatchState, analytics: MatchAnalyticsSnapshot) -> list[TeamSummary]:
    return [
        TeamSummary(
            team_id=stats.team_id, name=stats.name, side=side, goals=stats.goals, shots=stats.shots,
            shots_on_target=stats.shots_on_target, big_chances=stats.big_chances, xg=stats.xg,
            yellow_cards=stats.yellow_cards, substitutions_made=stats.substitutions_made,
            possession_estimate_percentage=stats.possession_estimate_percentage,
        )
        for side, stats in (("home", analytics.home), ("away", analytics.away))
    ]


def caveats_for(facts: SupportingFacts) -> list[str]:
    caveats = ["synthetic_match_data"]
    if facts.chance is not None and facts.chance.xg is not None:
        caveats.append("xg_heuristic_uncalibrated")
    if facts.chance is not None and facts.chance.big_chance is not None:
        caveats.append("big_chance_location_heuristic")
    if facts.momentum is not None:
        caveats.append("momentum_recent_pressure_indicator")
    if facts.win_probability is not None:
        caveats.append("win_probability_equal_strength_uncalibrated")
    if facts.team_summaries:
        caveats.append("possession_clock_estimate")
    return caveats
