"""Commentary orchestration: events -> moments -> model -> fact check -> line.

``plan_match`` runs Phases 1-4 and the schedulers (no network). ``LineWriter``
turns one moment into one checked line. ``render`` writes a whole plan;
``app.commentary.live`` does the same while a match plays.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol

from app.commentary.azure_client import GenerationError, ModelReply
from app.commentary.facts import build_book
from app.commentary.fallback import fallback_text
from app.commentary.delivery import build_timetable, period_offset, playback_info
from app.commentary.models import (
    CommentaryLine, CommentaryManifest, CommentaryMoment, CommentaryTrack, MatchBook, Mode, PlayerMention, ScheduledLine, VerificationInfo,
)
from app.commentary.prompts import PROMPT_VERSION, build_messages
from app.commentary.scheduler import ModeScheduler
from app.commentary.speech import speech_info
from app.commentary.verification import Verifier, add_missing_facts, add_outcome, drop_false_sentences, trim_filler
from app.importance.replay import ImportancePipeline, PipelineStep
from app.models.match import MatchDocument, MatchMetadata
from app.state.ingestion import MatchIngestor


class Generator(Protocol):
    async def generate(self, messages: list[dict[str, str]], priority: int = 4, max_tokens: int = 200) -> ModelReply: ...


class CommentaryPlanner:
    """Feeds one match, event by event, to a scheduler per mode."""

    def __init__(self, metadata: MatchMetadata, modes: tuple[Mode, ...]):
        # The pre-kickoff state holds the squads but no result, added time or seed.
        self.book: MatchBook = build_book(MatchIngestor(metadata).live_snapshot())
        self._pipeline = ImportancePipeline(metadata)
        self._schedulers = {mode: ModeScheduler(self.book, mode) for mode in modes}

    def ingest(self, event) -> tuple[PipelineStep, list[CommentaryMoment]]:
        step = self._pipeline.ingest_event(event)
        return step, [moment for scheduler in self._schedulers.values() for moment in scheduler.process(step)]


@dataclass
class MatchPlan:
    book: MatchBook
    moments: dict[Mode, list[CommentaryMoment]]
    events: list = field(default_factory=list)   # accepted events (for evaluation only)
    rejected: int = 0
    duplicates: int = 0


def plan_match(metadata: MatchMetadata, events: list, modes: tuple[Mode, ...]) -> MatchPlan:
    planner = CommentaryPlanner(metadata, modes)
    plan = MatchPlan(book=planner.book, moments={mode: [] for mode in modes})
    for raw in events:
        step, moments = planner.ingest(raw)
        if step.ingest.status == "applied":
            plan.events.append(step.ingest.event)
        elif step.ingest.status == "rejected":
            plan.rejected += 1
        else:
            plan.duplicates += 1
        for moment in moments:
            plan.moments[moment.mode].append(moment)
    return plan


def plan_document(document: MatchDocument, modes: tuple[Mode, ...]) -> MatchPlan:
    return plan_match(document.metadata, list(document.events), modes)


class LineWriter:
    """Writes the lines of one mode in order, remembering what was already said."""

    def __init__(self, book: MatchBook, generator: Generator | None, max_drafts: int = 2, delivery: str = "pre_generated"):
        self.book, self.generator, self.max_drafts, self.delivery = book, generator, max_drafts, delivery
        self.verifier = Verifier(book)
        self.history: list[str] = []

    async def write(self, moment: CommentaryMoment, order: int) -> CommentaryLine:
        findings: list[str] = []
        repairs: list[str] = []
        failure = feedback = None
        latency, drafts = 0.0, 0
        chosen: ModelReply | None = None
        if self.generator is None:
            failure = "model not used (offline run)"
        else:
            # One extra draft for the moments nobody may miss.
            for _ in range(self.max_drafts + (moment.priority == 1)):
                try:
                    reply = await self.generator.generate(build_messages(self.book, moment, self.history, feedback),
                                                          moment.priority, round(moment.max_words * 1.6) + 30)
                except GenerationError as error:
                    failure = str(error)
                    break
                drafts += 1
                latency += reply.latency_seconds
                text, issues, fixed = self._check(house_style(reply.text, moment), moment)
                findings += [str(issue) for issue in issues]
                if text is not None:
                    chosen, repairs = replace(reply, text=text), fixed
                    break
                feedback = f"Draft: {reply.text}\nProblems: " + "; ".join(str(issue) for issue in issues if issue.hard)
            if chosen is None and failure is None:
                failure = "every draft failed the fact check"
        return self._line(moment, order, chosen, latency, VerificationInfo(
            status="fallback" if chosen is None else "repaired" if repairs else "passed",
            drafts=drafts, findings=findings, repairs=repairs, failure=None if chosen else failure))

    def write_fallback(self, moment: CommentaryMoment, order: int, reason: str) -> CommentaryLine:
        return self._line(moment, order, None, 0.0, VerificationInfo(status="fallback", drafts=0, failure=reason))

    def _check(self, text: str, moment: CommentaryMoment) -> tuple[str | None, list, list[str]]:
        """Accept, repair without a new request, or refuse. Style findings are recorded but cost no redraft."""
        issues = self.verifier.verify(text, moment, self.history)
        if not any(issue.hard for issue in issues):
            finished = add_outcome(text, moment, self.book)
            return finished, issues, ["added how the chance ended"] if finished != text else []
        completed = add_missing_facts(text, moment, self.book, issues)
        if completed is not None and not any(i.hard for i in self.verifier.verify(completed, moment)):
            return completed, issues, ["added the missing score or the word goal"]
        shortened = drop_false_sentences(completed or text, moment, self.verifier)
        if shortened is not None:
            return add_outcome(shortened[0], moment, self.book), issues, [f"removed: {sentence}" for sentence in shortened[1]]
        return None, issues, []

    def _line(self, moment: CommentaryMoment, order: int, chosen: ModelReply | None, latency: float, verification: VerificationInfo) -> CommentaryLine:
        text, emotion = (chosen.text, chosen.emotion) if chosen else fallback_text(self.book, moment)
        self.history = (self.history + [text])[-12:]
        teams, players = self._mentions(text)
        speech = speech_info(text, emotion, moment.kind)
        return CommentaryLine(
            commentary_id=moment.moment_id, match_id=moment.match_id, mode=moment.mode, order=order, kind=moment.kind,
            priority=moment.priority, clock=moment.clock, from_sequence=moment.from_sequence, to_sequence=moment.to_sequence,
            event_ids=moment.event_ids, focus_event_id=moment.focus_event_id, trigger_id=moment.trigger_id,
            team_ids=teams, players=players, score=moment.facts.score, text=text, emotion=emotion, speech=speech,
            playback=playback_info(moment, self.delivery), verification=verification, source="azure" if chosen else "fallback",
            cached=bool(chosen and chosen.cached), model=chosen.model if chosen else None, prompt_version=PROMPT_VERSION,
            latency_seconds=round(latency, 3),
        )

    def _mentions(self, text: str) -> tuple[list[str], list[PlayerMention]]:
        tags = list(dict.fromkeys(re.findall(r"<(\w+)>", self.verifier.masker.mask(text))))
        players = [self.book.players[t] for t in tags if t in self.book.players]
        return ([t for t in tags if t not in self.book.players],
                [PlayerMention(player_id=p.player_id, team_id=p.team_id, name=p.call_name) for p in players])


def house_style(text: str, moment: CommentaryMoment) -> str:
    """Small corrections that need no judgement: the analyst never shouts, the commentator does not pad."""
    text = re.sub(r"\b(?:just|agoni[sz]ingly|narrowly|inches) (wide|over)\b(?! (?:to|for|on|by|half))", r"\1", text)  # how close is not recorded
    return text.replace("!", ".") if moment.mode == "analyst" else trim_filler(text, moment)


async def render(plan: MatchPlan, generator: Generator | None, segments: int = 1,
                 windows: list[tuple[int, int]] | None = None) -> dict[Mode, list[CommentaryLine]]:
    """Write every planned moment. Modes run concurrently; lines within a mode run in order.

    ``segments`` > 1 splits each mode into that many consecutive parts written at
    the same time. Faster, but the first line of a part has not seen the last
    lines of the part before it. Facts are unaffected.
    """
    async def write_part(moments: list[CommentaryMoment], first_order: int) -> list[CommentaryLine]:
        writer = LineWriter(plan.book, generator)
        return [await writer.write(moment, first_order + index) for index, moment in enumerate(moments)]

    async def write_mode(moments: list[CommentaryMoment]) -> list[CommentaryLine]:
        if windows:  # separate stretches of the match: each keeps its own continuity
            groups = [[m for m in moments if start <= m.clock.minute < end] for start, end in windows]
            parts, first = [], 1
            for group in groups:
                parts.append(write_part(group, first))
                first += len(group)
            return [line for part in await asyncio.gather(*parts) for line in part]
        size = max(1, -(-len(moments) // max(1, segments)))
        starts = range(0, len(moments), size)
        parts = await asyncio.gather(*(write_part(moments[s:s + size], s + 1) for s in starts))
        return [line for part in parts for line in part]

    results = await asyncio.gather(*(write_mode(moments) for moments in plan.moments.values()))
    return dict(zip(plan.moments, results))


async def recheck(plan: MatchPlan, lines: dict[Mode, list[CommentaryLine]], saved_replies: Generator | None) -> dict[Mode, list[CommentaryLine]]:
    """Apply today's fact check to a saved recording without asking the model anything.

    Each line's prompt is rebuilt from the recorded lines before it, which finds the
    original first draft in the cache. If that draft fails, the recorded text is checked;
    if that fails too, the line becomes fallback text. ``saved_replies`` must not make requests.
    """
    result: dict[Mode, list[CommentaryLine]] = {}
    for mode, recorded in lines.items():
        moments = {m.moment_id: m for m in plan.moments[mode]}
        writer = LineWriter(plan.book, None)
        said: list[str] = []
        result[mode] = []
        for old in recorded:
            moment = moments[old.commentary_id]
            candidates: list[ModelReply] = []
            if saved_replies is not None:
                try:
                    candidates.append(await saved_replies.generate(build_messages(plan.book, moment, said[-12:]), moment.priority, round(moment.max_words * 1.6) + 30))
                except GenerationError:
                    pass
            if old.source == "azure":
                candidates.append(ModelReply(text=old.text, emotion=old.emotion, model=old.model or "", cached=True, latency_seconds=0.0))
            said.append(old.text)
            chosen, findings, repairs = None, [], []
            for reply in candidates:
                text, issues, fixed = writer._check(house_style(reply.text, moment), moment)
                findings += [str(issue) for issue in issues]
                if text is not None:
                    chosen, repairs = replace(reply, text=text, cached=True), fixed
                    break
            result[mode].append(writer._line(moment, old.order, chosen, old.latency_seconds, VerificationInfo(
                status="fallback" if chosen is None else "repaired" if repairs else "passed", drafts=old.verification.drafts,
                findings=findings, repairs=repairs, failure=None if chosen else "failed a later fact check")))
    return result


# --- recordings --------------------------------------------------------------------


def save_recording(folder: Path, lines: dict[Mode, list[CommentaryLine]]) -> list[Path]:
    """One JSON Lines file per mode, in playback order."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for mode, items in lines.items():
        path = folder / f"{mode}.jsonl"
        path.write_text("".join(line.model_dump_json() + "\n" for line in items), encoding="utf-8")
        paths.append(path)
    return paths


def build_manifest(plan: MatchPlan, lines: dict[Mode, list[CommentaryLine]], delivery: str) -> CommentaryManifest:
    """Everything a player needs besides the lines: teams, period lengths and, per mode, a ready-made timetable."""
    ends = {p: max((e.clock_seconds() for e in plan.events if e.period == p), default=2700 * p) for p in (1, 2)}
    tracks = []
    for mode, items in lines.items():
        timetable = build_timetable(items, generated_ahead=delivery == "pre_generated", first_half_end=ends[1])
        tracks.append(CommentaryTrack(mode=mode, file=f"{mode}.jsonl", lines=len(items), schedule=[
            ScheduledLine(commentary_id=item.line.commentary_id, period=item.line.clock.period, status=item.status,
                          start_seconds=round(item.start - period_offset(item.line.clock.period, ends[1]), 2),
                          end_seconds=round(item.end - period_offset(item.line.clock.period, ends[1]), 2)) for item in timetable]))
    return CommentaryManifest(match_id=plan.book.match_id, delivery=delivery, prompt_version=PROMPT_VERSION, home=plan.book.home,
                              away=plan.book.away, period_length_seconds={1: ends[1], 2: ends[2] - 2700}, tracks=tracks)


def save_manifest(folder: Path, plan: MatchPlan, lines: dict[Mode, list[CommentaryLine]], delivery: str) -> Path:
    path = folder / "manifest.json"
    path.write_text(build_manifest(plan, lines, delivery).model_dump_json(indent=1), encoding="utf-8")
    return path


def load_recording(path: Path) -> list[CommentaryLine]:
    """Chronological, with repeated deliveries of the same line dropped."""
    unique: dict[str, CommentaryLine] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.strip():
            line = CommentaryLine.model_validate(json.loads(raw))
            unique.setdefault(line.commentary_id, line)
    return sorted(unique.values(), key=lambda line: (line.mode, line.order))
