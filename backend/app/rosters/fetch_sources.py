"""Download snapshots of the official Premier League sources used for rosters.

This is the ONLY module in the project that makes network requests, and it only
runs when invoked explicitly:

    python -m app.rosters.fetch_sources

It saves raw copies into ``data/sources/premier_league_2026_27/`` together with
a ``sources.json`` file recording URLs and retrieval times. The offline builder
(``python -m app.rosters.build``) then turns those snapshots into
``data/teams/*.json``. The simulator never touches the network.

Sources:
* Official 2026/27 squad lists article (registration status, legal names).
* Official 2026/27 squad numbers article (shirt numbers).
* The Premier League data API that powers premierleague.com/en/players and the
  club squad pages (positions, PL player IDs): the per-club squad endpoint and
  the season-wide player list. It is unauthenticated and undocumented, so it
  may change without notice.
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from app.paths import ROSTER_SOURCES_2026_27

SEASON_LABEL = "2026/27"
PL_API_SEASON_ID = "2026"  # The PL API identifies a season by its starting year.
PL_API_BASE = "https://sdp-prem-prod.premier-league-prod.pulselive.com/api"

SQUAD_LISTS_URL = (
    "https://www.premierleague.com/en/news/4706139/see-all-the-202627-premier-league-squad-lists"
)
SQUAD_NUMBERS_URL = (
    "https://www.premierleague.com/en/news/4725682/"
    "all-20-premier-league-clubs-squad-numbers-for-202627-season"
)
TEAMS_URL = f"{PL_API_BASE}/v1/competitions/8/seasons/{PL_API_SEASON_ID}/teams?_limit=50"
PLAYERS_URL = f"{PL_API_BASE}/v1/competitions/8/seasons/{PL_API_SEASON_ID}/players?_limit=100"
SQUAD_URL_TEMPLATE =f"{PL_API_BASE}/v2/competitions/8/seasons/{PL_API_SEASON_ID}/teams/{{pl_team_id}}/squad"

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) InsideTheGame-roster-snapshot/1.0"


def download(url: str) -> bytes:
    """Fetch a URL and return the raw response body."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def fetch_all(output_dir: Path = ROSTER_SOURCES_2026_27) -> None:
    """Download every source file and write ``sources.json`` metadata."""
    squads_dir = output_dir / "api_squads"
    squads_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []

    def save(url: str, relative_path: str, title: str, used_for: str) -> bytes:
        print(f"Fetching {url}", file=sys.stderr)
        body = download(url)
        (output_dir / relative_path).write_bytes(body)
        records.append(
            {
                "file": relative_path,
                "title": title,
                "url": url,
                "retrieved_at": utc_now_iso(),
                "used_for": used_for,
            }
        )
        return body

    save(
        SQUAD_LISTS_URL,
        "squad_lists.html",
        "Premier League: See all the 2026/27 Premier League squad lists",
        "Registered 25-man squads and Under-21 lists, legal names, home-grown flags",
    )
    save(
        SQUAD_NUMBERS_URL,
        "squad_numbers.html",
        "Premier League: All 20 Premier League clubs' squad numbers for 2026/27 season",
        "Verified shirt numbers",
    )
    teams_body = save(
        TEAMS_URL,
        "api_teams.json",
        "Premier League data API: 2026/27 competition teams",
        "Club list, PL team IDs, abbreviations, stadiums",
    )

    # Season-wide player list (paginated). Covers registered players who are
    # missing from the club squad endpoint, including Under-21 players.
    all_players: list[dict] = []
    next_token: str | None = None
    while True:
        url = PLAYERS_URL + (f"&_next={urllib.parse.quote(next_token)}" if next_token else "")
        page = json.loads(download(url))
        all_players.extend(page["data"])
        next_token = page["pagination"].get("_next")
        if not next_token:
            break
    (output_dir / "api_players.json").write_text(
        json.dumps({"data": all_players}, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    records.append(
        {
            "file": "api_players.json",
            "title": "Premier League data API: 2026/27 competition players (all pages)",
            "url": PLAYERS_URL,
            "retrieved_at": utc_now_iso(),
            "used_for": "Positions and PL player IDs for registered players not in the club squad endpoint",
        }
    )
    print(f"Fetched {len(all_players)} season players", file=sys.stderr)

    teams = json.loads(teams_body)["data"]
    for team in teams:
        save(
            SQUAD_URL_TEMPLATE.format(pl_team_id=team["id"]),
            f"api_squads/{team['abbr']}.json",
            f"Premier League data API: 2026/27 squad for {team['name']}",
            "Player positions, PL player IDs, display names, shirt numbers",
        )

    metadata = {"season": SEASON_LABEL, "sources": records}
    (output_dir / "sources.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"Saved {len(records)} source files to {output_dir}", file=sys.stderr)


if __name__ == "__main__":
    fetch_all()
