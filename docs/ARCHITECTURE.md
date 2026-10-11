# Architecture

This describes what **exists today** and how it fits the target design in `AGENTS.md` §3. Anything marked *planned* is not implemented.

## Pipeline status

```text
[IMPLEMENTED] Official PL source snapshots ──(app.rosters.build, offline)──> data/teams/*.json
[IMPLEMENTED] Synthetic Match Simulator  ──> MatchDocument (JSON file)  ──> JSONL stream (stdout)
[planned]     Event validation + Match State Engine (Phase 2)
[planned]     Analytics / derived metrics, significance detection (Phase 3)
[planned]     AI insight generation, verification, audience modes (Phases 5–6)
[planned]     API + realtime delivery, frontend (Phase 7), Azure (Phase 8)
```

## Components (Phase 1)

```text
backend/app/
├── paths.py                 Repo-relative paths (works from any working directory)
├── models/                  CONTRACTS (Pydantic) — the only shapes other layers depend on
│   ├── common.py            StrictModel (rejects unknown fields)
│   ├── roster.py            TeamRoster, Player, RosterManifest
│   ├── events.py            13 event types as a discriminated union, parse_event()
│   └── match.py             TeamSheet, MatchMetadata, MatchDocument (+ document-level checks)
├── rosters/                 REAL-WORLD REFERENCE DATA
│   ├── clubs.py             The 20 expected 2026/27 clubs
│   ├── fetch_sources.py     The ONLY network code; run explicitly to refresh snapshots
│   ├── build.py             Offline: snapshots -> data/teams/*.json (matching, exclusions)
│   ├── loader.py            Read/validate roster files (what the simulator uses)
│   └── verify.py            Roster checks (20 clubs, unique IDs, provenance, XI feasible)
└── simulator/               SYNTHETIC DATA PRODUCER
    ├── config.py            All invented probabilities/timings in one place
    ├── team_selection.py    Random or manual home/away selection
    ├── lineups.py           Formation-aware XI + bench
    ├── state.py             Simulator-internal bookkeeping (NOT the Phase 2 state engine)
    ├── engine.py            Event loop -> validated MatchDocument
    ├── output.py            Save/load JSON, JSONL playback with pacing
    └── cli.py, __main__.py  `python -m app.simulator teams|simulate|replay`
```

### Data flow for one simulation

1. `generate_match(seed, home, away)` creates **one** `random.Random(seed)`; every random choice below draws from it, which is what makes a seed reproducible.
2. `loader.load_all_rosters()` reads `data/teams/` (validated against `TeamRoster`).
3. `select_teams` picks two different clubs (uniform, draw order = home/away) or validates manual choices.
4. `build_team_sheet` picks a feasible formation and fills its slots at random from selectable players (25-man-squad players weighted 4:1 over U21s), then a 9-player bench (spare GK + at least two of each outfield position where possible).
5. Substitutions are planned up front (2–5 changes, ≤ 3 in-play windows, optional half-time change); they are executed at the next dead ball after the planned minute.
6. `MatchSimulator` runs each half: defensive check (tackle / foul + possible card) → on-ball action (shot or pass) → consequences (interception, throw-in, save, goal, goal kick, loose ball). Each step advances the clock, so events are chronological.
7. Every event is a Pydantic object at creation time (catches bugs immediately); finally the whole `MatchDocument` is re-validated, which runs the cross-event contract checks.
8. `output.save_match` writes the file; `output.play_events` streams the *same* event objects as JSON Lines.

## Boundaries and why they matter

- **Real vs invented data.** `data/teams/` contains only verified facts with sources; `simulator/config.py` contains only invented parameters; match files are labelled `data_origin: "synthetic"`. Nothing invented is written back to roster data.
- **Simulator state is not match state.** `simulator/state.py` exists only to keep generated events consistent. The authoritative Match State Engine (Phase 2) will rebuild state from events alone, so it can later consume a real feed through the same contract.
- **Contracts are the integration point.** Downstream stages should depend on `app.models.*` and the JSON files/stream, never on simulator internals.
- **Network isolation.** Only `app.rosters.fetch_sources` touches the network, and only when run explicitly. Building, verifying, simulating and testing are fully offline.
- **stdout discipline.** The CLI writes only JSONL events to stdout; logs go to stderr.

## Testing approach

`backend/tests/` (pytest) checks contracts, roster data, selection, lineups, reproducibility, output modes and CLI. `tests/invariants.py` is a stateful test oracle that replays each generated match and asserts football rules (active players only, substitution integrity, possession logic, shot follow-ups, running score, chronology). A test feeds it a corrupted match to prove it actually detects violations.
