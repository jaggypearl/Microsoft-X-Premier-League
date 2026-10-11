"""Serialisation and live-style playback.

Both output modes use the same ``MatchDocument``:

* Complete match JSON: ``save_match`` / ``load_match``.
* Simulated live stream: ``play_events`` writes one event per line (JSON Lines)
  to a text stream (stdout in the CLI), optionally pausing between events.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TextIO

from app.models.match import MatchDocument
from app.paths import GENERATED_DIR


def match_to_json(document: MatchDocument) -> str:
    return json.dumps(document.model_dump(mode="json"), indent=2, ensure_ascii=False)


def save_match(document: MatchDocument, path: Path | None = None) -> Path:
    """Write the complete match JSON. Defaults to data/generated/<match_id>.json."""
    if path is None:
        path = GENERATED_DIR / f"{document.metadata.match_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(match_to_json(document) + "\n", encoding="utf-8")
    return path


def load_match(path: Path) -> MatchDocument:
    """Load and fully re-validate a complete match JSON file."""
    return MatchDocument.model_validate_json(Path(path).read_text(encoding="utf-8"))


def event_to_json_line(event) -> str:
    """One compact JSON object, no newlines inside (JSON Lines format)."""
    return json.dumps(event.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))


def pause_seconds(previous, current, speed: float) -> float:
    """How long to wait before emitting `current`, given a playback speed.

    speed <= 0 means instantaneous. speed = 1 is real match time, speed = 60
    plays one match minute per real second. The half-time interval is not
    replayed: the second half starts straight after the half-time event.
    """
    if speed <= 0 or previous is None or previous.period != current.period:
        return 0.0
    gap = current.clock_seconds() - previous.clock_seconds()
    return max(gap, 0) / speed


def play_events(
    events: Iterable,
    out: TextIO,
    speed: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Write events to `out` as JSON Lines in sequence order. Returns the count.

    `sleep` is injectable so tests can check pacing without actually waiting.
    """
    previous = None
    count = 0
    for event in events:
        delay = pause_seconds(previous, event, speed)
        if delay > 0:
            sleep(delay)
        out.write(event_to_json_line(event) + "\n")
        out.flush()  # Make each event visible to a consumer immediately.
        previous = event
        count += 1
    return count
