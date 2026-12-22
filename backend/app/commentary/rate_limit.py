"""Client-side pacing so requests stay inside the deployment's per-minute quota.

Waiting requests are served by priority, and routine lines may not use the last
part of the quota: a goal call must never queue behind ordinary passing.
"""

from __future__ import annotations

import asyncio
import heapq
import itertools
import time
from collections import deque
from collections.abc import Callable

WINDOW_SECONDS = 60.0
RESERVED_SHARE = 0.25  # kept free for priority 1-2


class RateLimiter:
    def __init__(self, requests_per_minute: int, tokens_per_minute: int, reserved_share: float = RESERVED_SHARE,
                 clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep):
        self.requests_per_minute, self.tokens_per_minute = requests_per_minute, tokens_per_minute
        self.reserved_share = reserved_share
        self._clock, self._sleep = clock, sleep
        self._sent: deque[tuple[float, int]] = deque()
        self._queue: list[tuple[int, int]] = []
        self._ticket = itertools.count()
        self._blocked_until = 0.0

    def learn(self, headers) -> None:
        """Adopt the real limits Azure reports, e.g. after the owner raises the quota."""
        for name, attribute in (("x-ratelimit-limit-requests", "requests_per_minute"), ("x-ratelimit-limit-tokens", "tokens_per_minute")):
            value = str(headers.get(name, ""))
            if value.isdigit() and int(value) > 0:
                setattr(self, attribute, int(value))

    def block(self, seconds: float) -> None:
        """Azure said 'too many requests': nobody sends until this has passed."""
        self._blocked_until = max(self._blocked_until, self._clock() + seconds)

    def _wait_needed(self, tokens: int, priority: int) -> float:
        now = self._clock()
        while self._sent and now - self._sent[0][0] >= WINDOW_SECONDS:
            self._sent.popleft()
        if now < self._blocked_until:
            return self._blocked_until - now
        share = 1.0 if priority <= 2 else 1.0 - self.reserved_share
        max_requests = max(1, int(self.requests_per_minute * share))
        max_tokens = self.tokens_per_minute * share
        used = sum(t for _, t in self._sent)
        if not self._sent or (len(self._sent) < max_requests and used + tokens <= max_tokens):
            return 0.0
        return max(0.05, WINDOW_SECONDS - (now - self._sent[0][0]))

    async def acquire(self, tokens: int, priority: int = 4) -> float:
        """Wait for a turn; returns the seconds waited."""
        started = self._clock()
        ticket = (priority, next(self._ticket))
        heapq.heappush(self._queue, ticket)
        try:
            while True:
                wait = self._wait_needed(tokens, priority) if self._queue[0] == ticket else 0.1
                if wait <= 0:
                    self._sent.append((self._clock(), tokens))
                    return self._clock() - started
                await self._sleep(min(wait, 0.25))  # short naps: a more important request may arrive
        finally:
            self._queue.remove(ticket)
            heapq.heapify(self._queue)
