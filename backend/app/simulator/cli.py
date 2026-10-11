"""Command-line interface for the synthetic match simulator.

Examples (run from the repository root after `pip install -e .`):

    python -m app.simulator teams
    python -m app.simulator simulate                     # random fixture, random seed
    python -m app.simulator simulate --seed 42           # reproducible
    python -m app.simulator simulate --home ARS --away LIV --seed 7
    python -m app.simulator simulate --seed 42 --stream  # also print JSONL to stdout
    python -m app.simulator replay data/generated/sim_BOU_ARS_42.json --speed 60

stdout carries only machine-readable output (JSON Lines when streaming);
human-readable messages go to stderr.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import sys
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from app.models.match import MatchDocument, TeamStyle
from app.rosters.loader import RosterError, load_all_rosters, load_manifest
from app.simulator import config
from app.simulator.engine import generate_match
from app.simulator.output import load_match, play_events, save_match
from app.simulator.team_selection import TeamSelectionError


def log(message: str) -> None:
    print(message, file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.simulator", description="Inside the Game: synthetic match simulator (V1).")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("teams", help="List the 20 clubs and their team IDs.")

    simulate = commands.add_parser("simulate", help="Generate a complete synthetic match.")
    simulate.add_argument("--home", help="Home team ID (e.g. ARS). Random if omitted.")
    simulate.add_argument("--away", help="Away team ID (e.g. LIV). Random if omitted.")
    simulate.add_argument("--seed", type=int, help="Random seed for a reproducible match. Random if omitted.")
    simulate.add_argument("--output", type=Path, help="Output file (default: data/generated/<match_id>.json).")
    simulate.add_argument("--match-id", help="Override the generated match ID.")
    simulate.add_argument("--styles", type=Path, help="JSON file of invented team style multipliers (see docs).")
    simulate.add_argument("--home-advantage", type=float, default=config.DEFAULT_HOME_ADVANTAGE, help="Default %(default)s.")
    simulate.add_argument("--no-save", action="store_true", help="Do not write the complete match file.")
    simulate.add_argument("--stream", action="store_true", help="Also emit the events to stdout as JSON Lines.")
    simulate.add_argument("--speed", type=float, default=0.0, help="Stream pacing: 0 = instant (default), 1 = real time, 60 = 60x.")

    replay = commands.add_parser("replay", help="Stream a saved match as JSON Lines on stdout.")
    replay.add_argument("path", type=Path, help="A complete match JSON file.")
    replay.add_argument("--speed", type=float, default=0.0, help="0 = instant (default), 1 = real time, 60 = 60x.")
    return parser


def load_styles(path: Path | None) -> dict[str, TeamStyle]:
    if path is None:
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw = {k: v for k, v in raw.items() if not k.startswith("_")}  # Allow "_comment" keys.
    return TypeAdapter(dict[str, TeamStyle]).validate_python(raw)


def describe(document: MatchDocument) -> str:
    meta = document.metadata
    names = {p.player_id: p.display_name for sheet in (meta.home_team, meta.away_team) for p in sheet.starting_xi + sheet.bench}
    lines = [
        f"{meta.home_team.name} {meta.final_score.home}-{meta.final_score.away} {meta.away_team.name}  "
        f"(SYNTHETIC, seed {meta.simulation.seed}, {len(document.events)} events)"
    ]
    for event in document.events:
        if event.event_type == "goal":
            minute = event.minute + 1  # Football convention: 0:00-0:59 is the 1st minute.
            assist = f", assist {names[event.details.assist_player_id]}" if event.details.assist_player_id else ""
            lines.append(f"  {minute}'  GOAL {event.team_id}: {names[event.player_id]}{assist}")
    return "\n".join(lines)


def command_teams() -> int:
    for entry in load_manifest().teams:
        print(f"{entry.team_id}  {entry.name}")
    return 0


def command_simulate(args: argparse.Namespace) -> int:
    document = generate_match(
        seed=args.seed,
        home=args.home,
        away=args.away,
        rosters=load_all_rosters(),
        team_styles=load_styles(args.styles),
        home_advantage=args.home_advantage,
        match_id=args.match_id,
    )
    log(describe(document))
    if not args.no_save:
        path = save_match(document, args.output)
        log(f"Saved complete match to {path}")
    if args.stream:
        play_events(document.events, sys.stdout, speed=args.speed)
    return 0


def command_replay(args: argparse.Namespace) -> int:
    document = load_match(args.path)
    log(f"Replaying {document.metadata.match_id} ({len(document.events)} events, speed {args.speed})")
    play_events(document.events, sys.stdout, speed=args.speed)
    return 0


def use_utf8_console() -> None:
    """Windows consoles often default to a legacy code page; player names need UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    args = build_parser().parse_args(argv)
    try:
        if args.command == "teams":
            return command_teams()
        if args.command == "simulate":
            return command_simulate(args)
        return command_replay(args)
    except (RosterError, TeamSelectionError, ValidationError, FileNotFoundError, ValueError) as error:
        log(f"Error: {error}")
        return 2
    except KeyboardInterrupt:
        log("Stopped.")
        return 130
    except OSError as error:
        # The reader closed the pipe early (e.g. `| head`). Linux/macOS raise
        # BrokenPipeError (EPIPE); Windows raises EINVAL. Not an error for us.
        if isinstance(error, BrokenPipeError) or error.errno in (errno.EPIPE, errno.EINVAL):
            silence_stdout()
            return 0
        raise


def silence_stdout() -> None:
    """Point stdout at devnull so Python's exit-time flush does not complain."""
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, sys.stdout.fileno())
