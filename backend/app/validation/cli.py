"""Command-line interface for the event validator.

Examples (run from the repository root):

    # Full-match mode: check a saved match file and list every issue
    python -m app.validation check data/generated/sim_BOU_ARS_42.json
    python -m app.validation check data/generated/sim_BOU_ARS_42.json --json

    # Incremental mode: validate a JSON Lines stream event by event.
    # Accepted events are passed through to stdout; rejections go to stderr.
    python -m app.simulator replay data/generated/sim_BOU_ARS_42.json | python -m app.validation stream --metadata data/generated/sim_BOU_ARS_42.json
    python -m app.validation stream --metadata data/generated/sim_BOU_ARS_42.json --input events.jsonl

Exit codes: 0 = no issues, 1 = issues found, 2 = could not run (bad arguments,
missing file, invalid metadata).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from app.models.match import MatchMetadata
from app.validation.validator import EventValidator, validate_match_file


def log(message: str) -> None:
    print(message, file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.validation", description="Inside the Game: event validator (Phase 2A).")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="Validate a complete match JSON file (full-match mode).")
    check.add_argument("path", type=Path, help="A complete match JSON file.")
    check.add_argument("--json", action="store_true", help="Print the full report as JSON on stdout.")
    check.add_argument("--max-issues", type=int, default=20, help="Issues to print in text mode (default %(default)s).")

    stream = commands.add_parser("stream", help="Validate JSON Lines events one at a time (incremental mode).")
    stream.add_argument("--metadata", type=Path, required=True, help="Match file whose metadata (teams, lineups) to validate against.")
    stream.add_argument("--input", type=Path, help="JSONL file to read (default: stdin).")
    return parser


def command_check(args: argparse.Namespace) -> int:
    report = validate_match_file(args.path)
    if args.json:
        print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))
    else:
        status = "VALID" if report.valid else "INVALID"
        print(f"{status}: {report.match_id or args.path} - {report.events_checked} events, {report.events_rejected} rejected, {len(report.issues)} issue(s)")
        for issue in report.issues[: args.max_issues]:
            print(f"  {issue.describe()}")
        if len(report.issues) > args.max_issues:
            print(f"  ... {len(report.issues) - args.max_issues} more (use --json for all)")
        if report.events_rejected > 1:
            print("  Note: the first issue is usually the root cause; later ones can be knock-on effects of rejected events.")
    return 0 if report.valid else 1


def load_metadata(path: Path) -> MatchMetadata:
    """Read only the metadata block of a match file (the events are not needed)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return MatchMetadata.model_validate(raw.get("metadata") if isinstance(raw, dict) else None)


def command_stream(args: argparse.Namespace, stdin: TextIO) -> int:
    validator = EventValidator(load_metadata(args.metadata))
    accepted = rejected = 0
    source = args.input.open(encoding="utf-8") if args.input else stdin
    try:
        for line in source:
            if not line.strip():
                continue  # blank lines are not events
            result = validator.validate_line(line)
            if result.accepted:
                accepted += 1
                print(json.dumps(result.event.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")), flush=True)
            else:
                rejected += 1
                for issue in result.issues:
                    log(f"REJECTED {issue.describe()}")
    finally:
        if args.input:
            source.close()
    end_issues = validator.finish()
    for issue in end_issues:
        log(f"END {issue.describe()}")
    log(f"{accepted} accepted, {rejected} rejected, {len(end_issues)} end-of-match issue(s)")
    return 0 if rejected == 0 and not end_issues else 1


def main(argv: list[str] | None = None, stdin: TextIO | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # player names need UTF-8 on Windows
    args = build_parser().parse_args(argv)
    try:
        if args.command == "check":
            return command_check(args)
        return command_stream(args, stdin or sys.stdin)
    except (FileNotFoundError, json.JSONDecodeError, ValidationError) as error:
        log(f"Error: {error}")
        return 2
