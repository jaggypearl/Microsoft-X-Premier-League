# Decision Log

Append new decisions at the bottom. Format: context, decision, alternatives, rationale/trade-offs, reconsider when.

---

## D-001 · 2026-10-10 · Python package layout and tooling

- **Context:** Repo contained only `AGENTS.md`. Need a beginner-friendly Python layout on Windows.
- **Decision:** `backend/app/` package (`models`, `rosters`, `simulator`), tests in `backend/tests/`, root `pyproject.toml` with `pip install -e ".[dev]"`. Dependencies: `pydantic` (runtime), `pytest` (dev). Pytest is configured with `pythonpath = ["backend"]` so it works even without installation.
- **Alternatives:** flat `src/` layout; `requirements.txt` only; Poetry/uv.
- **Rationale:** matches the layout suggested in AGENTS.md, leaves room for `frontend/`, and uses only standard tooling.
- **Reconsider when:** an API service or frontend is added and needs its own packaging.

## D-002 · 2026-10-10 · Roster sources and inclusion rule

- **Context:** Rosters must be real 2026/27 squads, not invented. The official squad-list article has registration but no positions; the numbers article has numbers but no positions.
- **Decision:** Combine three first-party Premier League sources (squad lists article, squad numbers article, the PL data API behind premierleague.com/en/players). A player is included only if they are on an official squad list **and** have a PL API position. Under-21s are included only when first-team relevant (in the club squad endpoint or given a squad number). Everything else is listed under `excluded` with a reason.
- **Alternatives:** use only the API (rejected: it lists some unregistered players, e.g. departed ones); include all ~1,100 U21s (rejected: most have no position or first-team relevance); fill gaps from memory or third-party sites (rejected: unverifiable).
- **Trade-offs:** five registered senior players are excluded for lack of a verified position (see DATA_CONTRACTS.md). The PL API is undocumented and may change.
- **Reconsider when:** the PL publishes positions for those players, or a licensed data feed becomes available.

## D-003 · 2026-10-10 · Treat "(Loan)" players as not selectable

- **Context:** The squad-list article marks some players "(Loan)" without defining whether they are loaned in or out (e.g. Ethan Nwaneri is marked "(Loan)" yet has an Arsenal shirt number).
- **Decision:** Keep them in the roster with `available_for_selection: false` and a note.
- **Rationale:** avoids putting a player who may be at another club into a simulated line-up; keeps the fact that they are registered.
- **Reconsider when:** the meaning is confirmed from an official source.

## D-004 · 2026-10-10 · Source snapshots committed; fetch separated from build

- **Decision:** `fetch_sources` (network, explicit) saves raw snapshots to `data/sources/premier_league_2026_27/`; `build` (offline, deterministic) produces `data/teams/`. Ambiguous name matches are resolved in `manual_overrides.json` with cited evidence.
- **Rationale:** reproducible, auditable rosters; verification can prove every player traces to a source; no hidden network calls during simulation or tests.
- **Trade-off:** ~0.8 MB of source files in the repo.

## D-005 · 2026-10-10 · IDs

- **Decision:** `team_id` = PL abbreviation (`ARS`); `player_id` = `pl_<PL player ID>`; `match_id` = `sim_<HOME>_<AWAY>_<seed>`; `event_id` = `<match_id>_e<NNNN>`.
- **Alternatives:** shirt-number IDs like `ARS_07` (shown in AGENTS.md's illustrative example) — rejected because numbers change and are sometimes unknown.
- **Rationale:** stable, readable, traceable to the official source. Match IDs are deterministic so the same seed reproduces an identical file; random runs draw a fresh seed, so IDs differ.

## D-006 · 2026-10-10 · One `shot` event per attempt ("shot on target" is a flag)

- **Context:** Requirements list both "Shot" and "Shot on target" as event types and also require avoiding contradictory duplicate shot events.
- **Decision:** a single `shot` event with `details.on_target` and `details.outcome` (`goal`/`saved`/`missed`/`blocked`). `save` and `goal` are separate follow-up events referencing the shot.
- **Alternatives:** separate `shot_on_target` type (rejected: either duplicates the attempt or splits shot counts across two types, a classic double-counting trap).
- **Reconsider when:** a consumer genuinely needs a distinct type; it could be added as a derived view.

## D-007 · 2026-10-10 · Team-relative coordinates and elapsed clock

- **Decision:** coordinates are 0–100 in the acting team's frame (x=100 = opponent goal). Clock is elapsed match time; period 2 starts at 45:00; first-half added time stays in period 1 with minute ≥ 45. `sequence_number` is the authoritative order.
- **Rationale:** no half-time direction flip; simple for analytics; mirrors common event-data conventions.
- **Trade-off:** consumers drawing both teams on one pitch must convert with `(100 − x, 100 − y)`.

## D-008 · 2026-10-10 · Running score in goal/period events, validated

- **Decision:** `goal.details.score_after`, `halftime/full_time.details.score` and `metadata.final_score` are included for convenience, and their consistency with goal events is enforced by the contract and tests (AGENTS.md §6).

## D-009 · 2026-10-10 · Simplified football rules in V1

- **Decision:** no red cards (a booked player is never booked again), no penalties, corners, offsides or own goals; fouls only by the team without the ball; goalkeepers not substituted; substitutions happen at dead balls (half-time, fouls, throw-ins, goal kicks, after goals); PL limits of 5 substitutions, ≤ 3 in-play windows and 9 named substitutes.
- **Rationale:** keeps the simulator small and state-consistent; every simplification is listed in the README.
- **Reconsider when:** analytics or the UI need those events.

## D-010 · 2026-10-10 · Invented, centralised probabilities; neutral clubs by default

- **Decision:** all probabilities/timings live in `simulator/config.py`, documented as illustrative. Tuned only to broadly plausible averages (over 400 seeds: ~2.6 goals, ~21 shots, ~20 fouls, ~3.1 yellows, ~940 events). Clubs are equal by default; optional `--styles` multipliers are clearly labelled as invented and recorded in match metadata.
- **Rationale:** AGENTS.md forbids fabricated real-world claims; giving real clubs strength ratings would imply such claims.

## D-011 · 2026-10-10 · JSONL stream carries events only

- **Decision:** the stdout stream contains only `MatchEvent` lines (no metadata header); the complete match file holds metadata. Pacing via `--speed` (0 instant, 1 real time, N×).
- **Alternatives:** a first metadata line with a record-type wrapper (deferred; adds a second record shape).
- **Reconsider when:** Phase 2/7 consumers need lineups from the stream alone.

## D-012 · 2026-10-11 · Validation is its own package; one rule set for both modes

- **Context:** Phase 2A needs production validation of events, both for complete match files and for live streams, reusing Phase 1 rules that lived in a test helper.
- **Decision:** new package `backend/app/validation/` that depends only on `app.models`. `EventValidator` validates one event at a time against a small `ValidationContext`; full-match validation (`validate_match_document`) is a loop over `EventValidator` plus document-level checks. Rules are plain functions in `rules.py` that read the context and return violations; only the validator changes the context.
- **Alternatives:** separate implementations for each mode (rejected: they would drift); putting the rules inside the Pydantic `MatchDocument` validator (rejected: Pydantic stops at the first error and cannot validate a stream one event at a time); building the full Match State Engine now (rejected: out of scope for 2A).
- **Trade-off:** the validation context overlaps a little with what the Phase 2B state engine will track (players on pitch, score). Accepted to keep 2A independent; 2B may reuse the context or replace it.
- **Reconsider when:** the state engine exists and the duplication becomes a maintenance problem.

## D-013 · 2026-10-11 · Strict rejection policy

- **Decision:** an event is accepted only with zero issues. Rejected events never change match facts (players, score, possession, clock, phase), but schema-valid ones still use up their `event_id` and `sequence_number`. Sequence numbers only move forward; after a gap the validator continues from the new number. Any rejected event breaks "must immediately follow" chains.
- **Alternatives:** apply invalid events anyway on a best-effort basis (rejected: the validator's view would include facts we know are wrong, and the downstream state engine could not safely do the same); stop at the first rejected event (rejected: full-match mode must report all issues).
- **Trade-off:** one bad event can cause knock-on issues later (e.g. a rejected `halftime` marker rejects the whole second half). Reports list the root cause first; nothing is silently repaired.
- **Reconsider when:** a real feed with corrections/retractions or at-least-once delivery is integrated (Phase 2B idempotency).

## D-014 · 2026-10-11 · Keep `MatchDocument`'s fail-fast checks; retire the test-only oracle

- **Decision:** `MatchDocument` keeps its existing cross-event checks (match ID, sequence 1..N, unique IDs, known teams/players, final score), because `load_match` and the simulator rely on them to refuse a broken file immediately. The validator re-checks these with structured, all-issues reporting. `tests/invariants.py::check_match` now just calls the validator, so the stateful rules have one implementation. `models/match.py` gained `PLAYER_REFERENCE_FIELDS`/`player_references()` so both layers share the list of player-ID fields.
- **Rationale:** no change to Phase 1 behaviour or the event contract. A fuzz comparison (3,000 random corruptions) found no violation that the old oracle caught and the validator missed.
- **Reconsider when:** the overlap causes the two to disagree; then make `MatchDocument` call the validator's structural checks.

## D-015 · 2026-10-11 · Issue format: `kind` + stable `code`

- **Decision:** every issue has `kind` (`schema` or `rule`), a stable snake_case `code` from `ISSUE_CODES`, a human `message`, and where available `event_id`, `sequence_number`, `event_type`, `position` and `field` (dotted path). Codes are documented in DATA_CONTRACTS.md; a test fails if one is undocumented.
- **Rationale:** downstream code and tests can react to specific problems without parsing English; humans still get actionable messages. Pydantic errors are mapped to one `schema_violation` per error with the field path.


## D-016 · 2026-10-11 · Developer terminal viewer is a read-only debugging tool

- **Context:** inspecting matches as raw JSON is slow; a readable view is wanted before Phase 2B.
- **Decision:** `app.viewer` (stdlib only) formats contract models as text. It validates with `app.validation` before showing a match (refuses invalid ones unless `--force`, which marks rejected events), reuses `simulator.output.pause_seconds` for pacing and `generate_match` for `live`, and keeps **no match state**: scores shown are copied from `goal.details.score_after` / `full_time.details.score`. `--important-only` is a fixed event-type list.
- **Alternatives:** a richer TUI library (rich/textual) — rejected for now to avoid a dependency; tracking score/stats in the viewer — rejected, that is the Match State Engine's job.
- **Reconsider when:** the Match State Engine exists (the viewer could display its state instead of event fields), or the viewer outgrows plain text.

## D-017 · 2026-10-12 · Match State Engine is its own package, fed only through the validator

- **Context:** Phase 2B needs an authoritative match state built from events, independent of the simulator, ready to power the scoreboard, UI, analytics and AI layers later.
- **Decision:** new package `backend/app/state/`. `MatchState` (Pydantic, `state_schema_version` 1.0) is built by `initial_state(metadata)` and changed only by `MatchStateEngine.apply(event)`, one small handler per event type. `MatchIngestor` is the gate: every event goes through the Phase 2A `EventValidator`; only accepted events reach the engine. The engine depends on `app.models` only; ingestion adds `app.validation`; nothing imports the simulator (tested).
- **Alternatives:** extend the validator's `ValidationContext` into the state (rejected: it would mix "is the next event possible?" with the published record, and the context deliberately holds no statistics/timeline); let the engine re-validate everything itself (rejected: two rule implementations would drift).
- **Trade-off:** the context and the state both track players on the pitch and the score. Accepted for now; both come from the same accepted events, and the replay tests check the state against the metadata.
- **Reconsider when:** the duplication causes a disagreement, or a second consumer needs the validator's view.

## D-018 · 2026-10-12 · What the state copies from metadata, and the ball holder is never guessed

- **Decision:** the initial state copies only *who is playing* from metadata (teams, XIs, benches, substitution limit, `data_origin`). `final_score`, added time and simulation settings are **not** copied: results come only from events. The ball holder (`possession.player_id`) is set only when an event names who has the ball (kickoff taker, possession gainer, pass recipient, tackled player after a lost tackle); otherwise it is `null`. The last ball location keeps the event's team-relative coordinates plus a `frame_team_id`. Events (including the timeline) are stored as the original `MatchEvent` models; scores, coordinates and lineups reuse `Score`, `Coordinates` and `LineupPlayer`.
- **Alternatives:** infer the free-kick taker (= fouled player) or the keeper after a catch (rejected: not stated by the event; AGENTS.md forbids invented values); convert coordinates to a single home-team frame (rejected for now: would be a second coordinate convention).
- **Reconsider when:** the UI needs a continuous holder (it could be a clearly labelled derived field), or a shared pitch frame is agreed.

## D-019 · 2026-10-12 · Ingestion: quarantine rejections, ignore exact duplicates, engine guards

- **Decision:** a rejected event is never applied; `MatchIngestor` keeps it with its issues in `ingestor.rejected`. An event identical to an already-applied one (same `event_id`, same content) is a **duplicate** and is ignored *before* the validator, so re-delivery is idempotent and does not break the validator's "immediately follows" chains. A reused `event_id` with different content still goes to the validator and is rejected (`duplicate_event_id`); contract 1.0 has no corrections. The engine additionally raises `StateUpdateError` without changing anything for an event it cannot apply safely (wrong match, not after the last applied sequence, after full time, unknown team, impossible substitution). The engine mutates its state in place for speed; `snapshot()` gives deep copies.
- **Alternatives:** let the validator reject duplicates like any other event (rejected: a re-sent shot would then cause its goal to be rejected); pure-function `apply(state, event) -> new_state` (rejected: copying a ~900-event timeline per event is quadratic).
- **Reconsider when:** a real feed with corrections/retractions or out-of-order delivery is integrated.

## D-020 · 2026-10-13 · Only copies of the state leave the engine; lightweight live snapshot

- **Context:** the Phase 2B audit found that the live state object, the ingestor's engine and validator, and caller-owned event objects stored in the timeline could all be used to change the authoritative state without validation.
- **Decision:** `MatchIngestor` is the supported entry point; its validator, engine and bookkeeping are private by convention (`_validator`, `_engine`). The engine keeps its state in `_state`, `apply()` returns nothing, and it stores a deep copy of each event. Readers get copies only: `snapshot()` / `state` (complete `MatchState`) and `live_snapshot()` (`LiveMatchState`, every field except `timeline`). `MatchState` now subclasses `LiveMatchState` (so `timeline` is the last JSON field). `MatchStateEngine` is no longer exported from `app.state`.
- **Alternatives:** frozen/immutable Pydantic models (rejected: nested lists and dicts stay mutable, and the engine needs to update in place); read-only proxy objects (rejected: extra abstraction for a beginner-friendly codebase); a snapshot without timeline as a `MatchState` with an empty list (rejected: it would contradict `events_applied`).
- **Trade-off:** `ingestor.state` now copies on every access (~15 ms at full time), so callers should keep the result or use `live_snapshot()` (~0.4 ms). Copying each event adds ~0.07 ms per event to ingestion. "Private" is a naming convention, not enforcement.
- **Reconsider when:** an API layer needs to push many snapshots per second (then consider incremental diffs).

## D-021 · 2026-10-13 · Basic analytics consumes ingestion results and live state

- **Context:** Phase 3A requires incremental and replay statistics without coupling to the simulator or copying the timeline each event.
- **Decision:** `AnalyticsEngine` starts from an initial `LiveMatchState`, consumes applied `IngestResult` + immediate live snapshot, and returns detached Pydantic statistics. Replay uses `MatchIngestor` and the same engine. Existing components and event schemas are unchanged. Lightweight guards detect missing/mismatched consumer updates; football validation remains upstream.
- **Alternatives:** recompute from the complete timeline after each event (rejected: repeated historical work); embed analytics into MatchIngestor (unneeded coupling); read simulator counters (not authoritative).
- **Trade-offs:** callers must attach before kickoff and consume every accepted event in order; reconstruction requires replay. Snapshots are isolated copies, not recursively frozen objects. All squad players are included so unused substitutes are explicit.
- **Reconsider when:** durable consumer checkpoints or event corrections become required.

## D-022 · 2026-10-13 · Explicit metric meanings and possession approximation

- **Decision:** shots count only shot events; saves/goals only their accepted follow-ups; assists only recorded goal attribution. Off-target means `missed`, while `blocked` has its own counter. Tackles count attempts (won and lost). Goal totals use the authoritative scoreboard. Passing and conversion rates are percentages rounded to two decimals, zero with no attempts.
- **Possession:** sum within-period elapsed time assigned to the previous authoritative owner, including added time and unmeasured stoppages. Never bridge the halftime reset; unknown/interval time is omitted. Publish seconds and `possession_estimate_percentage`, with a method label; null until elapsed time exists.
- **Alternatives:** event-count possession (biased by event density and follow-up counts); exact ball-in-play possession (unsupported by schema 1.0).
- **Trade-offs:** elapsed-clock ownership is transparent but not official possession; missing events, loose-ball periods and stoppages can bias it. No player possession estimate is invented.
- **Reconsider when:** explicit ball-in-play/restart timestamps or licensed duration data become available. Future chance/xG/xA modeling also needs agreed definitions and additional context/calibration; Phase 3A adds no placeholders.

## D-023 · 2026-10-13 · Chance creation from derived pass→shot links, no contract change

- **Context:** Phase 3B needs key passes and chances created, but event contract 1.0 has no field linking a shot to the pass that created it. The task forbids fabricated links and unapproved contract changes.
- **Feasibility audit:** on 200 generated matches (4,155 shots), 84 % of shots immediately follow a completed pass to the shooter and 1.9 % follow pass → lost tackle(s) on the shooter; the rest follow possession changes, fouls/cards/substitutions (free kicks), saves or blocked shots. 424 of 434 recorded assists match the derived link; the other 10 were recorded across a foul/free kick (a simulator quirk: its assist memory survives fouls).
- **Decision:** derive the link from validated relationships only: the most recent completed pass whose recipient is the shooter, with only lost tackles on that player in between, and contiguous sequence numbers. Anything else breaks the link (`none`); a sequence gap or contradictory tackle gives `unknown`, counted per team in `shots_creator_unknown`, never guessed. Key pass = linked pass for a non-goal shot. Assists stay exactly as recorded (3A). Chances created = key passes + assists (disjoint sets). One `ChanceRecord` per shot keeps the shot, pass and goal event IDs for traceability.
- **Alternatives:** add `shot.details.created_by_event_id` to the contract (cleaner, but a contract and simulator change needing approval, and not needed for the simulator's data); credit the last pass by any team-mate within N seconds (rejected: credits unrelated passes); derive assists from links instead of the recorded field (rejected: 3A's rule is "never inferred" and the recorded field is explicit); let fouls keep the link like the simulator's assist memory (rejected: a free kick is a new set piece, and the state engine also clears the ball holder at a foul).
- **Trade-offs:** an assist recorded across a free kick is credited but has no pass event (`creating_pass_event_id: null`); a goal with a linked pass but no recorded assist credits nobody. Dribbles without a tackle are invisible in the contract, so "directly" means "no recorded event other than a lost tackle in between".
- **Pre-commit audit (2026-10-13):** all 10 unmatched assists are direct free-kick goals (pass → foul on the recipient → restart → recipient scores; 8 of 10 fouls inside the penalty area). They are simulator inconsistencies (no assist exists for a direct free kick), not a too-strict rule. Chances created count them once, as assists; no pass is linked twice; no goal is a key pass (checked on 200 matches). To stop them leaking into xA, each record now has an additive `creator_basis` (`linked_pass` / `recorded_assist_only` / null), and DATA_CONTRACTS fixes the Phase 3C rule: xA only from `linked_pass`.
- **Reconsider when:** a real feed provides explicit shot-creation links (prefer them, keep this as a fallback) or the simulator's assist rule is aligned with this link rule. Root-cause option (needs approval): clear the simulator's remembered pass at a foul. It draws no random numbers, so each seed's events stay identical except `assist_player_id` on those goals, and 3A assist totals for those matches drop.

## D-024 · 2026-10-13 · Big chances: location-only heuristic, separate from xG

- **Decision:** `big_chance = distance ≤ 11.0 m and goal-mouth angle ≥ 30.0°`, computed from shot coordinates on an assumed 105 × 68 m pitch with a 7.32 m goal; values are rounded to two decimals, published, then compared. The shot's outcome is never an input. No location → `null` (unknown). Labelled `location_heuristic_v1`; documented as a simulated heuristic, not Opta/Premier League data. Scored = accepted goal event; missed = saved/missed/blocked; created = credited key pass or assist.
- **Alternatives:** distance only (rejected: counts tight-angle shots near the byline); a probability threshold from an xG model (rejected: that is Phase 3C and would couple the two); treating goals as big chances (forbidden: outcome leakage); tuning thresholds to simulator conversion rates (rejected: would encode invented probabilities).
- **Trade-offs:** ignores one-on-ones, headers, set pieces, pressure and keeper position (not in the contract). The pitch size is an assumption. In simulator output big chances are converted at ~19 % (vs ~10 % for other shots), far below typical real-world figures, because the simulator's scoring probability barely depends on distance.
- **Reconsider when:** shot context fields exist, a licensed big-chance annotation is available, or Phase 3C needs shared geometry (move `shot_geometry` then, don't duplicate it).

## D-025 · 2026-10-13 · Heuristic location-only logistic xG, shared geometry

- **Decision:** `xG = 1 / (1 + e^−z)`, `z = −1.75 − 0.10·distance_m + 2.0·angle_radians`, on unrounded geometry from a new `analytics/geometry.py` (the 3B code moved there; `big_chances` keeps classifying the rounded values, so 3B output is unchanged). Coefficients chosen by hand so reference locations give plausible-looking values, fixed before looking at simulator totals; labelled `location_logistic_v1`, "not trained or calibrated, not official". No location → `null` + `shots_xg_unavailable`. Overflow-safe logistic; invalid geometry raises.
- **Alternatives:** fit a logistic regression to simulator shots (rejected: would learn the simulator's invented probabilities and present them as a model); distance-only or angle-only (rejected: both matter and the task names both); a lookup grid by zone (rejected: less transparent, discontinuous); reuse the big-chance flag as an input (rejected: keeps the two heuristics independent).
- **Trade-offs:** no body part, set piece, pressure or keeper position; assumed pitch size; no uncertainty. On generated data total xG ≈ goals by coincidence, while the per-region fit is poor (the simulator barely uses location).
- **Reconsider when:** licensed real shot data allows fitting and validating a model, or the contract gains shot context fields.

## D-026 · 2026-10-13 · xA only from linked passes; totals derived from shot records

- **Decision:** xA = the sum of the xG of shots created by **verified passes**: each shot record keeps its verified pass→shot link (`linked_pass_event_id`, `linked_passer_id`, set at the shot for every outcome, whatever the recorded assist) and its xG is credited, at the shot, to that passer. Recorded-assist-only goals (simulated direct free kicks), unknown creators and shots with no creating pass get none. The 3B credit fields (`creation`, `creator_id`, `creator_basis`, `creating_pass_event_id`) are unchanged. xG and xA live on the per-shot `ChanceRecord`; team/player/match totals are recomputed from the records with `math.fsum` on every published snapshot.
- **Pre-commit audit (2026-10-13):** the first 3C draft keyed xA on `creator_basis == "linked_pass"`, which silently dropped xA for a verified linked goal with no recorded assist (or a different recorded assister), contradicting the agreed definition. A 500-match audit found no such goal in simulator output (every linked goal records its passer as assister), so simulated results are identical, but contract 1.0 allows it for other feeds. Fixed by recording the link itself; regression tests cover the unassisted and conflicting-assister cases, and xA moved from the goal event to the shot (credited exactly once).
- **Alternatives:** credit xA to any recorded assister (rejected: would fabricate xA for the 10 audited free-kick assists per 200 matches); key xA on `creator_basis` (rejected in the audit above: ties xA to the recorded-assist field); treat a recorded assister who differs from the linked passer as an unknown creator (rejected: the pass link rests on validated events, while the validator never checks assists against passes; the conflict stays visible as `recorded_assist_only`); running-sum counters updated per event (rejected: double-counting risk on follow-ups and float drift between team and player sums).
- **Trade-offs:** derived totals cost a pass over ~30 records per snapshot (≈0.1 ms); team xG equals the fsum of its shots, while the sum of player totals can differ in the last float bit (tested with 1e-12 tolerance).
- **Reconsider when:** an explicit shot-creation field exists in a real feed, or a "potential xA" (every pass) definition is wanted.



## D-027 - 2026-10-14 - Decaying pressure separate from outcome probability

- Decision: schema 1.3 adds a 300-second linear-decay pressure window with shot
  weight 1 + on-target indicator + 4*xG, attacking forward pass weight 0.25,
  attacking-third won tackle weight 0.5, and score 100*(H-A)/(H+A+5).
  Follow-up goals/saves/recoveries add zero. Reset at period change, retain
  decayed values at end markers. No wall-clock updates.
- Rationale: transparent recent pressure, bounded, symmetric, neutral after quiet
  play. Dividing by H+A alone would preserve extreme scores as evidence fades.
- Tradeoff: arbitrary weights and event-density bias; halftime reset is a policy,
  not a claim about measured fatigue or psychology. Reconsider with richer feeds.

## D-028 - 2026-10-14 - Equal-strength Poisson baseline with unknown added time

- Decision: independent Poisson remaining goals at 1.35 per team per 90 minutes;
  score/time/status only, equal strengths and no home advantage. Adaptive tail
  bound 1e-14 per marginal, normalize joint mass, exact outcome at full-time.
  Added time is not announced in contract 1.0: first-half overtime leaves 45
  minutes for the second half; second-half remaining time has a 60-second live
  floor. Never read future metadata. Cache bounded to 512 immutable results.
- Alternatives: momentum-adjusted rates (unjustified calibration); zero remaining
  at 90:00 (false certainty during live stoppage time); using simulator planned
  durations (future leakage); training a model (outside scope).
- Tradeoff: probabilities plateau from 89:00 until score changes or full-time.
  This is a heuristic residual-time assumption, not a known stoppage duration.
  Reconsider with an approved announcement contract and licensed calibration data.

## D-029 · 2026-10-15 · Importance detection reads event boundaries through a thin pipeline

- **Context:** Phase 4 must compare each accepted event's state and analytics before and after it, without look-ahead, reconstruction or changes to Phases 1–3.
- **Decision:** new package `backend/app/importance/`. The detector consumes an `EventBoundary` (event + `LiveMatchState` and `MatchAnalyticsSnapshot` before/after). `ImportancePipeline` wires `MatchIngestor` → `AnalyticsEngine` → `ImportanceDetector` and reuses each post-event snapshot as the next pre-event snapshot. The detector checks boundary contiguity and counters (`ValueError` on integration errors) and treats an already processed event ID as a no-op duplicate. Analytics may be absent (state-only mode). Outputs: `ImportanceEvaluation` for every decision, `CommentaryTrigger` (schema 1.0) only for emitted ones; trigger ID `<match_id>_trg<source sequence>`.
- **Alternatives:** recompute "before" by replaying a prefix (rejected: quadratic, and invites reconstruction errors); give the detector internal access to the analytics engine (rejected: couples Phase 4 to private Phase 3 state); emit triggers for every scored event and let consumers filter (rejected: pushes rate limiting into the AI layer).
- **Trade-offs:** one full analytics snapshot per accepted event (see D-033 / BUILD_PLAN performance). The processed-ID set grows with match length (~1,000 short strings).
- **Reconsider when:** a streaming delivery layer needs cheaper per-event analytics, or event corrections/retractions are introduced.

## D-030 · 2026-10-15 · Max-of-signals scoring with a documented points table

- **Decision:** each event yields signals (goal, chance, momentum, probability, card, substitution, milestone); a signal scores the sum of its components (integers, 0–100). The event score is the **maximum** signal score; secondary signals keep their reason codes with `counted: false`. Goals and full time are always primary, mandatory (always emitted, never cooled down) and goals are floored at the high threshold. Within a chance, xG points and the big-chance flag are alternative quality measures (both from location) and only the larger counts. Levels: low < 25 ≤ medium < 50 ≤ high < 75 ≤ critical; emit threshold 50. All weights live in `ImportanceConfig` / `DEFAULT_POINTS`.
- **Alternatives:** additive scoring across signals (rejected: a goal plus its probability swing plus momentum would inflate correlated evidence); a learned model (rejected: no labelled data; would not be explainable); emitting medium events by default (rejected: commentary overload — ~26 medium evaluations per match).
- **Trade-offs:** weights are hand-chosen and illustrative. A high-xG goal can score lower than its own chance signal would; goals are a separate scale by design (game state and time drive goal importance).
- **Reconsider when:** commentary or viewer feedback exists to tune weights, or contract events like penalties and red cards are added.

## D-031 · 2026-10-15 · Hold a goal/saved shot for exactly one event, then merge

- **Context:** a shot and its save or goal are one opportunity, but the save adds goalkeeper evidence and the goal changes the score.
- **Decision:** a shot whose outcome is `goal` or `saved` is held (`deferred_awaiting_followup`). If the next accepted event is its follow-up (the contract requires this), they become one trigger: a `dangerous_chance` about the shot (detected at the save) or a `goal` about the goal event with the chance as evidence. Otherwise the shot is flushed on its own facts with `followup_not_received` and never claims a goal. `finish()` flushes at end of stream.
- **Alternatives:** trigger at the shot and ignore the save (rejected: loses keeper evidence); trigger at the shot and update it later (rejected: mutating published triggers breaks determinism and verification); trigger both (rejected: double counting).
- **Trade-offs:** merged chance triggers are published one accepted event later (normally 1 s of match clock). Importance does not depend on whether the follow-up arrives; it only enriches facts.
- **Reconsider when:** a feed delivers follow-ups late or out of order.

## D-032 · 2026-10-15 · Momentum hysteresis, probability drift and period-local cooldowns

- **Decision:** momentum shifts use a pressure state with hysteresis: enter at score ≥ 40 in a team's favour and decayed pressure ≥ 6.0 (more than one action, since one action weighs < 6), leave below 20; only entries are signals; markers never start a state; each period starts balanced with no history (Phase 3D's half-time reset is not a shift). Win-probability shifts use total variation distance ≥ 0.20 from a reference distribution (pre-kickoff, then reset by each emitted trigger reporting probability, including goals); goals and full time never add a separate probability alert. Cooldowns: momentum 300 s, probability 600 s of match clock, period-local; goals, full time and critical evaluations bypass them; suppressed evaluations are attached to the next trigger.
- **Evidence (60 generated matches):** |momentum| ≥ 40 occurs ~4.8 times per match but a 6.0 pressure floor leaves ~0.7 entries, ~60 % of them on the same shot as a chance (kept as evidence there). Drift ≥ 0.20 fires ~0.9 times per match.
- **Alternatives:** threshold only (rejected: flicker around one value); persistence timers (rejected: a single 0.8-xG shot still persists > 60 s above 40, so time alone cannot prove multiple actions); per-event probability deltas (rejected: between goals they are tiny, so only goals would ever fire); a lower pressure floor of 5.0 (rejected: lets one big chance count as "sustained pressure").
- **Trade-offs:** standalone momentum alerts are rare (~0.3 per match) because simulated pressure is shot-dominated.
- **Reconsider when:** richer feeds (carries, pressures, field tilt) make pressure less shot-dependent.

## D-033 · 2026-10-15 · Keep full analytics snapshots per event for now; lighter accessor proposed

- **Context:** seed 42 full replay takes ~0.71–0.73 s through the importance pipeline vs ~0.31–0.34 s for the Phase 3D analytics replay. The detector itself costs ~12 µs per event (~11 ms per match); ~350 ms is one `AnalyticsEngine.snapshot()` per accepted event.
- **Audit:** on routine events the detector reads only `momentum`, `win_probability`, `processed_events` and `last_event_id`; the chance list only on shots/goals; team totals only at half-time/full time. `snapshot()` costs ~0.27 ms for its deep copy (40 player records, all chance records) plus ~0.09 ms of total recalculation; copying just the two estimates costs ~3.5 µs. The deep copy is required by Phase 3's isolation guarantee, so it is not wasteful within Phase 3, only for Phase 4's routine events. JSON/dict round-trip copies give identical snapshots but are only 5–15 % faster. A throwaway prototype (light view on routine events, full snapshot on kick-off/shot/save/goal/half-time/full time) replayed seed 42 in ~0.36 s with identical triggers.
- **Decision:** no change now. Within Phase 4 alone the attainable saving is ~11 ms; the prototype needs a new public `AnalyticsEngine` accessor (Phase 3 API addition) and a looser `EventBoundary` analytics type (Phase 4 contract change), which require approval.
- **Live impact:** under 1 ms per accepted event (~0.38 ms snapshot + ~0.01 ms detection; the ~0.25 ms live state snapshot is already paid by analytics). Simulated events are ~6 s of match time apart, ~0.1 s even at 60× playback, so the cost matters for bulk replay and test time, not live processing.
- **Proposal (needs approval):** add `AnalyticsEngine.live_estimates()` returning copies of `momentum`, `win_probability`, the counters and the newest chance record; let boundaries carry it on routine events and a full snapshot only where facts need it. Expected replay ≈ analytics replay + ~15 %.
- **Reconsider when:** bulk replay speed matters (e.g. batch evaluation of many seeds) or a streaming API pushes many matches per process.

## D-034 · 2026-12-21 · Azure OpenAI through the official `openai` SDK and the v1 API

- **Decision:** `openai.AsyncOpenAI` with base URL `<endpoint>/openai/v1/`, which needs no API version. Setting `AZURE_OPENAI_API_VERSION` switches to `AsyncAzureOpenAI` and the dated API. Keys come from the environment or a git-ignored `.env`, parsed by a few lines of our own code (no extra dependency).
- **Consequences:** `openai` is a new runtime dependency (with `httpx`). SDK retries are off; ours are used so that every request is counted.
- **Reconsider when:** the deployment moves to Entra ID, or the model is retired (a third-party listing says April 2027; check in Foundry).

## D-035 · 2026-12-21 · Phase 5 is near-continuous commentary, not one insight per trigger

- **Decision:** at the owner's request, passages cover ordinary play as well as Phase 4 triggers, and all three audience modes (Phase 6) are included. Triggers still set priorities; the scheduler adds routine coverage around them. Phases 1–4 are unchanged.
- **Tradeoff:** more requests (about 300 per match for three modes) in exchange for continuous coverage.

## D-036 · 2026-12-21 · Group events into passages; never batch passages into one request

- **Context:** the quota is 10 requests per minute, so sending several passages per request looked attractive.
- **Decision:** one request per passage. In a batch, the model would see later events while writing earlier lines, which leaks the future. Savings come from grouping events (about 4–5 per passage), a stable system prompt that Azure can cache, tight reply limits and the response cache.
- **Reconsider when:** never for causal playback; a non-live "highlights" product could batch.

## D-037 · 2026-12-21 · Deterministic fact check, one redraft, then fallback

- **Decision:** names, teams, scores, times, statistics, event types, participants, required facts and unsupported details are checked with patterns against the `FactSheet`. A hard issue blocks the text. The model gets one more draft with the findings (two for goals and full time); a call that only forgot the score has the true score added; then plain fallback text is used. Style issues (repetition, length) also cause one redraft but never discard a factually clean line.
- **Alternatives:** a second model as judge (double cost and latency, and it can be wrong too).
- **Tradeoff:** patterns miss unusually worded claims and sometimes reject harmless text. The first costs trust, the second only a request, so rules lean strict.

## D-038 · 2026-12-21 · What commentary may not say

- **Decision:** details the event contract does not hold are banned: technique, how players moved, pass type, shot placement and distance, left/right side (the contract does not define which `y` side is left), crowd, managers, formations, outside knowledge. There is no dribble event; the closest true statement is that a player kept the ball under a tackle attempt.
- **Reconsider when:** the event contract gains those fields.

## D-039 · 2026-12-21 · Speech is prepared, not required

- **Decision:** every line carries spoken text, pace and pauses. An optional Azure Speech REST adapter uses standard prebuilt voices and caches audio. No real person's voice is imitated. It has not been run against a real speech resource because none exists yet.

## D-040 · 2026-12-21 · Remove the false sentence before asking for a new draft

- **Context:** an audit of recorded broadcast lines found factual flaws in 7 of 27 ordinary-play lines that the checker had accepted, mostly invented movement, invented turnovers and players from earlier passages. Stricter rules alone would have discarded many good drafts.
- **Decision:** rules were added for each pattern (who won or lost the ball, who takes part in this passage, whose statistic it is). When a draft fails, the false sentence is removed if the rest passes and still says enough; otherwise a new draft is requested. Repetition and length no longer cost a request. Supersedes the redraft rule for style issues in D-037.
- **Approved actions:** a player may only be the subject of verbs on a list (pass, touch, duel, shot). A held-out match showed that banning invented verbs one by one never catches the next one.
- **Tradeoff:** a repaired line is shorter and can read a little abruptly. Metaphor about a team or the match stays allowed; claims about what a player's body did do not.

## D-041 · 2026-12-21 · Commentary contract 1.1 for the match view

- **Decision:** playback and verification details moved into their own objects; lines name their teams, players and focus event; a manifest carries teams, period lengths and a timetable. Breaking against 1.0, which nothing outside this package had read.
- **Alternatives:** letting the frontend compute timing itself, which would duplicate the interruption rules in a second language.
- **Reconsider when:** a live stream is added; it needs the lines but not the manifest.

## D-042 · 2026-12-22 · The website: React, canvas and a standard-library server

- **Decision:** React + TypeScript + Vite; the ground is drawn on a 480x300 canvas and enlarged without smoothing. A small server on Python's standard library builds matches on request, on this computer only. Owner chose the 8-bit style and approved the framework.
- **Alternatives:** SVG (about 1,500 animated spectators and 22 sprites are heavy as page elements); FastAPI (a new dependency for two addresses; reconsider with live delivery).
- **Commentary:** chosen matches use template lines, because three AI modes take about 45 minutes and cost about $0.20 per match. The featured match uses its recording.
- **Off-ball players:** all 22 are shown, with a visible note that positions away from the ball are approximate. Owner's choice.
- **Kits:** redrawn from published 2026/27 designs. No crests, sponsors or maker's marks; our own emblems instead. Unconfirmed goalkeeper colours are marked on screen.
- **Phases:** the website became Phase 6. Audience modes, the former Phase 6, belong to Phase 5; live delivery is Phase 7.

## D-043 · 2026-12-23 · Hand-picked line-ups

- **Decision:** `generate_match` takes optional line-ups. The automatic ones are still drawn first, so a seed keeps its match when nothing is changed, and the featured match keeps its recording. A changed line-up gets its own match ID.
- **Positions:** starters must fit the formation by registered position, because the simulator weighs actions by it. There is no "out of position".
- **Contract:** match documents are unchanged. They already hold both line-ups, but a match with chosen line-ups cannot be rebuilt from its seed alone.
- **Reconsider when:** players may choose substitutions during a match; that needs a simulation that runs in step with playback (live delivery, Phase 7).
