"""Load a match for viewing (optionally validating it first) and play it back.

The viewer only *reads* data. It reuses:

* ``app.validation`` to check a match before it is shown,
* ``app.simulator.output.pause_seconds`` for playback pacing, so the viewer
  and the JSONL replay always agree on timing.

The score shown while playing is copied from the events themselves
(``goal.details.score_after`` and ``full_time.details.score``); the viewer
does not keep its own match state. The authoritative match state is built by
the Match State Engine (``app.state``); the viewer does not use it yet.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from app.models.events import EventBase, Score
from app.models.match import MatchDocument, MatchMetadata
from app.simulator.output import pause_seconds
from app.validation import EventValidator, MatchValidationReport, ValidationIssue, validate_match_document
from app.viewer.formatting import MatchView, Painter, format_event, format_footer, format_header

# Event types kept by --important-only. A fixed list (not the future AI
# importance detector): goals, shots and saves, cards, substitutions and the
# period markers. Passes, possession changes, tackles and fouls are hidden.
IMPORTANT_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "kickoff",
        "second_half_kickoff",
        "halftime",
        "full_time",
        "goal",
        "shot",
        "save",
        "yellow_card",
        "substitution",
    }
)


@dataclass
class ViewerEvent:
    """One event to show, plus any validator issues (only set in --force mode)."""

    event: EventBase
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def rejected(self) -> bool:
        return bool(self.issues)


@dataclass
class LoadedMatch:
    metadata: MatchMetadata
    events: list[ViewerEvent]
    report: MatchValidationReport | None = None  # None when validation was skipped
    unparseable_events: int = 0  # events too malformed to display (--force only)


class InvalidMatchError(Exception):
    """The match failed validation, so it is not shown (unless --force)."""

    def __init__(self, report: MatchValidationReport, reason: str = "validation found issues"):
        super().__init__(reason)
        self.report = report
        self.reason = reason


@dataclass
class ViewOptions:
    speed: float = 0.0  # 0 = instant, 1 = real match time, N = N times faster
    detailed: bool = False
    important_only: bool = False


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def prepare_document(document: MatchDocument, *, validate: bool = True, force: bool = False) -> LoadedMatch:
    """Wrap an in-memory match (e.g. one just simulated) for viewing."""
    if not validate:
        return LoadedMatch(document.metadata, [ViewerEvent(e) for e in document.events])
    report = validate_match_document(document)
    if report.valid:
        return LoadedMatch(document.metadata, [ViewerEvent(e) for e in document.events], report)
    if not force:
        raise InvalidMatchError(report)
    return flag_events(document.metadata, list(document.events), report)


def load_match_for_viewing(path: str | Path, *, validate: bool = True, force: bool = False) -> LoadedMatch:
    """Read a complete match JSON file.

    * validate=True (default): run the Phase 2A validator first. A valid match is
      loaded normally. An invalid one raises ``InvalidMatchError`` with the full
      report, or with force=True is returned with rejected events flagged.
    * validate=False: load through the contract only (``MatchDocument``), which
      stops at the first contract problem with a Pydantic ``ValidationError``.
    """
    text = Path(path).read_text(encoding="utf-8")
    if not validate:
        document = MatchDocument.model_validate_json(text)
        return LoadedMatch(document.metadata, [ViewerEvent(e) for e in document.events])

    report = validate_match_document(text)
    if report.valid:
        document = MatchDocument.model_validate_json(text)
        return LoadedMatch(document.metadata, [ViewerEvent(e) for e in document.events], report)
    if not force:
        raise InvalidMatchError(report)

    # --force: show what can be shown. Names come from the metadata, so it must be valid.
    try:
        raw = json.loads(text)
        metadata = MatchMetadata.model_validate(raw.get("metadata") if isinstance(raw, dict) else None)
    except (json.JSONDecodeError, ValidationError):
        raise InvalidMatchError(report, "the match metadata is invalid, so the events cannot be displayed") from None
    events = raw.get("events")
    return flag_events(metadata, events if isinstance(events, list) else [], report)


def flag_events(metadata: MatchMetadata, raw_events: list, report: MatchValidationReport) -> LoadedMatch:
    """Re-run the validator event by event to attach each event's own issues.

    Events that do not even match the schema cannot be formatted, so they are
    counted and skipped (their issues are in the report).
    """
    validator = EventValidator(metadata)
    events, unparseable = [], 0
    for raw_event in raw_events:
        result = validator.validate_event(raw_event)
        if result.event is None:
            unparseable += 1
            continue
        events.append(ViewerEvent(result.event, result.issues))
    return LoadedMatch(metadata, events, report, unparseable)


# ---------------------------------------------------------------------------
# Playback
# ---------------------------------------------------------------------------


def is_shown(event: EventBase, important_only: bool) -> bool:
    """Deterministic event-type filter used by --important-only."""
    return not important_only or event.event_type in IMPORTANT_EVENT_TYPES


def play_match(
    match: LoadedMatch,
    out: TextIO,
    options: ViewOptions,
    painter: Painter | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Print the header, each event in order (paced by ``options.speed``), then the final score.

    Returns how many events were shown. ``sleep`` is injectable so tests can
    check pacing without waiting.
    """
    painter = painter or Painter()
    view = MatchView.from_metadata(match.metadata)
    write(out, format_header(view, detailed=options.detailed, painter=painter))

    score = Score(home=0, away=0)
    final_score: Score | None = None
    goals = []
    previous = None
    shown = 0
    for item in match.events:
        event = item.event
        # Scores are read from the events (rejected events are ignored).
        if not item.rejected and event.event_type == "goal":
            score = event.details.score_after
            goals.append(event)
        if not item.rejected and event.event_type == "full_time":
            final_score = event.details.score
        if not is_shown(event, options.important_only):
            continue

        # Delay is measured between the events actually shown; within a half the
        # total waiting time is the same whether or not events are filtered.
        delay = pause_seconds(previous, event, options.speed)
        if delay > 0:
            sleep(delay)
        write(out, format_event(event, view, detailed=options.detailed, score=score, issues=item.issues, painter=painter))
        previous = event
        shown += 1

    write(
        out,
        format_footer(
            view,
            final_score,
            goals,
            shown=shown,
            total=len(match.events),
            important_only=options.important_only,
            painter=painter,
        ),
    )
    return shown


def write(out: TextIO, text: str) -> None:
    out.write(text + "\n")
    out.flush()  # show each event as soon as it is "played"
