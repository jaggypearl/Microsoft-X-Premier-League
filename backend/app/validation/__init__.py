"""Event validation layer (Phase 2A).

Checks that events follow the JSON contract (schema) and the match rules
(players, substitutions, possession, shots/goals, score, lifecycle). It keeps
only the minimal context needed to judge the next event, with no statistics
or timeline; the authoritative match state is built by the Match State Engine
(``app.state``) from the events accepted here.

Public API (see validator.py for usage examples):

* ``EventValidator(metadata)`` - incremental mode: ``validate_line`` (JSON text) or
  ``validate_event`` (dict / MatchEvent), then ``finish`` after the last event.
* ``validate_match_document(data)`` / ``validate_match_file(path)`` - full-match mode.
* ``ValidationIssue``, ``EventResult``, ``MatchValidationReport``, ``ISSUE_CODES``.
"""

from app.validation.issues import ISSUE_CODES, EventResult, MatchValidationReport, ValidationIssue
from app.validation.validator import EventValidator, validate_match_document, validate_match_file

__all__ = [
    "ISSUE_CODES",
    "EventResult",
    "EventValidator",
    "MatchValidationReport",
    "ValidationIssue",
    "validate_match_document",
    "validate_match_file",
]
