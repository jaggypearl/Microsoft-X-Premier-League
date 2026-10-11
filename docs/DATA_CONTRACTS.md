# Data Contracts

Status: **implemented, schema version 1.0** for roster files, match events and complete match documents, plus the **event validation** rules and error format (Phase 2A). The Pydantic models in `backend/app/models/` are the executable definition; this document explains them. If they disagree, the code describes current behaviour — please fix whichever is wrong and record it in `docs/DECISIONS.md`.

Contents: [General conventions](#general-conventions) · [Roster files](#roster-files) · [Match events](#match-events) · [Complete match document](#complete-match-document) · [JSON Lines stream](#json-lines-stream) · [Event validation](#event-validation) · [Compatibility policy](#compatibility-policy)

---

## General conventions

- Encoding: UTF-8 JSON. Unknown fields are **rejected** (`extra="forbid"`) to catch contract drift.
- `null` vs absent: every field in an envelope is always present. `null` means "not applicable / not known"; values are never invented to fill a gap.
- IDs:
  - `team_id`: official Premier League three-letter abbreviation, e.g. `ARS`, `BHA`, `NFO`.
  - `player_id`: `pl_<Premier League player ID>`, e.g. `pl_154561`. Stable across clubs and seasons because it comes from the PL data platform.
  - `match_id`: `sim_<HOME>_<AWAY>_<seed>` unless overridden, e.g. `sim_BOU_ARS_42`. The same seed + teams reproduce the same match, so they intentionally share the ID.
  - `event_id`: `<match_id>_e<sequence, 4 digits>`, e.g. `sim_BOU_ARS_42_e0566`.

---

## Roster files

Location: `data/teams/<club_slug>.json` (20 files) plus `data/teams/manifest.json`. Models: `backend/app/models/roster.py`.

### Sources (retrieved 2026-10-10, snapshots in `data/sources/premier_league_2026_27/`)

| Source | Used for |
|---|---|
| [PL: See all the 2026/27 Premier League squad lists](https://www.premierleague.com/en/news/4706139/see-all-the-202627-premier-league-squad-lists) (3 Sep 2026) | Who is registered (25-man squad / Under-21 list), legal name, home-grown flag, "(Loan)" annotation |
| [PL: All 20 clubs' squad numbers for 2026/27](https://www.premierleague.com/en/news/4725682/all-20-premier-league-clubs-squad-numbers-for-202627-season) (22 Sep 2026) | Verified shirt numbers |
| Premier League data API (backs [premierleague.com/en/players](https://www.premierleague.com/en/players) and club squad pages): `…/api/v1/competitions/8/seasons/2026/teams`, `…/api/v2/…/teams/{id}/squad`, `…/api/v1/…/seasons/2026/players` | Club list/IDs, player **positions**, PL player IDs, display names |

The API is official but undocumented and unauthenticated; it may change without notice. All data is first-party Premier League — no secondary source was needed.

### How players were included (see `backend/app/rosters/build.py`)

1. Each API player is matched to an official squad-list entry by name (accent-insensitive token matching, strictest pass first; a match is accepted only if exactly one entry qualifies). Two ambiguous cases are resolved in `manual_overrides.json`, each with cited evidence.
2. **25-man squad players** are included when a verified position exists.
3. **Under-21 players** are included only when *first-team relevant*: listed by the club squad endpoint **or** given a number in the squad-numbers article.
4. Shirt number comes from the numbers article when available (`shirt_number_source: "squad_numbers_article"`), otherwise from the PL API (`"pl_api"`), otherwise `null`.
5. Everything not included is listed in the file's `excluded` array with a reason.

Result: **591 players** (456 from 25-man squads, 135 first-team-relevant Under-21s), all traceable to an official squad list and a PL player ID.

### Known gaps (not fabricated — excluded or flagged)

- Five 25-man-squad players have **no record in any PL API endpoint**, so no verified position: Fraser Barnsley (EVE), Michael Allen and Terrell Works (FUL), Isaac Mabaya (LIV), Jacob Knightbridge (TOT). They are in `excluded`.
- Eight players marked **"(Loan)"** on the official squad list are kept but `available_for_selection: false`, because the article never defines the annotation and we cannot tell whether they are currently at the club: Ethan Nwaneri (ARS), Triston Rowe and Bradley Burrowes (AVL), Amario Cozier-Duberry and James Beadle (BHA), Morato and Zach Abbott (NFO), Mikey Moore (TOT).
- Two included players have no verified shirt number (`null`): James Beadle (BHA), Mateo Joseph (LEE). 34 numbers come from the PL API rather than the article.
- 13 players listed by the API club squad endpoint are **not** on the official squad lists (e.g. Richarlison at TOT) and are excluded.
- Around 980 other registered Under-21 players are excluded as not first-team relevant or lacking a position.

### `TeamRoster` (one club file)

| Field | Type | Notes |
|---|---|---|
| `schema_version` | `"1.0"` | |
| `roster_version` | string | `2026-27.<retrieval date>`, e.g. `2026-27.2026-10-10`; also in `manifest.json` |
| `season` | string | `"2026/27"` |
| `club` | object | `team_id`, `name`, `short_name`, `file_slug`, `pl_team_id`, `stadium`, `city` |
| `players` | `Player[]` | see below |
| `excluded` | object[] | `name`, `source`, `reason` |
| `sources` | object[] | `title`, `url`, `retrieved_at`, `used_for` |

`Player`: `player_id`, `pl_player_id`, `team_id`, `display_name` (e.g. "Gabriel Magalhães"), `full_name` (legal, first-last), `registered_name` (exactly as on the squad list), `shirt_number` (1–99 or null), `shirt_number_source`, `position` (`GK`/`DEF`/`MID`/`FWD`, mapped from the PL API's Goalkeeper/Defender/Midfielder/Forward), `position_source` (`pl_api`), `registration` (`squad_25` or `u21`), `home_grown`, `on_loan_at_club` (PL API flag: on loan *at* this club), `available_for_selection`, `notes`.

### Roster invariants (checked by `python -m app.rosters.verify` and the tests)

Exactly 20 unique clubs matching the expected list; manifest and files agree; player IDs unique across all clubs; every player's `team_id` equals the club; no placeholder-looking names; every `registered_name` appears in the official squad-list snapshot and every `pl_player_id` in the API snapshot; shirt numbers unique within a club; each club can field at least one supported formation with ≥14 selectable players.

---

## Match events

Models: `backend/app/models/events.py`. One event = common envelope + typed `details` chosen by `event_type`.

### Envelope

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `"1.0"` | |
| `event_id` | string | unique within the match |
| `match_id` | string | |
| `sequence_number` | int ≥ 1 | **authoritative order**; contiguous 1..N |
| `period` | 1 or 2 | |
| `minute`, `second` | int | elapsed match clock (see below) |
| `event_type` | string | one of the 13 types below |
| `team_id` | string or null | acting team (null only where stated) |
| `player_id` | string or null | acting player (null only where stated) |
| `coordinates` | `{x, y}` or null | event location (see pitch convention) |
| `details` | object | event-specific, typed |

**Clock vs order.** `minute`/`second` are elapsed match time: period 1 starts at 0:00, period 2 at 45:00. First-half added time stays in period 1 (e.g. "45+2" is `period: 1, minute: 47`). Several events can share a clock time (e.g. a goal and two later substitutions); `sequence_number` breaks ties. Ordering invariant: `(period, minute, second)` never decreases in sequence order. Display minute (football convention) = `minute + 1`.

**Pitch convention.** `x` and `y` are 0–100. Coordinates are in the frame of the event's `team_id`: `x = 0` is that team's own goal line, `x = 100` the opponent's goal line, `y = 50` is the middle of the pitch width. Because each team's frame always attacks towards x=100, no half-time direction switch is needed; to place an event in the opponent's frame use `(100 − x, 100 − y)`. Units are percentages of pitch length/width, not metres.

### Event types and details

| `event_type` | team / player | `details` |
|---|---|---|
| `kickoff` | team kicking off / taker | `{}` |
| `second_half_kickoff` | team kicking off / taker | `{}` |
| `pass` | passer's team / passer | `outcome` (`complete`/`incomplete`), `recipient_id` (teammate; **null when incomplete**), `end_coordinates` |
| `possession_change` | **gaining** team / player now on the ball | `gaining_team_id` (= `team_id`), `losing_team_id`, `cause`, `related_event_id` |
| `tackle` | tackler's team / tackler | `tackled_player_id`, `outcome` (`won`/`lost`) |
| `foul` | offender's team / offender | `fouled_player_id` |
| `shot` | shooter's team / shooter; `coordinates` required | `outcome` (`goal`/`saved`/`missed`/`blocked`), `on_target`, `blocked_by_player_id` |
| `save` | goalkeeper's team / goalkeeper | `shot_event_id`, `shooter_id`, `result` (`caught`/`parried`) |
| `goal` | scoring team / scorer | `shot_event_id`, `scorer_id` (= `player_id`), `assist_player_id` (or null), `scoring_team_id` (= `team_id`), `score_after` `{home, away}` |
| `yellow_card` | booked player's team / player | `card_type` (`yellow`), `reason` (`foul`), `related_event_id` (the foul) |
| `substitution` | team / **null** | `player_in_id`, `player_out_id` |
| `halftime` | **null / null** | `score`, `added_time_minutes` |
| `full_time` | **null / null** | `score` (final), `added_time_minutes` |

`possession_change.cause`: `interception`, `out_of_play` (throw-in), `tackle`, `goalkeeper_save`, `goal_kick`, `loose_ball` (after a block or parry), `kickoff_after_goal`.

**Shots.** Each attempt produces exactly **one** `shot` event. "Shot on target" is `details.on_target = true` (true exactly for `goal` and `saved`) rather than a separate event type, so shots can never be double-counted. A `goal` or `save` event always *immediately follows* its shot and references it via `shot_event_id`.

### Validation rules in the contract (rejected at parse time)

Unknown event types/fields; coordinates outside 0–100; `second` ≥ 60; period 2 with `minute < 45`; missing `team_id`/`player_id` where required, or present where it must be null; complete pass without recipient (or incomplete pass with one); shot without coordinates, `on_target` inconsistent with `outcome`, `blocked_by_player_id` on a non-blocked shot; goal where `scorer_id ≠ player_id`, `scoring_team_id ≠ team_id`, or the scorer assists themselves; possession change where `gaining_team_id ≠ team_id`; substitution with the same player in and out.

### Example (from `sim_BOU_ARS_42`)

```json
{"schema_version":"1.0","event_id":"sim_BOU_ARS_42_e0567","match_id":"sim_BOU_ARS_42","sequence_number":567,"period":2,"minute":56,"second":44,"team_id":"BOU","player_id":"pl_155408","coordinates":{"x":95.0,"y":27.2},"event_type":"goal","details":{"shot_event_id":"sim_BOU_ARS_42_e0566","scorer_id":"pl_155408","assist_player_id":"pl_200785","scoring_team_id":"BOU","score_after":{"home":1,"away":0}}}
```

---

## Complete match document

Models: `backend/app/models/match.py`. File: `data/generated/<match_id>.json` (or `--output`).

```text
{
  "schema_version": "1.0",
  "event_schema_version": "1.0",
  "metadata": {
    "match_id", "season", "competition",
    "data_origin": "synthetic", "disclaimer",
    "roster_version",
    "home_team": TeamSheet, "away_team": TeamSheet,
    "kickoff_team_id",
    "simulation": { "seed", "simulator_version", "home_advantage", "team_styles",
                    "max_substitutions", "team_selection": "random" | "manual" },
    "added_time": { "first_half_minutes", "second_half_minutes" },
    "final_score": { "home", "away" }
  },
  "events": [ MatchEvent, ... ]   // sequence order
}
```

`TeamSheet`: `team_id`, `name`, `short_name`, `formation` (`4-3-3` or `4-2-3-1`), `starting_xi` (exactly 11 `LineupPlayer`, exactly one GK), `bench` (≤ 9). `LineupPlayer`: `player_id`, `display_name`, `shirt_number`, `position`.

`team_styles` holds only invented multipliers (`attack`, `defence`, `passing`, each 0.5–1.5, neutral 1.0) for the two clubs, if any were supplied.

**Document-level checks** (run on every load): home ≠ away; no player in both squads; no player twice in a squad; `kickoff_team_id` is one of the teams; every event's `match_id` matches; `sequence_number` is exactly 1..N; event IDs unique; every `team_id` is home/away; every referenced player (envelope and details) is in one of the two match squads; goal events add up to `final_score`.

These model-level checks stop at the **first** problem (right for loading a file). **Stateful rules** (who is on the pitch at each moment, possession continuity, substitution integrity, running score, lifecycle) and reports listing *every* problem are the job of the event validator — see [Event validation](#event-validation).

---

## JSON Lines stream

`python -m app.simulator replay <file>` (or `simulate --stream`) writes **one event per line** to stdout, in `sequence_number` order, each line a complete `MatchEvent` exactly as in the match document (compact JSON). No metadata line is emitted; consumers needing lineups load the saved match file. Pacing (`--speed`): `0` instant, `1` real match time, `N` = N× faster; the wait between two events equals their clock difference ÷ speed, and the half-time interval is skipped.

---

## Event validation

Code: `backend/app/validation/` (Phase 2A). Checks a match's events against the schema **and** the match rules, using the match metadata (teams, lineups, kickoff team, added time, substitution limit, final score). It does **not** change the event contract above; it enforces it.

### Two modes, one rule set

| Mode | Call | Use |
|---|---|---|
| Incremental | `v = EventValidator(metadata)`, then `v.validate_line(json_text)` or `v.validate_event(dict_or_MatchEvent)` per event, then `v.finish()` | live JSONL streams, future ingestion |
| Full match | `validate_match_document(doc_or_dict_or_json_text)` / `validate_match_file(path)` | saved match files, tests |

Full-match mode is literally a loop over `EventValidator`, so both modes report the same issues for the same input (tested). Events must be supplied in stream order. `validate_line` treats its input as JSON text; `validate_event` takes an already-decoded value (so a string there is a schema error, not JSON to decode again).

### Results

`validate_line` / `validate_event` return an `EventResult`: `accepted` (bool), `event` (the parsed `MatchEvent`, or `null` if it failed the schema), `issues` (list). `finish()` returns end-of-match issues. Full-match mode returns a `MatchValidationReport`: `match_id`, `events_checked`, `events_rejected`, `issues`, and `.valid`.

Each issue (`ValidationIssue`, JSON-serialisable):

| Field | Meaning |
|---|---|
| `kind` | `schema` (does not match the Pydantic contract) or `rule` (well-formed but impossible in this match) |
| `code` | stable machine-readable code (table below) |
| `message` | human explanation, naming the IDs/values involved |
| `event_id`, `sequence_number`, `event_type` | the offending event; `null` when unknown (invalid JSON) or not about one event (end-of-match checks). For malformed events they are taken from the raw input when present. |
| `position` | 1-based position in the input (stream line / list index), counting every submission including malformed ones |
| `field` | dotted path of the field involved, e.g. `details.player_in_id`, `metadata.final_score`; `null` for whole-event problems |

Example (rejected event, from `check --json`):

```json
{"kind": "rule", "code": "player_not_on_pitch", "message": "'pl_201658' was substituted off earlier",
 "event_id": "sim_BOU_ARS_42_e0480", "sequence_number": 480, "event_type": "pass", "position": 480, "field": "player_id"}
```

### What happens when an event is rejected

1. An event is **accepted only if it has no issues**. Accepted events update the validation context and should be passed downstream.
2. A **rejected event never changes match facts** in the context (players on the pitch, substitutions, bookings, possession, score, clock, phase). Downstream components must not apply it either; log or quarantine it with its issues.
3. A schema-valid rejected event still **counts as arrived**: its `sequence_number` and `event_id` are used up (a later event reusing them is a duplicate). Sequence numbers only move forward; after a gap the validator continues from the new number, so one missing event is reported once.
4. Any rejected event (including malformed JSON) breaks "immediately follows" chains: a goal/save/yellow card arriving right after a rejected event is itself rejected.
5. **Knock-on issues are expected.** Because rejected events are not applied, later events that depended on them can also fail (e.g. a rejected `halftime` marker means the match never reaches half time, so the whole second half is rejected). The first issue in a report is normally the root cause. Validation never "repairs" or reinterprets an event.
6. Event IDs and sequence numbers are never reused; contract 1.0 has no correction/retraction mechanism.

### Rule codes

`schema` issues — found by Pydantic before any rule runs (see [Validation rules in the contract](#validation-rules-in-the-contract-rejected-at-parse-time)):

| Code | When |
|---|---|
| `invalid_json` | the text is not valid JSON (stream line or whole document) |
| `schema_violation` | missing/unknown field, wrong type, value out of range, unknown `event_type`, contract cross-field rule broken; also a bad document top level (`schema_version`, `event_schema_version`, unknown top-level key, `events` not a list) and invalid `metadata` (then events are not checked) |

`rule` issues — the event is well-formed but impossible here:

| Code | When |
|---|---|
| `match_id_mismatch` | `match_id` ≠ metadata `match_id` |
| `duplicate_event_id` | `event_id` already used by an earlier event |
| `sequence_not_increasing` | `sequence_number` ≤ the previous one (duplicate or out-of-order delivery) |
| `sequence_gap` | `sequence_number` skips ahead (events missing, or malformed lines in between) |
| `unknown_team` | `team_id` / `details.losing_team_id` is neither home nor away |
| `unknown_player` | a referenced player (envelope or details) is in neither match squad |
| `player_wrong_team` | acting player, pass recipient, assister, scorer or substitution players not of the event's team; tackled/fouled/blocking player or `save.shooter_id` not an opponent |
| `pass_to_self` | completed pass with `recipient_id` = passer |
| `unknown_related_event` | `possession_change.related_event_id` is not an earlier accepted event |
| `event_not_allowed_in_phase` | event type impossible at this stage: only `kickoff` before kickoff; in-play events + `halftime` in the first half; only `substitution`/`second_half_kickoff` in the interval; in-play events + `full_time` in the second half; nothing after full time |
| `wrong_period` | `period` is 1 after half time or 2 before it |
| `clock_backwards` | `(period, minute, second)` earlier than the previous accepted event |
| `period_marker_clock` | `kickoff` not at 0:00; `second_half_kickoff` not at 45:00; `halftime`/`full_time` before 45/90 minutes + metadata added time |
| `added_time_mismatch` | `halftime`/`full_time` `added_time_minutes` ≠ metadata `added_time` |
| `wrong_kickoff_team` | first-half kickoff not by `metadata.kickoff_team_id`, or second half kicked off by the same team |
| `player_not_on_pitch` | a referenced player is an unused substitute or was substituted off |
| `substitution_player_out_not_on_pitch` | player going off is not currently on the pitch |
| `substitution_player_in_unavailable` | player coming on is not an unused substitute of that team (already on, already used, or subbed off) |
| `substitution_limit_exceeded` | team already made `metadata.simulation.max_substitutions` changes |
| `save_by_non_goalkeeper` | `save` by a player whose lineup position is not GK |
| `possession_mismatch` | `pass`/`shot`/`goal` by the team without the ball; `tackle`/`foul`/`save` by the team with it; `possession_change.losing_team_id` did not have the ball |
| `ball_holder_mismatch` | after an accepted completed pass, the next `pass`/`shot` is not by the recipient |
| `shot_followup_missing` | a shot with outcome `goal`/`saved` is not immediately followed by its `goal`/`save` |
| `shot_reference_invalid` | `goal`/`save` does not immediately follow the referenced shot with the matching outcome; scorer ≠ shooter; `save.shooter_id` ≠ shooter |
| `second_yellow_card` | player already booked (second yellows/red cards are not in contract 1.0) |
| `card_without_foul` | yellow card not immediately after its `related_event_id` foul, or booked player ≠ fouler |
| `score_mismatch` | `goal.score_after` ≠ running score + this goal; `halftime`/`full_time` `score` ≠ running score of accepted goals |
| `match_incomplete` | *(end of match, from `finish()`)* no accepted `full_time` event |
| `final_score_mismatch` | *(end of match)* `metadata.final_score` ≠ accepted goal events |

A test fails if a code exists in `ISSUE_CODES` but is missing from this table.

### Context kept between events (minimum needed)

Lookups from metadata (player → team, player → position); players on the pitch and unused substitutes per team; substituted-off players; substitutions made per team; booked players; goals per team; match phase (`not_started` → `first_half` → `half_time` → `second_half` → `finished`); team in possession; clock of the last accepted event; IDs of accepted events; the immediately preceding event if it was accepted; last sequence number and all seen event IDs. No statistics, timeline or derived metrics — that is the Match State Engine (Phase 2B).

---

## Compatibility policy

- `schema_version` is bumped on any change. Adding an optional field or a new event type = minor (`1.1`); removing/renaming fields or changing meaning = major (`2.0`) and needs human approval (AGENTS.md §11).
- Consumers should reject unknown major versions rather than guessing.
- Any new field must be added to the Pydantic model, the tests and this document in the same change.
