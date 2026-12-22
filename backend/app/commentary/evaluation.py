"""Measurements: scheduling coverage, silence, repetition, fact-check results and cost."""

from __future__ import annotations

import re
from collections import Counter
from statistics import median

from app.commentary.delivery import build_timetable
from app.commentary.models import CommentaryLine, CommentaryMoment
from app.commentary.pipeline import MatchPlan
from app.commentary.prompts import build_messages
from app.commentary.verification import word_ngrams, Verifier

# Assumption, USD per 1M tokens (gpt-4.1-mini global standard, third-party listing checked 2026-12-21).
PRICE_INPUT, PRICE_CACHED_INPUT, PRICE_OUTPUT = 0.40, 0.10, 1.60
MAJOR_EVENTS = {"goal", "shot", "save", "yellow_card", "kickoff", "halftime", "second_half_kickoff", "full_time"}
SILENCE_TARGET_SECONDS = 120


def match_seconds(clock) -> int:
    return clock.minute * 60 + clock.second


def clock_gaps(items: list[CommentaryMoment] | list[CommentaryLine]) -> list[int]:
    """Match-clock seconds between consecutive passages, within each half."""
    return [match_seconds(b.clock) - match_seconds(a.clock) for a, b in zip(items, items[1:]) if a.clock.period == b.clock.period]


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))] if ordered else 0.0


def schedule_metrics(plan: MatchPlan, moments: list[CommentaryMoment]) -> dict:
    gaps = clock_gaps(moments)
    covered = {event_id for moment in moments for event_id in moment.event_ids}
    major = [e.event_id for e in plan.events if e.event_type in MAJOR_EVENTS]
    ordinary = [e.event_id for e in plan.events if e.event_type not in MAJOR_EVENTS]
    return {
        "moments": len(moments),
        "median_gap_seconds": median(gaps) if gaps else 0,
        "p95_gap_seconds": percentile(gaps, 0.95),
        "max_gap_seconds": max(gaps, default=0),
        "gaps_over_target": sum(gap > SILENCE_TARGET_SECONDS for gap in gaps),
        "major_event_coverage": round(sum(e in covered for e in major) / max(1, len(major)), 4),
        "ordinary_event_coverage": round(sum(e in covered for e in ordinary) / max(1, len(ordinary)), 4),
        "kinds": dict(Counter(moment.kind for moment in moments)),
    }


def playback_metrics(lines: list[CommentaryLine], generated_ahead: bool = False) -> dict:
    """Simulated real-time playback using recorded latencies and estimated speech length."""
    timetable = build_timetable(lines, generated_ahead=generated_ahead)
    heard = [item for item in timetable if item.heard]
    silences, speaking = [], sum(item.end - item.start for item in heard)
    spans = 0.0
    for period in (1, 2):
        half = [item for item in heard if item.line.clock.period == period]
        silences += [max(0.0, b.start - a.end) for a, b in zip(half, half[1:])]
        if half:
            spans += half[-1].end - half[0].start
    waits = [item.start - item.ready for item in heard]
    return {
        "heard": len(heard), **{status: sum(i.status == status for i in timetable) for status in ("interrupted", "superseded", "stale")},
        "median_silence_seconds": round(median(silences), 1) if silences else 0.0,
        "p95_silence_seconds": round(percentile(silences, 0.95), 1),
        "max_silence_seconds": round(max(silences, default=0.0), 1),
        "talking_share": round(speaking / spans, 3) if spans else 0.0,
        "median_backlog_seconds": round(median(waits), 2) if waits else 0.0,
        "max_backlog_seconds": round(max(waits, default=0.0), 2),
    }


def text_metrics(plan: MatchPlan, lines: list[CommentaryLine]) -> dict:
    masker = Verifier(plan.book).masker
    masked = [masker.mask(line.text) for line in lines]
    seen: set = set()
    repeated = 0
    for text in masked:
        grams = word_ngrams(text, 5)
        repeated += bool(grams & seen)
        seen |= grams
    openings = Counter(" ".join(re.sub(r"<\w+>", "NAME", text).lower().split()[:3]) for text in masked)
    issue_codes = Counter(issue.split(":")[0] for line in lines for issue in line.verification.findings)
    total = max(1, len(lines))
    return {
        "lines": len(lines), "words": sum(len(line.text.split()) for line in lines),
        "azure_lines": sum(line.source == "azure" for line in lines), "fallback_lines": sum(line.source == "fallback" for line in lines),
        "fallback_reasons": dict(Counter(line.verification.failure for line in lines if line.verification.failure)),
        "clean_first_draft_share": round(sum(line.verification.drafts == 1 and not line.verification.findings for line in lines) / total, 3),
        "first_draft_used_share": round(sum(line.verification.drafts == 1 and line.source == "azure" for line in lines) / total, 3),
        "repaired_lines": sum(line.verification.status == "repaired" for line in lines),
        "drafts": sum(line.verification.drafts for line in lines),
        "draft_issues": dict(issue_codes.most_common()),
        "exact_duplicates": len(lines) - len({line.text for line in lines}),
        "lines_reusing_a_5_word_phrase": repeated,
        "most_common_opening": openings.most_common(1)[0] if openings else None,
    }


def cost_usd(usage: dict) -> float:
    fresh = usage["prompt_tokens"] - usage["cached_prompt_tokens"]
    return round((fresh * PRICE_INPUT + usage["cached_prompt_tokens"] * PRICE_CACHED_INPUT + usage["completion_tokens"] * PRICE_OUTPUT) / 1e6, 5)


DRAFTS_PER_LINE = 1.2  # measured; see docs/BUILD_PLAN.md
REPLY_TOKENS = 60


def estimate_run(plan: MatchPlan, requests_per_minute: int = 10, tokens_per_minute: int = 10_000) -> dict:
    """Expected cost of writing a plan with Azure, from the real prompts. Sends nothing."""
    prompt = reserved = lines = 0
    for moments in plan.moments.values():
        for moment in moments:
            history = ["x" * 6 * moment.target_words] * 4
            size = sum(len(m["content"]) for m in build_messages(plan.book, moment, history)) // 4
            prompt, reserved, lines = prompt + size, reserved + size + 90 + round(moment.max_words * 1.6), lines + 1
    requests = round(lines * DRAFTS_PER_LINE)
    minutes = max(requests / requests_per_minute, reserved * DRAFTS_PER_LINE / tokens_per_minute)
    usage = {"prompt_tokens": round(prompt * DRAFTS_PER_LINE), "cached_prompt_tokens": 0, "completion_tokens": requests * REPLY_TOKENS}
    return {"lines": lines, "requests": requests, "prompt_tokens": usage["prompt_tokens"], "completion_tokens": usage["completion_tokens"],
            "minutes_at_quota": round(minutes, 1), "estimated_cost_usd": cost_usd(usage), "note": "estimate only; nothing was sent"}
