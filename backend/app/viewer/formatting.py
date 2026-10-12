"""Turn match metadata and events into readable terminal text.

Everything here is a pure function of the contract models in ``app.models``:
it returns strings and never prints, sleeps, simulates or validates. That keeps
the presentation easy to test and independent from the rest of the pipeline.

Facts shown are only ones present in the data: player and team names come
from the match metadata (lineups), scores from the events' own score fields.
Nothing is computed or guessed here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.models.events import Coordinates, Score
from app.models.match import LineupPlayer, MatchMetadata, TeamSheet
from app.validation.issues import ValidationIssue

RULE_WIDTH = 80

# Short label shown in the "event type" column, one per contract event type.
EVENT_LABELS: dict[str, str] = {
    "kickoff": "KICK-OFF",
    "second_half_kickoff": "2ND HALF",
    "pass": "PASS",
    "possession_change": "POSSESSION",
    "tackle": "TACKLE",
    "foul": "FOUL",
    "shot": "SHOT",
    "save": "SAVE",
    "goal": "GOAL!",
    "yellow_card": "YELLOW",
    "substitution": "SUB",
    "halftime": "HALF-TIME",
    "full_time": "FULL-TIME",
}
LABEL_WIDTH = max(len(label) for label in EVENT_LABELS.values())

# A 3-character marker at the start of each line makes key moments stand out
# even when colour is off. Everything else gets blank space.
MARKERS: dict[str, str] = {
    "kickoff": "===",
    "second_half_kickoff": "===",
    "halftime": "===",
    "full_time": "===",
    "goal": "***",
    "substitution": "<->",
    "yellow_card": "[Y]",
}
NO_MARKER = "   "

# Colour per event type (only used when colour is enabled).
EVENT_STYLES: dict[str, tuple[str, ...]] = {
    "kickoff": ("bold", "magenta"),
    "second_half_kickoff": ("bold", "magenta"),
    "halftime": ("bold", "magenta"),
    "full_time": ("bold", "magenta"),
    "goal": ("bold", "green"),
    "substitution": ("cyan",),
    "yellow_card": ("yellow",),
    "shot": ("bold",),
    "save": ("bold",),
    "possession_change": ("dim",),
}

ANSI_CODES = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "magenta": "35", "cyan": "36"}


@dataclass
class Painter:
    """Wraps text in ANSI colour codes, or returns it unchanged when disabled."""

    enabled: bool = False

    def __call__(self, text: str, *styles: str) -> str:
        if not self.enabled or not styles or not text:
            return text
        codes = ";".join(ANSI_CODES[style] for style in styles)
        return f"\033[{codes}m{text}\033[0m"


# ---------------------------------------------------------------------------
# Name lookups
# ---------------------------------------------------------------------------


@dataclass
class MatchView:
    """Lookups the formatter needs: player and team names from the metadata."""

    metadata: MatchMetadata
    player_names: dict[str, str]
    team_names: dict[str, str]

    @classmethod
    def from_metadata(cls, metadata: MatchMetadata) -> MatchView:
        sheets = (metadata.home_team, metadata.away_team)
        players = {p.player_id: p.display_name for sheet in sheets for p in sheet.starting_xi + sheet.bench}
        teams = {sheet.team_id: sheet.short_name for sheet in sheets}
        return cls(metadata=metadata, player_names=players, team_names=teams)

    def player(self, player_id: str | None) -> str:
        if player_id is None:
            return "-"
        # An unknown ID only appears in invalid data; show it as-is rather than guess a name.
        return self.player_names.get(player_id, f"{player_id} (not in squads)")

    def team(self, team_id: str | None) -> str:
        if team_id is None:
            return ""
        return self.team_names.get(team_id, f"{team_id} (unknown team)")

    @property
    def team_width(self) -> int:
        return max(len(name) for name in self.team_names.values())

    def score(self, score: Score) -> str:
        """e.g. 'BOU 1–0 ARS' (home first)."""
        return f"{self.metadata.home_team.team_id} {score.home}–{score.away} {self.metadata.away_team.team_id}"


# ---------------------------------------------------------------------------
# Small value formatters
# ---------------------------------------------------------------------------


def format_clock(event) -> str:
    """Period and elapsed match time, e.g. '2H 57:24'.

    The period is shown because added time makes the clock alone ambiguous:
    '46:10' can be first-half added time (1H) or early second half (2H).
    """
    return f"{event.period}H {event.minute:02d}:{event.second:02d}"


def format_point(point: Coordinates) -> str:
    return f"({point.x:g}, {point.y:g})"


def format_coordinates(event) -> str | None:
    """Pitch location(s) of the event, or None when the event has none."""
    if event.coordinates is None:
        return None
    text = format_point(event.coordinates)
    if event.event_type == "pass":
        text += f" → {format_point(event.details.end_coordinates)}"
    return text


def readable(code: str) -> str:
    """'goal_kick' -> 'goal kick'."""
    return code.replace("_", " ")


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


def event_parts(event, view: MatchView) -> list[str]:
    """The event-specific columns (players, outcome, score), in reading order."""
    d = event.details
    kind = event.event_type
    actor = view.player(event.player_id)

    if kind in ("kickoff", "second_half_kickoff"):
        return [actor]
    if kind == "pass":
        if d.outcome == "complete":
            return [f"{actor} → {view.player(d.recipient_id)}"]
        return [actor, "Incomplete"]
    if kind == "possession_change":
        return [actor, f"Won from {view.team(d.losing_team_id)} ({readable(d.cause)})"]
    if kind == "tackle":
        return [f"{actor} on {view.player(d.tackled_player_id)}", d.outcome.capitalize()]
    if kind == "foul":
        return [f"{actor} on {view.player(d.fouled_player_id)}"]
    if kind == "shot":
        outcomes = {"goal": "On target – goal", "saved": "On target – saved", "missed": "Off target"}
        if d.outcome == "blocked":
            return [actor, f"Blocked by {view.player(d.blocked_by_player_id)}"]
        return [actor, outcomes[d.outcome]]
    if kind == "save":
        return [actor, f"{d.result.capitalize()} shot from {view.player(d.shooter_id)}"]
    if kind == "goal":
        parts = [actor]
        if d.assist_player_id is not None:
            parts.append(f"Assisted by {view.player(d.assist_player_id)}")
        parts.append(f"Score: {view.score(d.score_after)}")
        return parts
    if kind == "yellow_card":
        return [actor, f"for {readable(d.reason)}"]
    if kind == "substitution":
        return [f"{view.player(d.player_out_id)} OFF → {view.player(d.player_in_id)} ON"]
    if kind in ("halftime", "full_time"):
        return [view.score(d.score), f"+{d.added_time_minutes} min added time"]
    return []  # an event type added to the contract later: still shown, just without extras


def related_references(event) -> list[str]:
    """IDs of other events this one points to (detailed mode)."""
    d = event.details
    refs = []
    if getattr(d, "shot_event_id", None):
        refs.append(f"shot {d.shot_event_id}")
    if getattr(d, "related_event_id", None):
        refs.append(f"related {d.related_event_id}")
    return refs


def format_event(
    event,
    view: MatchView,
    *,
    detailed: bool = False,
    score: Score | None = None,
    issues: Sequence[ValidationIssue] = (),
    painter: Painter | None = None,
) -> str:
    """Render one event as one line (compact) or a few lines (detailed).

    ``score`` is the score after this event, shown in detailed mode. ``issues``
    are validator issues; when present the event is flagged as rejected.
    """
    paint = painter or Painter()
    kind = event.event_type
    label = EVENT_LABELS.get(kind, kind.upper())

    columns = [format_clock(event), label.ljust(LABEL_WIDTH)]
    if event.team_id is not None:
        columns.append(view.team(event.team_id).ljust(view.team_width))
    columns += event_parts(event, view)
    if detailed:
        location = format_coordinates(event)
        if location:
            columns.append(location)

    marker = "!!!" if issues else MARKERS.get(kind, NO_MARKER)
    styles = ("red",) if issues else EVENT_STYLES.get(kind, ())
    lines = [paint(f"{marker} " + " | ".join(columns).rstrip(), *styles)]

    if detailed:
        info = [f"seq {event.sequence_number}", event.event_id]
        if score is not None:
            info.append(f"score {view.score(score)}")
        info += related_references(event)
        lines.append(paint("      " + " · ".join(info), "dim"))
    for issue in issues:
        lines.append(paint(f"      REJECTED by validator: {issue.describe()}", "red"))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Header and footer
# ---------------------------------------------------------------------------


def lineup_line(player: LineupPlayer) -> str:
    number = f"{player.shirt_number:>2}" if player.shirt_number is not None else "--"
    return f"  {number} {player.position.value:<3} {player.display_name}"


def team_column(sheet: TeamSheet, side: str) -> list[str]:
    lines = [f"{sheet.name} ({side}) · {sheet.formation}", "Starting XI"]
    lines += [lineup_line(p) for p in sheet.starting_xi]
    lines.append("Substitutes")
    lines += [lineup_line(p) for p in sheet.bench] or ["  (none)"]
    return lines


def side_by_side(left: list[str], right: list[str], width: int) -> list[str]:
    """Two columns of text; long left entries are cut so the right column stays aligned."""
    rows = max(len(left), len(right))
    left = left + [""] * (rows - len(left))
    right = right + [""] * (rows - len(right))
    out = []
    for a, b in zip(left, right):
        a = a if len(a) < width else a[: width - 2] + "…"
        out.append(f" {a.ljust(width)}{b}".rstrip())
    return out


def format_header(view: MatchView, *, detailed: bool = False, painter: Painter | None = None) -> str:
    paint = painter or Painter()
    meta = view.metadata
    sim = meta.simulation
    rule = "=" * RULE_WIDTH
    kickoff_team = view.team(meta.kickoff_team_id)
    lines = [
        rule,
        paint(" INSIDE THE GAME · Developer Match Viewer", "bold"),
        paint(f" {meta.data_origin.upper()} MATCH — fictional events, not real match data", "yellow"),
        rule,
        f" Match ID    : {meta.match_id}",
        f" Fixture     : {meta.home_team.name} (home) vs {meta.away_team.name} (away)",
        f" Competition : {meta.competition} · {meta.season}",
        f" Seed        : {sim.seed}   (simulator {sim.simulator_version}, rosters {meta.roster_version})",
        f" Kick-off    : {kickoff_team}",
        "",
    ]
    columns = side_by_side(team_column(meta.home_team, "home"), team_column(meta.away_team, "away"), width=RULE_WIDTH // 2)
    lines += columns
    lines.append(rule)
    if detailed:
        lines.append(" Coordinates are 0-100 in the acting team's frame: x=0 own goal line, x=100 opponent's goal line, y=50 centre.")
        lines.append(rule)
    return "\n".join(lines)


def format_footer(
    view: MatchView,
    final_score: Score | None,
    goals: Sequence,
    *,
    shown: int,
    total: int,
    important_only: bool,
    painter: Painter | None = None,
) -> str:
    """Final score and goal list. ``final_score`` comes from the full_time event;
    if there was none (an incomplete match), the metadata's final score is shown and labelled."""
    paint = painter or Painter()
    meta = view.metadata
    rule = "=" * RULE_WIDTH
    if final_score is not None:
        source = ""
    else:
        final_score, source = meta.final_score, "  (from metadata: no full_time event was shown)"
    lines = [
        rule,
        paint(f" FINAL SCORE: {meta.home_team.name} {final_score.home}–{final_score.away} {meta.away_team.name}", "bold", "green") + source,
    ]
    for goal in goals:
        assist = f", assist {view.player(goal.details.assist_player_id)}" if goal.details.assist_player_id else ""
        lines.append(f"   {format_clock(goal)}  {view.player(goal.player_id)} ({goal.team_id}{assist})")
    if not goals:
        lines.append("   No goals.")
    filter_note = "  (important events only)" if important_only else ""
    lines.append(f" Events shown: {shown} of {total}{filter_note}")
    lines.append(rule)
    return "\n".join(lines)
