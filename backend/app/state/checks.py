"""Self-consistency checks for a MatchState.

The engine stores a few facts in more than one place for convenience (the
score and each team's ``goals``; a player's ``status`` and the team's
``on_pitch`` list; ...). These checks prove the copies agree. Tests run them
after every event; any code can call them on a snapshot (``MatchState`` or
``LiveMatchState``; the timeline checks need the complete ``MatchState``).
"""

from __future__ import annotations

from app.state.models import LiveMatchState, MatchState


def consistency_problems(state: LiveMatchState) -> list[str]:
    """Every way the state contradicts itself (empty list = consistent)."""
    problems: list[str] = []
    home, away = state.home, state.away

    # Scoreboard
    if (state.score.home, state.score.away) != (home.goals, away.goals):
        problems.append(f"score {state.score.home}-{state.score.away} != team goals {home.goals}-{away.goals}")
    for team in (home, away):
        recorded = sum(1 for goal in state.goals if goal.team_id == team.team_id)
        if recorded != team.goals:
            problems.append(f"{team.team_id}: {team.goals} goals but {recorded} goal records")

    # Players and substitutions
    for team in (home, away):
        squad = {p.player_id for p in team.starting_xi + team.bench}
        groups = {
            "on_pitch": set(team.on_pitch),
            "unused_substitute": set(team.unused_substitutes),
            "substituted_off": set(team.substituted_off),
        }
        if len(team.on_pitch) != 11 or len(groups["on_pitch"]) != 11:
            problems.append(f"{team.team_id}: {len(team.on_pitch)} players on the pitch, expected 11 different players")
        if sum(len(ids) for ids in groups.values()) != len(squad) or set().union(*groups.values()) != squad:
            problems.append(f"{team.team_id}: on-pitch/unused/substituted-off lists do not split the squad exactly")
        for status, ids in groups.items():
            for player_id in ids:
                player = state.players.get(player_id)
                if player is None or player.status != status or player.team_id != team.team_id:
                    problems.append(f"{team.team_id}: {player_id} is listed as {status} but the player record disagrees")
        team_subs = [s for s in state.substitutions if s.team_id == team.team_id]
        if not (team.substitutions_made == len(team_subs) == len(team.substituted_on) == len(team.substituted_off)):
            problems.append(f"{team.team_id}: substitution counts disagree")
        if team.substitutions_made > state.max_substitutions:
            problems.append(f"{team.team_id}: {team.substitutions_made} substitutions exceeds the limit of {state.max_substitutions}")

    # Discipline
    for team in (home, away):
        recorded = sum(1 for card in state.cards if card.team_id == team.team_id)
        by_players = sum(p.yellow_cards for p in state.players.values() if p.team_id == team.team_id)
        if not (team.yellow_cards == recorded == by_players):
            problems.append(f"{team.team_id}: yellow card counts disagree ({team.yellow_cards} team, {recorded} records, {by_players} players)")

    # History (the timeline is only in the complete MatchState)
    if isinstance(state, MatchState):
        problems += timeline_problems(state)

    # Possession
    possession = state.possession
    if possession.team_id is not None and possession.team_id not in state.teams:
        problems.append(f"possession team {possession.team_id} is not in the match")
    if possession.player_id is not None:
        holder = state.players.get(possession.player_id)
        if holder is None or holder.status != "on_pitch" or holder.team_id != possession.team_id:
            problems.append(f"ball holder {possession.player_id} is not an on-pitch player of the team in possession")
    return problems


def timeline_problems(state: MatchState) -> list[str]:
    """Checks that need the complete timeline."""
    problems: list[str] = []
    if state.events_applied != len(state.timeline):
        problems.append(f"events_applied {state.events_applied} != timeline length {len(state.timeline)}")
    sequences = [event.sequence_number for event in state.timeline]
    if sequences != sorted(set(sequences)):
        problems.append("timeline is not in strictly increasing sequence order")
    if state.timeline:
        last = state.timeline[-1]
        if (state.last_event_id, state.last_sequence_number) != (last.event_id, last.sequence_number):
            problems.append("last_event_id / last_sequence_number do not match the timeline")
    elif state.last_event_id is not None or state.last_sequence_number is not None:
        problems.append("no events applied but a last event is set")
    return problems
