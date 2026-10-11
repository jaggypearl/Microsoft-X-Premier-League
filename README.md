# Inside the Game

Microsoft × Premier League hackathon project: an interactive football-match experience that will turn a live event feed into match state, analytics and AI-assisted explanations.

> **Current status: Phase 2A — Event validation.** The simulator, its roster data, the JSON event contract and a production event validator exist. The Match State Engine, analytics, AI insights, API and frontend are **planned, not built** (see [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md)).

**Every match produced by this code is fictional.** Club and player names come from the official 2026/27 Premier League squad lists, but all events, statistics and results are randomly generated. Each match file says so in `metadata.data_origin = "synthetic"` and `metadata.disclaimer`.

## What it does

- Loads real 2026/27 squads for all 20 Premier League clubs from local JSON (`data/teams/`).
- Picks two different clubs at random (or the ones you choose), assigns home/away, and builds a position-aware starting XI (4-3-3 or 4-2-3-1) and a 9-player bench.
- Simulates a coherent 90-minute match with added time: kick-offs, passes, possession changes, tackles, fouls, yellow cards, shots, saves, goals, substitutions, half-time and full-time.
- Saves the complete match (metadata + ordered events) as JSON, and can replay it as a JSON Lines stream on stdout: instantly, accelerated, or in real match time.
- The same seed always reproduces the same match.
- Validates match events against the JSON contract **and** the match rules (known players, who is on the pitch, substitutions, possession, shots → goals/saves, cards, running score, periods), either for a whole match file or one event at a time from a stream, with structured error reports.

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

Tests cover the roster data, team selection, lineups, the event/match contracts, simulation invariants (every generated match is run through the production validator), reproducibility, JSON round trips, JSONL playback, the event validator (valid and corrupted matches, both modes) and both CLIs.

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
