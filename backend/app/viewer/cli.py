"""Command-line interface for the developer terminal match viewer.

Examples (run from the repository root):

    python -m app.viewer live                              # new random match, 60x speed
    python -m app.viewer live --seed 42 --speed 0          # reproducible, instant
    python -m app.viewer live --home ARS --away LIV --speed 120 --important-only
    python -m app.viewer replay data/generated/sim_BOU_ARS_42.json --speed 0
    python -m app.viewer replay data/generated/sim_BOU_ARS_42.json --speed 120 --detailed

This is a debugging tool for humans: the match is printed to stdout as text
(not JSON). Errors and warnings go to stderr. For machine-readable JSONL use
``python -m app.simulator replay`` instead.

Exit codes: 0 = shown, 1 = the match failed validation (whether or not it was
then shown with --force), 2 = could not run (missing file, bad arguments, ...).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from app.rosters.loader import RosterError, load_all_rosters
from app.simulator.engine import generate_match
from app.simulator.output import save_match
from app.simulator.team_selection import TeamSelectionError
from app.validation import MatchValidationReport
from app.viewer.formatting import Painter
from app.viewer.playback import (
    InvalidMatchError,
    LoadedMatch,
    ViewOptions,
    load_match_for_viewing,
    play_match,
    prepare_document,
)

MAX_ISSUES_SHOWN = 10


def log(message: str) -> None:
    print(message, file=sys.stderr)


def non_negative_float(text: str) -> float:
    value = float(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def add_view_options(parser: argparse.ArgumentParser, default_speed: float) -> None:
    parser.add_argument(
        "--speed",
        type=non_negative_float,
        default=default_speed,
        help="Playback speed: 0 = instant, 1 = real match time, N = N times faster (default %(default)s).",
    )
    parser.add_argument("--detailed", action="store_true", help="Show coordinates, event IDs, sequence numbers, running score and related events.")
    parser.add_argument("--important-only", action="store_true", help="Only goals, shots, saves, cards, substitutions, kick-offs, half-time and full-time.")
    parser.add_argument("--color", choices=("auto", "always", "never"), default="auto", help="Coloured output (default: auto = only in a terminal; NO_COLOR is respected).")
    parser.add_argument("--no-validate", action="store_true", help="Skip the Phase 2A validator (the JSON contract is still enforced).")
    parser.add_argument("--force", action="store_true", help="Show a match even if validation fails; rejected events are marked '!!!'.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.viewer",
        description="Inside the Game: developer terminal match viewer (debugging tool, not the product UI).",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    live = commands.add_parser("live", help="Simulate a new match with the existing simulator and watch it.")
    live.add_argument("--home", help="Home team ID (e.g. ARS). Random if omitted.")
    live.add_argument("--away", help="Away team ID (e.g. LIV). Random if omitted.")
    live.add_argument("--seed", type=int, help="Random seed for a reproducible match. Random if omitted.")
    live.add_argument("--save", action="store_true", help="Also save the match JSON to data/generated/<match_id>.json.")
    add_view_options(live, default_speed=60.0)

    replay = commands.add_parser("replay", help="Watch a saved match JSON file.")
    replay.add_argument("path", type=Path, help="A complete match JSON file (e.g. data/generated/sim_BOU_ARS_42.json).")
    add_view_options(replay, default_speed=0.0)
    return parser


# ---------------------------------------------------------------------------
# Colour
# ---------------------------------------------------------------------------


def colour_enabled(choice: str, stream: TextIO) -> bool:
    if choice == "never":
        return False
    if choice == "always":
        enable_windows_ansi()  # best effort; the user asked for colour regardless
        return True
    if os.environ.get("NO_COLOR") or not stream.isatty():
        return False
    return enable_windows_ansi()


def enable_windows_ansi() -> bool:
    """Windows consoles need ANSI escape processing switched on explicitly.

    Returns True when ANSI colours can be used (always on other platforms).
    """
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        enable_virtual_terminal_processing = 0x0004
        return bool(kernel32.SetConsoleMode(handle, mode.value | enable_virtual_terminal_processing))
    except (AttributeError, OSError):
        return False


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def report_validation_problem(report: MatchValidationReport, reason: str, *, shown: bool, force_requested: bool) -> None:
    log(f"WARNING: match {report.match_id or '(unknown)'} is INVALID - {reason}.")
    log(f"  {report.events_checked} events checked, {report.events_rejected} rejected, {len(report.issues)} issue(s):")
    for issue in report.issues[:MAX_ISSUES_SHOWN]:
        log(f"  {issue.describe()}")
    if len(report.issues) > MAX_ISSUES_SHOWN:
        log(f"  ... {len(report.issues) - MAX_ISSUES_SHOWN} more (full report: python -m app.validation check <file> --json)")
    if report.events_rejected > 1:
        log("  The first issue is usually the root cause; later ones can be knock-on effects.")
    if shown:
        log("  --force: showing it anyway. Rejected events are marked '!!!' and do not change the score shown.")
    elif force_requested:
        log("  Cannot be shown, even with --force.")
    else:
        log("  Not shown. Use --force to view it anyway with rejected events marked.")


def load_for_command(args: argparse.Namespace) -> LoadedMatch:
    validate = not args.no_validate
    if args.command == "replay":
        return load_match_for_viewing(args.path, validate=validate, force=args.force)

    log("Simulating a new match with the Phase 1 simulator...")
    document = generate_match(seed=args.seed, home=args.home, away=args.away, rosters=load_all_rosters())
    if args.save:
        log(f"Saved complete match to {save_match(document)}")
    return prepare_document(document, validate=validate, force=args.force)


def run(args: argparse.Namespace, out: TextIO) -> int:
    try:
        match = load_for_command(args)
    except InvalidMatchError as error:
        report_validation_problem(error.report, error.reason, shown=False, force_requested=args.force)
        return 1

    exit_code = 0
    if match.report is not None and not match.report.valid:  # only possible with --force
        report_validation_problem(match.report, "validation found issues", shown=True, force_requested=True)
        if match.unparseable_events:
            log(f"  {match.unparseable_events} event(s) are too malformed to display and were skipped.")
        exit_code = 1
    elif match.report is None:
        log("Validation skipped (--no-validate).")

    options = ViewOptions(speed=args.speed, detailed=args.detailed, important_only=args.important_only)
    painter = Painter(enabled=colour_enabled(args.color, out))
    play_match(match, out, options, painter=painter)
    return exit_code


def use_utf8_console() -> None:
    """Windows consoles often default to a legacy code page; names and arrows need UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    args = build_parser().parse_args(argv)
    try:
        return run(args, sys.stdout)
    except (FileNotFoundError, RosterError, TeamSelectionError, ValueError) as error:
        # ValidationError is a ValueError: with --no-validate a broken file stops here.
        hint = " (try without --no-validate for a full report)" if isinstance(error, ValidationError) else ""
        log(f"Error: {error}{hint}")
        return 2
    except KeyboardInterrupt:
        log("\nStopped.")
        return 130
