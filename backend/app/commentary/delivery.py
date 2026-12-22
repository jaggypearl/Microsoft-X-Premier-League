"""Playback timing: what would be heard, when, if the match ran in real time.

Lines of one mode share one voice. A line can start once it has been written
and the voice is free. Important lines replace routine lines still waiting and
cut off one being spoken; routine lines that have waited too long are dropped.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.commentary.models import CommentaryLine, CommentaryMoment, PlaybackInfo

ROUTINE = 4
MAX_ROUTINE_WAIT_SECONDS = 25.0
HALF_TIME_BREAK_SECONDS = 15 * 60


def playback_info(moment: CommentaryMoment, delivery: str) -> PlaybackInfo:
    seconds = moment.clock.minute * 60 + moment.clock.second
    return PlaybackInfo(
        cue_seconds=seconds - (2700 if moment.clock.period == 2 else 0), delivery=delivery, interrupts=moment.interrupts,
        interruptible=moment.priority >= 3, expires_after_seconds=MAX_ROUTINE_WAIT_SECONDS if moment.priority == ROUTINE else None,
    )


def period_offset(period: int, first_half_end: int) -> float:
    return 0.0 if period == 1 else float(first_half_end + HALF_TIME_BREAK_SECONDS)


@dataclass(frozen=True)
class PlayedLine:
    line: CommentaryLine
    ready: float      # seconds since kick-off, real time
    start: float
    end: float
    status: Literal["played", "interrupted", "superseded", "stale"]

    @property
    def heard(self) -> bool:
        return self.status in ("played", "interrupted")


def timeline_seconds(clock, first_half_end: int) -> float:
    """Match clock to real seconds since kick-off (the second half starts after first-half added time and the break)."""
    seconds = clock.minute * 60 + clock.second
    return seconds - (2700 if clock.period == 2 else 0) + period_offset(clock.period, first_half_end)


def build_timetable(lines: list[CommentaryLine], speed: float = 1.0, generated_ahead: bool = False,
                    first_half_end: int | None = None) -> list[PlayedLine]:
    """Place lines on the voice. Live: a line is ready after its generation latency. ``generated_ahead``: ready at its cue.

    Pass ``first_half_end`` (clock seconds) when known: lines covering only part of a match cannot show it.
    """
    ordered = sorted({line.commentary_id: line for line in lines}.values(), key=lambda line: line.order)
    if first_half_end is None:
        first_half_end = max((l.clock.minute * 60 + l.clock.second for l in ordered if l.clock.period == 1), default=2700)
    if generated_ahead:
        ordered = [line.model_copy(update={"latency_seconds": 0.0}) for line in ordered]
    ready_times, writer_free = [], 0.0
    for line in ordered:
        happened = timeline_seconds(line.clock, first_half_end) / speed
        writer_free = max(happened, writer_free) + line.latency_seconds
        ready_times.append(writer_free)
    played: list[PlayedLine] = []
    voice_free = 0.0
    for index, line in enumerate(ordered):
        ready = ready_times[index]
        start = max(ready, voice_free)
        end = start + line.speech.estimated_seconds
        cut = min((ready_times[j] for j in range(index + 1, len(ordered)) if ordered[j].playback.interrupts), default=float("inf"))
        status = "played"
        if line.playback.expires_after_seconds is not None and start - ready > line.playback.expires_after_seconds:
            status = "stale"
        elif line.playback.interruptible and cut <= start:
            status = "superseded"
        elif line.playback.interruptible and cut < end:
            status, end = "interrupted", cut
        if status in ("stale", "superseded"):
            played.append(PlayedLine(line, ready, start, start, status))
            continue
        played.append(PlayedLine(line, ready, start, end, status))
        voice_free = end + (0.0 if status == "interrupted" else line.speech.pause_after_seconds)
    return played
