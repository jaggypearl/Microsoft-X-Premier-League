# Build Plan

Status legend: ✅ done · 🟡 in progress · ⬜ not started. Phases follow `AGENTS.md` §5.

| Phase | Deliverable | Status |
|---|---|---|
| 0 | Repo setup and project documentation | ✅ (AGENTS.md, README, docs/*, pyproject, .gitignore) |
| 1 | Synthetic Match Simulator V1 + real 2026/27 rosters + event contract | ✅ 2026-10-10 |
| 2A | Production event validation (schema + match rules, full-match and incremental) | ✅ 2026-10-11 |
| 2A+ | Developer terminal match viewer (debugging tool, not a pipeline stage) | ✅ 2026-10-11 |
| 2B | Event ingestion + Match State Engine | ⬜ |
| 3 | Basic analytics + meaningful-event triggers | ⬜ |
| 4 | Local end-to-end slice | ⬜ |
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

## Known open items carried forward

- Five registered senior players lack a verified position; eight "(Loan)" players are not selectable (see DATA_CONTRACTS.md "Known gaps").
- PL data API is undocumented; `fetch_sources` may need updating if it changes.
- V1 rule simplifications (no reds, penalties, corners, offsides, own goals) — see README.
- Validator limitations: the PL "3 in-play substitution windows" rule is not checked (only the total limit); coordinates are only range-checked; knock-on issues after a rejected event are reported rather than suppressed; no correction/retraction mechanism for events.
- The project `.venv` had no packages installed when Phase 2A was done; tests were run with the global Python 3.14 install (pydantic 2.13, pytest 9.1). Run `pip install -e ".[dev]"` inside the venv to use it.

## Recommended next task (not started)

**Phase 2B — Event ingestion + Match State Engine:** consume the JSONL stream (or match file) event by event through `EventValidator`, pass only accepted events to a new state engine, and deterministically build the authoritative scoreboard, clock/period, active players, substitutions, cards and timeline. Decide how rejected events are surfaced (log/quarantine) and whether duplicate deliveries should be ignored idempotently. Exit criterion: replaying any simulated match yields the same score, lineups and timeline as the match metadata.
