"""Terminal presentation only; all calculations live in the analytics engine."""

import argparse
import sys
from pathlib import Path

from app.analytics.models import MatchAnalyticsSnapshot
from app.analytics.replay import replay_match_file


def summarise(snapshot: MatchAnalyticsSnapshot) -> str:
    home, away = snapshot.home, snapshot.away
    clock = snapshot.clock
    lines = [
        f"MATCH ANALYTICS {snapshot.match_id} (SYNTHETIC - fictional match)",
        f"  {home.name} {snapshot.score.home}-{snapshot.score.away} {away.name}",
        f"  {snapshot.status} | {clock.period or '-'}H {clock.minute:02d}:{clock.second:02d} | "
        f"{snapshot.processed_events} events (last #{snapshot.last_sequence_number or 0})",
        f"  {'Metric':<35} {home.team_id:>12} {away.team_id:>12}",
    ]
    rows = [
        ("Goals / assists", lambda t: f"{t.goals} / {t.assists}"),
        ("Shots (on target)", lambda t: f"{t.shots} ({t.shots_on_target})"),
        ("Shots off target / blocked", lambda t: f"{t.shots_off_target} / {t.shots_blocked}"),
        ("Shot conversion", lambda t: f"{t.shot_conversion_percentage:.2f}%"),
        ("Passes completed / attempted", lambda t: f"{t.passes_completed} / {t.passes_attempted}"),
        ("Pass completion", lambda t: f"{t.pass_completion_percentage:.2f}%"),
        ("Possession estimate (clock-based)", lambda t: "unavailable" if t.possession_estimate_percentage is None else f"{t.possession_estimate_percentage:.2f}%"),
        ("Tackle attempts / fouls", lambda t: f"{t.tackles} / {t.fouls_committed}"),
        ("Saves / yellow cards", lambda t: f"{t.saves} / {t.yellow_cards}"),
        ("Substitutions", lambda t: str(t.substitutions_made)),
    ]
    lines.extend(f"  {label:<35} {render(home):>12} {render(away):>12}" for label, render in rows)
    lines.append("  Possession is an approximation; includes unmeasured dead-ball time.")
    notable = [p for p in snapshot.players.values() if p.goals or p.assists or p.shots or p.saves or p.yellow_cards]
    lines.append("  Notable contributors (goals, assists, shots, saves or cards):" if notable else "  Notable contributors: none yet")
    for player in notable:
        lines.append(
            f"    {player.name} ({player.team_id}): {player.goals} G, {player.assists} A, "
            f"{player.shots} shots ({player.shots_on_target} on target), {player.saves} saves, "
            f"{player.passes_completed}/{player.passes_attempted} passes "
            f"({player.pass_completion_percentage:.2f}%), {player.yellow_cards} yellow"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.analytics", description="Phase 3A: deterministic team and player statistics.")
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("replay", help="Rebuild statistics from a complete match JSON file.")
    replay.add_argument("path", type=Path)
    replay.add_argument("--json", action="store_true", help="Print the analytics snapshot as JSON.")
    replay.add_argument("--until", type=int, metavar="SEQ", help="Process through this sequence number, inclusive (0 = initial statistics).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = replay_match_file(args.path, args.until)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print(result.analytics.model_dump_json(indent=2) if args.json else summarise(result.analytics))
    for rejected in result.rejected:
        for issue in rejected.issues:
            print(f"REJECTED {issue.describe()}", file=sys.stderr)
    for issue in result.document_issues + result.end_issues:
        print(f"ISSUE {issue.describe()}", file=sys.stderr)
    print(f"{result.analytics.processed_events} applied, {result.duplicates} duplicates, {len(result.rejected)} rejected", file=sys.stderr)
    return 0 if result.clean else 1
