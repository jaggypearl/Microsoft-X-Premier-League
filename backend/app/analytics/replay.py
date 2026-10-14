"""Reconstruct analytics using exactly the incremental ingestion path."""

import json
from dataclasses import dataclass, field
from pathlib import Path

from app.analytics.engine import AnalyticsEngine
from app.analytics.models import MatchAnalyticsSnapshot
from app.models.match import MatchDocument, MatchMetadata
from app.state.ingestion import IngestResult, MatchIngestor, sequence_of
from app.validation import ValidationIssue
from app.validation.validator import check_document_shape


@dataclass
class AnalyticsReplayResult:
    analytics: MatchAnalyticsSnapshot
    duplicates: int
    rejected: list[IngestResult]
    end_issues: list[ValidationIssue] = field(default_factory=list)
    document_issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (self.rejected or self.end_issues or self.document_issues)


def replay_events(metadata: MatchMetadata, events: list, until_sequence: int | None = None) -> AnalyticsReplayResult:
    """Stop inclusively at a sequence number; only full replays run finish()."""
    if until_sequence is not None and until_sequence < 0:
        raise ValueError("until_sequence must be nonnegative")
    ingestor = MatchIngestor(metadata)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    for raw in events:
        sequence = sequence_of(raw)
        if until_sequence is not None and sequence is not None and sequence > until_sequence:
            break
        result = ingestor.ingest_event(raw)
        if result.status == "applied":
            engine.consume(result, ingestor.live_snapshot())
    return AnalyticsReplayResult(
        analytics=engine.snapshot(), duplicates=ingestor.duplicates, rejected=ingestor.rejected,
        end_issues=ingestor.finish() if until_sequence is None else [],
    )


def replay_match_document(data: MatchDocument | dict, until_sequence: int | None = None) -> AnalyticsReplayResult:
    if isinstance(data, MatchDocument):
        return replay_events(data.metadata, data.events, until_sequence)
    # Reuse document validation, but leave individual events to MatchIngestor.
    issues, metadata, events = check_document_shape(data)
    if metadata is None or events is None:
        raise ValueError("; ".join(issue.describe() for issue in issues))
    result = replay_events(metadata, events, until_sequence)
    result.document_issues = issues
    return result


def replay_match_file(path: str | Path, until_sequence: int | None = None) -> AnalyticsReplayResult:
    return replay_match_document(json.loads(Path(path).read_text(encoding="utf-8")), until_sequence)
