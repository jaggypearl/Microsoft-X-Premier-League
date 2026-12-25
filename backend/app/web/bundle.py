"""Everything the website needs to play one match, in a single JSON document.

The browser draws and plays. Events, statistics, estimates and commentary all come from the existing Python
engines, so the website never calculates a score or a statistic itself.
"""

import asyncio
import random
import re

from app.analytics.engine import AnalyticsEngine
from app.analytics.models import MatchAnalyticsSnapshot, TeamStatistics
from app.commentary.models import CommentaryLine, CommentaryManifest
from app.commentary.pipeline import build_manifest, load_recording, plan_document, render
from app.models.match import MatchDocument, TeamSheet
from app.paths import COMMENTARY_DIR
from app.rosters.loader import load_all_rosters
from app.simulator.engine import automatic_sheets, generate_match
from app.simulator.lineups import FORMATIONS, LineupChoice, LineupError, selectable_players, to_lineup_player
from app.state.ingestion import MatchIngestor

BUNDLE_VERSION = "1.0"
MODES = ("broadcast", "analyst", "casual")
DEMO = {"home": "HUL", "away": "BRE", "seed": 7}   # has a recording written by Azure (generated data, not in Git)
MAX_SEED = 2**31 - 1


class BundleError(ValueError):
    """The request cannot produce a match; the message is safe to show."""


def list_teams() -> list[dict]:
    clubs = [roster.club for roster in load_all_rosters().values()]
    return [{"team_id": c.team_id, "name": c.name, "short_name": c.short_name, "stadium": c.stadium, "city": c.city}
            for c in sorted(clubs, key=lambda c: c.name)]


def check_fixture(home: str, away: str, seed: int) -> None:
    known = {team["team_id"] for team in list_teams()}
    if home not in known or away not in known:
        raise BundleError("Unknown team.")
    if home == away:
        raise BundleError("Pick two different teams.")
    if not 1 <= seed <= MAX_SEED:
        raise BundleError(f"The match code must be between 1 and {MAX_SEED}.")


def list_squads(home: str, away: str, seed: int) -> dict:
    """Everyone who can be picked, and the line-ups this match gets if nobody changes them."""
    check_fixture(home, away, seed)
    rosters = load_all_rosters()
    sheets = automatic_sheets(random.Random(seed), rosters, *drawn_or_named(home, away, seed))
    return {
        "formations": {name: {position.value: count for position, count in slots.items()} for name, slots in FORMATIONS.items()},
        **{side: {
            "players": [to_lineup_player(p).model_dump(mode="json") for p in selectable_players(rosters[sheet.team_id])],
            "lineup": {"formation": sheet.formation, "starting_xi": [p.player_id for p in sheet.starting_xi],
                       "bench": [p.player_id for p in sheet.bench]},
        } for side, sheet in zip(("home", "away"), sheets)},
    }


def parse_lineup(text: str) -> LineupChoice:
    """``4-3-3;pl_1,pl_2,...;pl_12,...``: formation, starting eleven, bench."""
    try:
        formation, starters, bench = text.split(";")
    except ValueError:
        raise BundleError("The line-up could not be read.") from None
    return LineupChoice(formation, tuple(starters.split(",")), tuple(bench.split(",")) if bench else ())


def build_bundle(home: str, away: str, seed: int, home_lineup: str | None = None, away_lineup: str | None = None) -> dict:
    check_fixture(home, away, seed)
    lineups = {team: parse_lineup(text) for team, text in ((home, home_lineup), (away, away_lineup)) if text}
    try:
        document = make_match(home, away, seed, lineups)
    except LineupError as error:
        raise BundleError(str(error)) from error
    manifest, lines = commentary_for(document)
    metadata = document.metadata.model_dump(mode="json")
    # The result stays out, so nothing on the page can give it away before full time.
    metadata.pop("final_score")
    return {
        "bundle_version": BUNDLE_VERSION,
        "data_origin": "synthetic",
        "metadata": metadata,
        "period_length_seconds": manifest.period_length_seconds,
        "events": [event.model_dump(mode="json") for event in document.events],
        "analytics": analytics_frames(document),
        "commentary": {track.mode: playable_lines(track, lines[track.mode]) for track in manifest.tracks},
        "commentary_source": "azure" if any(line.source == "azure" for items in lines.values() for line in items) else "template",
    }


def drawn_or_named(home: str, away: str, seed: int) -> tuple[str | None, str | None]:
    """The demo was recorded from a random fixture. Choosing the same teams by hand uses the seed differently
    and gives another match under the same ID, so the demo has to be rebuilt the way it was made."""
    if {"home": home, "away": away, "seed": seed} == DEMO:
        sheets: tuple[TeamSheet, TeamSheet] = automatic_sheets(random.Random(seed), load_all_rosters(), None, None)
        if tuple(sheet.team_id for sheet in sheets) == (home, away):
            return None, None
    return home, away


def make_match(home: str, away: str, seed: int, lineups: dict[str, LineupChoice] | None = None) -> MatchDocument:
    named_home, named_away = drawn_or_named(home, away, seed)
    return generate_match(seed=seed, home=named_home, away=named_away, lineups=lineups)


def commentary_for(document: MatchDocument) -> tuple[CommentaryManifest, dict[str, list[CommentaryLine]]]:
    """A saved recording of exactly this match if there is one, otherwise template lines. Never calls Azure."""
    folder = COMMENTARY_DIR / ("demo_seed7" if is_demo(document) else document.metadata.match_id)
    if re.fullmatch(r"\w+", folder.name) and (folder / "manifest.json").is_file():
        manifest = CommentaryManifest.model_validate_json((folder / "manifest.json").read_text(encoding="utf-8"))
        if manifest.match_id == document.metadata.match_id and {t.mode for t in manifest.tracks} == set(MODES):
            lines = {t.mode: load_recording(folder / f"{t.mode}.jsonl") for t in manifest.tracks}
            if recording_fits(document, lines):
                return manifest, lines
    plan = plan_document(document, MODES)
    lines = asyncio.run(render(plan, None))
    return build_manifest(plan, lines, "pre_generated"), lines


def recording_fits(document: MatchDocument, lines: dict[str, list[CommentaryLine]]) -> bool:
    """Same ID is not enough: rosters or the simulator may have changed since. Every line's clock must match its event."""
    clocks = {e.sequence_number: (e.period, e.minute, e.second) for e in document.events}
    players = {p.player_id for sheet in (document.metadata.home_team, document.metadata.away_team) for p in sheet.starting_xi + sheet.bench}
    return all(clocks.get(line.to_sequence) == (line.clock.period, line.clock.minute, line.clock.second)
               and all(p.player_id in players for p in line.players) for items in lines.values() for line in items)


def is_demo(document: MatchDocument) -> bool:
    meta = document.metadata
    return (meta.home_team.team_id, meta.away_team.team_id, meta.simulation.seed) == (DEMO["home"], DEMO["away"], DEMO["seed"])


def playable_lines(track, lines: list[CommentaryLine]) -> list[dict]:
    """Lines joined with the timetable. Lines nobody would have heard are left out."""
    by_id = {line.commentary_id: line for line in lines}
    result = []
    for slot in track.schedule:
        line = by_id.get(slot.commentary_id)
        if line is None or slot.status not in ("played", "interrupted"):
            continue
        result.append({
            "id": slot.commentary_id, "period": slot.period, "start": slot.start_seconds, "end": slot.end_seconds,
            "minute": line.clock.minute, "to_sequence": line.to_sequence, "kind": line.kind, "priority": line.priority,
            "emotion": line.emotion, "text": line.text, "source": line.source,
        })
    return result


def analytics_frames(document: MatchDocument) -> list[dict]:
    """Statistics as they stood after every accepted event."""
    ingestor = MatchIngestor(document.metadata)
    engine = AnalyticsEngine(ingestor.live_snapshot())
    frames = [frame(engine.snapshot(), 0)]
    for event in document.events:
        result = ingestor.ingest_event(event)
        if result.status == "applied":
            engine.consume(result, ingestor.live_snapshot())
            frames.append(frame(engine.snapshot(), event.sequence_number))
    return frames


def frame(snapshot: MatchAnalyticsSnapshot, sequence: int) -> dict:
    win = snapshot.win_probability
    return {
        "sequence": sequence, "score": [snapshot.score.home, snapshot.score.away],
        "momentum": round(snapshot.momentum.score, 1),
        "win": [round(win.home_win, 3), round(win.draw, 3), round(win.away_win, 3)],
        "home": team_numbers(snapshot.home), "away": team_numbers(snapshot.away),
    }


def team_numbers(team: TeamStatistics) -> dict:
    possession = team.possession_estimate_percentage
    return {
        "possession": None if possession is None else round(possession), "shots": team.shots, "on_target": team.shots_on_target,
        "xg": round(team.xg, 2), "big_chances": team.big_chances, "passes": team.passes_completed,
        "pass_percentage": round(team.pass_completion_percentage), "tackles": team.tackles, "fouls": team.fouls_committed,
        "saves": team.saves, "yellow_cards": team.yellow_cards,
    }
