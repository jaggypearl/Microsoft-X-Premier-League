"""Phase 4: deterministic importance detection and commentary triggers.

Decides which accepted events and match-state changes deserve attention from
a future AI commentary layer. It scores, classifies, consolidates and
rate-limits moments; it never writes commentary text and never calls an LLM.

* ``models``   - trigger contract (schema 1.0), ``ImportanceConfig``, ``EventBoundary``.
* ``rules``    - pure scoring rules (goal, chance, card, substitution, milestones,
  momentum, probability) and signal consolidation.
* ``detector`` - ``ImportanceDetector``: stateful follow-ups, hysteresis, cooldowns.
* ``replay``   - ``ImportancePipeline`` (MatchIngestor -> AnalyticsEngine -> detector)
  and full-match replay helpers.
* ``cli``      - ``python -m app.importance replay``.
"""

from app.importance.detector import ImportanceDetector, PressureMonitor
from app.importance.models import (
    DETECTOR_VERSION, TRIGGER_SCHEMA_VERSION, CommentaryTrigger, DetectionResult, EventBoundary,
    ImportanceConfig, ImportanceEvaluation,
)
from app.importance.replay import (
    ImportancePipeline, ImportanceReplayResult, PipelineStep, replay_events, replay_match_document, replay_match_file,
)

__all__ = [
    "DETECTOR_VERSION", "TRIGGER_SCHEMA_VERSION", "CommentaryTrigger", "DetectionResult", "EventBoundary",
    "ImportanceConfig", "ImportanceDetector", "ImportanceEvaluation", "ImportancePipeline",
    "ImportanceReplayResult", "PipelineStep", "PressureMonitor",
    "replay_events", "replay_match_document", "replay_match_file",
]
