"""Terminal presentation only; every decision is made by the detector.

The one-line event descriptions here are developer debugging text (like the
terminal viewer), not commentary, and are never part of a trigger.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.importance.models import (
    DETECTOR_VERSION, TRIGGER_SCHEMA_VERSION, CommentaryTrigger, ImportanceConfig, ImportanceEvaluation,
)
from app.importance.replay import ImportanceReplayResult, replay_match_document
from app.models.events import MatchEvent, parse_event


def selected(evaluation: ImportanceEvaluation, important_only: bool, include_suppressed: bool, config: ImportanceConfig) -> bool:
    """Default: emitted triggers + medium-or-higher evaluations that were not emitted."""
    if evaluation.decision == "emitted":
        return True
    if evaluation.decision == "no_signal":
        return False
    if include_suppressed:
        return True
    if important_only:
        return False
    return evaluation.decision == "below_threshold" and evaluation.importance_score >= config.medium_min


def build_report(result: ImportanceReplayResult, evaluations: list[ImportanceEvaluation]) -> dict:
    return {
        "match_id": result.match_id,
        "data_origin": result.analytics.data_origin,
        "trigger_schema_version": TRIGGER_SCHEMA_VERSION,
        "detector_version": DETECTOR_VERSION,
        "processed_events": result.applied,
        "decision_counts": result.decision_counts(),
        "config": result.config.model_dump(mode="json"),
        "triggers": [trigger.model_dump(mode="json") for trigger in result.triggers],
        "evaluations": [evaluation.model_dump(mode="json") for evaluation in evaluations],
    }


# ---------------------------------------------------------------------------
# Text output
# ---------------------------------------------------------------------------


def clock_text(clock) -> str:
    return f"{clock.period}H {clock.minute:02d}:{clock.second:02d}"


def describe_event(event: MatchEvent | None, names: dict[str, str]) -> str:
    if event is None:
        return "(event not shown)"
    name = names.get
    team = event.team_id or ""
    kind = event.event_type
    if kind == "goal":
        assist = f", assist {name(event.details.assist_player_id)}" if event.details.assist_player_id else ""
        score = event.details.score_after
        return f"GOAL {team}: {name(event.player_id)}{assist} -> {score.home}-{score.away}"
    if kind == "shot":
        return f"Shot {team}: {name(event.player_id)} - {event.details.outcome}"
    if kind == "yellow_card":
        return f"Yellow card {team}: {name(event.player_id)}"
    if kind == "substitution":
        return f"Substitution {team}: {name(event.details.player_out_id)} OFF -> {name(event.details.player_in_id)} ON"
    if kind in ("kickoff", "second_half_kickoff"):
        return f"{'Kick-off' if kind == 'kickoff' else 'Second-half kick-off'} {team}: {name(event.player_id)}"
    if kind in ("halftime", "full_time"):
        score = event.details.score
        return f"{'Half-time' if kind == 'halftime' else 'Full-time'} {score.home}-{score.away}"
    return f"{kind.replace('_', ' ')} {team}: {name(event.player_id, '-')}"


def reasons_text(evaluation: ImportanceEvaluation | CommentaryTrigger) -> str:
    counted = [f"{part.code} +{part.points}" for part in evaluation.score_breakdown if part.counted]
    evidence = [part.code for part in evaluation.score_breakdown if not part.counted]
    return ", ".join(counted) + (f" | also: {', '.join(evidence)}" if evidence else "")


def percent(probability) -> str:
    return f"{100 * probability.home_win:.1f}/{100 * probability.draw:.1f}/{100 * probability.away_win:.1f}%"


def evidence_lines(trigger: CommentaryTrigger, names: dict[str, str]) -> list[str]:
    facts = trigger.supporting_facts
    lines = [f"score {facts.score_before.home}-{facts.score_before.away} -> {facts.score_after.home}-{facts.score_after.away}"]
    chance = facts.chance
    if chance is not None:
        parts = ["xG unavailable" if chance.xg is None else f"xG {chance.xg:.2f}"]
        if chance.big_chance is not None:
            parts.append("big chance" if chance.big_chance else "not a big chance")
        if chance.distance_to_goal_m is not None:
            parts.append(f"{chance.distance_to_goal_m:.1f} m, {chance.goal_angle_degrees:.1f} deg")
        result = chance.outcome
        if chance.save_result:
            result += f" ({chance.save_result})"
        parts.append(result)
        lines.append(" | ".join(parts))
    probability = facts.win_probability
    if probability is not None:
        line = f"win prob H/D/A {percent(probability.before)} -> {percent(probability.after)} (TVD {probability.total_variation_distance:.3f})"
        if probability.drift_from_reference is not None:
            origin = probability.reference_event_id or "pre-match"
            line += f"; drift {probability.drift_from_reference:.3f} since {origin} ({percent(probability.reference)})"
        lines.append(line)
    momentum = facts.momentum
    if momentum is not None:
        before = momentum.pressure_team_id_before or "balanced"
        after = momentum.pressure_team_id_after or "balanced"
        lines.append(f"momentum {momentum.before.score:+.1f} -> {momentum.after.score:+.1f} (pressure state {before} -> {after})")
    for team in facts.team_summaries:
        possession = "n/a" if team.possession_estimate_percentage is None else f"{team.possession_estimate_percentage:.1f}%"
        lines.append(
            f"{team.team_id}: {team.goals} goals, {team.shots} shots ({team.shots_on_target} on target), "
            f"xG {team.xg:.2f}, {team.big_chances} big chances, {team.yellow_cards} yellow, possession est. {possession}"
        )
    if facts.decisive_goal_event_id:
        lines.append(f"decisive goal: {facts.decisive_goal_event_id}")
    if facts.players:
        lines.append("players: " + ", ".join(f"{p.name} ({p.team_id}, {p.role})" for p in facts.players))
    if trigger.related_event_ids:
        lines.append("related: " + ", ".join(trigger.related_event_ids))
    for note in trigger.suppressed_since_previous:
        lines.append(f"suppressed earlier: #{note.source_sequence} {note.category} {note.importance_score} ({', '.join(note.reason_codes)})")
    lines.append("caveats: " + ", ".join(trigger.caveats))
    return lines


DECISION_LABEL = {
    "emitted": "EMIT", "below_threshold": "----", "suppressed_cooldown": "SUPP",
    "deferred_awaiting_followup": "HOLD", "no_signal": "    ",
}


def summarise(result: ImportanceReplayResult, evaluations: list[ImportanceEvaluation], events: dict[str, MatchEvent]) -> str:
    config = result.config
    analytics = result.analytics
    names = {player_id: player.name for player_id, player in analytics.players.items()}
    triggers = {trigger.trigger_id: trigger for trigger in result.triggers}
    lines = [
        f"IMPORTANCE TRIGGERS {result.match_id} (SYNTHETIC - fictional match, not real football data)",
        f"  {analytics.home.name} vs {analytics.away.name} | detector {DETECTOR_VERSION}, trigger schema {TRIGGER_SCHEMA_VERSION}",
        f"  Levels: low <{config.medium_min}, medium {config.medium_min}-{config.high_min - 1}, high {config.high_min}-"
        f"{config.critical_min - 1}, critical >={config.critical_min}; emit threshold {config.emit_threshold} (goals and full time always)",
        "  EMIT = trigger emitted, ---- = below threshold, SUPP = cooldown, HOLD = shot awaiting its goal/save",
        "",
    ]
    for evaluation in evaluations:
        label = DECISION_LABEL[evaluation.decision]
        lines.append(
            f"{label} {clock_text(evaluation.source_clock)} #{evaluation.source_sequence:<4} "
            f"{(evaluation.category or '-'):<21} {evaluation.importance_level.upper():<8} {evaluation.importance_score:>3}  "
            f"{describe_event(events.get(evaluation.source_event_id), names)}"
        )
        lines.append(f"     reasons: {reasons_text(evaluation)}")
        trigger = triggers.get(evaluation.trigger_id) if evaluation.trigger_id else None
        if trigger is not None:
            if trigger.detected_at_sequence != trigger.source_sequence:
                lines.append(f"     detected at #{trigger.detected_at_sequence} ({clock_text(trigger.detected_at_clock)})")
            lines.extend(f"     {line}" for line in evidence_lines(trigger, names))
    counts = result.decision_counts()
    levels = {level: sum(t.importance_level == level for t in result.triggers) for level in ("critical", "high", "medium", "low")}
    lines += [
        "",
        f"Summary: {result.applied} events processed; {counts['emitted']} triggers emitted "
        f"(critical {levels['critical']}, high {levels['high']}, medium {levels['medium']}, low {levels['low']})",
        f"  not emitted: {counts['below_threshold']} below threshold, {counts['suppressed_cooldown']} suppressed by cooldown, "
        f"{counts['deferred_awaiting_followup']} shots held for their goal/save, {counts['no_signal']} routine events",
        "  Scores are rule-based importance, not probabilities. xG, momentum and win probability are heuristic estimates.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.importance", description="Phase 4: importance detection and commentary triggers.")
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("replay", help="Replay a match file through validation, analytics and importance detection.")
    replay.add_argument("path", type=Path)
    replay.add_argument("--json", action="store_true", help="Print a JSON report (triggers + selected evaluations) to stdout.")
    replay.add_argument("--important-only", action="store_true", help="Only emitted commentary triggers.")
    replay.add_argument("--include-suppressed", action="store_true",
                        help="Also show cooldown-suppressed, held and low-scoring evaluations (debugging).")
    replay.add_argument("--until", type=int, metavar="SEQ", help="Process through this sequence number, inclusive.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        data = json.loads(args.path.read_text(encoding="utf-8"))
        result = replay_match_document(data, args.until)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    config = result.config
    evaluations = [e for e in result.evaluations if selected(e, args.important_only, args.include_suppressed, config)]
    if args.json:
        print(json.dumps(build_report(result, evaluations), indent=2))
    else:
        events = {}
        for raw in data.get("events", []):
            try:
                event = parse_event(raw)
            except ValueError:
                continue  # malformed events are reported by the validator below
            events.setdefault(event.event_id, event)
        print(summarise(result, evaluations, events))
    for rejected in result.rejected:
        for issue in rejected.issues:
            print(f"REJECTED {issue.describe()}", file=sys.stderr)
    for issue in result.document_issues + result.end_issues:
        print(f"ISSUE {issue.describe()}", file=sys.stderr)
    print(f"{result.applied} applied, {result.duplicates} duplicates, {len(result.rejected)} rejected, "
          f"{len(result.triggers)} triggers", file=sys.stderr)
    return 0 if result.clean else 1
