# Inside the Game

Microsoft × Premier League hackathon project: an interactive football-match experience that will turn a live event feed into match state, analytics and AI-assisted explanations.

> **Current status: Phase 6 - 8-bit match website.** Pick two clubs, their kits and line-ups, then watch the simulated match with commentary in three modes. It runs on your own computer. Live delivery, deployment and voice playback remain planned (see [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md)).

**Every match produced by this code is fictional.** Club and player names come from the official 2026/27 Premier League squad lists, but all events, statistics and results are randomly generated. Each match file says so in `metadata.data_origin = "synthetic"` and `metadata.disclaimer`.

## What it does

- Loads real 2026/27 squads for all 20 Premier League clubs from local JSON (`data/teams/`).
- Picks two different clubs at random (or the ones you choose), assigns home/away, and builds a position-aware starting XI (4-3-3 or 4-2-3-1) and a 9-player bench.
- Simulates a coherent 90-minute match with added time: kick-offs, passes, possession changes, tackles, fouls, yellow cards, shots, saves, goals, substitutions, half-time and full-time.
- Saves the complete match (metadata + ordered events) as JSON, and can replay it as a JSON Lines stream on stdout: instantly, accelerated, or in real match time.
- The same seed always reproduces the same match.
- Validates match events against the JSON contract **and** the match rules (known players, who is on the pitch, substitutions, possession, shots → goals/saves, cards, running score, periods), either for a whole match file or one event at a time from a stream, with structured error reports.
- Rebuilds the authoritative match state (score, goals, clock and status, who is on the pitch, substitutions, yellow cards, possession, timeline) from validated events only, either from a saved match or a live JSON Lines stream.
- Decides which moments deserve commentary: scores every accepted event 0–100, consolidates related signals and emits structured, verifiable commentary triggers (no AI, no text generation).
- Shows a match in the terminal as readable text (lineups, a paced event feed with player names, final score) for development and debugging.

## The website (Phase 6)

Needs the Python setup below plus Node.js 20.19 or newer.

```powershell
npm --prefix frontend install          # once
npm --prefix frontend run build        # once, and after every change in frontend/src
python -m app.web --open               # http://127.0.0.1:8000, on this computer only
```

- **New match** simulates any two clubs in a few seconds, free and offline. Its commentary is written by fixed rules, not by AI.
- **Featured: Hull v Brentford** plays the AI-written commentary if `data/generated/commentary/demo_seed7` exists. That folder is not in Git, so a fresh clone falls back to the rule-based text.
- **Line-ups**: choose the formation (4-3-3 or 4-2-3-1), swap starters, bench and reserves. Starters swap within their own position. The suggested line-ups are drawn at random, not predictions. A rematch keeps your choice.
- **Substitutions** are made automatically from the bench you chose, 2 to 5 per team, and shown on screen as they happen.
- During the match, home information is on the left and away on the right: Stats, Line-ups or Events. Press the active one again to hide it.
- The same clubs, line-ups and **match code** always give the same match.
- Keys: `Space` play/pause, arrows 30 seconds back/forward, `N` next chance, `M` sound.
- While changing the website: keep `python -m app.web` running and use `npm --prefix frontend run dev`. Tests: `npm --prefix frontend test`.

What is real and what is not: the ball and the players named in an event follow the simulation. Everybody else's position is an estimate for the picture only. Kits are pixel versions of the real 2026/27 designs without crests, sponsors or maker's marks; goalkeeper colours marked `*` could not be confirmed (sources in `frontend/src/data/kits.ts`). Players share one build and face; they are not likenesses.

## Setup (Windows / VS Code, Python 3.11+)

```powershell
cd "C:\Coding\Premier League Project"
python -m venv .venv
.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"             # installs pydantic + pytest, and the `app` package
```

Dependencies: `pydantic` (contracts) and `pytest` (tests, dev only). The simulator makes **no network calls**.

## Usage

All commands are run from the repository root with the virtual environment active.

```powershell
# List the 20 clubs and their team IDs
python -m app.simulator teams

# Random fixture, random seed (the seed is printed and stored in the file)
python -m app.simulator simulate

# Reproducible match
python -m app.simulator simulate --seed 42

# Manual fixture for testing
python -m app.simulator simulate --home ARS --away LIV --seed 7

# Choose the output file
python -m app.simulator simulate --seed 42 --output data/generated/match_001.json

# Generate and stream events to stdout as JSON Lines (file is still saved)
python -m app.simulator simulate --seed 42 --stream

# Replay a saved match: instant (default), 60x speed, or real match time
python -m app.simulator replay data/generated/sim_BOU_ARS_42.json
python -m app.simulator replay data/generated/sim_BOU_ARS_42.json --speed 60
python -m app.simulator replay data/generated/sim_BOU_ARS_42.json --speed 1

# Pipe the stream into another program / file
python -m app.simulator replay data/generated/sim_BOU_ARS_42.json > events.jsonl
```

`stdout` carries only JSON Lines events; summaries and errors go to `stderr`, so the stream stays machine-readable.

Example summary (stderr):

```text
AFC Bournemouth 1-0 Arsenal  (SYNTHETIC, seed 42, 926 events)
  57'  GOAL BOU: Lewis Cook, assist Tyler Adams
Saved complete match to ...\data\generated\sim_BOU_ARS_42.json
```

Example stream line (one event):

```json
{"schema_version":"1.0","event_id":"sim_BOU_ARS_42_e0566","match_id":"sim_BOU_ARS_42","sequence_number":566,"period":2,"minute":56,"second":43,"team_id":"BOU","player_id":"pl_155408","coordinates":{"x":95.0,"y":27.2},"event_type":"shot","details":{"outcome":"goal","on_target":true,"blocked_by_player_id":null}}
```

Optional invented team "styles" (illustrative multipliers, **not** real-world ratings):

```powershell
python -m app.simulator simulate --seed 5 --styles my_styles.json
```

where `my_styles.json` looks like `{"ARS": {"attack": 1.1, "defence": 1.0, "passing": 1.05}}`. All clubs are neutral (1.0) by default.

## Event validation

```powershell
# Full-match mode: check a saved match file (exit code 0 = valid, 1 = issues found)
python -m app.validation check data/generated/sim_BOU_ARS_42.json
python -m app.validation check data/generated/sim_BOU_ARS_42.json --json   # full JSON report

# Incremental mode: validate a JSON Lines stream event by event.
# Accepted events are passed through to stdout; rejections are reported on stderr.
python -m app.simulator replay data/generated/sim_BOU_ARS_42.json | python -m app.validation stream --metadata data/generated/sim_BOU_ARS_42.json
python -m app.validation stream --metadata data/generated/sim_BOU_ARS_42.json --input events.jsonl
```

Example report for a match where a substituted-off player was edited back into a pass:

```text
INVALID: sim_BOU_ARS_42 - 926 events, 1 rejected, 2 issue(s)
  [rule/player_not_on_pitch] #480 sim_BOU_ARS_42_e0480 (pass): player_id: 'pl_201658' was substituted off earlier
  [rule/ball_holder_mismatch] #480 sim_BOU_ARS_42_e0480 (pass): player_id: sim_BOU_ARS_42_e0479 passed to 'pl_494928', so the next pass must be by them
```

From Python:

```python
from app.validation import EventValidator, validate_match_file

report = validate_match_file("data/generated/sim_BOU_ARS_42.json")   # full match: every issue
report.valid, report.issues

validator = EventValidator(metadata)          # incremental: one event at a time
result = validator.validate_line(jsonl_line)  # or validate_event(dict_or_model)
result.accepted, result.issues
validator.finish()                            # end-of-match checks
```

Issues say whether the problem is a `schema` error (bad JSON / contract) or a `rule` violation, with a stable code, the event ID, the field and an explanation. A rejected event is never applied; later events that depended on it may be rejected too, so the first issue is usually the root cause. Rules, codes and the rejection policy: [docs/DATA_CONTRACTS.md](docs/DATA_CONTRACTS.md#event-validation).

## Terminal match viewer (developer tool)

A readable, paced view of a match for development and debugging, so you don't have to read raw JSON. **It is not the product frontend.** It only reads data through the event contract, validates the match with the Phase 2A validator before showing it, and keeps no match state of its own: the scores it shows come from the events' own score fields.

```powershell
# Simulate a new match with the existing simulator and watch it (default speed 60x)
python -m app.viewer live
python -m app.viewer live --speed 60
python -m app.viewer live --seed 42 --home ARS --away LIV --speed 120
python -m app.viewer live --seed 42 --save            # also save data/generated/<match_id>.json

# Replay a saved match file (default speed 0 = instant)
python -m app.viewer replay data/generated/sim_BOU_ARS_42.json --speed 120
python -m app.viewer replay data/generated/sim_BOU_ARS_42.json --speed 0

# Only goals, shots, saves, cards, substitutions, kick-offs, half-time and full-time
python -m app.viewer replay data/generated/sim_BOU_ARS_42.json --important-only

# Detailed mode: pitch coordinates, event IDs, sequence numbers, running score, related events
python -m app.viewer replay data/generated/sim_BOU_ARS_42.json --detailed

python -m app.viewer --help
python -m app.viewer replay --help
```

| Option | Meaning |
|---|---|
| `--speed N` | `0` = instant, `1` = real match time, `N` = N times faster. Delays come from the gaps between event timestamps; the half-time break is skipped. Defaults: `live` 60, `replay` 0. |
| `--detailed` | Adds coordinates, event ID, sequence number, the score after each event and related event IDs. |
| `--important-only` | Fixed event-type filter (not an AI importance detector). Passes, possession changes, tackles and fouls are hidden. |
| `--color auto\|always\|never` | Colour only in a real terminal by default; `NO_COLOR` is respected. Output stays readable without colour. |
| `--force` | Show a match even if validation fails. Rejected events are marked `!!!` with the validator's issue below. |
| `--no-validate` | Skip the validator (the JSON contract is still enforced when loading). |
| `--home`, `--away`, `--seed`, `--save` | `live` only: same meaning as for the simulator. |

Example (compact mode, abridged):

```text
================================================================================
 INSIDE THE GAME · Developer Match Viewer
 SYNTHETIC MATCH — fictional events, not real match data
================================================================================
 Match ID    : sim_BOU_ARS_42
 Fixture     : AFC Bournemouth (home) vs Arsenal (away)
 Competition : Premier League (synthetic fixture) · 2026/27
 Seed        : 42   (simulator 1.0.0, rosters 2026-27.2026-10-10)
 Kick-off    : Arsenal

 AFC Bournemouth (home) · 4-2-3-1        Arsenal (away) · 4-2-3-1
 Starting XI                             Starting XI
   20 GK  Michele Di Gregorio              13 GK  Kepa Arrizabalaga
   ...                                     ...
 Substitutes                             Substitutes
    1 GK  Djordje Petrovic                  1 GK  David Raya
   ...                                     ...
================================================================================
=== 1H 00:00 | KICK-OFF   | Arsenal     | Max Dowman
    1H 00:02 | PASS       | Arsenal     | Max Dowman → Mikel Merino
    1H 00:25 | SHOT       | Arsenal     | Eberechi Eze | Off target
    1H 00:43 | POSSESSION | Bournemouth | Michele Di Gregorio | Won from Arsenal (goal kick)
    1H 12:27 | SAVE       | Bournemouth | Michele Di Gregorio | Caught shot from Eberechi Eze
[Y] 1H 16:06 | YELLOW     | Arsenal     | Declan Rice | for foul
=== 1H 46:11 | HALF-TIME  | BOU 0–0 ARS | +1 min added time
<-> 2H 45:00 | SUB        | Arsenal     | Eberechi Eze OFF → Martin Ødegaard ON
=== 2H 45:00 | 2ND HALF   | Bournemouth | Ben Gannon-Doak
*** 2H 56:44 | GOAL!      | Bournemouth | Lewis Cook | Assisted by Tyler Adams | Score: BOU 1–0 ARS
=== 2H 97:00 | FULL-TIME  | BOU 1–0 ARS | +7 min added time
================================================================================
 FINAL SCORE: AFC Bournemouth 1–0 Arsenal
   2H 56:44  Lewis Cook (BOU, assist Tyler Adams)
 Events shown: 926 of 926
================================================================================
```

The clock is `period + elapsed mm:ss` (`1H 46:11` is first-half added time). Line markers: `===` period markers, `***` goals, `<->` substitutions, `[Y]` yellow cards, `!!!` events rejected by the validator.

Detailed mode adds a line under each event, plus coordinates (0–100, in the acting team's frame: x=100 is the opponent's goal line):

```text
    1H 27:18 | POSSESSION | Bournemouth | Max Aarons | Won from Arsenal (interception) | (19.8, 77.4)
      seq 282 · sim_BOU_ARS_42_e0282 · score BOU 0–0 ARS · related sim_BOU_ARS_42_e0281
```

If a file fails validation, the viewer prints the issues to stderr and does not show the match (exit code 1):

```text
WARNING: match sim_BOU_ARS_42 is INVALID - validation found issues.
  926 events checked, 1 rejected, 1 issue(s):
  [rule/unknown_player] #5 sim_BOU_ARS_42_e0005 (pass): player_id: 'pl_nobody' is not in either team's match squad
  Not shown. Use --force to view it anyway with rejected events marked.
```

Exit codes: `0` shown, `1` the match failed validation (even if shown with `--force`), `2` could not run (missing file, bad arguments). Viewer limitations: `--force` cannot show events too malformed to parse (they are counted and skipped) or a file whose metadata is invalid; the half-time break is not paused; very long names are cut in the side-by-side lineup.

## Match State Engine

Rebuilds the **authoritative state** of a match from its metadata (teams, lineups) plus the events the validator accepts. It never reads the simulator's internal state, so any producer that follows the event contract can drive it. Rejected events are never applied; an exact re-delivery of an already-applied event is ignored.

```powershell
# Rebuild a saved match and print a summary (stdout); counts/rejections go to stderr
python -m app.state replay data/generated/sim_BOU_ARS_42.json

# The state part-way through: after event #300
python -m app.state replay data/generated/sim_BOU_ARS_42.json --until 300

# The full state as JSON (scoreboard, teams, players, cards, subs, possession, timeline)
python -m app.state replay data/generated/sim_BOU_ARS_42.json --json > state.json

# Build the state event by event from a JSON Lines stream
python -m app.simulator replay data/generated/sim_BOU_ARS_42.json | python -m app.state stream --metadata data/generated/sim_BOU_ARS_42.json
```

Example summary (abridged):

```text
MATCH STATE  sim_BOU_ARS_42  (SYNTHETIC - fictional events, not real match data)
  AFC Bournemouth 1-0 Arsenal
  Status: Full time · clock 2H 97:00 · 926 events applied (last #926 sim_BOU_ARS_42_e0926)
  Goals:
    2H 56:44  Lewis Cook (BOU, assist Tyler Adams)  1-0
  Yellow cards: BOU 0, ARS 2
    1H 16:06  Declan Rice (ARS)
    2H 68:02  Mikel Merino (ARS)
  Substitutions: BOU 3/5, ARS 5/5
    2H 45:00  BOU: Marcus Tavernier OFF -> Juanlu Sánchez ON
    ...
  On the pitch (BOU): Michele Di Gregorio, António Silva, ...
  Possession: none (ball not in play)
```

From Python:

```python
from app.state import MatchIngestor, replay_match_file

result = replay_match_file("data/generated/sim_BOU_ARS_42.json")   # whole match
result.state.score, result.state.status, result.rejected, result.clean

ingestor = MatchIngestor(metadata)            # live: one event at a time
outcome = ingestor.ingest_line(jsonl_line)    # outcome.status: "applied" | "duplicate" | "rejected"
ingestor.live_snapshot()                      # cheap copy of the current state, no timeline (LiveMatchState)
ingestor.snapshot()                           # complete copy, timeline included (MatchState)
ingestor.finish()                             # end-of-match checks
```

`MatchIngestor` is the supported entry point: it validates every event, and everything it returns is a copy, so editing a snapshot can never change the authoritative state. The low-level `MatchStateEngine` (in `app.state.engine`) assumes events are already validated.

Exit codes: `0` every event applied and end-of-match checks passed, `1` some events were rejected (the state still reflects every accepted event), `2` could not run. The ball holder is only filled in when an event names who has the ball (otherwise `null`), and ball coordinates stay in the acting team's frame. Field-by-field contract: [docs/DATA_CONTRACTS.md](docs/DATA_CONTRACTS.md#match-state).

## Basic analytics (Phase 3A)

Rebuild team and player statistics from accepted events and authoritative live
snapshots. Analytics never reads simulator internals or changes match state.

```powershell
python -m app.analytics replay data/generated/sim_BOU_ARS_42.json
python -m app.analytics replay data/generated/sim_BOU_ARS_42.json --json
python -m app.analytics replay data/generated/sim_BOU_ARS_42.json --until 300
python -m app.analytics replay --help
python -m pytest backend/tests/test_analytics.py
```

The match file must already exist; create it with `python -m app.simulator simulate
--seed 42` if needed. `--until` includes that sequence number, matching the state
CLI; `--until 0` shows initial statistics. Full replay runs end-of-match checks;
partial replay does not. Exit codes: `0` clean, `1` validation issues (accepted
events still produce statistics), `2` unable to run. Diagnostics go to stderr;
`--json` writes only the analytics snapshot to stdout.

Statistics include goals, recorded assists, shots/on-target/off-target/blocked,
shot conversion, pass attempts/completions/accuracy, tackle attempts, fouls,
saves, yellow cards, substitutions and player participation. Blocked shots are
separate from off-target shots. Goal/save follow-ups never add shots; saves count
only from save events. Rates are `100 * successes / attempts`, rounded to two
decimals, or zero with no attempts.

**Possession is a clock-based estimate, not official possession.** Between accepted
events within a period, elapsed seconds belong to the previous authoritative
possession team. Added time counts; halftime and period resets do not. Unmeasured
stoppages and loose-ball time remain assigned to the last known owner. No measured
interval means `null`, not 50–50. Details: [analytics contract](docs/DATA_CONTRACTS.md#basic-analytics-phase-3a).

Incremental use (metadata and incoming events come from the existing contract):

```python
from app.state import MatchIngestor
from app.analytics import AnalyticsEngine, replay_match_file

ingestor = MatchIngestor(metadata)
analytics = AnalyticsEngine(ingestor.live_snapshot())  # attach before kickoff
for event in events:
    result = ingestor.ingest_event(event)  # or ingest_line(jsonl_line)
    if result.status == "applied":
        analytics.consume(result, ingestor.live_snapshot())
    # Handle result.issues when rejected; duplicates need no analytics update.
end_issues = ingestor.finish()
snapshot = analytics.snapshot()  # detached copy, no timeline

replay = replay_match_file("data/generated/sim_BOU_ARS_42.json")
replay.analytics, replay.clean, replay.rejected, replay.end_issues
```

Snapshots include both squads, with unused bench players marked as not started/not
entered. Momentum and win probability are not implemented.

## Chance creation and big chances (Phase 3B)

The same `python -m app.analytics replay` commands (text, `--json`, `--until`)
now also report, per team and player:

- **Key passes** — a completed pass directly creating a shot that did **not**
  score. "Directly" means the shooter is the pass recipient and nothing but a
  lost tackle on them happened in between (validated events, contiguous sequence
  numbers). Fouls/free kicks, regains, rebounds and saves break the link.
- **Chances created** = key passes + recorded assists (assists are never
  inferred; unassisted goals credit nobody).
- **Big chances**, scored, missed and created — a **simulated location heuristic**
  (within 11 m of goal and at least 30° of goal mouth on an assumed 105 × 68 m
  pitch), never using whether the shot scored. Not an official Premier League/Opta
  statistic.

```powershell
python -m app.analytics replay data/generated/sim_BOU_ARS_42.json          # adds a "Chance creation" section
python -m app.analytics replay data/generated/sim_BOU_ARS_42.json --json   # adds counters + a "chances" list
python -m pytest backend/tests/test_chance_creation.py
```

Every shot gets a traceable record in `snapshot.chances`: shot/goal/pass event
IDs, creator, `creation` (`key_pass`, `assist`, `none`, `unknown`,
`awaiting_goal_event`), `creator_basis` (`linked_pass` or
`recorded_assist_only`), distance, angle and big-chance status. If a missing or
rejected event breaks a chain, the creator is `unknown` and counted in the team's
`shots_creator_unknown` instead of being guessed. Body part, set-piece/penalty
context, pass type, pressure, keeper position and attacking sequences are not in
the event contract and are listed as unavailable. Full definitions and the
geometry: [chance contract](docs/DATA_CONTRACTS.md#chance-creation-and-big-chances-phase-3b).

## Expected goals and expected assists (Phase 3C)

**Heuristic estimates, not official Premier League/Opta xG/xA, and not trained or
calibrated on any data.** Every shot with a location gets

```text
xG = 1 / (1 + e^-z),   z = -1.75 - 0.10 * distance_m + 2.0 * goal_angle_radians
```

(geometry shared with big chances: assumed 105 x 68 m pitch, 7.32 m goal). The
shot's result is never used, so a goal does not get xG = 1. A shot's xG is
credited as **xA** to the player whose *verified completed pass* created it (the
Phase 3B link, `linked_pass_event_id`), whether or not the shot scores and whether
or not an assist was recorded. Recorded assists without a linked pass (the
simulator's direct-free-kick assists) and unknown creators get no xA. Missing locations give `null` (unavailable) and are counted, never treated
as 0.

```powershell
python -m app.analytics replay data/generated/sim_BOU_ARS_42.json             # adds "Expected metrics (heuristic)"
python -m app.analytics replay data/generated/sim_BOU_ARS_42.json --json      # unrounded xg/xa per team, player and shot
python -m app.analytics replay data/generated/sim_BOU_ARS_42.json --until 300 # only shots processed so far
python -m pytest backend/tests/test_expected_metrics.py
```

The text output shows team xG and xA, eligible/unavailable shots, xG per shot,
match xG and the top players by xG + xA (rounded to two decimals for display
only). Formula, coefficients, reference shots, attribution table and limitations:
[xG/xA contract](docs/DATA_CONTRACTS.md#expected-goals-and-expected-assists-phase-3c).

## Rosters

```powershell
python -m app.rosters.verify          # check the roster data (run any time)
python -m app.rosters.fetch_sources   # (network) re-download official source snapshots
python -m app.rosters.build           # (offline) rebuild data/teams/*.json from the snapshots
```

Rosters are built from official Premier League sources, saved as snapshots in `data/sources/premier_league_2026_27/`. See [docs/DATA_CONTRACTS.md](docs/DATA_CONTRACTS.md#roster-files) for how they were combined and which players are excluded and why. To refresh rosters later, run `fetch_sources` then `build` — no simulation code changes are needed.

## Tests

```powershell
python -m pytest
```

Tests cover the roster data, team selection, lineups, the event/match contracts, simulation invariants (every generated match is run through the production validator), reproducibility, JSON round trips, JSONL playback, the event validator (valid and corrupted matches, both modes), the Match State Engine (every sample match replayed and checked against its metadata, self-consistency after every event, rejections, duplicates), the terminal viewer, basic analytics (hand-authored cases and 30 generated seeds, aggregate counts, possession intervals, snapshot isolation and replay equivalence), chance creation and big chances (hand-authored match plus 30 generated seeds checked against an independent link oracle), heuristic xG/xA (model properties, numeric edge cases, attribution rules, 30 generated seeds), momentum and win probability, importance detection (scripted matches with known answers plus 30 generated seeds), AI commentary (scheduling, causality, fact checks, retries, quota pacing, cache, playback; always offline), and all CLIs.

If the project `.venv` has no packages yet, run `pip install -e ".[dev]"` inside it first (or use any Python 3.11+ that has pydantic and pytest).

## Project layout

```text
AGENTS.md                      agent/contributor guardrails
README.md
pyproject.toml                 dependencies, package + pytest config
docs/                          architecture, decisions, data contracts, build plan
backend/app/
  paths.py                     repository paths
  models/                      Pydantic contracts: roster.py, events.py, match.py
  rosters/                     clubs list, loader, verify, fetch_sources (network), build (offline)
  simulator/                   config, team_selection, lineups, state, engine, output, cli
  validation/                  event validator: issues, context, rules, validator, cli
  state/                       Match State Engine: models, engine, checks, ingestion, cli
  viewer/                      developer terminal viewer: formatting, playback, cli
  analytics/                   statistics, chance creation, xG/xA, momentum, win probability: models, statistics, chance_creation, big_chances, geometry, expected_metrics, momentum, win_probability, engine, replay, cli
  importance/                  Phase 4 commentary triggers: models, rules, detector, replay, cli
  commentary/                  Phase 5 AI commentary: facts, scheduler, prompts, Azure client, verification, live, speech, cli
backend/tests/                 pytest suite (invariants.py wraps the validator for simulator tests)
data/teams/                    20 club roster files + manifest.json
data/sources/premier_league_2026_27/   official source snapshots + manual_overrides.json
data/generated/                simulator output (git-ignored)
```

## V1 limitations (honest list)

- Probabilities in `backend/app/simulator/config.py` are **invented and illustrative**, tuned only so matches look broadly plausible (~2.6 goals, ~21 shots, ~20 fouls, ~3 yellow cards per match on average). They are not fitted to real data.
- No red cards, second yellows, penalties, corners, offsides, own goals, injuries, or set-piece routines. Fouls are always committed by the team without the ball.
- A booked player is never booked again (avoids needing sending-offs). Goalkeepers are never substituted.
- Player choice is random within position slots, weighted toward 25-man-squad players; it does not predict real line-ups or reflect player quality.
- Positions are coarse (GK/DEF/MID/FWD); there is no formation shape on the pitch, so coordinates are plausible but not tactically modelled.
- Possession recoveries by the attacking team after a block/parry are not emitted as events (possession did not change).
- The half-time interval is not paused during real-time playback.
- Some registered players are excluded for lack of verified data (see the data contract doc).
- The validator checks the total substitution limit but not the Premier League "three in-play windows" rule, and only range-checks coordinates.
- Chance analytics: big chances use location only (no body part, set piece, pressure or keeper position) and an assumed pitch size; the simulator converts big chances far less often than real football; ~2 % of simulated assists are on direct free-kick goals (a simulator quirk); they count as assists but are flagged `recorded_assist_only` and have no linked pass event.
- xG/xA are an uncalibrated, location-only heuristic (no body part, set piece, pressure or keeper position). Simulated goals do not follow location the way the model does, so match xG and the score can diverge for reasons that say nothing about real football.


## Momentum and win probability (Phase 3D)

Analytics JSON schema 1.3 includes `momentum` (recent attacking pressure, not a
probability) and `win_probability` (equal-strength, heuristic, uncalibrated).
Earlier statistics and CLI sections remain available.

```powershell
python -m app.simulator simulate --seed 42 --output data/generated/phase3d_42.json
python -m app.analytics replay data/generated/phase3d_42.json
python -m app.analytics replay data/generated/phase3d_42.json --json
python -m app.analytics replay data/generated/phase3d_42.json --until 300
python -m pytest -q
```

Momentum uses a five-minute linear-decay window with weighted shots, forward
attacking-third passes and won tackles. Score = 100*(home-away)/(home+away+5).
It resets at second-half kickoff; end markers preserve decayed recent pressure.
Win probabilities enumerate independent Poisson remaining goals at an assumed
1.35 goals per team per 90 minutes. They use score/clock/status, never future
results or the simulator's planned added time. A live one-minute remaining-time
floor avoids certainty before full-time; probabilities plateau after 89 minutes
unless the score changes. Full-time resolves exactly to the actual result.

See [the formulas and JSON contract](docs/DATA_CONTRACTS.md#momentum-and-win-probability-phase-3d)
for weights, decay, timing assumptions and numerical error bounds. These are
illustrative models, not official statistics or calibrated forecasts. Incremental
users keep using the existing `AnalyticsEngine.consume` / `snapshot` interface.
Phase 4 (below) consumes these fields.

## Importance detection and commentary triggers (Phase 4)

Decides which accepted events and match-state changes deserve attention from a
future AI commentary layer. **It writes no commentary and calls no AI**: every
decision is a documented rule, and every trigger is structured, verifiable facts.

```powershell
python -m app.importance replay data/generated/sim_BOU_ARS_42.json                       # emitted triggers + medium evaluations
python -m app.importance replay data/generated/sim_BOU_ARS_42.json --important-only      # emitted triggers only
python -m app.importance replay data/generated/sim_BOU_ARS_42.json --include-suppressed  # + cooldown, held and low evaluations
python -m app.importance replay data/generated/sim_BOU_ARS_42.json --json                # JSON report (triggers + selected evaluations)
python -m app.importance replay data/generated/sim_BOU_ARS_42.json --until 600           # only events up to sequence 600
python -m pytest backend/tests/test_importance.py
```

How it works, in short:

- Every accepted event is compared using the state and analytics snapshots taken
  **immediately before and after it**; rejected or duplicate deliveries never count.
- Each event gets an importance score from 0 to 100: **low** < 25, **medium** 25–49,
  **high** 50–74, **critical** ≥ 75. High and critical become triggers.
- Goals are always high or critical (equaliser, go-ahead goal, lead change, late
  goals, "potential" winner); big or high-xG chances, momentum shifts (with
  hysteresis), win-probability drift, cards, substitutions and kick-off / half-time /
  full time are scored too. Routine passes score 0.
- When one event has several reasons, its score is the **largest** one, not the sum,
  so a goal and the probability swing it causes are one trigger. A saved shot and
  its save are one trigger; a shot and its goal are one goal trigger.
- Momentum and probability alerts have cooldowns (300 s / 600 s of match clock);
  goals and full time always get through.

Example (text, abridged):

```text
EMIT 2H 56:44 #567  goal                  CRITICAL  75  GOAL BOU: Lewis Cook, assist Tyler Adams -> 1-0
     reasons: goal +55, opening_goal +0, go_ahead_goal +20, win_probability_swing +0, low_xg_goal +0 | also: shot_attempt, chance_quality_xg
     score 0-0 -> 1-0
     xG 0.04 | not a big chance | 16.4 m, 8.6 deg | goal
     win prob H/D/A 26.7/46.5/26.7% -> 73.3/20.8/5.9% (TVD 0.466)
---- 2H 68:02 #664  discipline            MEDIUM    30  Yellow card ARS: Mikel Merino
     reasons: yellow_card +30
```

From Python (incremental):

```python
from app.importance import ImportancePipeline

pipeline = ImportancePipeline(metadata)          # MatchIngestor -> AnalyticsEngine -> ImportanceDetector
for line in jsonl_stream:
    step = pipeline.ingest_line(line)            # step.ingest.status: applied / duplicate / rejected
    if step.detection:
        for trigger in step.detection.triggers:  # CommentaryTrigger (Pydantic, trigger schema 1.0)
            trigger.category, trigger.importance_score, trigger.supporting_facts
finish = pipeline.finish()                       # end-of-match checks + flush
```

On generated matches there are about 10 triggers per match. Weights and thresholds
are hand-chosen and illustrative (all in `ImportanceConfig`); scores are rankings,
not probabilities, and xG, momentum and win probability remain heuristic estimates
(each trigger lists `caveats`). Full replay is about 2× slower than the analytics
replay because the pipeline takes an analytics snapshot after every event; this does
not matter for live processing (see `docs/BUILD_PLAN.md`). Contract, scoring table,
cooldowns and guidance for the future commentary agent:
[commentary-trigger contract](docs/DATA_CONTRACTS.md#commentary-triggers-phase-4).

## AI commentary (Phase 5)

Near-continuous commentary written by the Azure OpenAI deployment and checked against
the match before it is shown. Three modes describe the same events: **broadcast**
(play-by-play), **analyst** (evidence and meaning) and **casual** (plain language).

### Azure setup

```powershell
pip install -e ".[dev]"          # installs the openai package too
Copy-Item .env.example .env       # only if you have no .env yet
# Put the endpoint, key and deployment name in .env. It is git-ignored: never commit it.
python -m app.commentary check    # one small real request; explains any problem
```

### Commands

```powershell
# Write commentary for minutes 50-62 of a reproducible match and save it
python -m app.commentary generate --seed 42 --from-minute 50 --to-minute 62

# All three modes for a saved match (a full match takes a long time at 10 requests per minute)
python -m app.commentary generate data/generated/sim_BOU_ARS_42.json --modes broadcast analyst casual

# Only selected stretches; and what a run would cost, without sending anything
python -m app.commentary generate --seed 7 --windows 0-4 88-96
python -m app.commentary generate --seed 7 --modes broadcast analyst casual --estimate

# Apply the current fact check to a saved recording again (free, no Azure requests)
python -m app.commentary recheck data/generated/commentary/full_azure_seed7 --seed 7 --output data/generated/commentary/demo_seed7

# JSON Schema of the output, for the frontend
python -m app.commentary schema

# Play a match in real time, writing commentary as events arrive
python -m app.commentary live --seed 42 --from-minute 54 --to-minute 58

# No Azure: deterministic fallback text
python -m app.commentary generate --seed 42 --offline

# Print a saved recording again (free), optionally paced
python -m app.commentary replay data/generated/commentary/sim_BOU_ARS_42/broadcast.jsonl --speed 1

# Scheduler measurements over 20 matches, without Azure
python -m app.commentary evaluate --matches 20

# Optional voice: needs your own Azure Speech resource (AZURE_SPEECH_KEY, AZURE_SPEECH_REGION in .env)
python -m app.commentary speak data/generated/commentary/sim_BOU_ARS_42/broadcast.jsonl --limit 5
```

Recordings, `manifest.json` (teams and timetable) and `report.json` (timing, checks, token use, estimated cost) go to
`data/generated/commentary/<match_id>/`. Model replies are cached in
`data/generated/commentary/cache/`, so repeating a command costs nothing; use
`--no-cache` for fresh wording. Every line says whether it came from Azure or the fallback.

### Limits to know about

- The fact check is pattern-based: it blocks the usual inventions but cannot understand every sentence.
- The feed has no technique, shot placement, left/right, crowd or injuries, so commentary may not mention them.
- The deployment's quota covers real-time play in three modes, not a full match rendered at speed.
- Speech output has only been tested against a fake server.
