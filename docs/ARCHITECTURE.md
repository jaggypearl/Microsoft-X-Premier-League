# Architecture

This describes what **exists today** and how it fits the target design in `AGENTS.md` §3. Anything marked *planned* is not implemented.

## Pipeline status

```text
[IMPLEMENTED] Official PL source snapshots ──(app.rosters.build, offline)──> data/teams/*.json
[IMPLEMENTED] Synthetic Match Simulator  ──> MatchDocument (JSON file)  ──> JSONL stream (stdout)
[IMPLEMENTED] Event validation (Phase 2A): schema + match rules, full-match and incremental modes
[DEV TOOL]    Terminal match viewer: prints a match file or a fresh simulation as text (not a pipeline stage)
[IMPLEMENTED] Match State Engine (Phase 2B): accepted events -> authoritative MatchState (score, players, cards, possession, timeline)
[IMPLEMENTED] Basic team/player analytics (Phase 3A): accepted events + live state -> statistics
[IMPLEMENTED] Chance creation + big chances (Phase 3B): pass->shot links, key passes, chances created, location heuristic
[IMPLEMENTED] Heuristic xG/xA (Phase 3C): location logistic xG per shot, xA from linked passes, derived totals
[IMPLEMENTED] Momentum / heuristic win probability (3D)
[IMPLEMENTED] Importance detection + commentary triggers (4): accepted event + before/after state/analytics -> scored, consolidated, rate-limited triggers
[IMPLEMENTED] AI commentary (5): adaptive passages -> Azure GPT-4.1-mini -> fact check -> broadcast / analyst / casual lines
[OPTIONAL]    Azure Speech adapter: written and unit-tested against a fake server, never run against a real speech resource
[IMPLEMENTED] Match website (6): app.web builds one JSON bundle per match on this computer -> React + canvas page plays it
[planned]     Realtime delivery (Phase 7), Azure deployment (Phase 8)
```

## Components (Phases 1–5)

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
├── state/                   MATCH STATE ENGINE (Phase 2B) — depends on app.models (+ app.validation for ingestion), never the simulator
│   ├── models.py            MatchState contract: TeamState, PlayerState, records, PossessionState
│   ├── engine.py            initial_state(metadata), MatchStateEngine.apply(event): one handler per event type (low-level; assumes validated events)
│   ├── checks.py            consistency_problems(state): the state agrees with itself
│   ├── ingestion.py         MatchIngestor (public entry point): validator gate -> engine; quarantine, duplicates; snapshots; replay helpers
│   └── cli.py, __main__.py  `python -m app.state replay|stream`
├── viewer/                  DEVELOPER TOOL — `python -m app.viewer live|replay`: formatting (pure text),
│                            playback (validate + pace), cli. Reads contracts only; keeps no match state.
├── analytics/               ANALYTICS (Phases 3A–3D) — consumes MatchIngestor results + live state; never the simulator
│   ├── models.py            MatchAnalyticsSnapshot (schema 1.3), Team/PlayerStatistics, ChanceRecord
│   ├── statistics.py        3A counting rules and percentages
│   ├── chance_creation.py   3B ChanceTracker: pass->shot links, key passes, assists -> chances created, big-chance credits
│   ├── big_chances.py       3B location-only big-chance heuristic (pure functions, no state)
│   ├── geometry.py          shot distance/angle (unrounded + rounded), pitch assumptions; shared by 3B and 3C
│   ├── expected_metrics.py  3C xG model, xA attribution from linked passes, totals derived from shot records
│   ├── engine.py            AnalyticsEngine: incremental consumer; calls statistics + ChanceTracker + expected metrics per applied event
│   ├── replay.py            full/partial replay through MatchIngestor
│   └── cli.py, __main__.py  `python -m app.analytics replay`
├── importance/              IMPORTANCE DETECTION (Phase 4) — consumes state + analytics snapshots; never the simulator
│   ├── models.py            CommentaryTrigger (trigger schema 1.0), ImportanceEvaluation, ImportanceConfig, EventBoundary
│   ├── rules.py             pure scoring: goal, chance, card, substitution, milestone, momentum, probability signals; combine()
│   ├── detector.py          ImportanceDetector (shot follow-ups, cooldowns, probability reference) + PressureMonitor (hysteresis)
│   ├── replay.py            ImportancePipeline (MatchIngestor -> AnalyticsEngine -> detector) and full/partial replay
│   └── cli.py, __main__.py  `python -m app.importance replay`
└── commentary/              AI COMMENTARY (Phase 5) — consumes ImportancePipeline steps; the only package that calls Azure
    ├── models.py            MatchBook, FactSheet, CommentaryMoment, CommentaryLine, CommentaryManifest (commentary schema 1.1)
    ├── facts.py             accepted events + snapshots -> fact lines and structured facts
    ├── scheduler.py         ModeScheduler: intensity, grouping, when to speak, priorities
    ├── prompts.py           versioned prompt templates per mode
    ├── verification.py      deterministic fact checks (hard) and style checks (soft)
    ├── fallback.py          deterministic text when the model is unavailable or keeps failing the checks
    ├── settings.py          Azure settings from the environment / `.env` (key masked)
    ├── azure_client.py      connectivity check, AzureGenerator (retries, metrics), error diagnosis
    ├── rate_limit.py        quota pacing with priorities and headroom for goals
    ├── cache.py             on-disk response cache
    ├── pipeline.py          planner -> writer -> lines; recordings
    ├── live.py              the same while a match plays; important moments replace routine ones
    ├── delivery.py          simulated real-time playback (interrupt, supersede, drop stale)
    ├── speech.py            spoken text, pacing, SSML, optional Azure Speech adapter
    └── evaluation.py, cli.py, __main__.py  `python -m app.commentary ...`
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
                                                     Match State Engine (2B) <──────────────┘
```

1. A caller creates `EventValidator(metadata)` once per match (metadata comes from the match file; the JSONL stream carries events only).
2. Each incoming event goes through `validate_line` (JSON text) or `validate_event` (dict/model). Schema problems are reported as `kind="schema"`; the event is not checked further.
3. Schema-valid events run through every rule in `rules.py` against the `ValidationContext`. Rules only read the context.
4. If there are no issues the event is **accepted** and applied to the context; otherwise it is **rejected** and the context's match facts stay unchanged (see DATA_CONTRACTS.md "What happens when an event is rejected"). The caller decides what to do with rejected events (log, quarantine, alert) — the validator never repairs them.
5. After the last event, `finish()` checks that full time was reached and the final score agrees.
6. Full-match mode (`validate_match_document`) checks the document's top level and metadata, then runs exactly this loop and collects every issue into a `MatchValidationReport`.

The Phase 2B `MatchIngestor` wraps `EventValidator` exactly this way and passes only accepted events to the Match State Engine (below); the validator's own `stream` command shows the same shape (accepted events → stdout, rejections → stderr).

### Data flow for the match state (Phase 2B)

```text
match metadata ──> initial_state(): teams, XIs, benches, sub limit (NOT final score / added time)
                                         │
event ─> MatchIngestor ─> duplicate of an applied event? ── yes ──> "duplicate" (ignored)
                              │ no
                              v
                        EventValidator ── rejected ──> "rejected": quarantined with issues, NOT applied
                              │ accepted
                              v
                   MatchStateEngine.apply(event) ──> MatchState (authoritative)
                     guards (StateUpdateError)         score, goals, status, clock, players/eligibility,
                     + one handler per event type      substitutions, cards, possession, timeline
```

1. `MatchIngestor(metadata)` creates a validator and an engine; the engine starts from `initial_state(metadata)`.
2. Each event (`ingest_line` / `ingest_event`) is first compared with already-applied events: an exact re-delivery is ignored, so ingestion is idempotent.
3. Otherwise the validator decides. Rejected events are kept in `ingestor.rejected` with their issues and never reach the engine.
4. `MatchStateEngine.apply` runs a few cheap guards, then the handler for that event type (`apply_goal`, `apply_substitution`, ...), then updates status, clock and history. It mutates its private state in place (cheap) and stores its own copy of each event. Nothing outside gets that object: `snapshot()` returns a complete deep copy (`MatchState`), `live_snapshot()` a cheap copy without the timeline (`LiveMatchState`).
5. `replay_match_document` / `replay_match_file` run a whole saved match through the same loop (optionally stopping at a sequence number) and return the final state, rejections and end-of-match issues.

The validator's `ValidationContext` and the `MatchState` track some of the same facts (players on the pitch, score). They are kept separate on purpose (see D-017): the context answers "is the next event possible?", the state is the published, richer record. Both are built from the same accepted events; the validator's `finish()` checks `metadata.final_score` against them.

### Basic analytics (Phase 3A)

`backend/app/analytics/` separates `models.py` (Pydantic output), `statistics.py`
(counting and percentages), `engine.py` (incremental consumer), `replay.py`
(validated reconstruction), and `cli.py`/`__main__.py` (terminal presentation).

```text
event -> MatchIngestor -> applied result + LiveMatchState -> AnalyticsEngine
                      -> rejected / duplicate: no analytics update
AnalyticsEngine.snapshot() -> detached MatchAnalyticsSnapshot -> CLI / future consumers
```

The caller attaches analytics before kickoff and supplies each applied result with
its immediate live snapshot. The engine checks consumer ordering, but does not
repeat football validation. The scoreboard, clock and status come from state;
contribution counters come from events. It retains counters and the previous
possession owner, not events or state snapshots. Snapshot copies scale with squad
size, not timeline length. `MatchIngestor` still retains its normal authoritative
timeline and duplicate bookkeeping; full replay also loads the match JSON in memory.

Possession uses elapsed intervals within each period, attributed to the last known
team. It is explicitly an estimate because ball-in-play/stoppage duration is absent.
The definitions and new independent output schema are in DATA_CONTRACTS.md.

Replay is the same incremental loop, using the existing document-shape validator
and `MatchIngestor` for all events. Neither the simulator, validator, state engine
nor terminal viewer needs modification. Later analytics can add focused calculators
and versioned output models without moving objective facts into an LLM or changing
this ingestion boundary. No future metric or trigger is implemented in 3A.

### Chance creation and big chances (Phase 3B)

```text
applied event -> AnalyticsEngine.consume -> statistics.count_event      (3A counters)
                                         -> ChanceTracker.apply        (3B)
                                              ├─ completed pass: remember it as the "open" pass
                                              ├─ lost tackle on its recipient: keep it open
                                              ├─ sequence gap / contradiction: creator unknown
                                              ├─ shot: ChanceRecord + big_chances.classify_big_chance(coordinates)
                                              │        non-goal + open pass to shooter -> key pass
                                              ├─ goal: recorded assist -> assist (+ pass link if same passer)
                                              └─ anything else: close the open pass
snapshot() -> deep copy -> percentages (3A) + chances_created = key_passes + assists (3B)
```

`ChanceTracker` lives inside `AnalyticsEngine` and keeps only constant-size link
state plus an index of this match's shot records (about 20–30), never the
timeline. It mutates only the engine's private snapshot; the authoritative state
and the ingestor's results are read-only inputs. The link rule uses facts the
validator already enforces (`ball_holder_mismatch`, contiguous sequence numbers),
so no event-contract field was added and the simulator, validator and state
engine are unchanged. Big-chance classification is a pure function of shot
location in its own module, so a future xG model (3C) can sit beside it without
either depending on the other. Definitions: DATA_CONTRACTS.md "Chance creation".

### Expected goals and assists (Phase 3C)

```text
applied event -> ... ChanceTracker.apply (3B record for the shot / goal)
                 -> expected_metrics.apply_expected_metrics
                      └─ shot: record.xg = estimate_xg(coordinates)   (location only; null without one)
                               verified linked pass (any outcome) -> record.xa_player_id / xa
                      (goal, save and every other event: nothing; follow-ups never change xG or xA)
snapshot() -> deep copy -> ... + calculate_expected_totals: team/player/match xG and xA = fsum over records
```

The 3B geometry moved into `geometry.py` (one implementation, unrounded for the
model, rounded for the big-chance rule and display), so `expected_metrics` and
`big_chances` do not depend on each other. xG/xA are written onto the existing
per-shot records and totals are recomputed from those records on publish, which
makes "counted exactly once" structural rather than a matter of careful
increments; with ~20–30 shots per match this costs well under a millisecond. No
running sums, timeline copies or state mutations were added. Definitions:
DATA_CONTRACTS.md "Expected goals and expected assists".

## Boundaries and why they matter

- **Real vs invented data.** `data/teams/` contains only verified facts with sources; `simulator/config.py` contains only invented parameters; match files are labelled `data_origin: "synthetic"`. Nothing invented is written back to roster data.
- **Simulator state is not match state.** `simulator/state.py` exists only to keep generated events consistent. The authoritative Match State Engine (`app.state`) rebuilds state from metadata + events alone (a test checks it never imports the simulator), so it can later consume a real feed through the same contract.
- **Validation context is not match state either.** `validation/context.py` keeps only what is needed to judge the next event (no statistics, no timeline). The validator depends on `app.models` only, never on the simulator, so it can validate any producer's events.
- **Contracts are the integration point.** Downstream stages should depend on `app.models.*` and the JSON files/stream, never on simulator internals.
- **Network isolation.** Only `app.rosters.fetch_sources` and `app.commentary` (its `check`, `generate`, `live` and `speak` commands) touch the network, and only when run explicitly. Building, verifying, simulating, analysing and testing are fully offline; `--offline` keeps commentary offline too.
- **The model never decides facts.** It words facts supplied by Phases 1–4; its text is checked against the same facts before anyone sees it.
- **stdout discipline.** The CLI writes only JSONL events to stdout; logs go to stderr.

## Testing approach

`backend/tests/` (pytest) checks contracts, roster data, selection, lineups, reproducibility, output modes and CLIs. Every generated match in the suite is run through the production validator (`tests/invariants.py::check_match` is now a thin wrapper around `app.validation`). `test_state.py` replays every sample match through the state engine and checks the result against the metadata and events, checks state self-consistency after every event, and covers rejection, duplicates, engine guards and the CLI. `test_validation.py` corrupts valid matches one way at a time and checks the exact issue code, event and field reported, and that full-match and incremental modes agree; a test also fails if an issue code is missing from DATA_CONTRACTS.md.


### Momentum and outcome estimates (Phase 3D)

After chance/xG processing, `AnalyticsEngine.consume` passes the accepted event,
its shot xG when present, and authoritative live state to `MomentumTracker`.
The tracker retains only weighted actions in a 300-second period-local deque.
`estimate_win_probability` reads score/clock/status only and uses a bounded cached
Poisson calculation. Both estimates are stored in the private analytics snapshot
and copied on publication. No simulator imports, timeline copies, state mutations,
new dependencies, triggers or delivery layers were added. Formula, timing policy,
JSON fields and future consumer guidance are in DATA_CONTRACTS.md Phase 3D.

### Importance detection (Phase 4)

```text
event -> MatchIngestor ── rejected / duplicate ──> (detector never sees it)
              │ applied
              v
        live_snapshot() ──> AnalyticsEngine.consume ──> snapshot()
              │                                            │
              v                                            v
   EventBoundary(event, state_before, state_after, analytics_before, analytics_after)
   (the *_before snapshots are the previous boundary's *_after objects)
              │
              v
   ImportanceDetector.process
     1. integrity checks (contiguous boundaries, matching counters), duplicate check
     2. resolve a held goal/saved shot: merge with its goal/save, or flush it
     3. PressureMonitor (momentum hysteresis) + probability drift vs reference
     4. event signal from rules.py (goal / chance / card / substitution / milestone)
     5. goal/saved shot? hold it for exactly one event : combine signals (max, goal first)
     6. threshold, mandatory rule, cooldown -> ImportanceEvaluation (+ CommentaryTrigger)
```

`ImportancePipeline` is the only integration code: it adds no Phase 1–3 changes and
keeps the previous post-event snapshots as the next pre-event snapshots, so the
detector compares true event boundaries without reconstruction or look-ahead.
`rules.py` is pure (facts in, scored signals out); all state lives in the detector
and is bounded: hysteresis state, one probability reference, last emission time per
cooldown category, at most one held shot, the last leader and each team's last
go-ahead goal, plus the set of processed event IDs (one per event, for duplicate
safety). No match history is rescanned; chance records are found from the newest
end of the list. The detector never mutates its inputs and copies every value it
publishes, so triggers stay valid if a caller edits a snapshot afterwards.
Triggers carry facts and caveat codes for a future AI layer but no prose; the
Phase 5 layer below turns them into text. Contract, rules and rationale: DATA_CONTRACTS.md
"Commentary triggers".

### AI commentary (Phase 5)

```text
event -> ImportancePipeline (validation, state, analytics, triggers)
             │ PipelineStep
             v
      ModeScheduler x 3   buffer events; publish on a major event, or when the
             │            interval for the current intensity has passed
             v
      CommentaryMoment    kind, priority, target length + FactSheet as of that event
             v
      LineWriter          prompt -> AzureGenerator -> Verifier ──ok──> CommentaryLine
             ^                                          │ issues
             │                    remove the false sentence, or add the missing score ──ok──> CommentaryLine
             └──────── one more draft, with feedback ───┘ still wrong -> fallback text
             v
      recording (JSONL + manifest) / live output -> playback timing -> optional speech
```

**Causality.** A moment is built inside the call that handles its last event, from
the snapshots of that event. The prompt code receives squads (`MatchBook`, taken from
the pre-kickoff state) and the `FactSheet`; it never receives match metadata, which
holds the final score, the seed and the planned added time. Tests cut a match short,
falsify that metadata, and require byte-identical prompts.

**Pacing.** Intensity (0–1) combines shots, turnovers, share of actions in the
final third, momentum and late close scores over 90 match seconds. Broadcast aims for
27 s between passages in quiet play down to 14 s at full intensity; casual 95–50 s;
analyst 200–120 s. A passage waits for a natural break (turnover, foul, substitution)
and is forced at 1.35 x the interval. Length is capped by how many facts there are.

**Prompt.** The model gets the passage, who has the ball now, a few notes (bookings, substitutions, time since the last
shot), its last four lines, and what to avoid: recent openings and overused words. Code decides what kind of
passage it is (attack, scrappy, long possession, pause, lull) and rotates how lines open. The analyst gets a question, the
statistics and only the decisive events, never the pass list. A passage with one fact asks for one short sentence.

**Pre-generated or live.** `generate` writes lines before playback, so each can start on its cue. `live` writes them while
the match runs: goals, chances and other priority 1–2 moments get fallback text if Azure needs more than 10 s, and
routine lines that took over 25 s are dropped. `playback.delivery` tells a consumer which it has.

**Quota.** The current deployment allows 10 requests and 10,000 tokens per minute.
Real-time commentary in all three modes fits; rendering faster than real time is
paced by the quota. Limits are re-read from Azure's response headers, a quarter is
kept free for priority 1–2 moments, and a 429 pauses every request for the time Azure asks.

**Failure behaviour.** Timeouts, 429 and 5xx: bounded retries with backoff. 401, 403, 404:
no further requests in that run, with a diagnosis. In every case the line is still
delivered, as fallback text marked `source: "fallback"` with the reason in `verification.failure`.

## Match website (Phase 6)

```text
backend/app/web/       bundle.py  simulator + analytics + commentary -> one match bundle (no football logic of its own)
                       server.py  standard-library server, 127.0.0.1 only: /api/teams, /api/squads, /api/match, built page
frontend/src/
├── data/              clubs (grounds), kits, emblems: plain data, one entry per club
├── match/             timeline (clock, speed), choreography (events -> positions), choices (kit suggestions), lineup (swaps, formations)
├── pixel/             drawing: font, kit patterns, player sprites, stadium scene
├── screens/           title, club choice, kit room, line-ups, match, commentary, statistics
└── audio.ts           generated sound effects
```

- Python stays the source of truth: score, statistics, estimates and commentary come from the bundle. The browser only decides what to show at time `t`.
- Positions are a pure function of match time, so pausing, jumping and replaying are consistent. Off-ball movement is an estimate and never flows back into data.
- The final score is removed from the bundle's match information. Later events are in the browser's memory, but the page shows only what has happened.
