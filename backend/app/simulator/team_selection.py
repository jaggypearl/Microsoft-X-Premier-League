"""Choose the home and away clubs for a simulated fixture."""

from __future__ import annotations

import random


class TeamSelectionError(ValueError):
    pass


def select_teams(
    rng: random.Random,
    available_team_ids: list[str],
    home: str | None = None,
    away: str | None = None,
) -> tuple[str, str]:
    """Return (home_team_id, away_team_id).

    * Neither given: two different clubs are drawn uniformly at random, and the
      draw order decides home/away, so every club is equally likely to be home
      or away.
    * One given: the other club is drawn uniformly from the remaining clubs.
    * Both given: they are validated and used as-is (manual selection).
    """
    pool = sorted(set(available_team_ids))  # Sorted so a seed always gives the same draw.
    for label, team_id in (("home", home), ("away", away)):
        if team_id is not None and team_id not in pool:
            raise TeamSelectionError(f"Unknown {label} team {team_id!r}. Choose from: {', '.join(pool)}")
    if home is not None and home == away:
        raise TeamSelectionError("Home and away teams must be different clubs.")
    if len(pool) < 2:
        raise TeamSelectionError("At least two clubs are needed to create a fixture.")

    if home is None and away is None:
        home, away = rng.sample(pool, 2)
    elif home is None:
        home = rng.choice([t for t in pool if t != away])
    elif away is None:
        away = rng.choice([t for t in pool if t != home])
    return home, away
