"""Stateful football-rule checks for generated matches (test helper).

Phase 1 implemented these rules here as a test-only oracle. In Phase 2A they
moved into the production validator (``app.validation``); this wrapper keeps
the old ``check_match`` entry point so existing tests read the same.
"""

from __future__ import annotations

from app.models.match import MatchDocument
from app.validation import validate_match_document


def check_match(document: MatchDocument) -> None:
    """Raise AssertionError listing every rule the match breaks."""
    report = validate_match_document(document)
    assert report.valid, f"{len(report.issues)} validation issue(s):\n" + "\n".join(issue.describe() for issue in report.issues[:20])
