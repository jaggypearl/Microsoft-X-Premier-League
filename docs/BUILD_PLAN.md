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
| 3B | Chance creation / big chances | ✅ 2026-10-13 |
| 3C | xG / xA (heuristic) | ✅ 2026-10-13 |
| 3D | Momentum / win probability | Complete 2026-10-14 |
| 4 | Importance detection + commentary triggers | ✅ 2026-10-15 |
| 5 | AI commentary: Azure generation + verification, in casual / analyst / broadcast modes | ✅ 2026-12-21 (refined in 5.1, same day) |
| 6 | Interactive 2D match visualization (website) | ✅ 2026-12-22, awaiting owner review |
| 7 | Live delivery | ⬜ (`live` command only) |
| 8 | Azure / Microsoft integrations | 🟡 Azure OpenAI in use; nothing deployed |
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

## Phase 3B acceptance checklist

- [x] Data feasibility audit (DATA_CONTRACTS.md "Data feasibility"; D-023): links derivable from contract 1.0 + validator rules; no contract, simulator, validator or state change
- [x] Key passes: linked completed pass → non-goal shot; one creator per shot, one shot per pass; pass precedes shot; unsuccessful/unrelated passes never credited
- [x] Chances created = key passes + recorded assists, for teams and players, without double counting; unassisted goals credit nobody
- [x] Big chances (location heuristic v1, outcome-blind): big chances, scored, missed, created; unknown when no location
- [x] Unknown attribution explicit (`creation: "unknown"`, `shots_creator_unknown`), never a confident zero; unavailable context listed in the snapshot
- [x] One traceable `ChanceRecord` per shot (shot, pass and goal event IDs, `creator_basis`); analytics schema 1.0 → 1.1 (additive)
- [x] Pre-commit audit: the 10 recorded assists without a pass link (200 matches) are simulator direct-free-kick assists; counted once as assists, flagged `recorded_assist_only`, excluded from future xA by documented rule
- [x] Incremental = prefix replay after every event; deterministic; duplicates/rejections handled; snapshots isolated; state never mutated
- [x] CLI: chance section, chance creators, big-chance list with event IDs, unavailable context; 3A output unchanged
- [x] Tests: 64 new in `tests/test_chance_creation.py` (hand-authored match + 30 generated seeds vs an independent oracle); full suite `python -m pytest -q` — **265 passed, 0 failed**
- [x] Docs: DATA_CONTRACTS, ARCHITECTURE, DECISIONS D-023–D-024, README

Local performance observation (seed 42, 926 events): full analytics replay
median 0.301 s with or without the chance tracker (no measurable overhead); the
full-time analytics snapshot copy is 0.30 ms (16 chance records, ~27 KB JSON).
Development-machine observations, not guarantees.

## Phase 3C acceptance checklist

- [x] Shared unrounded shot geometry (`analytics/geometry.py`); 3B big-chance results unchanged
- [x] xG `location_logistic_v1`: documented formula and hand-chosen coefficients, outcome-blind, bounded, overflow-safe; `null` when location is missing
- [x] xA `linked_pass_shot_xg_sum`: xG of shots with a verified linked pass (`linked_pass_event_id`), credited to the passer at the shot whatever the outcome or recorded assist; one recipient per shot; none for recorded-assist-only or unknown creators
- [x] Per-shot `xg`, `xa_player_id`, `xa`, `linked_pass_event_id`, `linked_passer_id`; team/player `xg`, `xa`, `shots_with_xg`, `shots_xg_unavailable`, `xa_unavailable`; team `xg_per_shot`; `match_xg`; analytics schema 1.1 → 1.2 (additive)
- [x] Totals derived from shot records with `math.fsum` (counted once; goal/save follow-ups add nothing); unrounded in JSON, rounded only in the CLI
- [x] Incremental = prefix replay after every event; deterministic; duplicates/rejections; snapshot isolation; state never mutated
- [x] CLI "Expected metrics (heuristic)" section with team xG/xA, eligible/unavailable shots, xG per shot, match xG, top players; earlier output unchanged
- [x] Tests: 57 new in `tests/test_expected_metrics.py` (model properties, edge cases, attribution rules incl. unassisted and conflicting-assister regressions, pipeline guarantees, 30 generated seeds vs the independent link oracle, CLI/JSON); the 3B schema-version pin updated 1.1 → 1.2; full suite `python -m pytest -q` — **322 passed, 0 failed**
- [x] Pre-commit xA audit (D-026): xA follows the verified link, not `creator_basis`; identical results on simulator data (500-match check), correct for feeds where assists and links disagree
- [x] Docs: DATA_CONTRACTS, ARCHITECTURE, DECISIONS D-025–D-026, README

Local performance observation (seed 42, 926 events): full analytics replay
median 0.306 s with xG/xA vs 0.305 s with them disabled (no measurable overhead);
`estimate_xg` ≈ 0.5 µs per shot; full-time snapshot copy + totals 0.42 ms
(~32 KB JSON). Development-machine observations, not guarantees.

## Known open items carried forward

- Five registered senior players lack a verified position; eight "(Loan)" players are not selectable (see DATA_CONTRACTS.md "Known gaps").
- PL data API is undocumented; `fetch_sources` may need updating if it changes.
- V1 rule simplifications (no reds, penalties, corners, offsides, own goals) — see README.
- Validator limitations: the PL "3 in-play substitution windows" rule is not checked (only the total limit); coordinates are only range-checked; knock-on issues after a rejected event are reported rather than suppressed; no correction/retraction mechanism for events.
- State engine limitations: no corrections/retractions or out-of-order buffering (out-of-order events are rejected); the ball holder is often `null` because events do not always name one; ball coordinates stay in each event's team frame; the viewer still shows scores from event fields rather than the state (D-016).
- The project `.venv` had no packages installed when Phase 2A was done; tests were run with the global Python 3.14 install (pydantic 2.13, pytest 9.1). Run `pip install -e ".[dev]"` inside the venv to use it.

- Chance creation (3B): the simulator records ~2 % of assists on direct free-kick goals (its remembered pass survives a foul); they are honoured as assists but flagged `creator_basis: "recorded_assist_only"` and must not carry xA. Root-cause simulator fix proposed in D-023, not applied; big chances are location-only and the simulator's conversion of them (~19 %) is unrealistically low; attacking sequences are not implemented because attacking-team recoveries after blocks/parries emit no event.
- xG/xA (3C): heuristic, uncalibrated, location-only; the simulator's scoring barely depends on location, so simulated goals and xG disagree by region (big chances 0.345 xG vs 18.9 % scored). A simulator realism change (location-dependent scoring) would need approval and would change every seed's output.

## Phase 3D acceptance checklist

- [x] Modular `momentum.py` and `win_probability.py`; only accepted events and authoritative live state
- [x] 300-second linearly decaying pressure window; explicit shot/pass/tackle weights; no goal/save follow-up double count
- [x] Equal-strength independent Poisson model; bounded adaptive tails and normalized probabilities; exact full-time result
- [x] Period resets, added-time policy, missing context, rejection/duplicate invariance, deterministic replay and detached snapshots
- [x] Analytics schema 1.3 and CLI estimates; previous statistics preserved; event contract, simulator and state engine unchanged
- [x] 95 new tests, including independent window checks over 30 generated matches; existing version pins updated only
- [x] Full suite: `python -m pytest -q` - **417 passed, 0 failed**, 85.25 seconds (2026-10-14)
- [x] Actual module CLI runs: seed 42 JSON through sequence 300 and seed 7 full text; zero rejections/duplicates
- [x] README, architecture, data contracts and decisions D-027/D-028 updated

### Performance and examples

Seed 42, 926 events, local Python; seven replay runs, median wall time, generation
excluded. Phase 3C before edits: model replay 0.29449 s. Phase 3D after tests
finished: model replay 0.31824 s (**+8.1%, +23.7 ms**); JSON-file replay 0.35041 s.
The earlier recorded 3C file benchmark was on a different run/day, so it is not
used as a controlled comparison. No whole-timeline scan was introduced.

Per-event calculator means (median of seven runs over prebuilt accepted contexts,
probability cache cleared at each run): momentum **2.50 us**, probability
**19.51 us**. Final snapshot copy/calculation **0.464 ms** (500 calls); JSON
serialization alone **0.115 ms**, vs pre-change **0.109 ms** (+6%). Small local
measurements vary by machine/load; these are observations, not guarantees.
The local benchmark script is `data/generated/benchmark_phase3d.py` (ignored,
alongside generated fixtures). Run with `PYTHONPATH=backend` or the installed app.

| Seed / fixture | Position | Score | Momentum | Home / away pressure | Home / draw / away probability |
|---|---|---|---|---|---|
| 42 BOU-ARS | sequence 300, 29:30 | 0-0 | +4.59 | 0.519 / 0.254 | 33.64% / 32.72% / 33.64% |
| 42 BOU-ARS | full-time, 97:00 | 1-0 | -11.86 | 1.197 / 2.191 | 100% / 0% / 0% |
| 7 HUL-BRE | sequence 300, 30:00 | 0-0 | +7.59 | 1.326 / 0.786 | 33.56% / 32.89% / 33.56% |
| 7 HUL-BRE | full-time, 95:02 | 1-1 | -11.96 | 0.911 / 1.837 | 0% / 100% / 0% |

Limitations: uncalibrated weights/rates, event-density sensitivity, period-local
pressure reset, no real team strengths, no actual added-time forecast. Probability
uses a 60-second live floor and plateaus from 89:00 unless score changes. Quiet
period decay is observed only at subsequent accepted match-clock updates.

## Phase 4 acceptance checklist

- [x] Package `backend/app/importance/` (models, rules, detector, replay, cli); depends on state + analytics, never the simulator; no Phase 1–3 file changed
- [x] `EventBoundary` input with true pre/post state and analytics snapshots via `ImportancePipeline`; contiguity/counter checks; rejected and duplicate deliveries never reach the detector; no future events or result metadata read
- [x] 0–100 integer scoring, levels low/medium/high/critical (25/50/75), emit threshold 50; max-of-signals consolidation; documented, configurable points (`DEFAULT_POINTS`, `ImportanceConfig`)
- [x] Goals (always high/critical, mandatory): opening, equaliser, go-ahead, lead change, two-goal lead, deficit reduced, late / very late / first-half added time, potential winning goal, probability swing as evidence
- [x] Chances: xG / big-chance quality (max of the two), saved, missed big chance, late close context; goal/saved shots held one event and merged with their save/goal; flushed with `followup_not_received` if the follow-up is rejected
- [x] Momentum shifts with hysteresis (enter 40 + pressure ≥ 6.0, exit 20), swing / quiet-spell reasons, period reset never reported; probability drift (TVD ≥ 0.20 from a reference) as one distribution; period-local cooldowns (300 s / 600 s) with suppressed notes
- [x] Cards, substitutions and milestones (kick-off, half-time, second half, full time with final result and decisive goal); routine cards/subs medium at most and not emitted
- [x] Trigger contract schema 1.0: deterministic IDs, reason codes, score breakdown, supporting facts, caveat codes, related events; no commentary text, no LLM
- [x] CLI `python -m app.importance replay` (text, `--json`, `--important-only`, `--include-suppressed`, `--until`)
- [x] Tests: 74 new in `tests/test_importance.py` (+ `tests/importance_scripts.py` scripted matches) covering all 25 required areas plus halftime, stoppage time, successive goals and orderings; full suite `python -m pytest -q` — **491 passed, 0 failed** (2026-10-15)
- [x] Docs: DATA_CONTRACTS "Commentary triggers", ARCHITECTURE, DECISIONS D-029–D-033, README

### Trigger counts and examples

60 generated matches (seeds 1–60), default config, per match: **10.4 triggers emitted** (3.0 milestones, 3.75 chances, 2.48 goals, 0.92 probability shifts, 0.25 momentum shifts); 26.3 evaluations below threshold (cards, substitutions, second-half kick-off, ordinary shots); 7.2 shots held for a follow-up; ~895 routine events. No cooldown suppression occurred with defaults on these matches (it is exercised by scripted tests).

| Match | Emitted | Below threshold | Suppressed | Held | Highlights |
|---|---|---|---|---|---|
| seed 42 BOU-ARS 1-0 | 7 | 25 | 0 | 4 | kick-off 50; 36:43 missed big chance 60; half-time 55; 56:09 drift 55 (draw most likely); 56:44 goal 75 (opening, go-ahead, TVD 0.466); 85:03 drift 50; full time 80 (decisive goal e0567) |
| seed 7 HUL-BRE 1-1 | 12 | 27 | 0 | 5 | 4 chances 60–70 (late close-game bonus); 3 probability drifts; 93:10 equaliser 90 (very late); full time 80 |

### Performance (seed 42, 926 events, local, median of 7)

| Measurement | Result |
|---|---|
| Phase 3D analytics replay | 341 ms |
| Phase 4 importance replay (validation + state + analytics + detection) | 727 ms (**+386 ms, +113 %**) |
| `ImportanceDetector.process` | 11.8 µs mean per event; 67 µs when a trigger is built; 9.9 µs otherwise |
| `AnalyticsEngine.snapshot()` per event (pipeline needs one) | 378 µs mean, ~350 ms per match (≈ 0.27 ms deep copy + 0.09 ms totals) |
| Peak traced memory | 5.3 MB analytics replay vs 7.7 MB importance replay |

The regression is in **full-match replay**, not live processing: under 1 ms per accepted event, while simulated events arrive ~6 s of match time apart. A prototype with a lighter analytics view on routine events replayed seed 42 in ~362 ms with identical triggers, but it needs a Phase 3 accessor and an `EventBoundary` contract change (proposal in D-033, not implemented). Script: `data/generated/benchmark_phase4.py` (git-ignored). Development-machine observations, not guarantees.

### Phase 4 limitations

Hand-chosen weights/thresholds (not calibrated against commentary or viewer data); scores are rankings, not probabilities. Phase 3 heuristics carry over (location-only xG, shot-dominated momentum, equal-strength probability). Standalone momentum alerts are rare (~0.3/match). Merged shot triggers are published one event after the shot. No red cards, penalties or injuries exist in contract 1.0. Replay is ~2× slower than analytics replay (D-033).

## Phase 5 acceptance checklist

- [x] Live Azure connectivity verified: `python -m app.commentary check` answered by `gpt-4.1-mini-2025-04-14` (2026-12-21)
- [x] Package `backend/app/commentary/`; no Phase 1–4 behaviour changed (only a new path constant in `paths.py`)
- [x] Adaptive scheduler for three modes; major events prioritised; routine lines superseded or interrupted
- [x] Causal facts: tests truncate a match, falsify final score, added time and seed, and require identical prompts
- [x] Azure generation: async, quota pacing learned from headers, bounded retries, structured output, usage metrics, cache, diagnosis, fallback
- [x] Deterministic fact check with one redraft (two for goals and full time), then fallback
- [x] Recording, simulated playback, real-time `live` command, replay, 24-match offline evaluation
- [x] Speech-ready text and pacing. Azure Speech adapter written but **not run against a real speech resource**
- [x] Tests: 76 new, all offline; full suite **567 passed, 0 failed**
- [ ] A complete 90-minute match generated with Azure. Not done: only the windows below were measured

### Scheduling, 24 simulated matches (seeds 1–24, no Azure)

| Per match | Broadcast | Casual | Analyst |
|---|---|---|---|
| Passages, mean (range) | 193 (177–204) | 71 (65–76) | 37 (34–41) |
| Median gap, match clock | 32 s | 90 s | 184 s |
| Longest gap in any match | 80 s | 142 s | 276 s |
| Major events covered | 100 % | 98 % | 77 % |
| Ordinary events covered | 100 % | 76 % | 48 % |

"Covered" means the event was in the facts given to a passage; the text need not mention it. Major = shots, saves, goals, cards and period markers. The 120 s target is met for broadcast in every match; casual and analyst are sparser by design. A goal and its reaction count as two passages.

### Real Azure measurements (seed 7, minute 78 to full time, 39 broadcast passages)

| | First run (prompt v2) | After fixes (prompt v3) |
|---|---|---|
| Lines from Azure | 29 of 39 | 37 of 39 |
| First draft accepted with no finding | 38 % | 49 % |
| Requests rate-limited | 0 | 0 |
| Silence between lines, median / longest (simulated) | 14 s / 49 s | 15 s / 45 s |
| Request latency, median / p95 | 1.0 s / 1.5 s (all modes) | 1.1 s / 1.6 s |
| Longest wait for the voice (backlog, simulated) | 12 s | 15 s |
| Lines reusing an earlier 5-word phrase | 3 | 0 |

Prompt v4 (score phrasing, restarts after goals) was checked on a 4-minute window: 8 of 9 lines from Azure. Real-time run, all modes, 5 match minutes: 15 of 16 lines from Azure, event to finished line median 1.7 s, longest 12.1 s, no passage superseded. Analyst and casual in the first run: 7 of 8 and 14 of 15 from Azure.

**Cost.** The after-fixes run used 59 requests, 75,869 prompt tokens (20,224 cached) and 3,307 completion tokens: about $0.030. Extrapolated, a full match is about $0.15 for broadcast and $0.25 for all three modes. Assumed prices per 1M tokens: $0.40 input, $0.10 cached input, $1.60 output (third-party listing, not confirmed on Microsoft's page).

### Phase 5 limitations

- Pattern checks miss some claims. Seen in accepted text: "doubles his shots" for a player with one shot; invented mood ("Hull pressing").
- About half of first drafts still need a redraft, mostly for invented movement or a repeated opening.
- The model leans on stock phrases ("tries to find", "quiet moment"). Good, not elite, broadcast prose.
- Quota of 10 requests per minute: a full match in three modes needs roughly an hour to render (about 40 minutes for broadcast alone, at the measured 7 requests per minute), or real time with `live`.
- Playback figures use estimated speech length, not real audio.

## Phase 5.1 acceptance checklist (commentary refinement, 2026-12-21)

- [x] Recorded lines audited by hand against their facts; every confirmed error pattern has a rule and a regression test (`test_commentary_quality.py`)
- [x] Checker: who won or lost the ball, who takes part in the passage, whose statistic it is, where play was, approved list of player actions
- [x] One false sentence is removed instead of discarding the draft; style findings no longer cost a request (D-040)
- [x] Prompt `commentary_v8`: spoken style, passage direction, rotating openings, overused words; Analyst answers a question and never sees the pass list; Casual explains one thing
- [x] 24 complete matches scheduled and written offline; one full offline timeline saved (`full_offline_seed7`)
- [x] Bounded Azure windows: early play, midfield, attacks, goals, quiet spells, late drama; two matches never used for tuning
- [x] Contract 1.1 with manifest, timetable and JSON Schema (D-041)
- [x] A complete match written by Azure in all three modes, approved by the owner; demo recording `data/generated/commentary/demo_seed7`
- [ ] A person has listened to the result as speech

### 24 complete matches, offline (seeds 1–24): median (range)

| Per match | Broadcast | Casual | Analyst |
|---|---|---|---|
| Passages | 190 (176–203) | 71 (65–75) | 37 (34–41) |
| Median gap between passages | 32 s (31–34) | 89 s (85–99) | 185 s (170–195) |
| Longest gap in any match | 80 s | 142 s | 276 s |
| Major events covered | 100 % | 98 % (91–100) | 75 % (59–97) |
| Ordinary events covered | 100 % | 76 % | 48 % |

All 53 goals called in every mode; half-time, second-half kick-off and full time exactly once; lines always in event order; no
line superseded or stale; no fallback text fails the fact check.

### Factual accuracy of accepted broadcast lines (hand audit)

| Sample | Ordinary play with a flaw | Other lines with a flaw |
|---|---|---|
| Before Phase 5.1 | 7 of 27 (26 %) | not audited |
| Tuning windows, seeds 3 and 7 | 4 of 33 (12 %) | 5 of 13 |
| First unseen match, seed 20 | 4 of 15 (27 %) | 2 of 5 |
| Second unseen match, seed 34 | 0 of 16 | 1 of 4 |
| Full match as generated, every 4th line | 12 of 42 (29 %), 4 of them serious | not tallied |
| **Same match after `recheck`, a different 42 lines** | **5 of 42 (12 %), none serious** | not tallied |

Serious = wrong player, team, ball-holder, number or outcome. The rest are embellishments ("Brentford regrouping").
The first unseen match showed that banning verbs one at a time does not generalise; the approved list replaced it. The full
match then showed that 0 of 16 had been partly luck, and exposed a hole in that list (a second player right behind the first was
skipped). The final sample shares no line with the one used to fix the rules, but it is the same match and one reviewer.

### Full match with Azure (seed 7, Hull 1-1 Brentford, 297 lines)

| | Broadcast | Casual | Analyst |
|---|---|---|---|
| Lines | 190 | 70 | 37 |
| From Azure after `recheck` | 184 | 66 | 33 |
| Lines reusing an earlier 5-word phrase | 16 | 16 | 5 |
| Longest silence, pre-generated playback | 55 s | 121 s | 220 s |

327 requests, 385,129 prompt and 19,451 completion tokens, about $0.18, 44 minutes. No line repeated exactly, no request
rate-limited, nothing superseded or stale. The raw recording is `full_azure_seed7`; `recheck` changed 26 lines without new requests.

### Azure use

Phase 5.1 windows: 203 requests, 232,726 prompt and 12,048 completion tokens, about $0.11. 182 lines, of which 1 fell back.
Request latency: median 0.7–1.0 s, p95 up to 2.1 s. About 1.2 drafts per line; about 1,250 prompt tokens per draft. In the final
run 9 of 20 lines had a sentence removed or added.
Little is served from Azure's prompt cache, because the shared prefix is close to the minimum size.

| Full match, estimated beforehand | Requests | Tokens in / out | Time at current quota | Cost |
|---|---|---|---|---|
| Broadcast | 228 | 320,000 / 14,000 | 30–40 min | $0.15 |
| All three modes | 356 | 483,000 / 21,000 | 45–60 min | $0.23 |

### Remaining limits

- Pattern rules cannot understand every sentence. Interpretation ("well-earned") passes and may be debatable.
- A repaired line can be abrupt, because the removed sentence held the link.
- Broadcast still lists passes in quiet spells. Good spoken rhythm, not a top professional.
- Fallback text is true but plain.

## Phase 6 acceptance checklist (website, 2026-12-22)

- [x] Any two of the 20 clubs; home, away and third kits plus three goalkeeper kits per club; look-alike warning
- [x] Full 8-bit pitch, numbered players in the chosen kits, animated crowd, a distinct ground for every club
- [x] Commentary in three modes, statistics, estimates, events, line-ups, substitutions, cards, goals
- [x] Play, pause, jump, five speeds, next chance, sound; usable by keyboard; works at phone, tablet and desktop sizes
- [x] Tests: ball and player at every pass and shot, 22 players at all times, no jumps, no early lines, suggested kits never clash in all 380 fixtures
- [ ] 22 of 60 goalkeeper colours could not be confirmed (marked `*` on screen)

### Owner feedback, round 1 (2026-12-23)

- [x] The pitch fills the window; scoreboard, statistics and commentary lie over the dark stands around it
- [x] Crowd dimmed and still during play; flags, banners, roof and scrolling board removed
- [x] Commentary at the bottom; home information left, away right; compact TV-style scoreboard top left
- [x] "Built-in phrases" notes removed. AI-written commentary is still labelled
- [x] Line-ups: formation, starters and bench for both clubs, checked again by the server
- [x] Substitutions already existed but flashed past; automatic speed now slows down for them and a notice stays 4.5 seconds
- [x] Larger ball in the colours of the 2026 World Cup ball
- [ ] Choosing substitutions during the match: not possible, because the whole match is simulated before kick-off

## Recommended next task (not started)

**Owner review of the website**, then Phase 7 (live delivery) or, with approval for the cost, AI commentary recordings for more matches.
