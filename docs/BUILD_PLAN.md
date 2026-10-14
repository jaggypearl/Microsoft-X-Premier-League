# Build Plan

Status legend: ✅ done · 🟡 in progress · ⬜ not started. Phases follow `AGENTS.md` §5.

| Phase | Deliverable | Status |
|---|---|---|
| 0 | Repo setup and project documentation | ✅ (AGENTS.md, README, docs/*, pyproject, .gitignore) |
| 1 | Synthetic Match Simulator V1 + real 2026/27 rosters + event contract | ✅ 2026-10-10 |
| 2A | Production event validation (schema + match rules, full-match and incremental) | ✅ 2026-10-11 |
| 2A+ | Developer terminal match viewer (debugging tool, not a pipeline stage) | ✅ 2026-10-11 |
| 2B | Event ingestion + Match State Engine | ✅ 2026-10-12 |
| 3A | Basic team and player statistics | ✅ 2026-10-13 |
| 3B | Chance creation / big chances | ⬜ |
| 3C | xG / xA | ⬜ |
| 3D | Momentum / win probability | ⬜ |
| 4 | Importance detection (before a later local end-to-end slice) | ⬜ |
| 5 | LLM-backed insight generation + verification | ⬜ |
| 6 | Casual / analyst / broadcast views | ⬜ |
| 7 | UI and live delivery | ⬜ |
| 8 | Azure / Microsoft integrations | ⬜ |
| 9 | Polish and hackathon demo | ⬜ |

## Phase 1 acceptance checklist

- [x] All 20 2026/27 clubs with real, sourced rosters (`data/teams/`, 591 players) and a roster verifier
- [x] Roster refresh path that does not touch simulation code (`fetch_sources` → `build`)
- [x] Random home/away selection (uniform, never the same club), manual override, seed support, unique match IDs
- [x] Position-aware XI (4-3-3 / 4-2-3-1) with exactly one GK; 9-player bench; no overlap
- [x] Chronological 2 × 45 min + added time; kickoff / halftime / second-half kickoff / full-time markers
- [x] Event types: kickoff, pass, possession change, tackle, foul, shot (+ on-target flag), save, goal, yellow card, substitution, halftime, second-half kickoff, full-time
- [x] State-consistent events: active players only, logical possession, GK saves, goals counted once, max 5 subs, substituted players never return
- [x] Pydantic contracts for rosters, events and match documents; documented in `docs/DATA_CONTRACTS.md`
- [x] Complete match JSON + JSONL stdout playback (instant / accelerated / real time) from the same data
- [x] pytest suite (51 tests) passing
- [x] README runbook and V1 limitations

## Phase 2A acceptance checklist

- [x] Reusable validator package `backend/app/validation/` that accepts match metadata + events in order
- [x] Schema errors (`kind: schema`) distinguished from match-rule violations (`kind: rule`)
- [x] Structured issues: code, message, event ID, sequence number, event type, position, field
- [x] Checks: schema; match/team/player IDs; sequence numbers and duplicates; clock order; lifecycle and periods; active players; substitution eligibility and limit; possession; shot → goal/save links; cards; running and final score
- [x] Full-match mode (all issues) and incremental mode (one event at a time, minimal context), sharing one rule set
- [x] Documented rejection policy (rejected events never change match facts)
- [x] Phase 1 oracle (`tests/invariants.py`) now delegates to the production validator; fuzz comparison against the old oracle found no missed violations
- [x] CLI: `python -m app.validation check | stream`
- [x] pytest suite (98 tests) passing; event contract unchanged

## Developer terminal viewer (added between 2A and 2B)

- [x] `backend/app/viewer/` (formatting, playback, cli); depends on the contracts, the validator, and the simulator (for `live` and the shared pacing helper)
- [x] `python -m app.viewer live | replay` with `--speed` (0 / 1 / N), `--detailed`, `--important-only`, `--color`, `--force`, `--no-validate`
- [x] Header with match ID, seed, clubs, formations, XIs and benches; player IDs shown as names; final score and goal list
- [x] Validates before showing; invalid matches are reported (not shown unless `--force`, which marks rejected events)
- [x] 20 tests in `tests/test_viewer.py`; full suite 118 passing; simulator, contracts and validator unchanged

## Phase 2B acceptance checklist

- [x] Package `backend/app/state/` that depends on the contracts (+ validator for ingestion), never on the simulator (tested)
- [x] Pydantic `MatchState`: identity/status/clock; scoreboard and goal records; XIs, benches, on-pitch players, substitutes used, eligibility (player status), substitution counts; possession team, ball holder when known, last ball location; yellow cards per player and team; timeline, events applied, last event ID/sequence
- [x] Initial state from metadata only (0–0, not started, no cards/events); result fields (`final_score`, added time) not copied
- [x] `MatchStateEngine.apply` — one handler per event type, deterministic, guards against unsafe events (`StateUpdateError`)
- [x] `MatchIngestor`: validator gate; rejected events quarantined and never applied; exact duplicate deliveries ignored (idempotent)
- [x] Full-match replay helpers (optionally stop at a sequence number) and CLI `python -m app.state replay | stream` (text or `--json`)
- [x] Exit criterion: replaying all 30 sample matches gives the metadata's final score, the `full_time` score, the goals, lineups/substitutions, cards and the exact timeline; self-consistency checked after every event
- [x] pytest suite passing; event contract, simulator, validator and viewer unchanged
- [x] Docs: DATA_CONTRACTS "Match state", ARCHITECTURE, DECISIONS D-017–D-020, README
- [x] Hardening (2026-10-13): `MatchIngestor` is the public entry point; internals private; only copies handed out (`snapshot()` complete, `live_snapshot()` without timeline, ~40× cheaper); engine copies incoming events; 7 regression tests (151 total)

## Phase 3A acceptance checklist

- [x] Independent analytics package; Pydantic team/player/match output schema 1.0
- [x] Goals, recorded assists, shots and outcomes, passes and accuracy, tackle attempts, fouls, saves, yellow cards, substitutions and participation
- [x] Explicit clock-based possession estimate with unavailable initial value and documented limitations
- [x] Incremental consumer of MatchIngestor results + authoritative live snapshots; isolated snapshots, no historical timeline copies
- [x] Replay and CLI with text, JSON, inclusive `--until`, diagnostics and help
- [x] Tests for counts, aggregates, rejections, duplicates, isolation, replay equivalence, CLI and 30 generated seeds
- [x] Full suite: `python -m pytest -q` — 201 passed, 0 failures (50 analytics tests), 32.67 seconds on 2026-10-13
- [x] Metric definitions, contracts, integration example and extension boundaries documented

Local performance observation: seed 42 (926 events), five complete JSON-file
analytics replays including ingestion/validation: median 0.293 seconds; final
analytics snapshot copy/calculation averaged 0.171 ms across 100 calls. These are
development-machine observations, not performance guarantees. No full timeline is
copied by analytics; the ingestor still retains its normal history.

## Known open items carried forward

- Five registered senior players lack a verified position; eight "(Loan)" players are not selectable (see DATA_CONTRACTS.md "Known gaps").
- PL data API is undocumented; `fetch_sources` may need updating if it changes.
- V1 rule simplifications (no reds, penalties, corners, offsides, own goals) — see README.
- Validator limitations: the PL "3 in-play substitution windows" rule is not checked (only the total limit); coordinates are only range-checked; knock-on issues after a rejected event are reported rather than suppressed; no correction/retraction mechanism for events.
- State engine limitations: no corrections/retractions or out-of-order buffering (out-of-order events are rejected); the ball holder is often `null` because events do not always name one; ball coordinates stay in each event's team frame; the viewer still shows scores from event fields rather than the state (D-016).
- The project `.venv` had no packages installed when Phase 2A was done; tests were run with the global Python 3.14 install (pydantic 2.13, pytest 9.1). Run `pip install -e ".[dev]"` inside the venv to use it.

## Recommended next task (not started)

**Phase 3B — Chance creation:** first agree on chance/big-chance definitions and what the existing event contract can support. Shots do not link directly to a creating pass, incomplete passes have no recipient, and there is no big-chance annotation, shot body part, pressure, defender/keeper positioning, or calibrated real-world outcome dataset. Do not infer those facts silently. xG/xA (3C), momentum/probability (3D) and importance detection (4) remain unstarted. No further phase is authorized by the Phase 3A task.
