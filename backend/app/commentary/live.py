"""Real-time commentary while a match plays: events arrive on a clock, one writer per mode.

A writer always takes the most important waiting moment. When an important
moment arrives, older routine moments still waiting are dropped and a routine
line being written is abandoned, so commentary never lags behind a goal.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from app.commentary.delivery import MAX_ROUTINE_WAIT_SECONDS
from app.commentary.models import CommentaryLine, CommentaryMoment, Mode
from app.commentary.pipeline import CommentaryPlanner, Generator, LineWriter
from app.models.match import MatchDocument


DEADLINE_SECONDS = 10.0  # after this, a major moment is delivered as fallback text rather than late


class LiveWriter:
    def __init__(self, writer: LineWriter, publish: Callable[[CommentaryLine, float], None]):
        self._writer, self._publish = writer, publish
        self._waiting: list[CommentaryMoment] = []
        self._submitted: dict[str, float] = {}
        self._wake = asyncio.Event()
        self._current: tuple[CommentaryMoment, asyncio.Task] | None = None
        self._closing = False
        self._order = 0
        self.superseded: list[str] = []

    def submit(self, moment: CommentaryMoment) -> None:
        if moment.interrupts:
            dropped = [m for m in self._waiting if m.priority >= 3]
            self._waiting = [m for m in self._waiting if m.priority < 3]
            self.superseded += [m.moment_id for m in dropped]
            if self._current and self._current[0].priority >= 3:
                self._current[1].cancel()
        elif moment.priority == 4:
            # Behind schedule: only the newest routine passage is still worth saying.
            self.superseded += [m.moment_id for m in self._waiting if m.priority == 4]
            self._waiting = [m for m in self._waiting if m.priority != 4]
        self._waiting.append(moment)
        self._submitted[moment.moment_id] = time.perf_counter()
        self._wake.set()

    def close(self) -> None:
        self._closing = True
        self._wake.set()

    async def run(self) -> None:
        while True:
            if not self._waiting:
                if self._closing:
                    return
                self._wake.clear()
                await self._wake.wait()
                continue
            moment = self._waiting.pop(0)  # arrival order; interruptions already removed what they replace
            task = asyncio.create_task(self._writer.write(moment, self._order + 1))
            self._current = (moment, task)
            try:
                deadline = DEADLINE_SECONDS if moment.priority <= 2 else None
                line = await asyncio.wait_for(task, deadline)
            except TimeoutError:
                line = self._writer.write_fallback(moment, self._order + 1, "Azure was too slow for a live major moment")
            except asyncio.CancelledError:
                if not task.cancelled() or asyncio.current_task().cancelling():
                    task.cancel()
                    raise
                self.superseded.append(moment.moment_id)
                continue
            finally:
                self._current = None
            waited = time.perf_counter() - self._submitted[moment.moment_id]
            if moment.priority == 4 and waited > MAX_ROUTINE_WAIT_SECONDS:
                self.superseded.append(moment.moment_id)  # finished too late to be worth saying
                continue
            self._order += 1
            self._publish(line, time.perf_counter() - self._submitted.pop(moment.moment_id))


async def play_live(document: MatchDocument, modes: tuple[Mode, ...], generator: Generator | None, publish: Callable[[CommentaryLine, float], None],
                    speed: float = 1.0, from_minute: int = 0, to_minute: int = 200) -> dict[Mode, list[str]]:
    """Play a match at ``speed`` x real time. Returns the superseded moment IDs per mode.

    ``publish`` receives each line and the real seconds since its last event arrived.
    """
    planner = CommentaryPlanner(document.metadata, modes)
    writers = {mode: LiveWriter(LineWriter(planner.book, generator, delivery="live"), publish) for mode in modes}
    tasks = [asyncio.create_task(writer.run()) for writer in writers.values()]
    loop = asyncio.get_running_loop()
    due = loop.time()
    previous = None
    try:
        for event in document.events:
            if event.minute >= to_minute:
                break
            inside = event.minute >= from_minute
            if inside and previous is not None and previous.period == event.period:
                due += (event.clock_seconds() - previous.clock_seconds()) / speed
                await asyncio.sleep(max(0.0, due - loop.time()))
            _, moments = planner.ingest(event)
            if inside:
                previous = event
                for moment in moments:
                    writers[moment.mode].submit(moment)
        for writer in writers.values():
            writer.close()
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
    return {mode: writer.superseded for mode, writer in writers.items()}
