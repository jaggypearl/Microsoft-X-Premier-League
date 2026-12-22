"""Adaptive commentary scheduling: which events become one passage, and when.

One ``ModeScheduler`` per mode reads pipeline steps as they arrive. Events are
buffered; a passage is published when something important happens, or when the
buffer has run long enough for the current intensity (preferring a natural
break such as a turnover). Decisions use only events already received.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.commentary.facts import build_facts, key_players
from app.commentary.models import CommentaryMoment, MatchBook, Mode, MomentKind
from app.importance.models import PRIORITY_BY_LEVEL, CommentaryTrigger, EventBoundary
from app.importance.replay import PipelineStep

INTENSITY_WINDOW_SECONDS = 90
RECENT_EVENTS = 8
NATURAL_BREAKS = {"possession_change", "foul", "substitution"}


@dataclass(frozen=True)
class ModeProfile:
    """Pacing for one mode. Seconds are match-clock seconds; values are hand-chosen."""

    calm_interval: int        # target gap between routine passages in quiet play
    intense_interval: int     # ... and at full intensity
    words_per_second: float   # routine passage length, per second since the last passage
    min_words: int
    max_target_words: int
    chance_min_score: int     # importance score needed for a shot to get its own passage
    chance_always_on_target: bool
    cards: bool               # own passage for a yellow card
    goal_reaction: bool       # second, reflective passage after a goal
    max_events: int           # events kept as passage facts (older ones are summarised by stats)


PROFILES: dict[Mode, ModeProfile] = {
    "broadcast": ModeProfile(27, 14, 1.6, 14, 46, 0, True, True, True, 14),
    "casual": ModeProfile(95, 50, 0.45, 16, 38, 25, True, True, False, 12),
    "analyst": ModeProfile(200, 120, 0.35, 30, 60, 50, False, False, False, 14),
}
MIN_EVENTS_AT_BREAK = 3
OVERRUN = 1.35  # publish at interval * OVERRUN even without a natural break

KIND_WORDS: dict[MomentKind, tuple[int, int, int]] = {  # target words: broadcast, analyst, casual
    "kickoff": (40, 40, 32), "chance": (28, 42, 26), "goal": (38, 50, 34), "goal_reaction": (48, 45, 34),
    "card": (20, 25, 18), "momentum": (34, 45, 28), "probability": (30, 45, 28), "halftime": (55, 75, 42),
    "second_half_kickoff": (30, 35, 24), "full_time": (65, 85, 48), "play": (0, 0, 0),
}
MILESTONES: dict[str, tuple[MomentKind, int]] = {
    "kickoff": ("kickoff", 2), "halftime": ("halftime", 2),
    "second_half_kickoff": ("second_half_kickoff", 3), "full_time": ("full_time", 1),
}


def seconds_of(boundary: EventBoundary) -> int:
    return boundary.event.clock_seconds()


def measure_intensity(boundaries: list[EventBoundary]) -> float:
    """0 (quiet) to 1 (frantic) from the last 90 seconds of accepted events."""
    last = boundaries[-1]
    now = seconds_of(last)
    window = [b for b in boundaries if b.event.period == last.event.period and now - seconds_of(b) <= INTENSITY_WINDOW_SECONDS]
    kinds = [b.event.event_type for b in window]
    shots = kinds.count("shot")
    turnovers = kinds.count("possession_change")
    located = [b.event.coordinates.x for b in window if b.event.event_type in ("pass", "shot") and b.event.coordinates]
    advanced = sum(x >= 66 for x in located) / len(located) if located else 0.0
    momentum = abs(last.analytics_after.momentum.score) / 100 if last.analytics_after else 0.0
    score = last.state_after.score
    late_and_close = last.event.minute >= 80 and abs(score.home - score.away) <= 1
    value = 0.30 * min(shots, 2) + 0.05 * min(turnovers, 5) + 0.35 * advanced + 0.2 * momentum + 0.2 * late_and_close
    return round(min(value, 1.0), 3)


class ModeScheduler:
    def __init__(self, book: MatchBook, mode: Mode):
        self.book, self.mode, self.profile = book, mode, PROFILES[mode]
        self._buffer: list[EventBoundary] = []
        self._history: list[EventBoundary] = []  # bounded; for intensity and "just before" context
        self._last_clock: tuple[int, int] | None = None  # (period, seconds) of the last passage
        self._count = 0

    def process(self, step: PipelineStep) -> list[CommentaryMoment]:
        """Feed one delivered event; duplicates and rejections carry no boundary and are ignored."""
        if step.boundary is None:
            return []
        boundary = step.boundary
        event = boundary.event
        self._buffer.append(boundary)
        self._history = (self._history + [boundary])[-60:]
        triggers = step.detection.triggers if step.detection else []
        trigger = triggers[-1] if triggers else None
        evaluations = step.detection.evaluations if step.detection else []
        importance = max((e.importance_score for e in evaluations), default=0)
        level = max(evaluations, key=lambda e: e.importance_score).importance_level if evaluations else "low"

        kind = event.event_type
        if kind in MILESTONES:
            name, priority = MILESTONES[kind]
            return [self._publish(name, priority, trigger)]
        if kind == "goal":
            moments = [self._publish("goal", 1, trigger)]
            if self.profile.goal_reaction:
                moments.append(self._publish("goal_reaction", 2, trigger, passage=self._history[-2:]))
            return moments
        if self._is_finished_chance(boundary):
            on_target = kind == "save"
            if importance >= self.profile.chance_min_score or (on_target and self.profile.chance_always_on_target):
                return [self._publish("chance", min(3, PRIORITY_BY_LEVEL[level]), trigger)]
        if kind == "yellow_card" and self.profile.cards:
            return [self._publish("card", 3, trigger)]
        if trigger is not None and trigger.category == "momentum_shift":
            return [self._publish("momentum", 3, trigger)]
        if trigger is not None and trigger.category == "win_probability_shift" and self.mode == "analyst":
            return [self._publish("probability", 3, trigger)]
        if self._routine_due(boundary):
            return [self._publish("play", 4, trigger)]
        return []

    # --- decisions -------------------------------------------------------------

    @staticmethod
    def _is_finished_chance(boundary: EventBoundary) -> bool:
        """A saved or scoring shot is finished by its own save/goal event, which arrives next."""
        event = boundary.event
        return event.event_type == "save" or (event.event_type == "shot" and event.details.outcome in ("missed", "blocked"))

    def _elapsed(self, boundary: EventBoundary) -> int:
        if self._last_clock is None or self._last_clock[0] != boundary.event.period:
            return seconds_of(boundary) - (0 if boundary.event.period == 1 else 2700)
        return seconds_of(boundary) - self._last_clock[1]

    def _routine_due(self, boundary: EventBoundary) -> bool:
        event = boundary.event
        if event.event_type == "shot":  # saved/scoring shot: its follow-up arrives next
            return False
        intensity = measure_intensity(self._history)
        interval = self.profile.calm_interval + intensity * (self.profile.intense_interval - self.profile.calm_interval)
        elapsed = self._elapsed(boundary)
        # A lone goal kick or throw-in is not worth a passage yet: thin facts invite padding.
        natural = event.event_type in NATURAL_BREAKS and len(self._buffer) >= MIN_EVENTS_AT_BREAK
        return elapsed >= interval * (1.0 if natural else OVERRUN)

    def _publish(self, kind: MomentKind, priority: int, trigger: CommentaryTrigger | None,
                 passage: list[EventBoundary] | None = None) -> CommentaryMoment:
        fresh = passage is None
        window = self._buffer if fresh else passage
        kept = window[-self.profile.max_events:]
        last = window[-1]
        first_kept = kept[0].event.sequence_number
        recent = [b for b in self._history if b.event.sequence_number < first_kept][-RECENT_EVENTS:]
        elapsed = self._elapsed(last)
        intensity = measure_intensity(self._history)
        if kind == "play":
            words = round(elapsed * self.profile.words_per_second)
            # Do not ask for more words than the facts can fill: that is what invites invention.
            supported = 14 + 5 * len(kept)
            target = max(self.profile.min_words, min(self.profile.max_target_words, words, supported))
        else:
            target = KIND_WORDS[kind][("broadcast", "analyst", "casual").index(self.mode)]
        wants_players = self.mode == "analyst" or kind in ("halftime", "full_time")
        leaders = key_players(last.analytics_after) if wants_players and last.analytics_after else []
        self._count += 1
        moment = CommentaryMoment(
            moment_id=f"{self.book.match_id}_{self.mode}_{self._count:04d}", match_id=self.book.match_id, mode=self.mode,
            kind=kind, priority=priority, interrupts=priority <= 2 and kind in ("goal", "chance", "full_time", "halftime"),
            clock=last.state_after.clock, from_sequence=first_kept, to_sequence=last.event.sequence_number,
            event_ids=[b.event.event_id for b in kept],
            focus_event_id=next((b.event.event_id for b in reversed(kept) if kind in ("goal_reaction", "goal", "chance", "card")
                                 and b.event.event_type in ("goal", "shot", "yellow_card")), last.event.event_id),
            trigger_id=trigger.trigger_id if trigger else None,
            reason_codes=list(trigger.reason_codes) if trigger else [], intensity=intensity,
            target_words=target, max_words=round(target * 1.6) + 8,
            facts=build_facts(self.book, self.mode, kept, recent, trigger, leaders),
        )
        if fresh:
            self._buffer = []
        self._last_clock = (last.event.period, seconds_of(last))
        return moment
