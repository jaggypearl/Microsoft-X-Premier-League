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
