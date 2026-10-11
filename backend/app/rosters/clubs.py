"""The 20 clubs of the 2026/27 Premier League season.

This is the single expected-club list shared by the roster builder and the
roster verifier. `team_id` is the official Premier League abbreviation;
`article_heading` is how the club is titled in the official PL articles.
"""

SEASON = "2026/27"

CLUBS: list[dict[str, str]] = [
    {"team_id": "ARS", "name": "Arsenal", "file_slug": "arsenal", "article_heading": "Arsenal"},
    {"team_id": "AVL", "name": "Aston Villa", "file_slug": "aston_villa", "article_heading": "Aston Villa"},
    {"team_id": "BOU", "name": "AFC Bournemouth", "file_slug": "afc_bournemouth", "article_heading": "AFC Bournemouth"},
    {"team_id": "BRE", "name": "Brentford", "file_slug": "brentford", "article_heading": "Brentford"},
    {"team_id": "BHA", "name": "Brighton & Hove Albion", "file_slug": "brighton_and_hove_albion", "article_heading": "Brighton & Hove Albion"},
    {"team_id": "CHE", "name": "Chelsea", "file_slug": "chelsea", "article_heading": "Chelsea"},
    {"team_id": "COV", "name": "Coventry City", "file_slug": "coventry_city", "article_heading": "Coventry City"},
    {"team_id": "CRY", "name": "Crystal Palace", "file_slug": "crystal_palace", "article_heading": "Crystal Palace"},
    {"team_id": "EVE", "name": "Everton", "file_slug": "everton", "article_heading": "Everton"},
    {"team_id": "FUL", "name": "Fulham", "file_slug": "fulham", "article_heading": "Fulham"},
    {"team_id": "HUL", "name": "Hull City", "file_slug": "hull_city", "article_heading": "Hull City"},
    {"team_id": "IPS", "name": "Ipswich Town", "file_slug": "ipswich_town", "article_heading": "Ipswich Town"},
    {"team_id": "LEE", "name": "Leeds United", "file_slug": "leeds_united", "article_heading": "Leeds United"},
    {"team_id": "LIV", "name": "Liverpool", "file_slug": "liverpool", "article_heading": "Liverpool"},
    {"team_id": "MCI", "name": "Manchester City", "file_slug": "manchester_city", "article_heading": "Manchester City"},
    {"team_id": "MUN", "name": "Manchester United", "file_slug": "manchester_united", "article_heading": "Manchester United"},
    {"team_id": "NEW", "name": "Newcastle United", "file_slug": "newcastle_united", "article_heading": "Newcastle United"},
    {"team_id": "NFO", "name": "Nottingham Forest", "file_slug": "nottingham_forest", "article_heading": "Nottingham Forest"},
    {"team_id": "SUN", "name": "Sunderland", "file_slug": "sunderland", "article_heading": "Sunderland"},
    {"team_id": "TOT", "name": "Tottenham Hotspur", "file_slug": "tottenham_hotspur", "article_heading": "Tottenham Hotspur"},
]

EXPECTED_TEAM_IDS = frozenset(club["team_id"] for club in CLUBS)
