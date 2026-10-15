"""Terminal presentation only; all calculations live in the analytics engine."""

import argparse
import sys
from pathlib import Path

from app.analytics import big_chances
from app.analytics.models import ChanceRecord, MatchAnalyticsSnapshot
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
    lines.extend(summarise_chances(snapshot))
    lines.extend(summarise_expected(snapshot))
    lines.extend(summarise_advanced(snapshot))
    return "\n".join(lines)


def summarise_advanced(snapshot: MatchAnalyticsSnapshot) -> list[str]:
    momentum, probability = snapshot.momentum, snapshot.win_probability
    side = "Home pressure" if momentum.score > 0 else "Away pressure" if momentum.score < 0 else "Balanced / no pressure"
    return [
        "INSIDE THE GAME - ADVANCED ANALYTICS (heuristic estimates)",
        "  Momentum: recent attacking pressure, not a probability",
        f"    Current: {momentum.score:+.1f} ({side})",
        f"    Home pressure: {momentum.home_pressure:.2f}",
        f"    Away pressure: {momentum.away_pressure:.2f}",
        "  Win Probability (equal strength; uncalibrated):",
        f"    Home win: {probability.home_win:.1%}",
        f"    Draw: {probability.draw:.1%}",
        f"    Away win: {probability.away_win:.1%}",
        f"    Estimated remaining time: {probability.remaining_seconds_estimate:.0f}s (unknown added time; live floor 60s)",
    ]


def describe_chance(snapshot: MatchAnalyticsSnapshot, chance: ChanceRecord) -> str:
    """One big chance, with the events that support it (sequence numbers)."""
    shooter = snapshot.players[chance.shooter_id].name
    result = chance.outcome
    if chance.outcome == "goal" and chance.goal_event_id is None:
        result = "goal (awaiting goal event)"
    if chance.creator_id is not None:
        source = f"pass {chance.creating_pass_event_id}" if chance.creating_pass_event_id else "no linked pass event"
        created = f"created by {snapshot.players[chance.creator_id].name} ({chance.creation.replace('_', ' ')}, {source})"
    else:
        created = {"none": "no creator", "unknown": "creator unknown", "awaiting_goal_event": "creator pending goal event"}[chance.creation]
    location = (
        "no location" if chance.distance_to_goal_m is None
        else f"{chance.distance_to_goal_m:.1f} m, {chance.goal_angle_degrees:.1f} deg"
    )
    return (
        f"    #{chance.sequence_number} {chance.period}H {chance.minute:02d}:{chance.second:02d} "
        f"{shooter} ({chance.team_id}) {location} - {result}; {created}"
    )


def summarise_chances(snapshot: MatchAnalyticsSnapshot) -> list[str]:
    """Phase 3B section: chance creation and big chances."""
    home, away = snapshot.home, snapshot.away
    lines = [f"  {'Chance creation':<35} {home.team_id:>12} {away.team_id:>12}"]
    rows = [
        ("Key passes", lambda t: str(t.key_passes)),
        ("Chances created (KP + assists)", lambda t: str(t.chances_created)),
        ("Big chances (scored / missed)", lambda t: f"{t.big_chances} ({t.big_chances_scored} / {t.big_chances_missed})"),
        ("Big chances created", lambda t: str(t.big_chances_created)),
        ("Shots: creator / big chance unknown", lambda t: f"{t.shots_creator_unknown} / {t.shots_big_chance_unknown}"),
    ]
    lines.extend(f"  {label:<35} {render(home):>12} {render(away):>12}" for label, render in rows)
    lines.append("  Key pass = completed pass linked to a shot that did not score; assists as recorded on goals.")
    lines.append(
        f"  Big chance = simulated location heuristic (<= {big_chances.MAX_DISTANCE_M:g} m and >= "
        f"{big_chances.MIN_GOAL_ANGLE_DEGREES:g} deg goal angle, assumed {big_chances.PITCH_LENGTH_M:g}x"
        f"{big_chances.PITCH_WIDTH_M:g} m pitch); not an official Premier League/Opta statistic."
    )
    if home.shots_creator_unknown or away.shots_creator_unknown:
        lines.append("  WARNING: some shots have an unknown creator; chances created may be undercounted.")
    creators = sorted(
        (p for p in snapshot.players.values() if p.chances_created),
        key=lambda p: (-p.chances_created, -p.big_chances_created, p.name),
    )
    lines.append("  Chance creators:" if creators else "  Chance creators: none yet")
    for player in creators:
        lines.append(
            f"    {player.name} ({player.team_id}): {player.chances_created} chances created "
            f"({player.key_passes} key passes, {player.assists} assists), {player.big_chances_created} big chances created"
        )
    big = [chance for chance in snapshot.chances if chance.big_chance]
    lines.append("  Big chances:" if big else "  Big chances: none yet")
    lines.extend(describe_chance(snapshot, chance) for chance in big)
    lines.append(f"  Unavailable (not in event contract 1.0): {', '.join(snapshot.unavailable_context)}")
    return lines


TOP_EXPECTED_PLAYERS = 8


def summarise_expected(snapshot: MatchAnalyticsSnapshot) -> list[str]:
    """Phase 3C section. Values are rounded here, for display only."""
    home, away = snapshot.home, snapshot.away
    lines = [f"  {'Expected metrics (heuristic)':<35} {home.team_id:>12} {away.team_id:>12}"]
    rows = [
        ("xG", lambda t: f"{t.xg:.2f}"),
        ("xA (linked-pass shots)", lambda t: f"{t.xa:.2f}"),
        ("Shots with xG / xG unavailable", lambda t: f"{t.shots_with_xg} / {t.shots_xg_unavailable}"),
        ("xG per shot", lambda t: "unavailable" if t.xg_per_shot is None else f"{t.xg_per_shot:.2f}"),
        ("Linked shots with xA unavailable", lambda t: str(t.xa_unavailable)),
    ]
    lines.extend(f"  {label:<35} {render(home):>12} {render(away):>12}" for label, render in rows)
    lines.append(f"  Match xG: {snapshot.match_xg:.2f} | goals {home.goals}-{away.goals}")
    lines.append(
        "  xG = illustrative location-only logistic model (location_logistic_v1); xA = xG of shots created by linked passes. "
        "Not trained or calibrated; not official Premier League/Opta xG/xA."
    )
    if home.shots_xg_unavailable or away.shots_xg_unavailable:
        lines.append("  WARNING: some shots have no location; xG/xA totals exclude them.")
    players = sorted(
        (p for p in snapshot.players.values() if p.xg or p.xa),
        key=lambda p: (-(p.xg + p.xa), p.name),
    )[:TOP_EXPECTED_PLAYERS]
    lines.append(f"  Top players by xG + xA (up to {TOP_EXPECTED_PLAYERS}):" if players else "  Top players by xG + xA: none yet")
    for player in players:
        lines.append(
            f"    {player.name} ({player.team_id}): xG {player.xg:.2f} from {player.shots_with_xg} shots, "
            f"{player.goals} goals | xA {player.xa:.2f}, {player.assists} assists"
        )
    return lines


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.analytics", description="Phases 3A-3D: statistics, chances, heuristic xG/xA, momentum and win probability.")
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
