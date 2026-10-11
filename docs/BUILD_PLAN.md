# Build Plan

Status legend: ✅ done · 🟡 in progress · ⬜ not started. Phases follow `AGENTS.md` §5.

| Phase | Deliverable | Status |
|---|---|---|
| 0 | Repo setup and project documentation | ✅ (AGENTS.md, README, docs/*, pyproject, .gitignore) |
| 1 | Synthetic Match Simulator V1 + real 2026/27 rosters + event contract | ✅ 2026-10-10 |
| 2 | Event ingestion + validation + Match State Engine | ⬜ |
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

## Known open items carried forward

- Five registered senior players lack a verified position; eight "(Loan)" players are not selectable (see DATA_CONTRACTS.md "Known gaps").
- PL data API is undocumented; `fetch_sources` may need updating if it changes.
- V1 rule simplifications (no reds, penalties, corners, offsides, own goals) — see README.

## Recommended next task (not started)

**Phase 2 — Event ingestion, validation and Match State Engine:** consume the JSONL stream (or match file) event by event, validate each event against the contract plus stateful rules (moving the logic now in `backend/tests/invariants.py` into an application validator with actionable errors), and deterministically build the authoritative scoreboard, clock/period, active players, substitutions, cards and timeline. Exit criterion: replaying any simulated match yields the same score, lineups and timeline as the match metadata.
