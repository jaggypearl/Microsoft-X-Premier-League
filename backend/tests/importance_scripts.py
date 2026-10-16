"""Hand-scripted, validator-clean matches for the Phase 4 importance tests.

``MatchScript`` writes events one football action at a time and inserts the
bookkeeping events the validator insists on (possession changes, a shot's
save/goal follow-up, the restart after a goal). Clocks are in elapsed match
seconds; leave at least ~60 s between scripted actions so follow-ups fit.
"""

from __future__ import annotations

from app.models.match import MatchMetadata

NEAR_GOAL = (92.0, 50.0)   # 8.4 m, ~47 deg: big chance, xG ~0.28
LONG_RANGE = (75.0, 50.0)  # 26 m: not a big chance, xG ~0.03


class MatchScript:
    def __init__(self, metadata: MatchMetadata):
        meta = metadata.model_copy(deep=True)
        meta.kickoff_team_id = meta.home_team.team_id
        meta.added_time.first_half_minutes = meta.added_time.second_half_minutes = 0
        self.meta = meta
        self.H, self.A = meta.home_team.team_id, meta.away_team.team_id
        sheets = {self.H: meta.home_team, self.A: meta.away_team}
        self.outfield = {team: [p.player_id for p in sheet.starting_xi if p.position != "GK"] for team, sheet in sheets.items()}
        self.keeper = {team: next(p.player_id for p in sheet.starting_xi if p.position == "GK") for team, sheet in sheets.items()}
        self.bench = {team: [p.player_id for p in sheet.bench if p.position != "GK"] for team, sheet in sheets.items()}
        self.events: list[dict] = []
        self.possession: str | None = None
        self.score = {self.H: 0, self.A: 0}
        self.period = 1
        self.booked: set[str] = set()

    def other(self, team: str) -> str:
        return self.A if team == self.H else self.H

    def emit(self, kind, clock, team=None, player=None, details=None, at=None) -> str:
        sequence = len(self.events) + 1
        self.events.append(dict(
            schema_version="1.0", event_id=f"{self.meta.match_id}_e{sequence:04d}", match_id=self.meta.match_id,
            sequence_number=sequence, period=self.period, minute=clock // 60, second=clock % 60,
            event_type=kind, team_id=team, player_id=player,
            coordinates=None if at is None else dict(x=at[0], y=at[1]), details=details or {},
        ))
        return self.events[-1]["event_id"]

    # --- lifecycle -----------------------------------------------------------------

    def kickoff(self) -> str:
        self.possession = self.H
        return self.emit("kickoff", 0, self.H, self.outfield[self.H][0])

    def halftime(self, clock: int = 2700) -> str:
        self.possession = None
        event_id = self.emit("halftime", clock, details=dict(score=self._score(), added_time_minutes=0))
        self.period = 2
        return event_id

    def second_half(self) -> str:
        self.possession = self.A
        return self.emit("second_half_kickoff", 2700, self.A, self.outfield[self.A][0])

    def full_time(self, clock: int = 5400) -> str:
        self.possession = None
        return self.emit("full_time", clock, details=dict(score=self._score(), added_time_minutes=0))

    def build(self) -> tuple[MatchMetadata, list[dict]]:
        self.meta.final_score.home, self.meta.final_score.away = self.score[self.H], self.score[self.A]
        return self.meta, self.events

    # --- play ------------------------------------------------------------------------

    def gain(self, team: str, clock: int, cause: str = "interception") -> None:
        if self.possession != team:
            self.emit("possession_change", clock, team, self.outfield[team][1],
                      dict(gaining_team_id=team, losing_team_id=self.other(team), cause=cause))
            self.possession = team

    def pass_(self, clock: int, team: str, start=(60.0, 50.0), end=(80.0, 50.0)) -> str:
        """A completed pass to the team's last outfield player (the default shooter)."""
        self.gain(team, clock - 1)
        return self.emit("pass", clock, team, self.outfield[team][2],
                         dict(outcome="complete", recipient_id=self.outfield[team][-1], end_coordinates=dict(x=end[0], y=end[1])), at=start)

    def shot(self, clock: int, team: str, outcome: str, at=NEAR_GOAL) -> str:
        """Shot by the team's last outfield player plus its follow-up and restart."""
        self.gain(team, clock - 1)
        opponent = self.other(team)
        shooter = self.outfield[team][-1]
        blocked_by = self.outfield[opponent][0] if outcome == "blocked" else None
        shot_id = self.emit("shot", clock, team, shooter,
                            dict(outcome=outcome, on_target=outcome in ("goal", "saved"), blocked_by_player_id=blocked_by), at=at)
        if outcome == "saved":
            self.emit("save", clock + 1, opponent, self.keeper[opponent], dict(shot_event_id=shot_id, shooter_id=shooter, result="caught"))
            self.gain(opponent, clock + 2, "goalkeeper_save")
        elif outcome == "goal":
            self.score[team] += 1
            self.emit("goal", clock + 1, team, shooter, dict(
                shot_event_id=shot_id, scorer_id=shooter, assist_player_id=None, scoring_team_id=team, score_after=self._score()))
            self.gain(opponent, clock + 30, "kickoff_after_goal")
        elif outcome == "missed":
            self.gain(opponent, clock + 20, "goal_kick")
        else:
            self.gain(opponent, clock + 2, "loose_ball")
        return shot_id

    def card(self, clock: int, team: str) -> str:
        """Foul by ``team`` (the side without the ball) and a yellow card for it."""
        self.gain(self.other(team), clock - 1)
        offender = next(p for p in self.outfield[team] if p not in self.booked)
        self.booked.add(offender)
        foul_id = self.emit("foul", clock, team, offender, dict(fouled_player_id=self.outfield[self.other(team)][0]))
        return self.emit("yellow_card", clock, team, offender, dict(card_type="yellow", reason="foul", related_event_id=foul_id))

    def substitution(self, clock: int, team: str, player_out: str | None = None) -> str:
        player_out = player_out or self.outfield[team][3]
        player_in = self.bench[team].pop(0)
        index = self.outfield[team].index(player_out)
        self.outfield[team][index] = player_in
        return self.emit("substitution", clock, team, None, dict(player_in_id=player_in, player_out_id=player_out))

    def _score(self) -> dict:
        return dict(home=self.score[self.H], away=self.score[self.A])
