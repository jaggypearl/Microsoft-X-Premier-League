"""Match State Engine (Phase 2B): accepted events -> authoritative match state.

**Low-level building block. Applications should use ``MatchIngestor``**
(``app.state.ingestion``), which validates every event before it gets here.

Usage (as ``MatchIngestor`` does it)::

    engine = MatchStateEngine(metadata)   # state before kickoff, from metadata only
    engine.apply(event)                   # one ALREADY-VALIDATED event at a time, in order
    engine.snapshot()                     # complete independent copy (MatchState, with timeline)
    engine.live_snapshot()                # lightweight independent copy (LiveMatchState, no timeline)

The authoritative state lives in ``engine._state`` (private by convention) and
is never handed out: callers only get copies, and ``apply`` stores its own copy
of each event, so nothing outside the engine can change the state by editing
an object it holds.

The engine ASSUMES that events have already passed the Phase 2A validator. It
does not re-check football rules: calling ``apply`` directly with an
unvalidated event can record an impossible match. It does refuse an event it cannot apply without
corrupting the state (wrong match, out of order, a substitution of a player who
is not on the pitch, ...) by raising ``StateUpdateError``; seeing that error
means something upstream let a bad event through.

The engine depends only on the contracts in ``app.models``. It never looks at
the simulator, so the same code will work for any event producer.
"""

from __future__ import annotations

import copy

from app.models.events import Coordinates, EventBase, MatchEvent, Score
from app.models.match import MatchMetadata, TeamSheet
from app.state.models import (
    BallPosition,
    CardRecord,
    GoalRecord,
    LiveMatchState,
    MatchClock,
    MatchState,
    MatchStatus,
    PlayerState,
    PossessionState,
    SubstitutionRecord,
    TeamState,
)

# Period markers move the match from one status to the next.
STATUS_AFTER_EVENT: dict[str, MatchStatus] = {
    "kickoff": "first_half",
    "halftime": "halftime",
    "second_half_kickoff": "second_half",
    "full_time": "full_time",
}


class StateUpdateError(Exception):
    """An event cannot be applied to the current state (it should have been rejected upstream)."""


# ---------------------------------------------------------------------------
# Initial state (metadata only)
# ---------------------------------------------------------------------------


def initial_state(metadata: MatchMetadata) -> MatchState:
    """The state before kickoff, built from the match metadata only.

    Only *who is playing* is taken from the metadata (teams, lineups, benches,
    substitution limit). Anything about the result - ``final_score``, added
    time - is deliberately NOT copied: those must come from events.
    """
    home, away = metadata.home_team, metadata.away_team
    players: dict[str, PlayerState] = {}
    for sheet in (home, away):
        for lineup_player in sheet.starting_xi:
            players[lineup_player.player_id] = PlayerState(player_id=lineup_player.player_id, team_id=sheet.team_id, started=True, status="on_pitch", yellow_cards=0)
        for lineup_player in sheet.bench:
            players[lineup_player.player_id] = PlayerState(player_id=lineup_player.player_id, team_id=sheet.team_id, started=False, status="unused_substitute", yellow_cards=0)

    return MatchState(
        match_id=metadata.match_id,
        data_origin=metadata.data_origin,
        home_team_id=home.team_id,
        away_team_id=away.team_id,
        max_substitutions=metadata.simulation.max_substitutions,
        status="not_started",
        clock=MatchClock(period=None, minute=0, second=0),
        score=Score(home=0, away=0),
        goals=[],
        teams={home.team_id: initial_team_state(home, "home"), away.team_id: initial_team_state(away, "away")},
        players=players,
        possession=PossessionState(team_id=None, player_id=None, ball=None),
        cards=[],
        substitutions=[],
        timeline=[],
        events_applied=0,
        last_event_id=None,
        last_sequence_number=None,
    )


def initial_team_state(sheet: TeamSheet, side: str) -> TeamState:
    return TeamState(
        team_id=sheet.team_id,
        name=sheet.name,
        short_name=sheet.short_name,
        side=side,
        formation=sheet.formation,
        # model_copy: the state must not share objects with the metadata.
        starting_xi=[player.model_copy() for player in sheet.starting_xi],
        bench=[player.model_copy() for player in sheet.bench],
        on_pitch=[player.player_id for player in sheet.starting_xi],
        unused_substitutes=[player.player_id for player in sheet.bench],
        substituted_on=[],
        substituted_off=[],
        substitutions_made=0,
        goals=0,
        yellow_cards=0,
    )


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------


class MatchStateEngine:
    """Owns one match's state and applies accepted events to it, in order."""

    def __init__(self, metadata: MatchMetadata):
        self.metadata = metadata
        self._state = initial_state(metadata)

    def snapshot(self) -> MatchState:
        """A complete deep copy of the current state, timeline included (later events will not change it)."""
        return self._state.model_copy(deep=True)

    def live_snapshot(self) -> LiveMatchState:
        """A deep copy of everything except the timeline: cheap enough to take after every event."""
        fields = {name: getattr(self._state, name) for name in LiveMatchState.model_fields}
        return LiveMatchState.model_validate(copy.deepcopy(fields))

    def apply(self, event: MatchEvent) -> None:
        """Apply one already-validated event. Read the result with ``snapshot``/``live_snapshot``."""
        event = event.model_copy(deep=True)  # the timeline must not share an object the caller can edit
        self.check_can_apply(event)
        handler = getattr(self, f"apply_{event.event_type}", None)
        if handler is None:
            raise StateUpdateError(f"no state rule for event type {event.event_type!r}")
        handler(event)

        state = self._state
        if event.event_type in STATUS_AFTER_EVENT:
            state.status = STATUS_AFTER_EVENT[event.event_type]
        state.clock = MatchClock(period=event.period, minute=event.minute, second=event.second)
        state.timeline.append(event)
        state.events_applied += 1
        state.last_event_id = event.event_id
        state.last_sequence_number = event.sequence_number

    def check_can_apply(self, event: MatchEvent) -> None:
        """Minimal guards so the state can never be silently corrupted."""
        state = self._state
        if event.match_id != state.match_id:
            raise StateUpdateError(f"{event.event_id}: belongs to match {event.match_id!r}, not {state.match_id!r}")
        if state.last_sequence_number is not None and event.sequence_number <= state.last_sequence_number:
            raise StateUpdateError(
                f"{event.event_id}: sequence_number {event.sequence_number} is not after the last applied event ({state.last_sequence_number})"
            )
        if state.status == "full_time":
            raise StateUpdateError(f"{event.event_id}: the match is already over")
        if event.team_id is not None and event.team_id not in state.teams:
            raise StateUpdateError(f"{event.event_id}: unknown team {event.team_id!r}")

    # --- helpers --------------------------------------------------------------

    def set_possession(self, team_id: str | None, player_id: str | None, ball: Coordinates | None, frame_team_id: str | None, source: EventBase) -> None:
        """Replace the possession picture. ``ball=None`` means the location is not known."""
        position = None
        if ball is not None and frame_team_id is not None:
            position = BallPosition(coordinates=ball.model_copy(), frame_team_id=frame_team_id, source_event_id=source.event_id)
        self._state.possession = PossessionState(team_id=team_id, player_id=player_id, ball=position)

    def keep_team_update_ball(self, player_id: str | None, ball: Coordinates | None, frame_team_id: str, event) -> None:
        """Same team in possession; new holder (or unknown) and ball location (kept if the event gives none)."""
        current = self._state.possession
        if ball is None:
            self._state.possession = PossessionState(team_id=current.team_id, player_id=player_id, ball=current.ball)
        else:
            self.set_possession(current.team_id, player_id, ball, frame_team_id, event)

    # --- one handler per event type ---------------------------------------------
    # Each handler changes only what that event type changes. Status, clock and
    # history are updated for every event in ``apply``.

    def apply_kickoff(self, event) -> None:
        self.set_possession(event.team_id, event.player_id, event.coordinates, event.team_id, event)

    def apply_second_half_kickoff(self, event) -> None:
        self.set_possession(event.team_id, event.player_id, event.coordinates, event.team_id, event)

    def apply_pass(self, event) -> None:
        # Complete: the recipient now has the ball at the target. Incomplete: the
        # ball is loose at the target until a possession_change says who won it.
        holder = event.details.recipient_id if event.details.outcome == "complete" else None
        self.keep_team_update_ball(holder, event.details.end_coordinates, event.team_id, event)

    def apply_possession_change(self, event) -> None:
        self.set_possession(event.team_id, event.player_id, event.coordinates, event.team_id, event)

    def apply_tackle(self, event) -> None:
        # Lost tackle: the tackled player keeps the ball. Won tackle: the winner is
        # named by the possession_change that follows; until then, not known.
        holder = event.details.tackled_player_id if event.details.outcome == "lost" else None
        self.keep_team_update_ball(holder, event.coordinates, event.team_id, event)

    def apply_foul(self, event) -> None:
        # The fouled team keeps the ball; who takes the free kick is not in the event.
        self.keep_team_update_ball(None, event.coordinates, event.team_id, event)

    def apply_shot(self, event) -> None:
        # The ball has left the shooter; the follow-up events say where it went.
        self.keep_team_update_ball(None, event.coordinates, event.team_id, event)

    def apply_save(self, event) -> None:
        # Possession formally changes only with the possession_change that follows
        # (which names the keeper after a catch), so the holder is left unknown here.
        self.keep_team_update_ball(None, event.coordinates, event.team_id, event)

    def apply_goal(self, event) -> None:
        state = self._state
        state.teams[event.team_id].goals += 1
        state.score = Score(home=state.home.goals, away=state.away.goals)
        state.goals.append(
            GoalRecord(
                event_id=event.event_id,
                shot_event_id=event.details.shot_event_id,
                team_id=event.team_id,
                scorer_id=event.player_id,
                assist_player_id=event.details.assist_player_id,
                period=event.period,
                minute=event.minute,
                second=event.second,
                score_after=state.score.model_copy(),
            )
        )
        # Ball in the net: nobody holds it until the restart (possession_change).
        self.keep_team_update_ball(None, event.coordinates, event.team_id, event)

    def apply_yellow_card(self, event) -> None:
        state = self._state
        player = self.player(event.player_id, event)
        player.yellow_cards += 1
        state.teams[event.team_id].yellow_cards += 1
        state.cards.append(
            CardRecord(
                event_id=event.event_id,
                team_id=event.team_id,
                player_id=event.player_id,
                card_type=event.details.card_type,
                foul_event_id=event.details.related_event_id,
                period=event.period,
                minute=event.minute,
                second=event.second,
            )
        )

    def apply_substitution(self, event) -> None:
        state = self._state
        team = state.teams[event.team_id]
        player_in, player_out = event.details.player_in_id, event.details.player_out_id
        if player_out not in team.on_pitch:
            raise StateUpdateError(f"{event.event_id}: {player_out!r} is not on the pitch for {team.team_id}")
        if player_in not in team.unused_substitutes:
            raise StateUpdateError(f"{event.event_id}: {player_in!r} is not an unused substitute of {team.team_id}")

        team.on_pitch[team.on_pitch.index(player_out)] = player_in  # the substitute takes the same place in the list
        team.unused_substitutes.remove(player_in)
        team.substituted_on.append(player_in)
        team.substituted_off.append(player_out)
        team.substitutions_made += 1

        incoming, outgoing = self.player(player_in, event), self.player(player_out, event)
        incoming.status, incoming.substituted_on_event_id = "on_pitch", event.event_id
        outgoing.status, outgoing.substituted_off_event_id = "substituted_off", event.event_id

        state.substitutions.append(
            SubstitutionRecord(
                event_id=event.event_id,
                team_id=event.team_id,
                player_in_id=player_in,
                player_out_id=player_out,
                period=event.period,
                minute=event.minute,
                second=event.second,
            )
        )
        if state.possession.player_id == player_out:
            # Substitutions happen at dead balls; the player leaving cannot still hold it.
            state.possession = PossessionState(team_id=state.possession.team_id, player_id=None, ball=state.possession.ball)

    def apply_halftime(self, event) -> None:
        self.set_possession(None, None, None, None, event)

    def apply_full_time(self, event) -> None:
        self.set_possession(None, None, None, None, event)

    def player(self, player_id: str, event) -> PlayerState:
        try:
            return self._state.players[player_id]
        except KeyError:
            raise StateUpdateError(f"{event.event_id}: {player_id!r} is not in either match squad") from None
