"""Pick a starting XI and bench from a club roster.

V1 is deliberately simple: players are drawn at random *within* the position
slots of a common formation. It does not try to predict real line-ups. A caller
can also name the line-up itself with a ``LineupChoice``.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from app.models.match import LineupPlayer, TeamSheet
from app.models.roster import Player, Position, TeamRoster
from app.simulator import config

# Outfield slots per formation (plus one goalkeeper).
FORMATIONS: dict[str, dict[Position, int]] = {
    "4-3-3": {Position.DEF: 4, Position.MID: 3, Position.FWD: 3},
    "4-2-3-1": {Position.DEF: 4, Position.MID: 5, Position.FWD: 1},
}

POSITION_ORDER = {Position.GK: 0, Position.DEF: 1, Position.MID: 2, Position.FWD: 3}


class LineupError(ValueError):
    """A hand-picked line-up that cannot play; the message is safe to show."""


@dataclass(frozen=True)
class LineupChoice:
    """A line-up picked by hand. Within a position, players stand in the order given."""

    formation: str
    starting_xi: tuple[str, ...]
    bench: tuple[str, ...]


def selectable_players(roster: TeamRoster) -> list[Player]:
    """Players the simulator is allowed to pick, in a stable order."""
    return sorted(
        (p for p in roster.players if p.available_for_selection),
        key=lambda p: p.player_id,
    )


def by_position(players: list[Player], position: Position) -> list[Player]:
    return [p for p in players if p.position == position]


def can_field_formation(players: list[Player], formation: str) -> bool:
    """True if `players` has a goalkeeper and enough players for every slot."""
    if not by_position(players, Position.GK):
        return False
    return all(len(by_position(players, pos)) >= count for pos, count in FORMATIONS[formation].items())


def feasible_formations(roster: TeamRoster) -> list[str]:
    players = selectable_players(roster)
    return [name for name in FORMATIONS if can_field_formation(players, name)]


def weighted_sample(rng: random.Random, players: list[Player], k: int) -> list[Player]:
    """Pick k distinct players, favouring 25-man-squad players over U21s."""
    remaining = list(players)
    chosen: list[Player] = []
    for _ in range(min(k, len(remaining))):
        weights = [config.REGISTRATION_SELECTION_WEIGHT[p.registration.value] for p in remaining]
        pick = rng.choices(remaining, weights=weights, k=1)[0]
        chosen.append(pick)
        remaining.remove(pick)
    return chosen


def to_lineup_player(player: Player) -> LineupPlayer:
    return LineupPlayer(
        player_id=player.player_id,
        display_name=player.display_name,
        shirt_number=player.shirt_number,
        position=player.position,
    )


def build_team_sheet(roster: TeamRoster, rng: random.Random, formation: str | None = None) -> TeamSheet:
    """Create the starting XI and bench for one club.

    Starting XI: 1 goalkeeper + the formation's outfield slots.
    Bench (up to 9): one spare goalkeeper if available, then up to two players
    from each outfield position, then anyone left, all drawn at random.
    """
    options = feasible_formations(roster)
    if not options:
        raise ValueError(f"{roster.club.team_id} cannot field any supported formation")
    if formation is None:
        formation = rng.choice(options)
    elif formation not in options:
        raise ValueError(f"{roster.club.team_id} cannot field formation {formation}")

    players = selectable_players(roster)
    starters = weighted_sample(rng, by_position(players, Position.GK), 1)
    for position, count in FORMATIONS[formation].items():
        starters += weighted_sample(rng, by_position(players, position), count)

    starter_ids = {p.player_id for p in starters}
    leftovers = [p for p in players if p.player_id not in starter_ids]
    bench = weighted_sample(rng, by_position(leftovers, Position.GK), 1)
    for position in (Position.DEF, Position.MID, Position.FWD):
        bench += weighted_sample(rng, by_position(leftovers, position), 2)
    bench_ids = {p.player_id for p in bench}
    rest = [p for p in leftovers if p.player_id not in bench_ids and p.position != Position.GK]
    bench += weighted_sample(rng, rest, config.BENCH_SIZE - len(bench))

    sort_key = lambda p: (POSITION_ORDER[p.position], p.shirt_number or 100)  # noqa: E731
    return make_sheet(roster, formation, sorted(starters, key=sort_key), sorted(bench, key=sort_key))


def build_chosen_sheet(roster: TeamRoster, choice: LineupChoice) -> TeamSheet:
    """Turn a hand-picked line-up into a team sheet, or raise LineupError with a reason that can be shown."""
    name = roster.club.short_name
    if choice.formation not in FORMATIONS:
        raise LineupError(f"{name}: unknown formation.")
    ids = choice.starting_xi + choice.bench
    if len(ids) != len(set(ids)):
        raise LineupError(f"{name}: a player was picked twice.")
    if len(choice.bench) > config.BENCH_SIZE:
        raise LineupError(f"{name}: the bench has room for {config.BENCH_SIZE} players.")
    squad = {p.player_id: p for p in selectable_players(roster)}
    if any(player_id not in squad for player_id in ids):
        raise LineupError(f"{name}: a picked player is not available.")
    starters = [squad[player_id] for player_id in choice.starting_xi]
    slots = {Position.GK: 1, **FORMATIONS[choice.formation]}
    if any(len(by_position(starters, position)) != count for position, count in slots.items()):
        raise LineupError(f"{name}: the starting eleven does not fit {choice.formation}.")
    starters.sort(key=lambda p: POSITION_ORDER[p.position])  # stable: keeps the chosen order within a position
    return make_sheet(roster, choice.formation, starters, [squad[player_id] for player_id in choice.bench])


def make_sheet(roster: TeamRoster, formation: str, starters: list[Player], bench: list[Player]) -> TeamSheet:
    return TeamSheet(
        team_id=roster.club.team_id,
        name=roster.club.name,
        short_name=roster.club.short_name,
        formation=formation,
        starting_xi=[to_lineup_player(p) for p in starters],
        bench=[to_lineup_player(p) for p in bench],
    )
