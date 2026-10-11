"""Event validation in two modes that share exactly the same rules.

Incremental mode (live streams) - validate one event at a time::

    validator = EventValidator(metadata)          # metadata: MatchMetadata
    for line in jsonl_stream:
        result = validator.validate_line(line)    # JSON text; use validate_event for a dict/MatchEvent
        if result.accepted:
            ...pass result.event downstream...
        else:
            ...log/quarantine result.issues; do NOT apply the event...
    end_issues = validator.finish()               # after the last event

Full-match mode - validate a complete match document and get every issue::

    report = validate_match_file("data/generated/sim_BOU_ARS_42.json")
    report.valid, report.issues

Full-match mode is literally a loop over ``EventValidator``, so the two modes
cannot drift apart.

Rejection policy: an event is accepted only if it has no issues. A rejected
event never changes the match facts in the context (players, score, ...). It
does still count as "arrived" for the sequence number and event ID checks.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from app.models.events import EventBase, match_event_adapter
from app.models.match import MatchDocument, MatchMetadata
from app.validation.context import ValidationContext
from app.validation.issues import (
    ISSUE_CODES,
    EventResult,
    MatchValidationReport,
    ValidationIssue,
    issues_from_pydantic,
)
from app.validation.rules import check_event

DOCUMENT_KEYS = {"schema_version", "event_schema_version", "metadata", "events"}


class EventValidator:
    """Validates the events of one match, in order, one at a time."""

    def __init__(self, metadata: MatchMetadata):
        self.context = ValidationContext.from_metadata(metadata)

    def validate_line(self, line: str | bytes) -> EventResult:
        """Check one line of a JSON Lines stream (JSON text for one event)."""
        try:
            data = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:  # bytes that are not UTF-8 are not JSON either
            position = self.next_position()
            self.context.previous_event = None  # something arrived, so nothing "immediately follows" the last good event
            issue = ValidationIssue(kind="schema", code="invalid_json", message=f"not valid JSON: {error}", position=position)
            return EventResult(accepted=False, issues=[issue])
        return self.validate_event(data)

    def validate_event(self, data: dict | EventBase) -> EventResult:
        """Check one already-decoded event (a dict or a MatchEvent) against the contract and the match so far.

        Accepted events update the context; rejected ones do not.
        """
        ctx = self.context
        position = self.next_position()

        event, schema_issues = parse_with_issues(data, position)
        if event is None:
            ctx.previous_event = None
            return EventResult(accepted=False, issues=schema_issues)

        issues = [
            ValidationIssue(
                kind=ISSUE_CODES[violation.code][0],
                code=violation.code,
                message=violation.message,
                event_id=event.event_id,
                sequence_number=event.sequence_number,
                event_type=event.event_type,
                position=position,
                field=violation.field,
            )
            for violation in check_event(event, ctx)
        ]
        ctx.record_arrival(event)
        if issues:
            ctx.previous_event = None
            return EventResult(accepted=False, event=event, issues=issues)
        ctx.apply(event)
        return EventResult(accepted=True, event=event)

    def next_position(self) -> int:
        """Count every submission (even malformed ones) so issues can say where they are."""
        self.context.events_received += 1
        return self.context.events_received

    def finish(self) -> list[ValidationIssue]:
        """End-of-stream checks: the match reached full time and the final score agrees."""
        ctx = self.context
        issues = []
        if ctx.phase != "finished":
            issues.append(
                ValidationIssue(
                    kind="rule",
                    code="match_incomplete",
                    message=f"the stream ended in phase {ctx.phase!r}, without an accepted full_time event",
                )
            )
        final = ctx.metadata.final_score
        if (final.home, final.away) != ctx.score():
            home, away = ctx.score()
            issues.append(
                ValidationIssue(
                    kind="rule",
                    code="final_score_mismatch",
                    message=f"metadata.final_score is {final.home}-{final.away}, but accepted goal events give {home}-{away}",
                    field="metadata.final_score",
                )
            )
        return issues


def parse_with_issues(data, position: int):
    """Schema step. Returns (event, []) or (None, [schema issues])."""
    if isinstance(data, EventBase):
        return data, []  # already a validated model
    try:
        # validate_python (not parse_event): `data` is already decoded, so a
        # string here is a wrong type, not JSON text to decode again.
        return match_event_adapter.validate_python(data), []
    except ValidationError as error:
        # Best effort: name the event even though it is malformed.
        where = data if isinstance(data, dict) else {}
        event_id = where.get("event_id") if isinstance(where.get("event_id"), str) else None
        sequence = where.get("sequence_number") if isinstance(where.get("sequence_number"), int) else None
        event_type = where.get("event_type") if isinstance(where.get("event_type"), str) else None
        return None, issues_from_pydantic(error, event_id=event_id, sequence_number=sequence, event_type=event_type, position=position)


# ---------------------------------------------------------------------------
# Full-match mode
# ---------------------------------------------------------------------------


def validate_match_document(data: MatchDocument | dict | str | bytes) -> MatchValidationReport:
    """Validate a complete match (model, parsed JSON dict, or JSON text) and report every issue.

    Unlike ``MatchDocument.model_validate`` (which stops at the first problem),
    this keeps going and returns all schema and rule issues it can find.
    """
    if isinstance(data, MatchDocument):
        return run_events(data.metadata, list(data.events))

    issues, metadata, events = check_document_shape(data)
    if metadata is None or events is None:
        # Without valid metadata (teams, lineups) the events cannot be judged.
        match_id = metadata.match_id if metadata is not None else None
        return MatchValidationReport(match_id=match_id, events_checked=0, events_rejected=0, issues=issues)
    # Other top-level problems (e.g. a wrong version) are reported, and the events still checked.
    return run_events(metadata, events, document_issues=issues)


def validate_match_file(path: str | Path) -> MatchValidationReport:
    """Full-match validation of a JSON file on disk."""
    return validate_match_document(Path(path).read_text(encoding="utf-8"))


def run_events(metadata: MatchMetadata, events: list, document_issues: list[ValidationIssue] | None = None) -> MatchValidationReport:
    validator = EventValidator(metadata)
    issues = list(document_issues or [])
    rejected = 0
    for event in events:
        result = validator.validate_event(event)
        if not result.accepted:
            rejected += 1
            issues += result.issues
    issues += validator.finish()
    return MatchValidationReport(match_id=metadata.match_id, events_checked=len(events), events_rejected=rejected, issues=issues)


def check_document_shape(data: dict | str | bytes):
    """Top level of a match document. Returns (issues, metadata or None, raw events or None)."""
    if isinstance(data, (str, bytes)):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as error:
            return [ValidationIssue(kind="schema", code="invalid_json", message=f"not valid JSON: {error}")], None, None
    if not isinstance(data, dict):
        return [ValidationIssue(kind="schema", code="schema_violation", message="a match document must be a JSON object")], None, None

    issues = []
    for key in sorted(set(data) - DOCUMENT_KEYS):
        issues.append(ValidationIssue(kind="schema", code="schema_violation", message="unknown top-level field", field=key))
    for key in ("schema_version", "event_schema_version"):
        if data.get(key) != "1.0":
            issues.append(ValidationIssue(kind="schema", code="schema_violation", message=f"must be '1.0' (got {data.get(key)!r})", field=key))

    metadata = None
    try:
        metadata = MatchMetadata.model_validate(data.get("metadata"))
    except ValidationError as error:
        issues += issues_from_pydantic(error, field_prefix="metadata")

    events = data.get("events")
    if not isinstance(events, list):
        issues.append(ValidationIssue(kind="schema", code="schema_violation", message="must be a list of events", field="events"))
        events = None
    return issues, metadata, events
