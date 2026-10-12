# Architecture

This describes what **exists today** and how it fits the target design in `AGENTS.md` §3. Anything marked *planned* is not implemented.

## Pipeline status

```text
[IMPLEMENTED] Official PL source snapshots ──(app.rosters.build, offline)──> data/teams/*.json
[IMPLEMENTED] Synthetic Match Simulator  ──> MatchDocument (JSON file)  ──> JSONL stream (stdout)
[IMPLEMENTED] Event validation (Phase 2A): schema + match rules, full-match and incremental modes
[DEV TOOL]    Terminal match viewer: prints a match file or a fresh simulation as text (not a pipeline stage)
[planned]     Match State Engine (Phase 2B): authoritative scoreboard, active players, timeline
[planned]     Analytics / derived metrics, significance detection (Phase 3)
[planned]     AI insight generation, verification, audience modes (Phases 5–6)
[planned]     API + realtime delivery, frontend (Phase 7), Azure (Phase 8)
```

## Components (Phases 1 and 2A)

```text
backend/app/
├── paths.py                 Repo-relative paths (works from any working directory)
├── models/                  CONTRACTS (Pydantic) — the only shapes other layers depend on
│   ├── common.py            StrictModel (rejects unknown fields)
│   ├── roster.py            TeamRoster, Player, RosterManifest
│   ├── events.py            13 event types as a discriminated union, parse_event()
│   └── match.py             TeamSheet, MatchMetadata, MatchDocument (+ fail-fast document checks),
│                            player_references() (every player field an event mentions)
├── rosters/                 REAL-WORLD REFERENCE DATA
│   ├── clubs.py             The 20 expected 2026/27 clubs
│   ├── fetch_sources.py     The ONLY network code; run explicitly to refresh snapshots
│   ├── build.py             Offline: snapshots -> data/teams/*.json (matching, exclusions)
│   ├── loader.py            Read/validate roster files (what the simulator uses)
│   └── verify.py            Roster checks (20 clubs, unique IDs, provenance, XI feasible)
├── simulator/               SYNTHETIC DATA PRODUCER
│   ├── config.py            All invented probabilities/timings in one place
│   ├── team_selection.py    Random or manual home/away selection
│   ├── lineups.py           Formation-aware XI + bench
│   ├── state.py             Simulator-internal bookkeeping (NOT the Phase 2 state engine)
│   ├── engine.py            Event loop -> validated MatchDocument
│   ├── output.py            Save/load JSON, JSONL playback with pacing
│   └── cli.py, __main__.py  `python -m app.simulator teams|simulate|replay`
├── validation/              EVENT VALIDATION (Phase 2A) — consumes the contracts, knows nothing about the simulator
│   ├── issues.py            ValidationIssue / EventResult / MatchValidationReport, ISSUE_CODES catalogue
│   ├── context.py           ValidationContext: the minimum running facts between events
│   ├── rules.py             One small check function per rule group (read-only on the context)
│   ├── validator.py         EventValidator (incremental) + validate_match_document/_file (full match)
│   └── cli.py, __main__.py  `python -m app.validation check|stream`
└── viewer/                  DEVELOPER TOOL — `python -m app.viewer live|replay`: formatting (pure text),
                             playback (validate + pace), cli. Reads contracts only; keeps no match state.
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

### Data flow for validation (Phase 2A)

```text
match metadata ─┐
                v
event (JSONL line / dict / model) ─> [schema: Pydantic] ─> [rules: rules.check_event(event, context)]
                                          │ fail                     │ fail                 │ pass
                                          v                          v                      v
                                  EventResult(rejected,      EventResult(rejected,    context.apply(event)
                                  kind=schema issues)        kind=rule issues)        EventResult(accepted)
                                                                                            │
                                                     future: Match State Engine (2B) <──────┘
```

1. A caller creates `EventValidator(metadata)` once per match (metadata comes from the match file; the JSONL stream carries events only).
2. Each incoming event goes through `validate_line` (JSON text) or `validate_event` (dict/model). Schema problems are reported as `kind="schema"`; the event is not checked further.
3. Schema-valid events run through every rule in `rules.py` against the `ValidationContext`. Rules only read the context.
4. If there are no issues the event is **accepted** and applied to the context; otherwise it is **rejected** and the context's match facts stay unchanged (see DATA_CONTRACTS.md "What happens when an event is rejected"). The caller decides what to do with rejected events (log, quarantine, alert) — the validator never repairs them.
5. After the last event, `finish()` checks that full time was reached and the final score agrees.
6. Full-match mode (`validate_match_document`) checks the document's top level and metadata, then runs exactly this loop and collects every issue into a `MatchValidationReport`.

How future components will call it: the Phase 2B ingestion step will wrap `EventValidator` and pass only accepted events to the Match State Engine; the CLI `stream` command already demonstrates that shape (accepted events → stdout, rejections → stderr).

## Boundaries and why they matter

- **Real vs invented data.** `data/teams/` contains only verified facts with sources; `simulator/config.py` contains only invented parameters; match files are labelled `data_origin: "synthetic"`. Nothing invented is written back to roster data.
- **Simulator state is not match state.** `simulator/state.py` exists only to keep generated events consistent. The authoritative Match State Engine (Phase 2B) will rebuild state from events alone, so it can later consume a real feed through the same contract.
- **Validation context is not match state either.** `validation/context.py` keeps only what is needed to judge the next event (no statistics, no timeline). The validator depends on `app.models` only, never on the simulator, so it can validate any producer's events.
- **Contracts are the integration point.** Downstream stages should depend on `app.models.*` and the JSON files/stream, never on simulator internals.
- **Network isolation.** Only `app.rosters.fetch_sources` touches the network, and only when run explicitly. Building, verifying, simulating and testing are fully offline.
- **stdout discipline.** The CLI writes only JSONL events to stdout; logs go to stderr.

## Testing approach

`backend/tests/` (pytest) checks contracts, roster data, selection, lineups, reproducibility, output modes and CLIs. Every generated match in the suite is run through the production validator (`tests/invariants.py::check_match` is now a thin wrapper around `app.validation`). `test_validation.py` corrupts valid matches one way at a time and checks the exact issue code, event and field reported, and that full-match and incremental modes agree; a test also fails if an issue code is missing from DATA_CONTRACTS.md.
