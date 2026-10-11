"""Build ``data/teams/*.json`` from the saved official source snapshots.

Run (offline, deterministic):

    python -m app.rosters.build

How the three official sources are combined, per club:

1. **Squad lists article** -> who is registered (25-man squad or Under-21 list),
   legal name, home-grown flag, "(Loan)" annotation.
2. **PL data API squad** -> position, PL player ID, display name. Each API player
   is matched to a squad-list entry by name (see ``match_api_to_registered``).
3. **Squad numbers article** -> verified shirt number, matched to API players by
   shirt number and confirmed by name.

A player is written to the roster only when they are on an official squad list
AND have a position from the PL API (or a documented manual entry). Everything
else is recorded under ``excluded`` with a reason, never silently dropped or
guessed.

To refresh rosters later: run ``python -m app.rosters.fetch_sources`` and then
this builder. Simulation code does not change.
"""

from __future__ import annotations

import html
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from app.models.roster import (
    Club,
    ExcludedEntry,
    ManifestEntry,
    Player,
    Position,
    Registration,
    RosterManifest,
    SourceReference,
    TeamRoster,
)
from app.paths import ROSTER_SOURCES_2026_27, TEAMS_DIR
from app.rosters.clubs import CLUBS, SEASON

API_POSITION_TO_POSITION = {
    "Goalkeeper": Position.GK,
    "Defender": Position.DEF,
    "Midfielder": Position.MID,
    "Forward": Position.FWD,
}


# ---------------------------------------------------------------------------
# Small data holders used only while building
# ---------------------------------------------------------------------------


@dataclass
class RegisteredEntry:
    """One line from the official squad lists article."""

    registered_name: str
    registration: Registration
    home_grown: bool
    loan_annotation: bool
    tokens: set[str] = field(default_factory=set)
    surname_tokens: set[str] = field(default_factory=set)


@dataclass
class NumberEntry:
    """One line from the official squad numbers article."""

    shirt_number: int
    name: str


@dataclass
class ApiPlayer:
    """A player from the PL data API, normalised across the two endpoints."""

    pl_player_id: str
    display_name: str
    first_name: str
    last_name: str
    api_position: str
    shirt_number: int | None
    on_loan_at_club: bool
    in_club_squad: bool  # True if listed by the club squad endpoint.


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------


# Letters that Unicode decomposition does not turn into plain ASCII.
SPECIAL_LETTERS = str.maketrans(
    {"ø": "o", "Ø": "O", "ß": "ss", "æ": "ae", "Æ": "AE", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "ı": "i"}
)


def name_tokens(name: str) -> set[str]:
    """Lowercase, accent-free word tokens: 'Gabriel Magalhães' -> {'gabriel', 'magalhaes'}."""
    decomposed = unicodedata.normalize("NFKD", name.translate(SPECIAL_LETTERS))
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    ascii_only = ascii_only.replace("'", "").replace("’", "")
    return {token for token in re.split(r"[^a-z0-9]+", ascii_only.lower()) if token}


def legal_to_full_name(registered_name: str) -> str:
    """'Raya Martin, David' -> 'David Raya Martin'. Names without a comma are kept."""
    if "," not in registered_name:
        return registered_name.strip()
    surname, given = registered_name.split(",", 1)
    return f"{given.strip()} {surname.strip()}".strip()


def article_sections(raw_html: str) -> dict[str, list[str]]:
    """Split a PL news article into {club heading: [text lines]}.

    Club sections are an <h5> heading followed by <p> blocks with one item
    per <br /> line. Text after a section's paragraphs (widgets, footers) is
    ignored because only <p> content is read.
    """
    sections: dict[str, list[str]] = {}
    parts = re.split(r"<h5[^>]*>(.*?)</h5>", raw_html, flags=re.S)
    # parts = [before, heading1, body1, heading2, body2, ...]
    for heading_html, body in zip(parts[1::2], parts[2::2]):
        heading = clean_text(heading_html)
        lines: list[str] = []
        for paragraph in re.findall(r"<p[^>]*>(.*?)</p>", body, flags=re.S):
            for piece in re.split(r"<br\s*/?>", paragraph):
                text = clean_text(piece)
                if text:
                    lines.append(text)
        sections[heading] = lines
    return sections


def clean_text(fragment: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", fragment))
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


# ---------------------------------------------------------------------------
# Source parsers
# ---------------------------------------------------------------------------


def parse_registered_entries(lines: list[str]) -> list[RegisteredEntry]:
    """Parse one club's squad-list lines into registered entries."""
    entries: list[RegisteredEntry] = []
    current: Registration | None = None
    for line in lines:
        lowered = line.lower()
        if "squad players" in lowered:
            current = Registration.SQUAD_25
            continue
        if lowered.startswith("u21 players"):
            current = Registration.U21
            continue
        if current is None:
            continue

        name = line
        loan = False
        if "(loan)" in name.lower():
            loan = True
            name = re.sub(r"\(loan\)", "", name, flags=re.I).strip()
        home_grown = False
        if name.endswith("*"):
            home_grown = True
            name = name.rstrip("*").strip()
        elif name.endswith(" HG"):  # One club's list uses "HG" instead of "*".
            home_grown = True
            name = name[: -len(" HG")].strip()

        surname = name.split(",", 1)[0]
        entries.append(
            RegisteredEntry(
                registered_name=name,
                registration=current,
                home_grown=home_grown,
                loan_annotation=loan,
                tokens=name_tokens(name),
                surname_tokens=name_tokens(surname),
            )
        )
    return entries


def parse_number_entries(lines: list[str]) -> list[NumberEntry]:
    entries = []
    for line in lines:
        match = re.match(r"^(\d{1,2})\s+(.+)$", line)
        if match:
            entries.append(NumberEntry(int(match.group(1)), match.group(2).strip()))
    return entries


def club_api_pool(pl_team_id: str, squad_players: list[dict], season_players: list[dict]) -> list[ApiPlayer]:
    """Merge the club squad endpoint and the season player list for one club.

    The squad endpoint is preferred when a player appears in both. Placeholder
    "Trialist" records in the season list are skipped.
    """
    pool: dict[str, ApiPlayer] = {}
    for raw in season_players:
        team = raw.get("currentTeam") or {}
        name = raw.get("name") or {}
        if str(team.get("id")) != pl_team_id or name.get("firstName") == "Trialist":
            continue
        first, last = name.get("firstName", ""), name.get("lastName", "")
        pl_id = str(raw["id"]["playerId"])
        pool[pl_id] = ApiPlayer(
            pl_player_id=pl_id,
            display_name=name.get("knownName") or f"{first} {last}".strip(),
            first_name=first,
            last_name=last,
            api_position=raw.get("position", ""),
            shirt_number=raw.get("shirtNum"),
            on_loan_at_club=bool(team.get("loan")),
            in_club_squad=False,
        )
    for raw in squad_players:
        name = raw["name"]
        pl_id = str(raw["id"])
        pool[pl_id] = ApiPlayer(
            pl_player_id=pl_id,
            display_name=name["display"],
            first_name=name.get("first", ""),
            last_name=name.get("last", ""),
            api_position=raw.get("position", ""),
            shirt_number=raw.get("shirtNum"),
            on_loan_at_club=bool(raw.get("loan")),
            in_club_squad=True,
        )
    return sorted(pool.values(), key=lambda p: (not p.in_club_squad, p.pl_player_id))


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def match_api_to_registered(
    pool: list[ApiPlayer],
    registered: list[RegisteredEntry],
    manual_matches: dict[str, str],
) -> dict[str, RegisteredEntry]:
    """Return {pl_player_id: RegisteredEntry} for API players on an official list.

    Matching passes, strictest first (each registered entry is used once):
      1. manual override from manual_overrides.json (documented exceptions)
      2. every token of the API display name appears in the legal name
      3. every token of the API first+last name appears in the legal name
      4. the API last name appears in the legal surname
         (e.g. 'Tammy Abraham' -> 'Bakumo-Abraham, Kevin ...')
    A pass only accepts a match when exactly one remaining entry qualifies.
    """
    result: dict[str, RegisteredEntry] = {}
    by_name = {entry.registered_name: entry for entry in registered}
    used: set[str] = set()

    for pl_id, registered_name in manual_matches.items():
        if registered_name not in by_name:
            raise ValueError(f"Manual match for {pl_id} names unknown entry {registered_name!r}")
        result[pl_id] = by_name[registered_name]
        used.add(registered_name)

    def run_pass(wanted_tokens, entry_tokens) -> None:
        for player in pool:
            if player.pl_player_id in result:
                continue
            wanted = wanted_tokens(player)
            if not wanted:
                continue
            candidates = [
                entry
                for entry in registered
                if entry.registered_name not in used and wanted <= entry_tokens(entry)
            ]
            if len(candidates) == 1:
                result[player.pl_player_id] = candidates[0]
                used.add(candidates[0].registered_name)

    run_pass(lambda p: name_tokens(p.display_name), lambda e: e.tokens)
    run_pass(lambda p: name_tokens(f"{p.first_name} {p.last_name}"), lambda e: e.tokens)
    run_pass(lambda p: name_tokens(p.last_name), lambda e: e.surname_tokens)
    return result


def match_numbers_to_api(
    numbers: list[NumberEntry], pool: list[ApiPlayer]
) -> tuple[dict[str, NumberEntry], list[NumberEntry]]:
    """Match article shirt numbers to API players. Returns (matched, unmatched).

    A match needs the same shirt number AND at least one shared name token, so
    a number re-used by a different player is never attached by accident.
    Otherwise an exact name match is accepted (the API number may be stale).
    """
    matched: dict[str, NumberEntry] = {}
    unmatched: list[NumberEntry] = []
    for entry in numbers:
        entry_tokens = name_tokens(entry.name)
        by_number = [
            p
            for p in pool
            if p.shirt_number == entry.shirt_number and entry_tokens & name_tokens(p.display_name)
        ]
        same_name = [p for p in pool if name_tokens(p.display_name) == entry_tokens]
        if len(by_number) == 1:
            matched[by_number[0].pl_player_id] = entry
        elif len(same_name) == 1:
            matched[same_name[0].pl_player_id] = entry
        else:
            unmatched.append(entry)
    return matched, unmatched


# ---------------------------------------------------------------------------
# Building one club
# ---------------------------------------------------------------------------


def build_club_roster(
    club_info: dict[str, str],
    api_team: dict,
    pool: list[ApiPlayer],
    registered: list[RegisteredEntry],
    numbers: list[NumberEntry],
    manual: dict,
    roster_version: str,
    sources: list[SourceReference],
) -> TeamRoster:
    """Combine one club's sources into a validated TeamRoster.

    Inclusion rule:
      * 25-man squad players are included when a verified position exists.
      * Under-21 players are included only when they are also "first-team
        relevant": listed by the club squad endpoint or given a number in the
        squad numbers article. Other registered U21s are listed in `excluded`.
    """
    team_id = club_info["team_id"]
    manual_matches = {
        item["pl_player_id"]: item["registered_name"] for item in manual.get("matches", {}).get(team_id, [])
    }
    api_to_reg = match_api_to_registered(pool, registered, manual_matches)
    api_to_number, unmatched_numbers = match_numbers_to_api(numbers, pool)

    players: list[Player] = []
    excluded: list[ExcludedEntry] = []
    included_names: set[str] = set()
    excluded_reasons: dict[str, str] = {}

    for api_player in pool:
        pl_id = api_player.pl_player_id
        entry = api_to_reg.get(pl_id)
        if entry is None:
            # Only report squad-endpoint players; the season list also holds
            # many academy players who are simply not first-team relevant.
            if api_player.in_club_squad:
                excluded.append(
                    ExcludedEntry(
                        name=api_player.display_name,
                        source="pl_api",
                        reason="Listed by the PL API club squad but not on the club's official 2026/27 squad lists.",
                    )
                )
            continue

        number_entry = api_to_number.get(pl_id)
        if entry.registration is Registration.U21 and not (api_player.in_club_squad or number_entry):
            excluded_reasons[entry.registered_name] = (
                "Registered Under-21 player outside the club's first-team squad data and the "
                "squad numbers article; not treated as first-team relevant in V1."
            )
            continue

        position = API_POSITION_TO_POSITION.get(api_player.api_position)
        if position is None:
            excluded_reasons[entry.registered_name] = f"Unrecognised API position {api_player.api_position!r}."
            continue

        notes: list[str] = []
        if number_entry is not None:
            shirt_number = number_entry.shirt_number
            number_source = "squad_numbers_article"
            if api_player.shirt_number and api_player.shirt_number != shirt_number:
                notes.append(f"PL API lists shirt number {api_player.shirt_number}; article value used.")
        elif api_player.shirt_number:
            shirt_number = api_player.shirt_number
            number_source = "pl_api"
        else:
            shirt_number = None
            number_source = None

        available = True
        if entry.loan_annotation:
            # The squad list marks some players "(Loan)" without defining it.
            # We cannot tell whether they are currently at the club, so the
            # simulator does not pick them.
            available = False
            notes.append("Marked '(Loan)' on the official squad list; excluded from selection.")
        if not api_player.in_club_squad:
            notes.append("Position taken from the PL API season player list (not the club squad endpoint).")

        players.append(
            Player(
                player_id=f"pl_{pl_id}",
                pl_player_id=pl_id,
                team_id=team_id,
                display_name=api_player.display_name,
                full_name=legal_to_full_name(entry.registered_name),
                registered_name=entry.registered_name,
                shirt_number=shirt_number,
                shirt_number_source=number_source,
                position=position,
                position_source="pl_api",
                registration=entry.registration,
                home_grown=entry.home_grown,
                on_loan_at_club=api_player.on_loan_at_club,
                available_for_selection=available,
                notes=notes,
            )
        )
        included_names.add(entry.registered_name)

    for entry in registered:
        if entry.registered_name in included_names:
            continue
        reason = excluded_reasons.get(entry.registered_name)
        if reason is None and entry.registration is Registration.U21:
            reason = "Registered Under-21 player with no matching record in the official PL API data, so no verified position."
        elif reason is None:
            reason = "On the 25-man squad list but no matching player with a verified position in the official PL data."
        excluded.append(ExcludedEntry(name=entry.registered_name, source="squad_lists_article", reason=reason))

    for entry in unmatched_numbers:
        excluded.append(
            ExcludedEntry(
                name=f"{entry.shirt_number} {entry.name}",
                source="squad_numbers_article",
                reason="Shirt number entry could not be matched to an official PL API player for this club.",
            )
        )

    players.sort(key=lambda p: (p.shirt_number is None, p.shirt_number or 0, p.display_name))
    stadium = api_team.get("stadium") or {}
    club = Club(
        team_id=team_id,
        name=club_info["name"],
        short_name=api_team.get("shortName", club_info["name"]),
        file_slug=club_info["file_slug"],
        pl_team_id=str(api_team["id"]),
        stadium=stadium.get("name"),
        city=stadium.get("city"),
    )
    return TeamRoster(
        roster_version=roster_version,
        season=SEASON,
        club=club,
        players=players,
        excluded=excluded,
        sources=sources,
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build_all(source_dir: Path = ROSTER_SOURCES_2026_27, teams_dir: Path = TEAMS_DIR) -> RosterManifest:
    """Build every club file plus ``manifest.json``. Returns the manifest."""
    metadata = load_json(source_dir / "sources.json")
    source_records = metadata["sources"]
    retrieved_date = min(record["retrieved_at"] for record in source_records)[:10]
    roster_version = f"2026-27.{retrieved_date}"

    manual_path = source_dir / "manual_overrides.json"
    manual = load_json(manual_path) if manual_path.exists() else {}

    squad_sections = article_sections((source_dir / "squad_lists.html").read_text(encoding="utf-8"))
    number_sections = article_sections((source_dir / "squad_numbers.html").read_text(encoding="utf-8"))
    api_teams = {team["abbr"]: team for team in load_json(source_dir / "api_teams.json")["data"]}
    season_players = load_json(source_dir / "api_players.json")["data"]

    def refs(*files: str) -> list[SourceReference]:
        return [
            SourceReference(title=r["title"], url=r["url"], retrieved_at=r["retrieved_at"], used_for=r["used_for"])
            for r in source_records
            if r["file"] in files
        ]

    teams_dir.mkdir(parents=True, exist_ok=True)
    manifest_entries: list[ManifestEntry] = []
    for club_info in CLUBS:
        team_id = club_info["team_id"]
        heading = club_info["article_heading"]
        if heading not in squad_sections:
            raise ValueError(f"Squad lists article has no section titled {heading!r}")
        if heading not in number_sections:
            raise ValueError(f"Squad numbers article has no section titled {heading!r}")
        if team_id not in api_teams:
            raise ValueError(f"PL API team list has no club with abbreviation {team_id!r}")

        api_team = api_teams[team_id]
        squad_file = f"api_squads/{team_id}.json"
        pool = club_api_pool(str(api_team["id"]), load_json(source_dir / squad_file)["players"], season_players)
        roster = build_club_roster(
            club_info=club_info,
            api_team=api_team,
            pool=pool,
            registered=parse_registered_entries(squad_sections[heading]),
            numbers=parse_number_entries(number_sections[heading]),
            manual=manual,
            roster_version=roster_version,
            sources=refs("squad_lists.html", "squad_numbers.html", "api_teams.json", "api_players.json", squad_file),
        )
        file_name = f"{club_info['file_slug']}.json"
        write_json(teams_dir / file_name, roster.model_dump(mode="json"))
        manifest_entries.append(ManifestEntry(team_id=team_id, name=club_info["name"], file=file_name))
        selectable = sum(p.available_for_selection for p in roster.players)
        print(
            f"{team_id}: {len(roster.players)} players ({selectable} selectable), "
            f"{len(roster.excluded)} excluded entries",
            file=sys.stderr,
        )

    manifest = RosterManifest(
        roster_version=roster_version,
        season=SEASON,
        competition="Premier League",
        teams=manifest_entries,
    )
    write_json(teams_dir / "manifest.json", manifest.model_dump(mode="json"))
    return manifest


if __name__ == "__main__":
    build_all()
