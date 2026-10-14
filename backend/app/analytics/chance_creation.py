"""Phase 3B chance creation: link each shot to the pass that created it.

Event contract 1.0 has no "this pass led to that shot" field, so the link is
derived from explicit, validated relationships only:

* A completed pass names its ``recipient_id``; the validator guarantees the
  next pass/shot is made by that recipient (``ball_holder_mismatch``).
* The only events allowed between the pass and the shot are LOST tackles on
  the recipient: the state contract says the tackled player keeps the ball.
* Sequence numbers must be contiguous. A missing or rejected event in between
  makes the creator ``unknown`` rather than guessed.

Anything else in between (possession change, foul/free kick, card,
substitution, save, an earlier shot) breaks the link: that shot was not created
by a pass. Each pass can create at most one shot and each shot has at most one
creator, so nothing is double-counted.

Credits (definitions in docs/DATA_CONTRACTS.md):
* key pass  = linked pass before a shot that did NOT become a goal;
* assist    = the goal event's recorded ``assist_player_id`` (never inferred);
* chances created = key passes + assists (two disjoint sets of shots).

``creator_basis`` records the evidence: ``linked_pass`` or, for an assist with
no linked pass by the assister, ``recorded_assist_only`` (never xA evidence).
``linked_pass_event_id`` / ``linked_passer_id`` keep the verified link itself for
EVERY shot, whatever its outcome or recorded assist (the basis for xA, Phase 3C).
"""

from app.analytics.big_chances import classify_big_chance
from app.analytics.models import ChanceRecord, MatchAnalyticsSnapshot
from app.models.events import GoalEvent, MatchEvent, PassEvent, ShotEvent


def credit(snapshot: MatchAnalyticsSnapshot, team_id: str, field: str, player_id: str | None) -> None:
    """Add one to a counter for the team and, when known, the player."""
    team = snapshot.home if team_id == snapshot.home.team_id else snapshot.away
    setattr(team, field, getattr(team, field) + 1)
    if player_id is not None:
        player = snapshot.players[player_id]
        setattr(player, field, getattr(player, field) + 1)


def calculate_chance_totals(snapshot: MatchAnalyticsSnapshot) -> None:
    """Chances created = key passes + recorded assists, for teams and players."""
    for stats in (snapshot.home, snapshot.away, *snapshot.players.values()):
        stats.chances_created = stats.key_passes + stats.assists


class ChanceTracker:
    """Feed every applied event, in order, with the engine's private snapshot."""

    def __init__(self) -> None:
        self._last_sequence = 0
        # The completed pass whose recipient still has the ball, if any.
        self._open_pass: PassEvent | None = None
        # True after a sequence gap or an inconsistent chain: the creator of the
        # next shot cannot be determined (until a new pass or restart is seen).
        self._link_unknown = False
        # shot_event_id -> its record (inside the engine's private snapshot).
        self._records: dict[str, ChanceRecord] = {}
        # Goal-outcome shots waiting for their goal event: shot_event_id -> linked pass.
        self._awaiting_goal: dict[str, PassEvent | None] = {}

    def apply(self, snapshot: MatchAnalyticsSnapshot, event: MatchEvent) -> None:
        if event.sequence_number != self._last_sequence + 1:
            self._open_pass, self._link_unknown = None, True  # something we never saw happened here
        self._last_sequence = event.sequence_number
        if event.event_type == "shot":
            self._record_shot(snapshot, event)
        elif event.event_type == "goal":
            self._record_goal(snapshot, event)
        self._update_link(event)

    def _update_link(self, event: MatchEvent) -> None:
        """Decide what the NEXT shot could be linked to."""
        if event.event_type == "pass" and event.details.outcome == "complete":
            self._open_pass, self._link_unknown = event, False
        elif event.event_type == "tackle" and event.details.outcome == "lost":
            # The tackled player kept the ball. If that is not the pass recipient,
            # the events contradict each other: do not guess.
            if self._open_pass is not None and event.details.tackled_player_id != self._open_pass.details.recipient_id:
                self._open_pass, self._link_unknown = None, True
        else:
            # Restart, regain, dead ball or the shot itself: no pass is "open".
            self._open_pass, self._link_unknown = None, False

    def _linked_pass(self, shot: ShotEvent) -> PassEvent | None:
        if self._open_pass is not None and self._open_pass.details.recipient_id == shot.player_id:
            return self._open_pass
        return None

    def _record_shot(self, snapshot: MatchAnalyticsSnapshot, shot: ShotEvent) -> None:
        assessment = classify_big_chance(shot.coordinates)
        linked = self._linked_pass(shot)
        unknown = self._link_unknown or (self._open_pass is not None and linked is None)
        record = ChanceRecord(
            shot_event_id=shot.event_id, sequence_number=shot.sequence_number,
            period=shot.period, minute=shot.minute, second=shot.second,
            team_id=shot.team_id, shooter_id=shot.player_id,
            coordinates=shot.coordinates.model_copy() if shot.coordinates else None,
            outcome=shot.details.outcome, creation="none",
            big_chance=assessment.big_chance, distance_to_goal_m=assessment.distance_to_goal_m,
            goal_angle_degrees=assessment.goal_angle_degrees,
        )
        if linked is not None:
            record.linked_pass_event_id, record.linked_passer_id = linked.event_id, linked.player_id
        if shot.details.outcome == "goal":
            # Goals are credited from the recorded assist on the goal event.
            record.creation = "awaiting_goal_event"
            self._awaiting_goal[shot.event_id] = linked
        elif unknown:
            record.creation = "unknown"
            credit(snapshot, shot.team_id, "shots_creator_unknown", None)
        elif linked is not None:
            record.creation, record.creator_id, record.creating_pass_event_id = "key_pass", linked.player_id, linked.event_id
            record.creator_basis = "linked_pass"
            credit(snapshot, shot.team_id, "key_passes", linked.player_id)

        if record.big_chance is None:
            credit(snapshot, shot.team_id, "shots_big_chance_unknown", None)
        elif record.big_chance:
            credit(snapshot, shot.team_id, "big_chances", shot.player_id)
            if shot.details.outcome != "goal":
                credit(snapshot, shot.team_id, "big_chances_missed", shot.player_id)
            if record.creation == "key_pass":
                credit(snapshot, shot.team_id, "big_chances_created", record.creator_id)
        snapshot.chances.append(record)
        self._records[shot.event_id] = record

    def _record_goal(self, snapshot: MatchAnalyticsSnapshot, goal: GoalEvent) -> None:
        # The validator only accepts a goal immediately after its accepted shot.
        record = self._records[goal.details.shot_event_id]
        linked = self._awaiting_goal.pop(goal.details.shot_event_id)
        record.goal_event_id = goal.event_id
        if record.big_chance:
            credit(snapshot, goal.team_id, "big_chances_scored", record.shooter_id)
        assister = goal.details.assist_player_id
        if assister is None:
            record.creation = "none"
            return
        record.creation, record.creator_id = "assist", assister
        # Trace the assist to a pass event only when the chain names the same passer.
        if linked is not None and linked.player_id == assister:
            record.creating_pass_event_id, record.creator_basis = linked.event_id, "linked_pass"
        else:
            record.creator_basis = "recorded_assist_only"
        if record.big_chance:
            credit(snapshot, goal.team_id, "big_chances_created", assister)
