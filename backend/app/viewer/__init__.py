"""Developer terminal match viewer (debugging tool, not the production frontend).

Shows a match file, or a freshly simulated match, as readable text: header with
lineups, a paced stream of formatted events, and the final score. It only reads
data through the contracts (``app.models``), reuses the Phase 2A validator, and
keeps no match state of its own.

* ``formatting`` - pure functions: events/metadata -> text.
* ``playback``   - load (+ validate) a match and play it with pacing.
* ``cli``        - ``python -m app.viewer live | replay``.
"""
