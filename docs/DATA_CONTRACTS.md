# Data Contracts

Status: **implemented, schema version 1.0** for roster files, match events and complete match documents, plus **event validation** (Phase 2A), **match state** (Phase 2B), **basic analytics** (Phase 3A), **chance creation / big chances** (Phase 3B) **heuristic xG / xA** (Phase 3C), **momentum / win probability** (Phase 3D), **commentary triggers** (Phase 4, trigger schema 1.0) and **AI commentary** (Phase 5, commentary schema 1.1). Pydantic models in `backend/app/models/`, `backend/app/state/models.py`, `backend/app/analytics/models.py`, `backend/app/importance/models.py` and `backend/app/commentary/models.py` are the executable definitions. If they disagree with this document, code describes current behaviour; fix whichever is wrong and record it in `docs/DECISIONS.md`.

Contents: [General conventions](#general-conventions) · [Roster files](#roster-files) · [Match events](#match-events) · [Complete match document](#complete-match-document) · [JSON Lines stream](#json-lines-stream) · [Event validation](#event-validation) · [Match state](#match-state) · [Basic analytics](#basic-analytics-phase-3a) · [Chance creation](#chance-creation-and-big-chances-phase-3b) · [xG / xA](#expected-goals-and-expected-assists-phase-3c) · [Momentum / win probability](#momentum-and-win-probability-phase-3d) · [Commentary triggers](#commentary-triggers-phase-4) · [AI commentary](#ai-commentary-phase-5) · [Compatibility policy](#compatibility-policy)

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

## Match state

Code: `backend/app/state/` (Phase 2B). Model: `backend/app/state/models.py` (`MatchState`, `state_schema_version: "1.0"`). The **authoritative** picture of a match so far, rebuilt only from the match metadata (who is playing) plus the events **accepted** by the validator (what happened). It is an output contract: it does not change the event contract, and no event field was added for it.

### Where facts come from

| Fact | Source |
|---|---|
| teams, names, formations, starting XIs, benches, `max_substitutions`, `data_origin` | match metadata, copied once at initialisation |
| everything else (score, goals, status, clock, players' status, substitutions, cards, possession, timeline) | accepted events only |
| **never copied** from metadata | `final_score`, `added_time`, seed/simulation knobs: results must come from events (the validator's `finish()` then checks `final_score` against them) |

Initial state (before kickoff): `status: "not_started"`, `clock: {period: null, minute: 0, second: 0}`, score 0–0, every XI player `on_pitch`, every bench player `unused_substitute`, no goals/cards/substitutions, empty timeline, no possession.

### `MatchState` fields

| Field | Meaning |
|---|---|
| `state_schema_version` | `"1.0"` |
| `match_id`, `data_origin` | identity; `data_origin` is `"synthetic"` for simulator output |
| `home_team_id`, `away_team_id`, `max_substitutions` | from metadata |
| `status` | `not_started` → `first_half` (after `kickoff`) → `halftime` (after `halftime`) → `second_half` (after `second_half_kickoff`) → `full_time` (after `full_time`) |
| `clock` | `{period, minute, second}` of the most recent accepted event (elapsed match time, same convention as events; `period` null before kickoff). Half-time substitutions are period 2 at 45:00, as in the events. |
| `score` | `{home, away}` from accepted `goal` events |
| `goals` | `GoalRecord[]` in order: `event_id`, `shot_event_id`, `team_id`, `scorer_id`, `assist_player_id`, `period`, `minute`, `second`, `score_after` |
| `teams` | `{team_id: TeamState}` — see below |
| `players` | `{player_id: PlayerState}` for both match squads — see below |
| `possession` | `{team_id, player_id, ball}` — see below |
| `cards` | `CardRecord[]`: `event_id`, `team_id`, `player_id`, `card_type` (`yellow`), `foul_event_id`, `period`, `minute`, `second` |
| `substitutions` | `SubstitutionRecord[]`: `event_id`, `team_id`, `player_in_id`, `player_out_id`, `period`, `minute`, `second` |
| `events_applied`, `last_event_id`, `last_sequence_number` | history counters (`null` before the first event) |
| `timeline` | every accepted event, unchanged (`MatchEvent` objects), in sequence order. **Last field** in the JSON. |

`TeamState`: `team_id`, `name`, `short_name`, `side` (`home`/`away`), `formation`, `starting_xi` and `bench` (`LineupPlayer[]`, fixed from metadata), and live lists of player IDs `on_pitch` (always 11; a substitute takes the place in the list of the player they replaced), `unused_substitutes`, `substituted_on`, `substituted_off`; counters `substitutions_made`, `goals`, `yellow_cards`.

`PlayerState`: `player_id`, `team_id`, `started`, `status`, `yellow_cards`, `substituted_on_event_id`, `substituted_off_event_id`. **`status` is the player's eligibility**: `on_pitch` = may take part (and may be substituted off); `unused_substitute` = may come on if the team has substitutions left (`substitutions_made < max_substitutions`); `substituted_off` = may not return.

### Possession and ball

`possession.team_id` is the team in possession by the contract's rules: set by `kickoff`, `second_half_kickoff` and `possession_change`; unchanged by every other in-play event; `null` after `halftime`/`full_time`.

`possession.player_id` (ball holder) is filled **only when an event says who has the ball**, otherwise `null` — never guessed:

| Event | Holder afterwards |
|---|---|
| `kickoff`, `second_half_kickoff`, `possession_change` | the event's `player_id` |
| `pass` complete / incomplete | `recipient_id` / `null` (loose until the `possession_change`) |
| `tackle` lost / won | the tackled player (keeps the ball) / `null` (the next `possession_change` names the winner) |
| `foul` | `null` (free-kick taker is not in the event) |
| `shot`, `save`, `goal` | `null` (the follow-up event says what happened) |
| `yellow_card` | unchanged |
| `substitution` | unchanged, or `null` if the holder was the player going off |
| `halftime`, `full_time` | `null` |

`possession.ball` (last known ball location) is `{coordinates, frame_team_id, source_event_id}`, updated from the event's location (`pass`: `end_coordinates`). Coordinates keep the event contract's team-relative frame, so `frame_team_id` says whose frame they are in (use `(100 − x, 100 − y)` for the other team). Events without coordinates leave it unchanged; it is `null` before kickoff and after `halftime`/`full_time`.

### State invariants (`app.state.consistency_problems`, checked after every event in the tests)

`score` = teams' `goals` = number of `GoalRecord`s per team; each team has exactly 11 different players `on_pitch`; `on_pitch` + `unused_substitutes` + `substituted_off` split the squad exactly and agree with every `PlayerState.status`; substitution counts agree (`substitutions_made`, records, `substituted_on`, `substituted_off`) and do not exceed `max_substitutions`; team, record and per-player yellow card counts agree; `events_applied` = timeline length; timeline strictly increasing by sequence number and its last event = `last_event_id`/`last_sequence_number`; the ball holder is an on-pitch player of the team in possession.

### Snapshots: `MatchState` and `LiveMatchState`

Consumers never receive the engine's own state object, only copies:

| Call | Returns | Contents | Cost (one ~950-event match, at full time) |
|---|---|---|---|
| `ingestor.snapshot()` (also `ingestor.state`, `ReplayResult.state`) | `MatchState` | every field above, including `timeline` | ~15 ms, ~330 KB JSON |
| `ingestor.live_snapshot()` | `LiveMatchState` | exactly the same fields **except `timeline`** | ~0.4 ms, ~14 KB JSON |

`LiveMatchState` is meant for live consumers (scoreboard, pitch view) that read the state after every event; `MatchState` inherits from it and adds `timeline`, so for the same moment `live.model_dump_json() == full.model_dump_json(exclude={"timeline"})` (tested). Both are deterministic. Each call makes a new deep copy, so editing a snapshot cannot change the authoritative state, and `ingestor.rejected` returns a copy of the quarantine list.

### Ingestion policy (`MatchIngestor`)

`MatchIngestor` is the supported public entry point; its validator and engine are private (`_validator`, `_engine`). Every event goes through `EventValidator` first; the engine only ever sees accepted events, and it stores its own copy of each event, so a caller editing an event object after ingesting it cannot change the timeline. Per event the result is `applied`, `rejected` (validator issues attached; never applied; kept in `ingestor.rejected` as a quarantine list) or `duplicate`. **Duplicate** = same `event_id` and identical content to an already **applied** event: it is ignored (idempotent re-delivery) and checked *before* the validator, so a re-sent event does not break "must immediately follow" chains. Same `event_id` with different content is **not** a duplicate: the validator rejects it (`duplicate_event_id`). `MatchStateEngine` (`app.state.engine`, not exported from `app.state`) **assumes events are already validated**; called directly, it does not check football rules. As a last line of defence it raises `StateUpdateError` (and changes nothing) for an event it cannot apply safely: wrong `match_id`, `sequence_number` not after the last applied one, any event after full time, unknown team, impossible substitution.

---

## Basic analytics (Phase 3A)

Output models live in `backend/app/analytics/models.py`; existing event and state
contracts are unchanged. `MatchAnalyticsSnapshot` has its own
`analytics_schema_version` (`"1.0"` in 3A, `"1.1"` in 3B, `"1.2"` in 3C, `"1.3"` since 3D), with the compatibility policy below.

- Identity/context: `match_id`, `data_origin`, `status`, `clock` (existing
  `MatchClock`), `score` (existing `Score`), `processed_events`, `last_event_id`,
  `last_sequence_number`. Clock, score and status come from the authoritative state.
- `home` and `away`: `TeamStatistics`, identified by `team_id` and `name`.
- `players`: dictionary keyed by stable player ID, for both complete match squads
  including unused substitutes. `PlayerStatistics` adds `player_id`, `team_id`,
  `name`, `started`, `entered_as_substitute`, `substituted_off`. Names and starting
  status come from state metadata; substitution flags come from accepted events.
- Every team and player includes nonnegative integer `goals`, `assists`, `shots`,
  `shots_on_target`, `shots_off_target`, `shots_blocked`, `passes_attempted`,
  `passes_completed`, `tackles`, `fouls_committed`, `saves`, `yellow_cards`, and
  numeric `pass_completion_percentage` (0–100).
- Teams additionally include `shot_conversion_percentage`, `substitutions_made`,
  `possession_estimated_seconds`, `possession_estimate_percentage` (nullable).
- `possession_method` is `"elapsed_clock_last_known_team"`; this is an estimate,
  **not official possession or measured ball-in-play time**.

### Counting and percentage definitions

| Metric | Rule |
|---|---|
| Goals | Accepted goal events; published team goals equal the authoritative scoreboard |
| Assists | Only a non-null `goal.details.assist_player_id`; no inferred assists |
| Shots | One per `shot`; `goal` and `save` add no shots |
| Shots on target | `shot.details.on_target` is true |
| Shots off target | Outcome `missed` only; blocked shots are a separate category |
| Shots blocked | Outcome `blocked`; shots = on target + off target + blocked |
| Shot conversion | 100 × accepted goals / shots |
| Pass attempts / completions | All `pass` events / outcome `complete` |
| Pass completion | 100 × completed / attempted |
| Tackles | Every `tackle`, won or lost; these are tackle attempts |
| Fouls, saves, yellow cards | One per corresponding event, credited to the actor |
| Substitutions | One per substitution event, not one per window |

Rates are rounded to two decimals; zero shot/pass denominators yield `0.0`.
No possession denominator yields `null` (unavailable), never an invented 50–50.
Team/player counters use the same credit operation; saves belong to the goalkeeper,
assists to the recorded assister. No inference from missing follow-up events: a
saved-outcome shot adds an on-target attempt, but no save until its save event is
accepted; similarly a goal-outcome shot adds no goal until its goal event.

### Possession estimate

For consecutive **accepted** snapshots in the same period, assign their elapsed
clock difference to the possession team in the earlier snapshot. Zero-time events
add zero. Count through halftime/full-time markers, then stop. Do not bridge periods
(the second half resets to 45:00), unknown ownership, or the halftime interval.
Divide each team's accumulated seconds by the sum of both teams' assigned seconds.
First-half added time is retained. Snapshots stop at the last accepted event; no
wall-clock extrapolation occurs. Rejected/duplicate deliveries add no time, though
the next accepted event may close an interval spanning a rejected timestamp.

The state changes ownership only at kickoffs and explicit possession changes.
Consequently this approximation assigns stoppages, loose-ball gaps and time before
a recorded restart to the last known team. Sparse/missing events can bias it. Exact
ball-in-play durations and player possession cannot be reconstructed from schema 1.0.

### Processing and extension

Create `AnalyticsEngine(ingestor.live_snapshot())` before the first event, then
call `consume(result, ingestor.live_snapshot())` immediately after ingestion.
Only `applied` results update analytics. Rejected and duplicate deliveries do nothing;
repeating the latest applied update is harmless. Missing/mismatched updates raise
`ValueError`; they are integration errors, not a second football validator.
Callers must pass unmodified ingestor results and their corresponding snapshots.
Analytics never mutates those arguments. `snapshot()` returns a detached deep copy,
following the state engine's isolation convention (nested objects remain editable
by the recipient). It never contains or copies the historical timeline.

Replay uses the same loop and the validator's existing document-shape checks.
Results include `analytics`, `duplicates`, `rejected`, `end_issues`,
`document_issues`, and `clean`. `--until N` stops inclusively by sequence, as in the
state CLI; partial replay skips finish checks, and `--until 0` yields initial stats.
No precomputed final statistics are used. Future metrics can add versioned models
alongside these basic statistics; no xG/xA/momentum/probability placeholders exist.

## Chance creation and big chances (Phase 3B)

Code: `backend/app/analytics/chance_creation.py` (links and credits),
`big_chances.py` (location heuristic; geometry in `geometry.py` since 3C). **The event contract is unchanged** (still
1.0); Phase 3B only adds analytics output. `analytics_schema_version` is now
**`"1.1"`** (additive: every 1.0 field keeps its meaning).

### Data feasibility (event contract 1.0)

| Need | Support | How |
|---|---|---|
| Shot event IDs, shooter, team | 1 · direct | `shot` envelope |
| Shot location | 1 · direct | `shot.coordinates` (required) |
| Shot outcome | 1 · direct | `shot.details.outcome` + `goal`/`save` follow-ups |
| Goals and recorded assists | 1 · direct | `goal.details.assist_player_id` (nullable) |
| Pass recipient | 1 · direct | `pass.details.recipient_id` (complete passes only) |
| Pass directly preceding a shot | 2 · derivable | sequence order + recipient + the validator's `ball_holder_mismatch` rule (below) |
| Player who created a non-goal shot | 2 · derivable | the linked pass's `player_id` |
| Distance / angle to goal | 3 · heuristic | needs an **assumed** pitch size (coordinates are percentages) |
| Big chance | 3 · heuristic | location-only rule (below); no official definition is reproducible |
| Attacking sequences | 3 → 4 | possession spans exist, but attacking-team recoveries after a block/parry emit no event, so sequence boundaries are incomplete; **not implemented** |
| Body part, open play / set piece / penalty, pass type (cross, through ball), defensive pressure, goalkeeper position | 4 · unsupported | not in the contract; listed in `unavailable_context` |

### How a pass is linked to a shot (`chance_link_method: "completed_pass_to_shooter"`)

A shot is **created by a pass** when, among accepted events:

1. the most recent completed `pass` before the shot has `recipient_id` = the shooter, and
2. every event between that pass and the shot is a **lost tackle on the shooter**
   (`tackle.outcome = "lost"`, `tackled_player_id` = shooter — the state contract
   says the tackled player keeps the ball), and
3. sequence numbers from the pass to the shot are **contiguous** (no missing or
   rejected event in between).

Any other event in between — possession change, foul (free kick), card,
substitution, save, an earlier shot — means no pass created the shot. Rule 1
cannot be contradicted directly: the validator rejects a pass/shot right after a
completed pass unless it is by the recipient (`ball_holder_mismatch`). Each pass
can be linked to at most one shot (the link closes when a shot is taken) and each
shot to at most one pass (the most recent), so there is one creator per shot.

A shot's creator is **unknown** (`creation: "unknown"`, counted in the team's
`shots_creator_unknown`) when a sequence gap lies in the chain, or a lost tackle
names a player other than the pass recipient. Nothing is guessed in either case.

### Definitions

| Metric | Rule |
|---|---|
| Key pass | A linked pass (above) whose shot's outcome is **not** `goal`. Credited to the passer when the shot is accepted. |
| Assist | Unchanged from 3A: only a non-null `goal.details.assist_player_id`, credited when the goal event is accepted. Never inferred from passes. |
| Chances created | `key_passes + assists`. The two sets are disjoint (non-goal vs goal shots), so no opportunity is counted twice. A goal without a recorded assist credits nobody, even if a pass is linked to it. |
| Big chance | A shot whose location is within **11.0 m** of the goal centre **and** sees the goal mouth at **≥ 30.0°** (see below). Credited to the shooter at the shot. |
| Big chance scored | A big-chance shot whose `goal` event has been accepted (credited to the scorer). |
| Big chance missed | A big-chance shot with outcome `saved`, `missed` or `blocked`. |
| Big chance created | A big chance whose shot is credited as a key pass or assist; credited to that creator. This includes recorded assists with no linked pass (`creator_basis: "recorded_assist_only"`; 3 of 855 credits in 200 generated matches). |

At a moment between a goal-outcome shot and its goal event, the shot is a big
chance that is neither scored nor missed yet (`creation: "awaiting_goal_event"`),
mirroring 3A's "no goal until the goal event". At full time of a clean match,
`big_chances = big_chances_scored + big_chances_missed` (tested).

Different providers define these terms differently; these are **this project's**
definitions and are not claimed to match Opta or any official statistic.

### Big-chance rule (`big_chance_method: "location_heuristic_v1"`)

Inputs: the shot's coordinates only. **The shot's result is never an input**
(`classify_big_chance(coordinates)` has no outcome parameter; tested by moving a
goal and checking the classification is identical to the location alone).

```text
along  = (100 − x) / 100 × 105 m          # metres in front of the goal line
across = (y − 50) / 100 × 68 m            # metres from the goal's centre line
distance_to_goal_m = √(along² + across²)
goal_angle_degrees = |atan2(across + 3.66, along) − atan2(across − 3.66, along)|   # between the posts (goal 7.32 m wide)
big_chance = distance_to_goal_m ≤ 11.0  and  goal_angle_degrees ≥ 30.0
```

Both values are rounded to two decimals **before** comparing, and published, so
any decision can be re-checked from the output. Reference points: penalty spot
(x≈89.5, y=50) 11.0 m / 36.81° → big; centre of the six-yard line (x≈94.8, y=50)
5.5 m / 67.28° → big; x=96, y=37: 9.79 m but only 20.46° (tight angle) → not big;
x=75, y=50: 26.25 m / 15.87° → not big. **Assumptions:** a 105 × 68 m pitch (the contract's coordinates are
percentages, not metres); goals are 7.32 m wide at y = 50. With no location the
status is `null` (unknown) and counted in `shots_big_chance_unknown`; contract 1.0
requires shot coordinates, so this only arises for future feeds.

Thresholds were chosen from football geometry (penalty-spot distance; a wide
goal-mouth view), **not tuned to simulator outcomes**. On 200 generated matches
22.5 % of shots are big chances (2.3 per team per match), converted at 18.9 %
versus 9.6 % for other shots. The simulator's scoring probability depends only
weakly on distance, so this conversion gap is a property of the synthetic data,
not evidence of real-world calibration.

### Output fields (analytics schema 1.1)

Added to every team **and** player (`ContributionStatistics`), all nonnegative
integers defaulting to 0: `key_passes`, `chances_created`, `big_chances`,
`big_chances_scored`, `big_chances_missed`, `big_chances_created`. For players,
`big_chances*` (except `_created`) count shots they took.

Added to `TeamStatistics` only: `shots_creator_unknown` (non-goal shots whose
creator could not be determined — `chances_created` may be undercounted by up to
this many; per-player attribution of those shots is **unavailable**, not zero) and
`shots_big_chance_unknown`.

Added to `MatchAnalyticsSnapshot`: `chance_link_method`, `big_chance_method`,
`unavailable_context` (context the contract does not record:
`shot_body_part`, `shot_situation`, `pass_type`, `defensive_pressure`,
`goalkeeper_position`, `attacking_sequences`), and `chances` — **last field**,
one `ChanceRecord` per accepted shot in sequence order:

| Field | Meaning |
|---|---|
| `shot_event_id`, `sequence_number`, `period`, `minute`, `second`, `team_id`, `shooter_id`, `coordinates`, `outcome` | copied from the shot event |
| `goal_event_id` | the accepted goal event, else `null` |
| `creation` | `key_pass`, `assist`, `none` (no creating pass / no recorded assist), `unknown` (see above), `awaiting_goal_event` |
| `creator_id` | key passer or recorded assister; `null` otherwise |
| `creating_pass_event_id` | the linked pass. For an assist, set only when the linked pass is by the recorded assister; otherwise `null` |
| `creator_basis` | evidence for `creator_id`: `linked_pass` (a pass event in the validated chain created the shot: every key pass, and assists whose linked pass is by the assister), `recorded_assist_only` (the goal names an assister but no pass by them is linked), or `null` when there is no creator |
| `linked_pass_event_id`, `linked_passer_id` | *(added in 3C, schema 1.2)* the verified pass→shot link itself, set when the shot is accepted, for **every** shot outcome and **whatever** the recorded assist; `null` when the chain identifies no pass (or is unknown). Equal to `creating_pass_event_id` / `creator_id` whenever `creator_basis` is `linked_pass`. This is the basis for xA. |
| `big_chance` | `true` / `false` / `null` (unknown) |
| `distance_to_goal_m`, `goal_angle_degrees` | the rounded values that were classified; `null` without a location |

Records are built from accepted events only; rejected and duplicate deliveries
never create or change one. Snapshots remain detached deep copies.

**Recorded assists without a pass link (audit, 200 generated matches).** 10 of 434
recorded assists (~2.3 %) have `creator_basis: "recorded_assist_only"`. Every one
is the same simulator pattern: completed pass to P → foul on P (sometimes a yellow
card) → 24–48 s restart → P scores from the foul location, i.e. a **direct free-kick
goal**. The simulator remembers the last completed pass until possession changes
team, so the pre-foul passer is recorded as assister. In football a direct free
kick has no assist, and 8 of the 10 fouls were inside the penalty area, where a
penalty would be awarded (the simulator has no penalties). These are therefore
simulator inconsistencies, not a too-strict link rule. They are still counted as
assists and chances created (assists are taken as recorded, 3A), exactly once each;
`creator_basis` makes the missing pass evidence explicit.

### Implications for xG / xA (implemented in Phase 3C, below)

The records already hold what a location-based xG model needs per shot (location,
distance, angle, outcome) and what xA needs (one creator per shot, with the pass
event when linked). Phase 3C can consume `chances` without event-contract changes.

**xA attribution rule (as implemented in Phase 3C):** xA is credited **only**
from a verified pass→shot link (`linked_pass_event_id`), to that pass's player,
independent of the shot's outcome and of the recorded assist. A recorded assist
with no linked pass (`recorded_assist_only`), an `unknown` creator or a shot with
no creating pass carries **no xA**; never fall back to `creator_id` alone, or the
simulator's free-kick assists would produce fabricated xA. Big chances stay an independent heuristic (not an xG input or target). Any xG
model fitted to simulator output would only learn the simulator's invented
probabilities.

## Expected goals and expected assists (Phase 3C)

Code: `backend/app/analytics/expected_metrics.py` (model, attribution, totals) and
`geometry.py` (shot geometry shared with the 3B big-chance rule). **The event
contract is unchanged** (still 1.0). Phase 3C introduced `analytics_schema_version` **`"1.2"`**
(additive: every 1.1 field keeps its meaning).

These are **heuristic estimates**: `xg_model: "location_logistic_v1"` and
`xa_method: "linked_pass_shot_xg_sum"`. The coefficients were chosen by hand,
**not trained or calibrated** on any historical or simulated data, and the values
are not official Premier League/Opta xG or xA. Providers' xA methods differ
(e.g. some credit the xG of every pass's *potential* shot); this is this
project's definition.

### xG formula

```text
distance_m, angle_radians = geometry.measure_shot(coordinates)   # unrounded
z  = −1.75 − 0.10 × distance_m + 2.0 × angle_radians
xG = 1 / (1 + e^(−z))
```

Geometry (same assumptions as 3B): coordinates are percentages, converted on an
assumed **105 × 68 m** pitch; `distance_m` is to the centre of the goal;
`angle_radians` is the angle between the directions to the two posts of a
**7.32 m** goal (π on the goal line between the posts, 0 on the goal line outside
them). The values are not rounded before the model (3B's published
`distance_to_goal_m` / `goal_angle_degrees` are rounded copies for display).

| Coefficient | Value | Effect |
|---|---|---|
| intercept | −1.75 | baseline log-odds |
| distance | −0.10 per metre | each extra metre multiplies the scoring odds by e^−0.10 ≈ 0.90 |
| angle | +2.0 per radian | each extra 10° of visible goal mouth multiplies the odds by e^0.349 ≈ 1.42 |

Reference shots (from the code; illustrative, not targets fitted to data):

| Location | Distance / angle | xG |
|---|---|---|
| goal line, centre (x=100, y=50) | 0.0 m / 180° | 0.989 |
| six-yard line, centre | 5.5 m / 67.3° | 0.512 |
| penalty spot (open play) | 11.0 m / 36.8° | 0.173 |
| inside box, tight angle (x=96, y=37) | 9.8 m / 20.5° | 0.118 |
| edge of box, centre | 16.5 m / 25.0° | 0.074 |
| 25 m, centre | 25.0 m / 16.7° | 0.025 |
| 35 m, centre | 35.0 m / 11.9° | 0.008 |
| goal line beside the goal (x=100, y=30) | 13.6 m / 0° | 0.043 |

Properties (tested): 0 < xG < 1 for every contract location; xG falls with
distance at a fixed angle and rises with angle at a fixed distance, so moving
towards goal along the centre line always raises it; identical coordinates give
bit-identical xG; the shot's outcome is never an input (`estimate_xg(coordinates)`
has no other parameter, and the module never reads `outcome`/`big_chance`), so a
goal does **not** get xG = 1 and follow-up events cannot change a shot's xG.
`logistic(z)` uses the overflow-safe form (`e^z / (1 + e^z)` for z < 0), and
`xg_from_geometry` raises `ValueError` for non-finite, negative or > π inputs
(impossible from contract coordinates). With contract bounds z lies in about
[−12.7, 4.5], so xG never reaches exactly 0 or 1 in practice. Big chances remain
a separate rule (they share only the geometry module).

### Missing data

A shot without coordinates has `xg: null` (**unavailable**, never 0) and is
counted in `shots_xg_unavailable` for its team and shooter; xG totals exclude it.
If that shot qualifies for xA, `xa_player_id` is still set (the creator is known)
but `xa` is `null` and it is counted in `xa_unavailable`. Contract 1.0 requires
shot coordinates, so these counters are 0 for every valid feed today.

### xA attribution (`linked_pass_shot_xg_sum`)

xA = the sum of the xG of shots **created by verified passes**, independent of
whether the shot scores or an assist is recorded. A shot's xG is credited as xA to
**one** player when its record has a `linked_pass_event_id` (the Phase 3B link
rule: the most recent completed pass to the shooter, only lost tackles on them in
between, contiguous sequence numbers); the recipient is `linked_passer_id`. It is
set **when the shot is accepted** (the link is fully known then), so a later goal
or save event never adds or changes xA.

| Shot | xA |
|---|---|
| any shot (missed, saved, blocked or goal) with a verified linked pass | **yes**, to the linked passer, at the shot |
| goal whose recorded assister made the linked pass | yes, to that player (assist and xA agree) |
| goal with a linked pass but **no** recorded assist | **yes**, to the linked passer (who still gets no assist / chance created) |
| goal whose recorded assister is **not** the linked passer | **yes, to the linked passer**; the recorded assister keeps the assist (`creator_basis: "recorded_assist_only"`) but gets no xA |
| goal with a recorded assist and **no** linked pass (e.g. simulated direct free kicks) | **no** |
| `creation: "unknown"` (gap or contradictory chain) or no creating pass | **no** |
| goal-outcome shot whose goal event is missing or rejected | the shot's xG and xA stand (both events that support them were accepted); no goal, assist or chance created is counted |

xA is never inferred from `creator_id` or the recorded assist. A team's xA is
always ≤ its own xG.

**When can a verified link exist without a matching recorded assist?** Not in
simulator output: a 500-match audit (1,315 goals) found every linked goal (1,166)
recorded with that same passer as assister, because the simulator credits the
last completed pass to the scorer until possession changes (a looser rule than the
link). It **can** happen in other contract-1.0 feeds: `assist_player_id` is
nullable and the validator never checks it against passes. The two rows marked
"yes, to the linked passer" exist for those feeds and are covered by regression
tests; they change nothing for simulated matches.

### Aggregation and output fields

Totals are **derived from the shot records when a snapshot is published**, using
`math.fsum` over unrounded values, so each shot's xG is counted exactly once and
later goal/save events cannot add to it. Rounding happens only in the CLI.

Added to every team **and** player: `xg` (sum over their shots that have an
estimate), `shots_with_xg`, `shots_xg_unavailable`, `xa`, `xa_unavailable`.
Team only: `xg_per_shot` = `xg / shots_with_xg` (`null` with no estimated shots).
Snapshot: `xg_model`, `xa_method`, `match_xg` (home + away xG). Each
`ChanceRecord` adds `xg`, `xa_player_id` and `xa` (= the shot's `xg` when
credited, else `null`). JSON keeps full float precision.

### Behaviour on generated data (200 matches, 4,155 shots)

Mean xG per shot 0.123 (1.27 xG and 1.13 xA per team per match); shot xG ranges
0.003–0.80. Total xG 509 vs 485 goals is a **coincidence of the simulator's
invented probabilities, not calibration**: by region they disagree (big-chance
shots average xG 0.345 but the simulator converts 18.9 % of them; other shots
average ≈ 0.058 but convert 9.6 %), because the simulator's scoring probability
barely depends on location while this model is driven by it. The coefficients
were fixed before this check and were not adjusted afterwards.

### Limitations and use by future AI commentary

Location only: no body part, assist type, set piece/penalty, defensive pressure,
keeper position or game state; the pitch size is assumed; there is no uncertainty
interval. A calibrated model would be fitted to many labelled real shots and
validated (e.g. calibration curves, log loss); this one has not been, and fitting
it to simulator output would only learn the simulator. Future commentary
(Phase 5+) should **read** `xg`, `xa`, `xg_per_shot` and the per-shot records
instead of estimating probabilities itself, always describe them as model-based
estimates of chance quality ("a chance worth about 0.17 xG"), never as facts or
predictions, and treat `null` values as "not available".

## Compatibility policy

- `schema_version` is bumped on any change. Adding an optional field or a new event type = minor (`1.1`); removing/renaming fields or changing meaning = major (`2.0`) and needs human approval (AGENTS.md §11).
- Consumers should reject unknown major versions rather than guessing.
- `MatchState` has its own `state_schema_version` and follows the same rules, independently of the event `schema_version`.
- `MatchAnalyticsSnapshot` has its own `analytics_schema_version` under the same rules: 1.0 → 1.1 (Phase 3B) → 1.2 (Phase 3C) and 1.3 (Phase 3D) add metrics without changing prior metric meanings.
- `CommentaryTrigger` has its own `trigger_schema_version` (1.0) and a separate `detector_version` (`importance_rules_v1`). Changing a rule's points or a threshold default changes which moments are emitted, so it bumps `detector_version`; adding/removing/renaming trigger fields or reason codes follows the schema rules above.
- Any new field must be added to the Pydantic model, the tests and this document in the same change.


## Momentum and win probability (Phase 3D)

Analytics schema **1.3** adds `momentum` and `win_probability`; event and state
schemas remain 1.0. No prior metric changes meaning. Older JSON must be migrated
or replayed to produce the new required probability object; no fabricated default
probabilities are supplied. Code: `analytics/momentum.py`, `win_probability.py`.

### Momentum: attacking pressure indicator

`momentum` contains `score` ([-100,100]), `home_pressure`, `away_pressure`
(nonnegative weighted units), `window_seconds` (300), `method`
(`attacking_pressure_linear_v1`), and `designation` (`heuristic_pressure_indicator`).
It approximates recent attacking pressure, not official momentum, possession,
causal dominance, or probability of winning.

| Accepted action | Weight |
|---|---|
| Shot | 1 + indicator(on_target) + 4*xG |
| Completed forward pass ending in attacking third | 0.25 |
| Won tackle in attacking third | 0.5 |
| Everything else, including goals, saves, possession changes | 0 |

Attacking third means x >= 200/3 in the acting team's coordinate frame.
Forward means end.x > start.x. A pass needs both coordinates; a tackle needs
its location. Missing locations contribute no territorial weight. A shot with
unavailable xG retains base/on-target weight with no xG bonus (not an assertion
that its xG equals zero). Today's validator requires shot locations; defensive
fallbacks do not relax that contract. Use the existing Phase 3C shot record's xG.

For age a seconds, decay = max(0, 1-a/300). Sum weight * decay separately as H,A.
Score = **100 * (H-A)/(H+A+5)**. The constant 5 dampens sparse evidence and ensures
that uniformly fading pressure approaches zero; a difference divided only by
H+A would fail this property. Equal pressures give zero; +/-100 are limiting
extremes. All constants are illustrative and uncalibrated. Goals/saves never
add another chance; won-tackle possession follow-ups also add nothing. Passes
and tackles are intentional smaller territorial contributions, not chance counts.

Only actions from the current period's last 300 seconds are retained in a deque.
Accepted events advance decay using authoritative match time, including added
time. At halftime/full-time, decay to that marker and retain the result; no
wall-clock ticking or invented events. At the first second-period event the
window resets, avoiding a backwards clock jump from first-half added time to
45:00 and treating the interval as a tactical reset. No interval duration is
assumed. Quiet time becomes visible when the next accepted event advances time.

### Win/draw/loss probabilities

`win_probability` contains `home_win`, `draw`, `away_win` (each [0,1], sum 1
within floating-point tolerance), `remaining_seconds_estimate` (nonnegative),
`model: equal_strength_poisson_v1`, `designation: heuristic_uncalibrated`.
Full precision is retained in JSON; CLI percentages are rounded for readability.

Assume independent stationary scoring processes with **1.35 goals per team per
90 minutes**, a hand-chosen illustrative rate, not a measured league average.
Equal strengths, no home advantage, no club ratings, no momentum/xG adjustment.
Current score and authoritative clock/status are the only model inputs.

Remaining time R (seconds): before kickoff 5400; first half
max(2700-clock_seconds,0)+2700; halftime 2700; second half
max(5400-clock_seconds,60); full-time 0. First-half added time never subtracts
from the second half. Contract 1.0 has no added-time announcement: durations
appear only at period-end markers. Neither final-score nor added-time metadata
is consulted. The live **60-second floor** is an explicit residual-time estimate,
not a claim that the whistle is due in a minute. Probabilities plateau from
89:00 until a score change or full-time. This avoids falsely declaring an outcome
certain at 90:00 while play continues, but cannot predict actual stoppage duration.

Each side's remaining mean is lambda = 1.35 * R/5400. For k additional goals,
p(k)=exp(-lambda) lambda^k/k!, evaluated by p(0)=exp(-lambda),
p(k+1)=p(k) lambda/(k+1). Enumerate both sides, multiply their probabilities,
and group by the sign of current score difference + home additional - away
additional goals. Divide each group sum by the total retained joint mass.
`math.fsum` reduces roundoff. At R=0 the score maps directly to (1,0,0),
(0,1,0), or (0,0,1), exactly; full-time always uses this branch.

For a retained last index n, next term q=p(n+1) and r=lambda/(n+2), the
remaining tail is bounded by q/(1-r) when r<1. Stop only when this bound is
<=1e-14 per marginal (joint omitted mass <=2e-14). The supported lambda range
is [0,1.35], so exp(-lambda) cannot underflow; out-of-domain inputs are rejected.
A bounded 512-entry cache keyed by score difference and remaining seconds avoids
repeated work at the same clock without retaining state or future information.

### Incremental use and limitations

Both calculators run only after the existing AnalyticsEngine acceptance/order
guards. Rejections and duplicates do nothing, including no clock advance. Inputs
are never mutated; published snapshots remain detached copies. Momentum work
scales with the small recent action window, probability work with the bounded
Poisson support; neither scans or copies the historical event timeline.

Future Phase 4 consumers can read these objects alongside `last_event_id`,
`last_sequence_number`, clock, score and model versions to compare accepted
snapshots. Later commentary must call them heuristic estimates and distinguish
pressure from outcome likelihood. No trigger or commentary logic is implemented.
No reds, tactics, injuries, team quality, time-varying strength or uncertainty
intervals are modeled. Event density and missing events bias pressure; the
probability model is not calibrated on real or synthetic match outcomes.

## Commentary triggers (Phase 4)

Code: `backend/app/importance/` — `models.py` (contract, `ImportanceConfig`,
`EventBoundary`), `rules.py` (pure scoring), `detector.py` (stateful detector),
`replay.py` (pipeline + replay), `cli.py`. Event, state and analytics contracts
are **unchanged**. New output contract: `trigger_schema_version: "1.0"`,
`detector_version: "importance_rules_v1"`. Triggers hold structured facts only —
never commentary text — and no LLM takes part in any decision.

### Input: `EventBoundary`

`event`, `state_before`, `state_after` (`LiveMatchState`), `analytics_before`,
`analytics_after` (`MatchAnalyticsSnapshot`; both `null` = state-only mode, in which
goals, cards, substitutions and milestones still work). `ImportancePipeline` builds
boundaries (`MatchIngestor` → `AnalyticsEngine` → `ImportanceDetector`) and reuses
each post-event snapshot as the next pre-event snapshot: nothing is reconstructed
or read ahead, and rejected/duplicate deliveries never reach the detector. The
detector raises `ValueError` for a boundary whose `state_after` is not for its
event, whose `state_before` is not the previous boundary's `state_after` (skipped or
out-of-order events) or whose analytics counters disagree with the state.
Re-processing an already processed event returns `duplicate: true` and changes
nothing.

### Outputs

`process(boundary)` → `DetectionResult` (`duplicate`, `evaluations`, `triggers`);
`finish()` flushes a shot still waiting for its follow-up.

**`ImportanceEvaluation`** — one per decision: `source_event_id`, `source_sequence`,
`source_event_type`, `source_clock`, `detected_at_sequence`, `category` (null when
routine), `importance_score`, `importance_level`, `reason_codes`, `score_breakdown`,
`related_event_ids`, `decision`, `should_comment` (true exactly when emitted),
`trigger_id`.

| `decision` | Meaning |
|---|---|
| `emitted` | a `CommentaryTrigger` was published |
| `below_threshold` | scored, but under `emit_threshold` (e.g. a routine yellow card) |
| `suppressed_cooldown` | would be emitted, but its category is cooling down; noted on the next trigger |
| `deferred_awaiting_followup` | a `goal`/`saved` shot held for its goal/save (exactly one accepted event) |
| `no_signal` | routine event, score 0 |

**`CommentaryTrigger`** — emitted only:

| Field | Meaning |
|---|---|
| `trigger_id` | `<match_id>_trg<source_sequence, 4 digits>`, e.g. `sim_BOU_ARS_42_trg0567`; one per source event; no clock time or randomness |
| `match_id`, `data_origin` | identity; `"synthetic"` for simulator output |
| `category` | `goal`, `dangerous_chance`, `momentum_shift`, `win_probability_shift`, `discipline`, `substitution`, `match_milestone` |
| `importance_score`, `importance_level`, `priority` | integer 0–100; `low`/`medium`/`high`/`critical`; 1 (critical) … 4 (low) |
| `team_id` | team the moment is about; `null` for match-wide moments |
| `source_*` (`event_id`, `sequence`, `event_type`, `clock`) | what it is about: the goal event for goals, the **shot** for chances |
| `detected_at_*` (`event_id`, `sequence`, `clock`) | the accepted event whose processing emitted it (e.g. the save for a saved shot) |
| `reason_codes`, `score_breakdown` | codes (primary signal first); `ScoreComponent` = `code`, `points`, `category`, `counted`. Counted components sum to the score (except a goal floored at `high_min` under a custom config) |
| `related_event_ids` | shot + linked pass for a goal, save for a chance, foul for a card |
| `supporting_facts` | below |
| `caveats` | `synthetic_match_data` always; plus `xg_heuristic_uncalibrated`, `big_chance_location_heuristic`, `momentum_recent_pressure_indicator`, `win_probability_equal_strength_uncalibrated`, `possession_clock_estimate` when those numbers are included |
| `suppressed_since_previous` | cooldown-suppressed evaluations since the last trigger (max 5, newest kept) |

**`SupportingFacts`** — copied from accepted events and snapshots only:
`status_after`, `score_before`, `score_after`; `players` (`player_id`, `team_id`,
squad display `name`, `role`: scorer, assister, shooter, chance_creator,
goalkeeper, blocker, booked_player, fouled_player, player_on, player_off,
kickoff_taker); `chance` (the Phase 3B/3C record: shot ID, outcome, `xg` +
`xg_model`, `big_chance` + `big_chance_method`, distance/angle, `creation`,
`creator_id`, `linked_pass_event_id`, plus `save_event_id`/`save_result`,
`goal_event_id`; unavailable = `null`, never 0); `win_probability` (`before`/`after`
as full `WinProbabilityEstimate` objects, `total_variation_distance`,
`most_likely_before`/`_after` (null on a tie), and for drift triggers `reference`,
`reference_event_id` (null = pre-kickoff), `drift_from_reference`); `momentum`
(`before`/`after` `MomentumEstimate`, `pressure_team_id_before`/`_after`,
`previous_pressure_team_id`, `quiet_seconds_before`); `team_summaries` (half-time /
full time); `final_result` and `decisive_goal_event_id` (full time only: the
winner's goal that gave them the lead for the last time). A merged shot + follow-up
spans from the shot's pre-event to the follow-up's post-event snapshots.

### Scoring

Each event yields zero or more **signals**; a signal scores the sum of its counted
components, clamped to 0–100. The event's score is the **maximum** signal score:
secondary signals keep their codes (`counted: false`) but add nothing, so correlated
signals (a goal and the probability swing it causes; a shot and the pressure it
adds) cannot inflate one another. A goal or full time is always the primary signal.

| Level | Score | Default handling |
|---|---|---|
| low | 0–24 | never emitted |
| medium | 25–49 | listed, not emitted (`emit_threshold` 50) |
| high | 50–74 | emitted |
| critical | 75–100 | emitted, bypasses cooldowns |

Goals and full time are **mandatory**: always emitted, never cooled down; a goal is
never below `high_min`. Default points (`DEFAULT_POINTS`, configurable):

| Signal | Components (points) |
|---|---|
| Goal | `goal` 55. One game-state code: `equaliser` 20, `go_ahead_goal` 20, `lead_change` 25 (go-ahead while the opponent led last), `two_goal_lead` 5, `extends_lead` 0, `deficit_reduced_to_one` 10, `deficit_reduced` 0. At most one timing code: `very_late_goal` 15 (2nd half, minute ≥ 88), `late_goal` 10 (≥ 80), `first_half_added_time_goal` 5. Evidence (0): `opening_goal`, `potential_winning_goal` (go-ahead from minute 85), `win_probability_swing` (TVD ≥ 0.10), `big_chance_scored`, `low_xg_goal` (xG < 0.05) |
| Chance (one per shot) | `shot_attempt` 10; quality = larger of `chance_quality_xg` (round(100·xG), cap 55) and `big_chance` 40 — both derive from location, so only one counts; `shot_saved` 10; `big_chance_missed` 10 (missed/blocked big chance); `late_chance_close_game` 10 (≥ 80', margin ≤ 1). Evidence: `high_xg_chance` (xG ≥ 0.25), `xg_unavailable`, `followup_not_received` |
| Momentum shift | `momentum_shift` 50; `pressure_swing` 10 or `pressure_after_quiet_spell` 5; `strong_pressure` 5 (\|score\| ≥ 55) |
| Win-probability shift | `win_probability_shift` 50; `most_likely_outcome_changed` 5 |
| Yellow card | `yellow_card` 30; `late_card_close_game` 10 |
| Substitution | `substitution` 20; `goal_involved_player_substituted` 10; `booked_player_substituted` 5 |
| Milestones | `match_kickoff` 50, `halftime` 55, `second_half_kickoff` 35, `full_time` 80 |

Rationale: goals change the result, so they start in the high band, and game state
and time remaining raise them. Chance quality reuses the existing xG/big-chance
heuristics, and the outcome adds a little (a saved or squandered big chance is a
talking point). Late, close context makes the same chance or card matter more.
Momentum and probability alerts are "high, never critical" because they are model
readings, not events. Typical values: opening goal 75, late equaliser 90, late lead
change 95, big chance missed/saved 60, yellow 30, substitution 20. The weights are
**hand-chosen and illustrative**, not calibrated.

### Shot follow-ups

A `goal`/`saved` shot is held until the next accepted event, which the contract
requires to be its goal/save. **Save** → one `dangerous_chance` trigger about the
shot, enriched with goalkeeper, save result and save ID; the save never gets its own
evaluation. **Goal** → one `goal` trigger about the goal event, with the shot's
chance facts as evidence. **Anything else** (follow-up rejected) → the shot is
flushed on its own facts with `followup_not_received`; the score is unchanged and
`goal_event_id` stays `null`, so no goal is claimed.

### Momentum shifts

`PressureMonitor` adds hysteresis to the Phase 3D momentum score. A team **enters**
a pressure state at momentum ≥ 40 in its favour **and** decayed pressure ≥ 6.0;
it **leaves** below 20. One action weighs < 6 (1 + 1 + 4·xG, xG < 1), so entry
always needs more than one attacking action. Only entering is a signal
(`pressure_swing` if the opponent held a state within 300 s this period;
`pressure_after_quiet_spell` after ≥ 600 s balanced). Period-end markers can end a
state but never start one, and each period starts balanced with no history, so
Phase 3D's second-half reset is never reported as a shift or swing.

### Win-probability shifts

The three probabilities are one distribution; distance is total variation
(TVD = ½·Σ|Δp|). A shift fires when TVD from the **reference** reaches 0.20. The
reference starts as the pre-kickoff distribution and is reset by every emitted
trigger that reports probability (drift triggers and goals). Goal and full-time
events never produce a separate probability signal: the goal trigger carries the
swing; full time carries the resolved result. Between goals only time moves the
estimate, so drift means "time is changing the likely outcome" (e.g. the draw
becoming favourite at 0-0).

### Cooldowns and suppression

Only the recurring categories cool down: `momentum_shift` 300 s and
`win_probability_shift` 600 s of match clock, started by any emitted trigger that
includes the category (primary or evidence). Cooldowns are period-local (the clock
restarts at 45:00). Goals, full time and critical evaluations bypass them; one
category's cooldown never affects another. Suppressed evaluations remain in the
evaluation log and are attached to the next trigger.

### Determinism and leakage

Same events + config → identical evaluations, triggers and JSON. Incremental
processing equals prefix replay after every event; partial replay (`--until`)
does not flush a held shot. Metadata results (`final_score`, `added_time`) and
later events are never read (altering them does not change earlier triggers; tested).

### Example (seed 42, abridged)

```json
{"trigger_id": "sim_BOU_ARS_42_trg0567", "category": "goal", "importance_score": 75,
 "importance_level": "critical", "priority": 1, "team_id": "BOU",
 "source_event_id": "sim_BOU_ARS_42_e0567", "source_clock": {"period": 2, "minute": 56, "second": 44},
 "reason_codes": ["goal", "opening_goal", "go_ahead_goal", "win_probability_swing", "low_xg_goal", "shot_attempt", "chance_quality_xg"],
 "related_event_ids": ["sim_BOU_ARS_42_e0566", "sim_BOU_ARS_42_e0565"],
 "supporting_facts": {"score_before": {"home": 0, "away": 0}, "score_after": {"home": 1, "away": 0},
   "players": [{"player_id": "pl_155408", "team_id": "BOU", "name": "Lewis Cook", "role": "scorer"},
               {"player_id": "pl_200785", "team_id": "BOU", "name": "Tyler Adams", "role": "assister"}],
   "chance": {"shot_event_id": "sim_BOU_ARS_42_e0566", "xg": 0.0436, "big_chance": false, "creation": "assist"},
   "win_probability": {"before": {"home_win": 0.267, "draw": 0.465, "away_win": 0.267},
                       "after": {"home_win": 0.733, "draw": 0.208, "away_win": 0.059},
                       "total_variation_distance": 0.466, "most_likely_before": "draw", "most_likely_after": "home_win"}},
 "caveats": ["synthetic_match_data", "xg_heuristic_uncalibrated", "big_chance_location_heuristic",
             "momentum_recent_pressure_indicator", "win_probability_equal_strength_uncalibrated"]}
```

### Guidance for the future commentary agent

Comment only on emitted triggers (or medium evaluations for a ticker). Take every
number, name and score from `supporting_facts`, so a verifier can check each claim.
Present xG, momentum and win probability with their caveats, never as facts or
forecasts. `potential_winning_goal` means a late lead, not a win; only the full-time
trigger's `final_result`/`decisive_goal_event_id` say who won. Treat `null` as "not
available". Contract 1.0 records no tactics, intentions, injuries, red cards or
penalties; never infer them.

### Limitations

Weights and thresholds are hand-chosen, not tuned against real commentary or viewer
data; scores are rankings, not probabilities. All Phase 3 limitations carry over.
Simulated pressure is shot-dominated, so standalone momentum alerts are rare (most
momentum entries appear as evidence on the chance that caused them). A merged shot
trigger is published one accepted event after the shot (normally 1 s of match clock).

## AI commentary (Phase 5)

Commentary schema **1.1** (Phase 5.1). This is the interface for the match view. A recording is a folder with
`manifest.json` and one JSON Lines file per mode, one `CommentaryLine` per line, in playback order.
`python -m app.commentary schema` prints the JSON Schema of both, for generating frontend types.

1.1 replaced the fields `interrupts`, `attempts`, `rejected_issues` and `failure` of 1.0 with the `playback` and
`verification` objects. No released consumer read 1.0, so 1.0 recordings are not migrated: generate them again.

### `CommentaryLine`

| Field | Meaning |
|---|---|
| `commentary_schema_version` | `"1.1"` |
| `commentary_id` | `<match_id>_<mode>_<4 digits>`; deterministic; use it to drop repeated deliveries |
| `match_id`, `data_origin` | `data_origin` is always `"synthetic"` |
| `mode` | `broadcast`, `analyst`, `casual` |
| `order` | 1-based playback order within the mode |
| `kind` | `kickoff`, `play`, `chance`, `goal`, `goal_reaction`, `card`, `momentum`, `probability`, `halftime`, `second_half_kickoff`, `full_time` |
| `priority` | 1 critical … 4 routine (same scale as triggers) |
| `clock`, `score` | match clock and score after the last event covered |
| `from_sequence`, `to_sequence`, `event_ids` | events the line was written from; nothing after `to_sequence` was known |
| `focus_event_id` | the one event to highlight: the shot, goal or card, otherwise the last event covered |
| `team_ids`, `players` | who the text names, in order; `players` items are `{player_id, team_id, name}`. IDs match rosters and events |
| `playback` | see below |
| `verification` | see below |
| `trigger_id` | Phase 4 trigger behind the line, else `null` |
| `text`, `emotion` | the words; `calm`, `building`, `excited`, `explosive`, `reflective` |
| `speech` | `text` as spoken ("two nil"), `words_per_minute`, `estimated_seconds`, `pause_before_seconds`, `pause_after_seconds` |
| `source` | `azure` or `fallback`; `cached` is `true` when an earlier Azure reply was reused |
| `model`, `prompt_version` | `model` is `null` for fallback |
| `latency_seconds` | time Azure took, all drafts included; excludes waiting for quota |

**`playback`**

| Field | Meaning |
|---|---|
| `cue_seconds` | seconds since the period kicked off (not since the match began); the line must not start earlier |
| `delivery` | `pre_generated`: written before playback, so it can start on its cue. `live`: written while the match ran, so it exists only after `latency_seconds` plus any quota wait |
| `interrupts` | `true`: may cut off an interruptible line that is playing, and replaces those waiting |
| `interruptible` | `true` for priority 3–4 |
| `expires_after_seconds` | drop the line if it has waited this long (25 s for routine lines); `null`: never drop |

**`verification`**

| Field | Meaning |
|---|---|
| `status` | `passed`: the text passed the fact check. `repaired`: false sentences were removed, or a missing score or shot result added. `fallback`: deterministic text |
| `drafts` | model replies considered |
| `findings`, `repairs` | what the checker reported on all drafts, and what was changed. For developers, not for display |
| `failure` | why the model was not used, else `null` |

**`manifest.json` (`CommentaryManifest`)**: `match_id`, `data_origin`, `delivery`, `prompt_version`, `home` and `away`
(`team_id`, `name`, `short_name`, `side`), `period_length_seconds` (actual length including added time) and `tracks`. Each
track has `mode`, `file`, `lines` and a `schedule` of `{commentary_id, period, start_seconds, end_seconds, status}`:
a ready-made timetable for one voice, in seconds since that period kicked off, never overlapping and never before the
cue. `status` is `played`, `interrupted`, `superseded` or `stale` (the last two are not heard). The manifest is written after the match and reveals
its length, so a live view must not use it.

**Keeping views in step.** Drive everything from one match clock. Pitch and scoreboard follow events by `sequence`; a
line may be shown once the event at `to_sequence` has been applied, and its `score` then equals the scoreboard. Tests
check that every ID exists in the match, that `clock` and `score` equal those of the last event, and that
the timetable never runs ahead of the action. When playing faster than real time, spoken lines no longer fit: show text only.

`goal` and `goal_reaction` share the same `clock` and `to_sequence`; `order` separates them.

### `FactSheet` (internal, inside `CommentaryMoment`)

The `*_lines` are the only match facts in the prompt. The structured fields (`mentionable`, `passage_players`, `beats`, `turnovers`, `signals`, `pass_chains`, `duels`, `actors`, `goals`, `stats`) are what the verifier checks against. Both come from the same accepted events and snapshots. `minute` is the football minute (clock 66:12 is minute 67).

### Checker findings

Hard (the sentence is removed, or the draft refused): `player_not_involved`, `not_in_this_passage`, `no_such_turnover`, `unknown_name`, `wrong_team`, `unsupported_detail`, `wrong_score`, `wrong_leader`, `wrong_time`, `wrong_statistic`, `unsupported_number`, `unqualified_estimate`, `event_did_not_happen`, `wrong_outcome`, `wrong_participants`, `future_leak`, `missing_key_fact`, `empty`.
Soft (recorded, never costs a request): `too_long`, `repeated_opening`, `repeated_phrase`.

## Match bundle (Phase 6)

`GET /api/match?home=ARS&away=LIV&seed=5` on the local server (`app.web`). `seed` is optional. Errors: `{"error": "..."}` with status 400, 404 or 500. `GET /api/teams` returns `teams` and the `demo` fixture.

Optional `home_lineup` and `away_lineup` choose the players: `formation;starting eleven;bench`, with player IDs separated by commas, e.g. `4-3-3;pl_1,...;pl_12,...`. The eleven must fit the formation by registered position; the bench holds up to 9; nobody twice. Within a position, the order given is the order from the team's left to its right. Anything else is refused with status 400.

`GET /api/squads?home=ARS&away=LIV&seed=5` returns `formations` (players per position) and, for `home` and `away`, `players` (everyone who can be picked, as in the line-ups) and `lineup` (`formation`, `starting_xi`, `bench`): the line-up this match uses if none is sent. Sending exactly that line-up gives exactly the same match. Any other choice gives another match, whose `match_id` ends in `_xi` and a code made from both line-ups.

| Field | Meaning |
|---|---|
| `bundle_version` | `"1.0"` |
| `data_origin` | always `"synthetic"` |
| `metadata` | `MatchMetadata` **without** `final_score`, so the page cannot reveal it |
| `period_length_seconds` | `{"1": ..., "2": ...}` as in the commentary manifest |
| `events` | the event contract 1.0, unchanged |
| `analytics` | one entry per accepted event, first entry before kick-off (`sequence` 0): `score` `[home, away]`, `momentum` (-100 to 100), `win` `[home, draw, away]`, and `home` / `away` numbers. `possession` is null while unknown |
| `commentary` | per mode, the lines that would be heard: `id`, `period`, `start` and `end` (seconds since the period began), `minute`, `to_sequence`, `kind`, `priority`, `emotion`, `text`, `source` |
| `commentary_source` | `"azure"` (a recording that fits this exact match) or `"template"` |

A match ID does not fully identify a match: the same teams, line-ups and seed give a different match when the fixture was drawn at random. A recording is therefore used only if every line's clock and players fit the events.
