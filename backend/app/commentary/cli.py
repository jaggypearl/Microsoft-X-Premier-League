"""Command line for Phase 5 commentary. Lines go to stdout; progress and reports to stderr."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from app.commentary.azure_client import CHECK_ERRORS, AzureGenerator, GenerationConfig, check_connectivity, diagnose
from app.commentary.cache import ResponseCache
from app.commentary.evaluation import cost_usd, estimate_run, playback_metrics, schedule_metrics, text_metrics
from app.commentary.live import play_live
from app.commentary.models import MODES, CommentaryLine, CommentaryManifest
from app.commentary.pipeline import load_recording, plan_document, recheck, render, save_manifest, save_recording
from app.commentary.settings import SettingsError, load_settings
from app.commentary.speech import AzureSpeech, load_speech_settings
from app.commentary.verification import Verifier
from app.models.match import MatchDocument
from app.paths import COMMENTARY_DIR
from app.simulator.engine import generate_match


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def format_line(line: CommentaryLine) -> str:
    clock = f"{line.clock.minute:02d}:{line.clock.second:02d}"
    origin = "AZURE" if line.source == "azure" else "FALLBACK"
    return f"[{line.clock.period}H {clock}] {line.mode.upper()} {line.kind} ({origin}, {line.emotion})\n    {line.text}"


def load_match(args: argparse.Namespace) -> MatchDocument:
    if args.path:
        return MatchDocument.model_validate_json(args.path.read_text(encoding="utf-8"))
    return generate_match(seed=args.seed, home=args.home, away=args.away)


def make_generator(args: argparse.Namespace) -> AzureGenerator | None:
    if args.offline:
        log("OFFLINE: deterministic fallback commentary, no Azure requests.")
        return None
    return AzureGenerator(load_settings(), GenerationConfig(concurrency=args.concurrency, reserved_share=0.25 if args.command == "live" else 0.0), ResponseCache(None) if args.no_cache else ResponseCache())


def usage_report(generator: AzureGenerator | None) -> dict | None:
    if generator is None:
        return None
    usage = generator.metrics.report()
    return {**usage, "estimated_cost_usd": cost_usd(usage)}


async def command_check(args: argparse.Namespace) -> int:
    settings = load_settings()
    print(f"endpoint {settings.endpoint} | deployment {settings.deployment} | API {settings.api_version or 'v1'}")
    try:
        result = await check_connectivity(settings)
    except CHECK_ERRORS as error:
        log(f"FAILED: {diagnose(error)}")
        return 1
    print(f"OK: live reply from {result.model} in {result.latency_seconds:.2f} s "
          f"({result.prompt_tokens} prompt + {result.completion_tokens} completion tokens): {result.reply.line}")
    return 0


async def command_generate(args: argparse.Namespace) -> int:
    document = load_match(args)
    plan = plan_document(document, tuple(args.modes))
    log(f"SYNTHETIC match {plan.book.match_id}: {plan.book.home.name} v {plan.book.away.name}")
    windows = args.windows or [(args.from_minute, args.to_minute)]
    schedule = {mode: schedule_metrics(plan, moments) for mode, moments in plan.moments.items()}
    for mode, moments in plan.moments.items():
        plan.moments[mode] = [m for m in moments if any(start <= m.clock.minute < end for start, end in windows)]
    if args.estimate:
        print(json.dumps(estimate_run(plan), indent=2))
        return 0
    generator = make_generator(args)
    started = time.perf_counter()
    try:
        lines = await render(plan, generator, args.segments, args.windows)
    finally:
        if generator:
            await generator.close()
    folder = args.output or COMMENTARY_DIR / plan.book.match_id
    save_recording(folder, lines)
    save_manifest(folder, plan, lines, "pre_generated")
    report = {
        "match_id": plan.book.match_id, "data_origin": "synthetic", "minutes": windows,
        "wall_seconds": round(time.perf_counter() - started, 1), "schedule_whole_match": schedule,
        "text": {mode: text_metrics(plan, items) for mode, items in lines.items()},
        "playback": {mode: playback_metrics(items, generated_ahead=True) for mode, items in lines.items()},
        "playback_if_live": {mode: playback_metrics(items) for mode, items in lines.items()}, "azure_usage": usage_report(generator),
    }
    (folder / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if not args.quiet:
        for items in lines.values():
            for line in items:
                print(format_line(line))
    log(json.dumps({key: report[key] for key in ("wall_seconds", "text", "playback", "azure_usage")}, indent=2, ensure_ascii=False))
    log(f"Saved to {folder}")
    if generator and generator.disabled:
        log(f"FAILED: {generator.disabled}")
        return 1
    return 0


async def command_live(args: argparse.Namespace) -> int:
    document = load_match(args)
    generator = make_generator(args)
    lines: list[CommentaryLine] = []
    delays: list[float] = []

    def publish(line: CommentaryLine, delay: float) -> None:
        lines.append(line)
        delays.append(delay)
        print(line.model_dump_json() if args.json else format_line(line), flush=True)

    try:
        superseded = await play_live(document, tuple(args.modes), generator, publish, args.speed, args.from_minute, args.to_minute)
    finally:
        if generator:
            await generator.close()
    log(f"{len(lines)} lines; superseded: " + ", ".join(f"{mode} {len(ids)}" for mode, ids in superseded.items()))
    if lines:
        log(f"delay from event to finished line: median {sorted(delays)[len(delays) // 2]:.1f} s, max {max(delays):.1f} s; "
            f"{sum(line.source == 'azure' for line in lines)} from Azure")
        for line, delay in zip(lines, delays):
            if line.verification.status != "passed" or delay > 10:
                log(f"  {line.commentary_id} {line.source} {delay:.1f} s {line.verification.model_dump_json()}")
    log(json.dumps(usage_report(generator)))
    return 0


async def command_replay(args: argparse.Namespace) -> int:
    lines = load_recording(args.path)
    previous = None
    for line in lines:
        if args.speed > 0 and previous and previous.clock.period == line.clock.period:
            gap = (line.clock.minute - previous.clock.minute) * 60 + line.clock.second - previous.clock.second
            await asyncio.sleep(max(0, gap) / args.speed)
        print(format_line(line), flush=True)
        previous = line
    return 0


async def command_recheck(args: argparse.Namespace) -> int:
    """Re-apply the current fact check to a saved recording. Never contacts Azure."""
    old = {path.stem: load_recording(path) for path in sorted(args.folder.glob("*.jsonl"))}
    plan = plan_document(load_match(args), tuple(old))
    if any(line.match_id != plan.book.match_id for lines in old.values() for line in lines):
        raise SystemExit(f"This recording is not from {plan.book.match_id}. Give the same match file or --seed.")
    saved = AzureGenerator(load_settings())
    saved.disabled = "recheck only reads saved replies"
    new = await recheck(plan, old, saved)
    await saved.close()
    args.output.mkdir(parents=True, exist_ok=True)
    save_recording(args.output, new)
    save_manifest(args.output, plan, new, "pre_generated")
    changed = {mode: sum(a.text != b.text for a, b in zip(old[mode], new[mode])) for mode in old}
    report = {"rechecked_from": str(args.folder), "changed_lines": changed, "text": {m: text_metrics(plan, x) for m, x in new.items()},
              "playback_if_pre_generated": {m: playback_metrics(x, generated_ahead=True) for m, x in new.items()}}
    (args.output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


async def command_evaluate(args: argparse.Namespace) -> int:
    """Scheduler and fallback measurements over many matches. Never contacts Azure."""
    rows = []
    for seed in range(args.first_seed, args.first_seed + args.matches):
        plan = plan_document(generate_match(seed=seed), MODES)
        lines = await render(plan, None)
        for mode in MODES:
            verifier = Verifier(plan.book)
            failures = sum(any(i.hard for i in verifier.verify(line.text, moment)) for line, moment in zip(lines[mode], plan.moments[mode]))
            rows.append({"seed": seed, "mode": mode, **schedule_metrics(plan, plan.moments[mode]),
                         "playback": playback_metrics(lines[mode]), "fallback_fact_failures": failures})
    summary = {}
    for mode in MODES:
        mine = [row for row in rows if row["mode"] == mode]
        average = lambda key: round(sum(row[key] for row in mine) / len(mine), 3)
        summary[mode] = {
            "matches": len(mine), "moments_per_match_mean": average("moments"),
            "moments_per_match_range": [min(r["moments"] for r in mine), max(r["moments"] for r in mine)],
            "median_gap_seconds_mean": average("median_gap_seconds"), "p95_gap_seconds_mean": average("p95_gap_seconds"),
            "max_gap_seconds": max(r["max_gap_seconds"] for r in mine), "gaps_over_120s": sum(r["gaps_over_target"] for r in mine),
            "max_silence_seconds": max(r["playback"]["max_silence_seconds"] for r in mine),
            "major_event_coverage": average("major_event_coverage"), "ordinary_event_coverage": average("ordinary_event_coverage"),
            "fallback_fact_failures": sum(r["fallback_fact_failures"] for r in mine),
        }
    print(json.dumps({"note": "offline: fallback text, zero latency, no Azure requests", "summary": summary, **({"matches": rows} if args.details else {})}, indent=2))
    return 0


async def command_speak(args: argparse.Namespace) -> int:
    speech = AzureSpeech(load_speech_settings())
    for line in load_recording(args.path)[:args.limit]:
        print(speech.synthesize(line))
    return 0


def minute_window(text: str) -> tuple[int, int]:
    start, _, end = text.partition("-")
    if not (start.isdigit() and end.isdigit() and int(start) < int(end)):
        raise argparse.ArgumentTypeError(f"'{text}' is not a range such as 40-46")
    return int(start), int(end)


async def command_schema(args: argparse.Namespace) -> int:
    print(json.dumps({"CommentaryLine": CommentaryLine.model_json_schema(), "CommentaryManifest": CommentaryManifest.model_json_schema()}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.commentary", description="Phase 5: AI commentary for a synthetic match.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="Send one small real request to the configured Azure deployment.").set_defaults(run=command_check)

    def match_options(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("path", type=Path, nargs="?", help="Match JSON file. Omit to simulate a match.")
        sub.add_argument("--seed", type=int)
        sub.add_argument("--home")
        sub.add_argument("--away")
        sub.add_argument("--modes", nargs="+", choices=MODES, default=["broadcast"])
        sub.add_argument("--from-minute", type=int, default=0)
        sub.add_argument("--to-minute", type=int, default=200)
        sub.add_argument("--offline", action="store_true", help="Deterministic fallback text only; no Azure requests.")
        sub.add_argument("--no-cache", action="store_true", help="Ignore stored model replies and do not store new ones.")
        sub.add_argument("--concurrency", type=int, default=6, help="Most Azure requests in flight.")

    generate = commands.add_parser("generate", help="Write commentary for a match (or part of it) and save it.")
    match_options(generate)
    generate.add_argument("--segments", type=int, default=1, help="Write this many parts of the match at once (faster, looser continuity).")
    generate.add_argument("--windows", nargs="+", type=minute_window, metavar="FROM-TO", help="Only these minute ranges, e.g. 0-4 40-46.")
    generate.add_argument("--estimate", action="store_true", help="Print expected requests, tokens, time and cost; contact nobody.")
    generate.add_argument("--output", type=Path, help="Folder (default: data/generated/commentary/<match_id>).")
    generate.add_argument("--quiet", action="store_true", help="Do not print the lines.")
    generate.set_defaults(run=command_generate)

    live = commands.add_parser("live", help="Play a match on a clock and write commentary as events arrive.")
    match_options(live)
    live.add_argument("--speed", type=float, default=1.0, help="1 = real time, 10 = ten times faster.")
    live.add_argument("--json", action="store_true", help="One JSON line per passage on stdout.")
    live.set_defaults(run=command_live)

    replay = commands.add_parser("replay", help="Print a saved recording (.jsonl).")
    replay.add_argument("path", type=Path)
    replay.add_argument("--speed", type=float, default=0.0, help="0 = instant (default), 1 = real time.")
    replay.set_defaults(run=command_replay)

    again = commands.add_parser("recheck", help="Apply the current fact check to a saved recording, without Azure requests.")
    again.add_argument("folder", type=Path)
    again.add_argument("path", type=Path, nargs="?", help="Match document (.json); default: simulate --seed.")
    again.add_argument("--seed", type=int, default=42)
    again.add_argument("--home")
    again.add_argument("--away")
    again.add_argument("--output", type=Path, required=True)
    again.set_defaults(run=command_recheck)

    evaluate = commands.add_parser("evaluate", help="Measure scheduling over many simulated matches, without Azure.")
    evaluate.add_argument("--matches", type=int, default=20)
    evaluate.add_argument("--first-seed", type=int, default=1)
    evaluate.add_argument("--details", action="store_true")
    evaluate.set_defaults(run=command_evaluate)

    commands.add_parser("schema", help="Print the JSON Schema of the output contract (for frontend types).").set_defaults(run=command_schema)

    speak = commands.add_parser("speak", help="Optional: turn a recording into audio with Azure Speech.")
    speak.add_argument("path", type=Path)
    speak.add_argument("--limit", type=int, default=5)
    speak.set_defaults(run=command_speak)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if getattr(args, "speed", 1.0) < 0 or (args.command == "live" and args.speed == 0):
        log("ERROR: --speed must be positive")
        return 2
    try:
        return asyncio.run(args.run(args))
    except SettingsError as error:
        log(f"NOT CONFIGURED: {error}")
        return 2
    except (OSError, ValueError, RuntimeError) as error:
        log(f"ERROR: {error}")
        return 2
    except KeyboardInterrupt:
        return 130
