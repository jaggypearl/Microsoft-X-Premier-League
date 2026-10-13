"""Event ingestion: validator gate -> Match State Engine.

``MatchIngestor`` is the supported public entry point for processing events.
It is the only path by which events should reach the state engine::

    ingestor = MatchIngestor(metadata)
    for line in jsonl_stream:
        result = ingestor.ingest_line(line)   # or ingest_event(dict_or_MatchEvent)
        result.status                         # "applied", "duplicate" or "rejected"
        ingestor.live_snapshot()              # cheap copy of the current state (no timeline)
    end_issues = ingestor.finish()            # after the last event
    ingestor.snapshot()                       # complete copy, timeline included

Rules:

* Every event goes through the Phase 2A ``EventValidator`` first. Only
  **accepted** events are applied to the state.
* **Rejected** events are never applied. They are kept (with the validator's
  structured issues) in ``ingestor.rejected``, a quarantine list callers can
  log or show.
* **Duplicate delivery**: an event identical to one already applied (same
  ``event_id`` and same content) is ignored and reported as ``"duplicate"``.
  This makes re-delivery harmless (idempotent). It is checked before the
  validator, so a re-sent event does not break the validator's
  "must immediately follow" chains. An event that reuses an applied
  ``event_id`` with *different* content is not a duplicate: the validator
  rejects it (``duplicate_event_id``).
* **Read-only from outside**: the validator, the engine and the authoritative
  state are private (``_validator``, ``_engine``). Everything public returns
  copies, so editing what you get back can never change the match state.

Full-match helpers ``replay_match_document`` / ``replay_match_file`` run a whole
saved match through the same loop.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from app.models.common import StrictModel
from app.models.events import EventBase, MatchEvent, match_event_adapter
from app.models.match import MatchDocument, MatchMetadata
from app.state.engine import MatchStateEngine
from app.state.models import LiveMatchState, MatchState
from app.validation import EventValidator, ValidationIssue

IngestStatus = Literal["applied", "duplicate", "rejected"]


class IngestResult(StrictModel):
    status: IngestStatus
    event: MatchEvent | None = Field(default=None, description="The parsed event; null if it failed schema validation.")
    issues: list[ValidationIssue] = Field(default_factory=list, description="Validator issues (rejected events only).")


class MatchIngestor:
    """Feeds one match's events through the validator into the state engine."""

    def __init__(self, metadata: MatchMetadata):
        self._validator = EventValidator(metadata)
        self._engine = MatchStateEngine(metadata)
        self._applied_by_id: dict[str, EventBase] = {}  # private copies, for duplicate detection
        self._rejected: list[IngestResult] = []
        self.duplicates = 0

    # --- reading the state (always copies) ---------------------------------------

    def snapshot(self) -> MatchState:
        """Complete independent copy of the current state, timeline included."""
        return self._engine.snapshot()

    def live_snapshot(self) -> LiveMatchState:
        """Independent copy of the current state without the timeline (cheap; use it after every event)."""
        return self._engine.live_snapshot()

    @property
    def state(self) -> MatchState:
        """Same as ``snapshot()``: a complete copy, made on every access (keep it if you need it twice)."""
        return self._engine.snapshot()

    @property
    def rejected(self) -> list[IngestResult]:
        """Quarantined events with their validation issues (a copy of the list)."""
        return list(self._rejected)

    # --- feeding events ------------------------------------------------------------

    def ingest_line(self, line: str | bytes) -> IngestResult:
        """One line of a JSON Lines stream."""
        try:
            data = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self._reject(self._validator.validate_line(line))  # the validator reports invalid_json
        return self.ingest_event(data)

    def ingest_event(self, data: dict | EventBase) -> IngestResult:
        """One already-decoded event (a dict or a MatchEvent)."""
        duplicate = self._as_duplicate(data)
        if duplicate is not None:
            self._validator.next_position()  # keep the validator's input positions in step with the stream
            self.duplicates += 1
            return IngestResult(status="duplicate", event=duplicate)

        result = self._validator.validate_event(data)
        if not result.accepted:
            return self._reject(result)
        self._engine.apply(result.event)  # the engine stores its own copy
        self._applied_by_id[result.event.event_id] = result.event.model_copy(deep=True)
        return IngestResult(status="applied", event=result.event)

    def finish(self) -> list[ValidationIssue]:
        """End-of-stream checks from the validator (full time reached, final score agrees)."""
        return self._validator.finish()

    # --- internals -----------------------------------------------------------------

    def _as_duplicate(self, data) -> EventBase | None:
        """The parsed event if it is an exact copy of an already-applied event, else None."""
        if isinstance(data, EventBase):
            event = data
        else:
            if not isinstance(data, dict) or data.get("event_id") not in self._applied_by_id:
                return None
            try:
                event = match_event_adapter.validate_python(data)
            except ValidationError:
                return None  # malformed: let the validator report it
        return event if self._applied_by_id.get(event.event_id) == event else None

    def _reject(self, validation_result) -> IngestResult:
        result = IngestResult(status="rejected", event=validation_result.event, issues=validation_result.issues)
        self._rejected.append(result)
        return result


# ---------------------------------------------------------------------------
# Full-match replay
# ---------------------------------------------------------------------------


@dataclass
class ReplayResult:
    state: MatchState
    applied: int
    duplicates: int
    rejected: list[IngestResult]
    end_issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        """True when every event was applied and the end-of-match checks passed."""
        return not self.rejected and not self.end_issues


def replay_events(metadata: MatchMetadata, events: list, until_sequence: int | None = None) -> ReplayResult:
    """Ingest events in order. ``until_sequence`` stops after that sequence number (a mid-match state).

    End-of-match checks run only for a full replay.
    """
    ingestor = MatchIngestor(metadata)
    applied = 0
    for raw in events:
        if until_sequence is not None and sequence_of(raw) is not None and sequence_of(raw) > until_sequence:
            break
        if ingestor.ingest_event(raw).status == "applied":
            applied += 1
    end_issues = ingestor.finish() if until_sequence is None else []
    return ReplayResult(state=ingestor.snapshot(), applied=applied, duplicates=ingestor.duplicates, rejected=ingestor.rejected, end_issues=end_issues)


def replay_match_document(data: MatchDocument | dict, until_sequence: int | None = None) -> ReplayResult:
    """Replay a complete match (a MatchDocument, or the parsed JSON of a match file).

    A dict is not loaded as a ``MatchDocument`` first, because that would stop
    at the first broken event; instead each event goes through the validator.
    Invalid metadata raises ``pydantic.ValidationError`` (nothing can be replayed without it).
    """
    if isinstance(data, MatchDocument):
        return replay_events(data.metadata, list(data.events), until_sequence)
    metadata = MatchMetadata.model_validate(data.get("metadata") if isinstance(data, dict) else None)
    events = data.get("events")
    if not isinstance(events, list):
        raise ValueError("a match document needs an 'events' list")
    return replay_events(metadata, events, until_sequence)


def replay_match_file(path: str | Path, until_sequence: int | None = None) -> ReplayResult:
    return replay_match_document(json.loads(Path(path).read_text(encoding="utf-8")), until_sequence)


def sequence_of(raw) -> int | None:
    if isinstance(raw, EventBase):
        return raw.sequence_number
    value = raw.get("sequence_number") if isinstance(raw, dict) else None
    return value if isinstance(value, int) else None
