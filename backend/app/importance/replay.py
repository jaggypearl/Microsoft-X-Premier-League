"""Integration: MatchIngestor -> AnalyticsEngine -> ImportanceDetector, one event at a time.

``ImportancePipeline`` is the minimal adapter that gives the detector honest
pre-event and post-event snapshots. It keeps the snapshots taken after the
previous accepted event and reuses them as the next event's "before"
snapshots, so nothing is reconstructed and nothing is read ahead::

    pipeline = ImportancePipeline(metadata)
    for line in jsonl_stream:
        step = pipeline.ingest_line(line)        # or ingest_event(dict_or_MatchEvent)
        step.ingest.status                       # "applied" | "duplicate" | "rejected"
        step.detection.triggers if step.detection else []
    finish = pipeline.finish()                   # end-of-match checks + flush

Rejected and duplicate deliveries never reach the detector. Full-match replay
(``replay_match_file``) is literally this loop.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from app.analytics.engine import AnalyticsEngine
from app.analytics.models import MatchAnalyticsSnapshot
from app.importance.detector import ImportanceDetector
from app.importance.models import (
    CommentaryTrigger, DetectionResult, EventBoundary, ImportanceConfig, ImportanceEvaluation,
)
from app.models.match import MatchDocument, MatchMetadata
from app.state.ingestion import IngestResult, MatchIngestor, sequence_of
from app.state.models import LiveMatchState
from app.validation import ValidationIssue
from app.validation.validator import check_document_shape


@dataclass
class PipelineStep:
    """What happened to one delivered event."""

    ingest: IngestResult
    boundary: EventBoundary | None = None      # only for applied events
    detection: DetectionResult | None = None   # only for applied events


@dataclass
class PipelineFinish:
    end_issues: list[ValidationIssue]
    detection: DetectionResult


class ImportancePipeline:
    """Validated ingestion, analytics and importance detection for one match."""

    def __init__(self, metadata: MatchMetadata, config: ImportanceConfig | None = None):
        self._ingestor = MatchIngestor(metadata)
        state = self._ingestor.live_snapshot()
        self._analytics = AnalyticsEngine(state)
        self._detector = ImportanceDetector(state, config)
        self._state: LiveMatchState = state
        self._analytics_snapshot: MatchAnalyticsSnapshot = self._analytics.snapshot()

    @property
    def config(self) -> ImportanceConfig:
        return self._detector.config

    @property
    def rejected(self) -> list[IngestResult]:
        return self._ingestor.rejected

    @property
    def duplicates(self) -> int:
        return self._ingestor.duplicates

    def analytics_snapshot(self) -> MatchAnalyticsSnapshot:
        """Analytics after the last accepted event (a detached copy)."""
        return self._analytics_snapshot.model_copy(deep=True)

    def ingest_line(self, line: str | bytes) -> PipelineStep:
        return self._step(self._ingestor.ingest_line(line))

    def ingest_event(self, data) -> PipelineStep:
        return self._step(self._ingestor.ingest_event(data))

    def finish(self) -> PipelineFinish:
        return PipelineFinish(end_issues=self._ingestor.finish(), detection=self._detector.finish())

    def _step(self, result: IngestResult) -> PipelineStep:
        if result.status != "applied":
            return PipelineStep(ingest=result)
        state_after = self._ingestor.live_snapshot()
        self._analytics.consume(result, state_after)
        analytics_after = self._analytics.snapshot()
        boundary = EventBoundary(
            event=result.event, state_before=self._state, state_after=state_after,
            analytics_before=self._analytics_snapshot, analytics_after=analytics_after,
        )
        detection = self._detector.process(boundary)
        self._state, self._analytics_snapshot = state_after, analytics_after
        return PipelineStep(ingest=result, boundary=boundary, detection=detection)


# ---------------------------------------------------------------------------
# Full-match replay
# ---------------------------------------------------------------------------


@dataclass
class ImportanceReplayResult:
    match_id: str
    config: ImportanceConfig
    triggers: list[CommentaryTrigger]
    evaluations: list[ImportanceEvaluation]   # every evaluation, in decision order
    analytics: MatchAnalyticsSnapshot          # after the last accepted event
    applied: int
    duplicates: int
    rejected: list[IngestResult]
    end_issues: list[ValidationIssue] = field(default_factory=list)
    document_issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (self.rejected or self.end_issues or self.document_issues)

    def decision_counts(self) -> dict[str, int]:
        counts = {"emitted": 0, "below_threshold": 0, "suppressed_cooldown": 0, "deferred_awaiting_followup": 0, "no_signal": 0}
        for evaluation in self.evaluations:
            counts[evaluation.decision] += 1
        return counts


def replay_events(metadata: MatchMetadata, events: list, until_sequence: int | None = None,
                  config: ImportanceConfig | None = None) -> ImportanceReplayResult:
    """Stop inclusively at a sequence number. Only a full replay runs finish() (and flushes)."""
    if until_sequence is not None and until_sequence < 0:
        raise ValueError("until_sequence must be nonnegative")
    pipeline = ImportancePipeline(metadata, config)
    triggers: list[CommentaryTrigger] = []
    evaluations: list[ImportanceEvaluation] = []
    applied = 0
    for raw in events:
        sequence = sequence_of(raw)
        if until_sequence is not None and sequence is not None and sequence > until_sequence:
            break
        step = pipeline.ingest_event(raw)
        if step.detection is not None:
            applied += 1
            triggers.extend(step.detection.triggers)
            evaluations.extend(step.detection.evaluations)
    end_issues: list[ValidationIssue] = []
    if until_sequence is None:
        finish = pipeline.finish()
        end_issues = finish.end_issues
        triggers.extend(finish.detection.triggers)
        evaluations.extend(finish.detection.evaluations)
    return ImportanceReplayResult(
        match_id=metadata.match_id, config=pipeline.config, triggers=triggers, evaluations=evaluations,
        analytics=pipeline.analytics_snapshot(), applied=applied, duplicates=pipeline.duplicates,
        rejected=pipeline.rejected, end_issues=end_issues,
    )


def replay_match_document(data: MatchDocument | dict, until_sequence: int | None = None,
                          config: ImportanceConfig | None = None) -> ImportanceReplayResult:
    if isinstance(data, MatchDocument):
        return replay_events(data.metadata, list(data.events), until_sequence, config)
    # Reuse document validation, but leave individual events to MatchIngestor.
    issues, metadata, events = check_document_shape(data)
    if metadata is None or events is None:
        raise ValueError("; ".join(issue.describe() for issue in issues))
    result = replay_events(metadata, events, until_sequence, config)
    result.document_issues = issues
    return result


def replay_match_file(path: str | Path, until_sequence: int | None = None,
                      config: ImportanceConfig | None = None) -> ImportanceReplayResult:
    return replay_match_document(json.loads(Path(path).read_text(encoding="utf-8")), until_sequence, config)
