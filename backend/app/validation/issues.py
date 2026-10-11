"""Structured validation results: what went wrong, where, and why.

Two kinds of problem are reported:

* ``schema`` - the data does not match the JSON contract in ``app.models``
  (not JSON at all, a missing or unknown field, a wrong type, a value out of
  range...). Pydantic finds these before any football rule is looked at.
* ``rule`` - the event is well-formed but impossible in *this* match, given its
  metadata and the events accepted before it (unknown player, player not on the
  pitch, wrong running score, ...).

Every issue has a stable ``code`` from ``ISSUE_CODES`` so other components and
tests can react to a specific problem without parsing the human message.
Docs: docs/DATA_CONTRACTS.md, section "Event validation".
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationError, field_validator

from app.models.common import StrictModel
from app.models.events import EVENT_TYPES, MatchEvent

IssueKind = Literal["schema", "rule"]

# code -> (kind, one-line meaning). Keep in sync with docs/DATA_CONTRACTS.md
# (a test checks that every code is documented there).
ISSUE_CODES: dict[str, tuple[IssueKind, str]] = {
    # --- Schema (Pydantic contract) ---
    "invalid_json": ("schema", "The text is not valid JSON."),
    "schema_violation": ("schema", "The data does not match the Pydantic contract."),
    # --- Stream identity and order ---
    "match_id_mismatch": ("rule", "match_id differs from the match being validated."),
    "duplicate_event_id": ("rule", "event_id was already used by an earlier event."),
    "sequence_not_increasing": ("rule", "sequence_number is not after the previous one (duplicate or out of order)."),
    "sequence_gap": ("rule", "sequence_number skips ahead: events are missing or were rejected as malformed."),
    # --- References to teams and players ---
    "unknown_team": ("rule", "A team ID is neither the home nor the away team."),
    "unknown_player": ("rule", "A player ID is not in either team's match squad (XI + bench)."),
    "player_wrong_team": ("rule", "A player is on the wrong side for their role (e.g. pass to an opponent)."),
    "pass_to_self": ("rule", "A completed pass names the passer as recipient."),
    "unknown_related_event": ("rule", "related_event_id does not name an earlier accepted event."),
    # --- Match lifecycle and clock ---
    "event_not_allowed_in_phase": ("rule", "This event type cannot happen at this stage of the match."),
    "wrong_period": ("rule", "period does not match the stage of the match."),
    "clock_backwards": ("rule", "The match clock is earlier than the previous accepted event."),
    "period_marker_clock": ("rule", "A kickoff/halftime/full-time marker is at an impossible time."),
    "added_time_mismatch": ("rule", "added_time_minutes differs from the match metadata."),
    "wrong_kickoff_team": ("rule", "The wrong team kicks off this half."),
    # --- Who is on the pitch ---
    "player_not_on_pitch": ("rule", "A player who is not currently on the pitch takes part."),
    "substitution_player_out_not_on_pitch": ("rule", "The player being substituted off is not on the pitch."),
    "substitution_player_in_unavailable": ("rule", "The player coming on is not an unused substitute."),
    "substitution_limit_exceeded": ("rule", "The team has already used all its substitutions."),
    "save_by_non_goalkeeper": ("rule", "A save is credited to a player who is not a goalkeeper."),
    # --- Possession ---
    "possession_mismatch": ("rule", "The event is made by the wrong team for who has the ball."),
    "ball_holder_mismatch": ("rule", "After a completed pass, the next on-ball action is not by the recipient."),
    # --- Shots, goals and cards ---
    "shot_followup_missing": ("rule", "A goal/saved shot is not immediately followed by its goal/save event."),
    "shot_reference_invalid": ("rule", "A goal/save does not match the shot immediately before it."),
    "second_yellow_card": ("rule", "A player is booked twice (second yellows are not in contract 1.0)."),
    "card_without_foul": ("rule", "A yellow card does not immediately follow the referenced foul by the same player."),
    # --- Score ---
    "score_mismatch": ("rule", "A score in an event differs from the running score of accepted goals."),
    # --- End of match (reported by finish(), not tied to one event) ---
    "match_incomplete": ("rule", "The event stream ended before the full_time event."),
    "final_score_mismatch": ("rule", "metadata.final_score differs from the accepted goal events."),
}


class ValidationIssue(StrictModel):
    """One problem found by the validator."""

    kind: IssueKind
    code: str = Field(description="Stable machine-readable code, a key of ISSUE_CODES.")
    message: str = Field(description="Human-readable explanation.")
    event_id: str | None = Field(default=None, description="Null when unknown (e.g. invalid JSON) or not about one event.")
    sequence_number: int | None = None
    event_type: str | None = None
    position: int | None = Field(default=None, description="1-based position of the event in the input (line or list index).")
    field: str | None = Field(default=None, description="Dotted path of the field involved, e.g. 'details.player_in_id'.")

    @field_validator("code")
    @classmethod
    def code_must_be_known(cls, code: str) -> str:
        if code not in ISSUE_CODES:
            raise ValueError(f"unknown issue code {code!r}; add it to ISSUE_CODES and the docs")
        return code

    def describe(self) -> str:
        """One-line summary for logs and the CLI."""
        where = f"#{self.position}" if self.position is not None else "match"
        if self.event_id:
            where += f" {self.event_id}"
        if self.event_type:
            where += f" ({self.event_type})"
        field = f" {self.field}:" if self.field else ""
        return f"[{self.kind}/{self.code}] {where}:{field} {self.message}"


class EventResult(StrictModel):
    """Outcome of validating one event in incremental mode."""

    accepted: bool
    event: MatchEvent | None = Field(default=None, description="The parsed event; null if it failed schema validation.")
    issues: list[ValidationIssue] = Field(default_factory=list)


class MatchValidationReport(StrictModel):
    """Outcome of validating a complete match document."""

    match_id: str | None
    events_checked: int
    events_rejected: int
    issues: list[ValidationIssue]

    @property
    def valid(self) -> bool:
        return not self.issues

    def codes(self) -> list[str]:
        """Issue codes in the order found (handy in tests)."""
        return [issue.code for issue in self.issues]


def issues_from_pydantic(
    error: ValidationError,
    *,
    field_prefix: str = "",
    event_id: str | None = None,
    sequence_number: int | None = None,
    event_type: str | None = None,
    position: int | None = None,
) -> list[ValidationIssue]:
    """Turn a Pydantic ValidationError into one schema issue per problem."""
    issues = []
    for detail in error.errors():
        location = list(detail["loc"])
        # For the event union, Pydantic prefixes the location with the chosen
        # event type (e.g. ("pass", "details", "outcome")); drop that tag.
        if location and location[0] in EVENT_TYPES:
            location = location[1:]
        if detail["type"] in ("union_tag_invalid", "union_tag_not_found"):
            location = ["event_type"]
        field = ".".join(str(part) for part in location)
        if field_prefix:
            field = f"{field_prefix}.{field}" if field else field_prefix

        message = detail["msg"].removeprefix("Value error, ")
        bad_value = detail.get("input")
        if isinstance(bad_value, (str, int, float, bool)) and detail["type"] != "json_invalid":
            message += f" (got {bad_value!r})"

        issues.append(
            ValidationIssue(
                kind="schema",
                code="invalid_json" if detail["type"] == "json_invalid" else "schema_violation",
                message=message,
                event_id=event_id,
                sequence_number=sequence_number,
                event_type=event_type,
                position=position,
                field=field or None,
            )
        )
    return issues
