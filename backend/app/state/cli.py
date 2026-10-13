"""Command-line interface for the Match State Engine.

Examples (run from the repository root):

    # Rebuild the state of a saved match and print a summary
    python -m app.state replay data/generated/sim_BOU_ARS_42.json
    python -m app.state replay data/generated/sim_BOU_ARS_42.json --json        # full state as JSON
    python -m app.state replay data/generated/sim_BOU_ARS_42.json --until 400   # state after event #400

    # Build the state from a JSON Lines stream, one event at a time
    python -m app.simulator replay data/generated/sim_BOU_ARS_42.json | python -m app.state stream --metadata data/generated/sim_BOU_ARS_42.json

stdout carries the result (summary text, or JSON with --json). Rejected events
and other messages go to stderr.

Exit codes: 0 = every event applied and end-of-match checks passed, 1 = some
events were rejected or end-of-match checks failed (the state still reflects
every accepted event), 2 = could not run (missing file, invalid metadata, ...).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from app.models.match import MatchMetadata
from app.state.ingestion import IngestResult, MatchIngestor, replay_match_file
from app.state.models import LiveMatchState, MatchState
from app.validation import ValidationIssue

STATUS_TEXT = {
    "not_started": "Not started",
    "first_half": "First half",
    "halftime": "Half-time",
    "second_half": "Second half",
    "full_time": "Full time",
}


def log(message: str) -> None:
    print(message, file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.state", description="Inside the Game: Match State Engine (Phase 2B).")
    commands = parser.add_subparsers(dest="command", required=True)

    replay = commands.add_parser("replay", help="Rebuild the match state from a complete match JSON file.")
    replay.add_argument("path", type=Path, help="A complete match JSON file.")
    replay.add_argument("--until", type=int, metavar="SEQ", help="Stop after this sequence number (state mid-match).")
    replay.add_argument("--json", action="store_true", help="Print the full state as JSON instead of a summary.")

    stream = commands.add_parser("stream", help="Build the match state from JSON Lines events (stdin or --input).")
    stream.add_argument("--metadata", type=Path, required=True, help="Match file whose metadata (teams, lineups) to start from.")
    stream.add_argument("--input", type=Path, help="JSONL file to read (default: stdin).")
    stream.add_argument("--json", action="store_true", help="Print the final state as JSON instead of a summary.")
    return parser


# ---------------------------------------------------------------------------
# Text summary
# ---------------------------------------------------------------------------


def clock_text(state: LiveMatchState) -> str:
    clock = state.clock
    if clock.period is None:
        return "--"
    return f"{clock.period}H {clock.minute:02d}:{clock.second:02d}"


def summarise(state: LiveMatchState) -> str:
    home, away = state.home, state.away
    name = state.player_name
    lines = [
        f"MATCH STATE  {state.match_id}  ({state.data_origin.upper()} - fictional events, not real match data)",
        f"  {home.name} {state.score.home}-{state.score.away} {away.name}",
        f"  Status: {STATUS_TEXT[state.status]} · clock {clock_text(state)} · "
        f"{state.events_applied} events applied (last #{state.last_sequence_number or 0} {state.last_event_id or '-'})",
    ]

    lines.append("  Goals:" if state.goals else "  Goals: none")
    for goal in state.goals:
        assist = f", assist {name(goal.assist_player_id)}" if goal.assist_player_id else ""
        lines.append(f"    {goal.period}H {goal.minute:02d}:{goal.second:02d}  {name(goal.scorer_id)} ({goal.team_id}{assist})  {goal.score_after.home}-{goal.score_after.away}")

    lines.append(f"  Yellow cards: {home.team_id} {home.yellow_cards}, {away.team_id} {away.yellow_cards}")
    for card in state.cards:
        lines.append(f"    {card.period}H {card.minute:02d}:{card.second:02d}  {name(card.player_id)} ({card.team_id})")

    lines.append(f"  Substitutions: {home.team_id} {home.substitutions_made}/{state.max_substitutions}, {away.team_id} {away.substitutions_made}/{state.max_substitutions}")
    for sub in state.substitutions:
        lines.append(f"    {sub.period}H {sub.minute:02d}:{sub.second:02d}  {sub.team_id}: {name(sub.player_out_id)} OFF -> {name(sub.player_in_id)} ON")

    for team in (home, away):
        lines.append(f"  On the pitch ({team.team_id}): " + ", ".join(name(player_id) for player_id in team.on_pitch))

    possession = state.possession
    if possession.team_id is None:
        lines.append("  Possession: none (ball not in play)")
    else:
        holder = name(possession.player_id) if possession.player_id else "holder not known"
        ball = ""
        if possession.ball is not None:
            point = possession.ball.coordinates
            ball = f" · ball at ({point.x:.1f}, {point.y:.1f}) in {possession.ball.frame_team_id}'s frame"
        lines.append(f"  Possession: {possession.team_id} ({holder}){ball}")
    return "\n".join(lines)


def print_state(state: MatchState, as_json: bool) -> None:
    if as_json:
        print(json.dumps(state.model_dump(mode="json"), indent=2, ensure_ascii=False))
    else:
        print(summarise(state))


def report_problems(rejected: list[IngestResult], end_issues: list[ValidationIssue]) -> None:
    for result in rejected:
        for issue in result.issues:
            log(f"REJECTED (not applied) {issue.describe()}")
    for issue in end_issues:
        log(f"END {issue.describe()}")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def command_replay(args: argparse.Namespace) -> int:
    result = replay_match_file(args.path, until_sequence=args.until)
    print_state(result.state, args.json)
    report_problems(result.rejected, result.end_issues)
    log(f"{result.applied} applied, {result.duplicates} duplicate(s) ignored, {len(result.rejected)} rejected, {len(result.end_issues)} end-of-match issue(s)")
    return 0 if result.clean else 1


def load_metadata(path: Path) -> MatchMetadata:
    """Read only the metadata block of a match file (the events come from the stream)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return MatchMetadata.model_validate(raw.get("metadata") if isinstance(raw, dict) else None)


def command_stream(args: argparse.Namespace, stdin: TextIO) -> int:
    ingestor = MatchIngestor(load_metadata(args.metadata))
    source = args.input.open(encoding="utf-8") if args.input else stdin
    try:
        for line in source:
            if line.strip():  # blank lines are not events
                ingestor.ingest_line(line)
    finally:
        if args.input:
            source.close()
    end_issues = ingestor.finish()
    state = ingestor.snapshot()
    print_state(state, args.json)
    report_problems(ingestor.rejected, end_issues)
    log(f"{state.events_applied} applied, {ingestor.duplicates} duplicate(s) ignored, {len(ingestor.rejected)} rejected, {len(end_issues)} end-of-match issue(s)")
    return 0 if not ingestor.rejected and not end_issues else 1


def main(argv: list[str] | None = None, stdin: TextIO | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # player names need UTF-8 on Windows
    args = build_parser().parse_args(argv)
    try:
        if args.command == "replay":
            return command_replay(args)
        return command_stream(args, stdin or sys.stdin)
    except (FileNotFoundError, json.JSONDecodeError, ValidationError, ValueError) as error:
        log(f"Error: {error}")
        return 2
