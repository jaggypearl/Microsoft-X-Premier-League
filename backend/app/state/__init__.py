"""Match State Engine (Phase 2B).

Rebuilds the authoritative state of a match - scoreboard, clock and status,
players and eligibility, substitutions, cards, possession and timeline - from
the match metadata plus the events accepted by the Phase 2A validator. It
never reads the simulator's internal state, so any producer that follows the
event contract can drive it.

Use ``MatchIngestor`` (or the replay helpers) to process events: it validates
every event before applying it and only ever hands out copies of the state.

* ``models``    - the ``MatchState`` / ``LiveMatchState`` Pydantic contracts.
* ``ingestion`` - ``MatchIngestor``: validator gate -> engine (rejections quarantined,
  exact duplicates ignored), ``snapshot()`` / ``live_snapshot()``;
  ``replay_match_document`` / ``replay_match_file``.
* ``engine``    - ``MatchStateEngine`` (low-level, assumes validated events; import it
  from ``app.state.engine`` only if you really need it): initial state, ``apply(event)``.
* ``checks``    - ``consistency_problems(state)``: the state agrees with itself.
* ``cli``       - ``python -m app.state replay | stream``.
"""

from app.state.checks import consistency_problems
from app.state.engine import StateUpdateError, initial_state
from app.state.ingestion import IngestResult, MatchIngestor, ReplayResult, replay_match_document, replay_match_file
from app.state.models import LiveMatchState, MatchState

__all__ = [
    "IngestResult",
    "LiveMatchState",
    "MatchIngestor",
    "MatchState",
    "ReplayResult",
    "StateUpdateError",
    "consistency_problems",
    "initial_state",
    "replay_match_document",
    "replay_match_file",
]
