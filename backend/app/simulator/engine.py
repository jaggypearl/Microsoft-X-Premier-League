"""Generate a complete, internally consistent synthetic match.

How it works (one loop per half):

1. The team in possession has a ball carrier at a pitch location.
2. Before each on-ball action the defending team may tackle or foul.
3. Otherwise the carrier shoots (more likely near goal and for forwards) or
   passes (recipients weighted by position and pitch zone).
4. Each action advances the match clock by a few seconds, so events are
   always chronological.
5. Dead balls (fouls, throw-ins, goal kicks, goals) are when planned
   substitutions happen.

All probabilities come from app/simulator/config.py and are illustrative only.
"""

from __future__ import annotations

import hashlib
import random

from app.models.events import (
    CardDetails,
    Coordinates,
    FoulDetails,
    FoulEvent,
    FullTimeEvent,
    GoalDetails,
    GoalEvent,
    HalftimeEvent,
    KickoffEvent,
    PassDetails,
    PassEvent,
    PeriodEndDetails,
    PossessionChangeDetails,
    PossessionChangeEvent,
    SaveDetails,
    SaveEvent,
    SecondHalfKickoffEvent,
    ShotDetails,
    ShotEvent,
    SubstitutionDetails,
    SubstitutionEvent,
    TackleDetails,
    TackleEvent,
    YellowCardEvent,
)
from app.models.match import (
    AddedTime,
    LineupPlayer,
    MatchDocument,
    MatchMetadata,
    SimulationSettings,
    TeamSheet,
    TeamStyle,
)
from app.models.roster import Position, TeamRoster
from app.rosters.loader import load_all_rosters
from app.simulator import config
from app.simulator.lineups import LineupChoice, build_chosen_sheet, build_team_sheet
from app.simulator.state import SimulationState, SubstitutionWindow, TeamState
from app.simulator.team_selection import select_teams

# ---------------------------------------------------------------------------
# Small geometry helpers (coordinates are 0-100 in the acting team's frame)
# ---------------------------------------------------------------------------


def point(x: float, y: float) -> Coordinates:
    """Build coordinates, clamped inside the pitch and rounded for readability."""
    return Coordinates(x=round(min(max(x, 0.5), 99.5), 1), y=round(min(max(y, 0.5), 99.5), 1))


def flip(c: Coordinates) -> Coordinates:
    """Convert a location into the opponent's frame (they attack the other way)."""
    return point(100 - c.x, 100 - c.y)


def zone(x: float) -> str:
    if x < config.DEFENSIVE_THIRD_END:
        return "defensive"
    if x < config.ATTACKING_THIRD_START:
        return "middle"
    return "attacking"


# ---------------------------------------------------------------------------
# The simulator
# ---------------------------------------------------------------------------


class MatchSimulator:
    """Runs the event loop for one match, appending events to `state.events`."""

    def __init__(self, state: SimulationState, rng: random.Random, max_substitutions: int):
        self.state = state
        self.rng = rng
        self.max_substitutions = max_substitutions

    # --- generic helpers -------------------------------------------------

    def emit(self, event_class, **fields):
        """Create, validate and record an event at the current clock time."""
        event = event_class(**self.state.next_event_fields(), **fields)
        self.state.events.append(event)
        return event

    def seconds(self, bounds: tuple[int, int]) -> int:
        return self.rng.randint(*bounds)

    def pick(self, players: list[LineupPlayer], weights_by_position: dict) -> LineupPlayer:
        weights = [weights_by_position[p.position] for p in players]
        return self.rng.choices(players, weights=weights, k=1)[0]

    def pick_defender(self, team: TeamState, location: Coordinates) -> LineupPlayer:
        """An outfield player of `team`, weighted by where the ball is in their frame."""
        return self.pick(team.outfield(), config.DEFENDER_WEIGHTS_BY_ZONE[zone(location.x)])

    def kickoff_taker(self, team: TeamState) -> LineupPlayer:
        forwards = [p for p in team.on_pitch if p.position == Position.FWD]
        return self.rng.choice(forwards or [p for p in team.on_pitch if p.position == Position.MID])

    def change_possession(self, gaining: TeamState, player: LineupPlayer, ball: Coordinates, cause: str, related_event_id: str | None):
        losing = self.state.opponent(gaining.team_id)
        self.state.give_ball(gaining.team_id, player.player_id, ball)
        return self.emit(
            PossessionChangeEvent,
            event_type="possession_change",
            team_id=gaining.team_id,
            player_id=player.player_id,
            coordinates=ball,
            details=PossessionChangeDetails(
                gaining_team_id=gaining.team_id,
                losing_team_id=losing.team_id,
                cause=cause,
                related_event_id=related_event_id,
            ),
        )

    # --- match structure -------------------------------------------------

    def run(self, kickoff_team_id: str, added_time: AddedTime) -> None:
        s = self.state
        self.play_period(1, kickoff_team_id, added_time.first_half_minutes)
        self.emit(
            HalftimeEvent,
            event_type="halftime",
            team_id=None,
            player_id=None,
            details=PeriodEndDetails(score=s.score(), added_time_minutes=added_time.first_half_minutes),
        )
        second_half_kickoff = s.opponent(kickoff_team_id).team_id
        self.play_period(2, second_half_kickoff, added_time.second_half_minutes)
        self.emit(
            FullTimeEvent,
            event_type="full_time",
            team_id=None,
            player_id=None,
            details=PeriodEndDetails(score=s.score(), added_time_minutes=added_time.second_half_minutes),
        )

    def play_period(self, period: int, kickoff_team_id: str, added_minutes: int) -> None:
        s = self.state
        s.period = period
        start = 0 if period == 1 else config.PERIOD_LENGTH_SECONDS
        end = start + config.PERIOD_LENGTH_SECONDS + added_minutes * 60
        s.clock_seconds = start
        if period == 2:
            self.make_due_substitutions(halftime=True)

        team = s.team(kickoff_team_id)
        taker = self.kickoff_taker(team)
        centre = point(50, 50)
        s.give_ball(team.team_id, taker.player_id, centre)
        s.last_completed_pass = None
        if period == 1:
            self.emit(KickoffEvent, event_type="kickoff", team_id=team.team_id, player_id=taker.player_id, coordinates=centre)
        else:
            self.emit(
                SecondHalfKickoffEvent,
                event_type="second_half_kickoff",
                team_id=team.team_id,
                player_id=taker.player_id,
                coordinates=centre,
            )

        # Keep playing until the clock passes the end of added time. An action
        # that is already under way may finish a few seconds after it.
        while True:
            s.advance(self.seconds(config.SECONDS_BEFORE_ACTION))
            if s.clock_seconds >= end:
                break
            self.play_action()

    # --- one step of play --------------------------------------------------

    def play_action(self) -> None:
        s = self.state
        defending = s.defending()
        holder = s.holder()
        if holder.position != Position.GK:  # Nobody challenges a keeper holding the ball.
            roll = self.rng.random()
            tackle_chance = config.TACKLE_ATTEMPT_PROBABILITY * defending.style.defence
            if roll < tackle_chance:
                self.tackle()
                return
            if roll < tackle_chance + config.FOUL_PROBABILITY:
                self.foul()
                return
        if self.rng.random() < self.shot_probability(holder):
            self.shoot()
        else:
            self.pass_ball()

    def shot_probability(self, holder: LineupPlayer) -> float:
        base = 0.0
        for min_x, probability in config.SHOT_PROBABILITY_BY_X:
            if self.state.ball.x >= min_x:
                base = probability
                break
        ball = self.state.ball
        if ball.x > config.NO_SHOT_X or abs(ball.y - 50) > config.NO_SHOT_Y_OFFSET:
            return 0.0  # Practically no angle (on the goal line or the touchline).
        if abs(self.state.ball.y - 50) > config.WIDE_SHOT_Y_OFFSET:
            base *= config.WIDE_SHOT_MULTIPLIER  # Tight angle: players usually cross or pass.
        return base * config.SHOOTER_POSITION_MULTIPLIER[holder.position] * self.state.attacking().attack_multiplier

    def tackle(self) -> None:
        s = self.state
        defending = s.defending()
        holder = s.holder()
        location = flip(s.ball)  # In the tackler's frame.
        tackler = self.pick_defender(defending, location)
        s.advance(self.seconds(config.SECONDS_TACKLE))
        won = self.rng.random() < config.TACKLE_WIN_PROBABILITY
        tackle = self.emit(
            TackleEvent,
            event_type="tackle",
            team_id=defending.team_id,
            player_id=tackler.player_id,
            coordinates=location,
            details=TackleDetails(tackled_player_id=holder.player_id, outcome="won" if won else "lost"),
        )
        if won:
            self.change_possession(defending, tackler, location, "tackle", tackle.event_id)
        # If the tackle is lost, the attacking team simply keeps the ball.

    def foul(self) -> None:
        s = self.state
        attacking, defending = s.attacking(), s.defending()
        holder = s.holder()
        location = flip(s.ball)
        fouler = self.pick_defender(defending, location)
        foul = self.emit(
            FoulEvent,
            event_type="foul",
            team_id=defending.team_id,
            player_id=fouler.player_id,
            coordinates=location,
            details=FoulDetails(fouled_player_id=holder.player_id),
        )
        # V1 never shows a second yellow (no red cards / sending-offs yet), so an
        # already-booked player is not carded again.
        if fouler.player_id not in defending.booked and self.rng.random() < config.YELLOW_CARD_PER_FOUL_PROBABILITY:
            defending.booked.add(fouler.player_id)
            self.emit(
                YellowCardEvent,
                event_type="yellow_card",
                team_id=defending.team_id,
                player_id=fouler.player_id,
                coordinates=location,
                details=CardDetails(card_type="yellow", reason="foul", related_event_id=foul.event_id),
            )
        s.advance(self.seconds(config.SECONDS_FREE_KICK_RESTART))
        self.make_due_substitutions()
        # The fouled team keeps the ball and takes the free kick.
        if not attacking.is_on_pitch(s.holder_id):
            s.holder_id = self.rng.choice(attacking.outfield()).player_id

    def pass_ball(self) -> None:
        s = self.state
        attacking, defending = s.attacking(), s.defending()
        holder = s.holder()
        start = s.ball
        teammates = [p for p in attacking.on_pitch if p.player_id != holder.player_id]
        recipient = self.pick(teammates, config.RECIPIENT_WEIGHTS_BY_ZONE[zone(start.x)])

        if holder.position == Position.GK:
            dx = self.rng.uniform(*config.GOALKEEPER_PASS_RANGE)
        else:
            dx = self.rng.gauss(config.PASS_FORWARD_MEAN, config.PASS_FORWARD_SD)
        end_x = min(max(start.x + dx, config.MIN_PASS_END_X), config.MAX_PASS_END_X)
        end_y = start.y + self.rng.gauss(0, 18)
        if zone(end_x) == "attacking":
            end_y = 50 + (end_y - 50) * config.ATTACKING_WIDTH_SQUEEZE  # Attacks funnel inwards.
        end = point(end_x, min(max(end_y, config.TOUCHLINE_MARGIN), 100 - config.TOUCHLINE_MARGIN))

        completion = config.PASS_COMPLETION_BY_ZONE[zone(end.x)] * attacking.style.passing / defending.style.defence**0.5
        if holder.position == Position.GK:
            completion *= 0.75  # Long balls are less reliable.
        complete = self.rng.random() < min(max(completion, 0.3), 0.97)

        pass_event = self.emit(
            PassEvent,
            event_type="pass",
            team_id=attacking.team_id,
            player_id=holder.player_id,
            coordinates=start,
            details=PassDetails(
                outcome="complete" if complete else "incomplete",
                recipient_id=recipient.player_id if complete else None,
                end_coordinates=end,
            ),
        )
        s.advance(self.seconds(config.SECONDS_PASS))

        if complete:
            s.last_completed_pass = (holder.player_id, recipient.player_id)
            s.holder_id = recipient.player_id
            s.ball = end
            return

        if self.rng.random() < config.INTERCEPTION_SHARE_OF_INCOMPLETE:
            location = flip(end)
            self.change_possession(defending, self.pick_defender(defending, location), location, "interception", pass_event.event_id)
            return

        # Ball out of play: throw-in to the other team on the nearest touchline.
        s.advance(self.seconds(config.SECONDS_THROW_IN))
        self.make_due_substitutions()
        landing = flip(end)
        location = point(landing.x, 0.5 if landing.y < 50 else 99.5)
        self.change_possession(defending, self.pick_defender(defending, location), location, "out_of_play", pass_event.event_id)

    # --- shots and their consequences --------------------------------------

    def shoot(self) -> None:
        s = self.state
        attacking, defending = s.attacking(), s.defending()
        shooter = s.holder()
        location = s.ball
        # Crude distance measure in pitch-percentage units (not metres).
        distance = (100 - location.x) + abs(location.y - 50) * 0.6

        on_target_chance = max(0.15, config.SHOT_ON_TARGET_BASE - distance * config.SHOT_ON_TARGET_DISTANCE_PENALTY)
        roll = self.rng.random()
        blocked_by = None
        if roll < config.SHOT_BLOCK_PROBABILITY:
            outcome = "blocked"
            blocked_by = self.pick_defender(defending, flip(location)).player_id
        elif roll < config.SHOT_BLOCK_PROBABILITY + on_target_chance:
            goal_chance = config.GOAL_GIVEN_ON_TARGET_BASE - distance * config.GOAL_GIVEN_ON_TARGET_DISTANCE_PENALTY
            goal_chance = min(max(goal_chance, 0.05), 0.65) * attacking.attack_multiplier / defending.style.defence
            outcome = "goal" if self.rng.random() < goal_chance else "saved"
        else:
            outcome = "missed"

        shot = self.emit(
            ShotEvent,
            event_type="shot",
            team_id=attacking.team_id,
            player_id=shooter.player_id,
            coordinates=location,
            details=ShotDetails(
                outcome=outcome,
                on_target=outcome in ("goal", "saved"),
                blocked_by_player_id=blocked_by,
            ),
        )
        s.advance(1)

        if outcome == "goal":
            self.score_goal(shot.event_id, shooter)
        elif outcome == "saved":
            self.goalkeeper_save(shot.event_id, shooter)
        elif outcome == "blocked":
            self.loose_ball(shot.event_id, location)
        else:
            s.advance(self.seconds(config.SECONDS_GOAL_KICK))
            self.make_due_substitutions()
            self.change_possession(defending, defending.goalkeeper(), point(6, 50), "goal_kick", shot.event_id)

    def score_goal(self, shot_event_id: str, scorer: LineupPlayer) -> None:
        s = self.state
        attacking, defending = s.attacking(), s.defending()
        attacking.goals += 1
        assist = None
        if s.last_completed_pass and s.last_completed_pass[1] == scorer.player_id:
            assist = s.last_completed_pass[0]
        goal = self.emit(
            GoalEvent,
            event_type="goal",
            team_id=attacking.team_id,
            player_id=scorer.player_id,
            coordinates=s.ball,
            details=GoalDetails(
                shot_event_id=shot_event_id,
                scorer_id=scorer.player_id,
                assist_player_id=assist,
                scoring_team_id=attacking.team_id,
                score_after=s.score(),
            ),
        )
        s.advance(self.seconds(config.SECONDS_GOAL_CELEBRATION))
        self.make_due_substitutions()
        self.change_possession(defending, self.kickoff_taker(defending), point(50, 50), "kickoff_after_goal", goal.event_id)

    def goalkeeper_save(self, shot_event_id: str, shooter: LineupPlayer) -> None:
        s = self.state
        defending = s.defending()
        keeper = defending.goalkeeper()
        save_location = point(self.rng.uniform(1, 5), 100 - s.ball.y + self.rng.gauss(0, 4))
        caught = self.rng.random() < config.SAVE_CAUGHT_PROBABILITY
        save = self.emit(
            SaveEvent,
            event_type="save",
            team_id=defending.team_id,
            player_id=keeper.player_id,
            coordinates=save_location,
            details=SaveDetails(shot_event_id=shot_event_id, shooter_id=shooter.player_id, result="caught" if caught else "parried"),
        )
        s.advance(1)
        if caught:
            self.change_possession(defending, keeper, save_location, "goalkeeper_save", save.event_id)
        else:
            self.loose_ball(save.event_id, s.ball)

    def loose_ball(self, related_event_id: str, near: Coordinates) -> None:
        """After a block or parry, either team may win the ball back."""
        s = self.state
        attacking, defending = s.attacking(), s.defending()
        if self.rng.random() < config.DEFENDING_TEAM_WINS_LOOSE_BALL:
            location = flip(point(near.x - 3, near.y + self.rng.gauss(0, 8)))
            self.change_possession(defending, self.pick_defender(defending, location), location, "loose_ball", related_event_id)
            return
        # The attacking team recovers: possession does not change, so no event
        # is emitted; the next action starts from the recovering player.
        recoverer = self.pick(attacking.outfield(), config.RECIPIENT_WEIGHTS_BY_ZONE["attacking"])
        s.holder_id = recoverer.player_id
        s.ball = point(near.x - self.rng.uniform(5, 15), near.y + self.rng.gauss(0, 10))
        s.last_completed_pass = None

    # --- substitutions --------------------------------------------------------

    def make_due_substitutions(self, halftime: bool = False) -> None:
        """Carry out planned substitution windows that are due (dead balls only)."""
        s = self.state
        for team in (s.home, s.away):
            for window in team.sub_windows:
                if window.done or window.is_halftime != halftime:
                    continue
                if not halftime and s.clock_seconds < window.earliest_clock_seconds:
                    continue
                made_any = False
                for _ in range(window.count):
                    if team.substitutions_made >= self.max_substitutions:
                        break
                    made_any = self.substitute_one(team) or made_any
                window.done = True
                if made_any and not halftime:
                    s.advance(self.seconds(config.SECONDS_SUBSTITUTION))

    def substitute_one(self, team: TeamState) -> bool:
        """Replace one outfield player, like-for-like by position when possible."""
        bench_outfield = [p for p in team.bench if p.position != Position.GK]
        if not bench_outfield:
            return False
        # Prefer not to take off a player who has already come on as a substitute.
        starters_left = [p for p in team.outfield() if p.player_id not in team.came_on]
        candidates = starters_left or team.outfield()
        weights = [
            config.SUB_OFF_POSITION_WEIGHT[p.position]
            * (config.SUB_OFF_BOOKED_MULTIPLIER if p.player_id in team.booked else 1.0)
            for p in candidates
        ]
        player_off = self.rng.choices(candidates, weights=weights, k=1)[0]
        same_position = [p for p in bench_outfield if p.position == player_off.position]
        player_on = self.rng.choice(same_position or bench_outfield)

        team.on_pitch[team.on_pitch.index(player_off)] = player_on
        team.bench.remove(player_on)
        team.subbed_off.add(player_off.player_id)
        team.came_on.add(player_on.player_id)
        team.substitutions_made += 1
        self.emit(
            SubstitutionEvent,
            event_type="substitution",
            team_id=team.team_id,
            player_id=None,
            details=SubstitutionDetails(player_in_id=player_on.player_id, player_out_id=player_off.player_id),
        )
        if self.state.holder_id == player_off.player_id:
            self.state.holder_id = player_on.player_id  # The new player takes the restart.
        return True


# ---------------------------------------------------------------------------
# Planning and the public entry point
# ---------------------------------------------------------------------------


def plan_substitutions(team: TeamState, rng: random.Random, max_substitutions: int) -> list[SubstitutionWindow]:
    """Decide in advance how many changes a team makes and roughly when."""
    available = len([p for p in team.bench if p.position != Position.GK])
    counts = list(config.SUBSTITUTION_COUNT_WEIGHTS)
    planned = rng.choices(counts, weights=list(config.SUBSTITUTION_COUNT_WEIGHTS.values()), k=1)[0]
    remaining = min(planned, max_substitutions, available)

    windows: list[SubstitutionWindow] = []
    if remaining > 0 and rng.random() < config.HALFTIME_SUBSTITUTION_PROBABILITY:
        windows.append(SubstitutionWindow(config.PERIOD_LENGTH_SECONDS, 1, is_halftime=True))
        remaining -= 1
    if remaining > 0:
        window_count = min(remaining, rng.randint(1, config.MAX_IN_PLAY_SUB_WINDOWS))
        sizes = [1] * window_count
        for _ in range(remaining - window_count):
            sizes[rng.randrange(window_count)] += 1
        low, high = config.SUBSTITUTION_MINUTE_RANGE
        minutes = sorted(rng.sample(range(low, high + 1), window_count))
        windows += [SubstitutionWindow(minute * 60, size) for minute, size in zip(minutes, sizes)]
    return windows


def lineup_code(sheets: tuple[TeamSheet, ...]) -> str:
    """A short code for these exact line-ups, so that different matches never share an ID."""
    text = "|".join(",".join([s.formation] + [p.player_id for p in s.starting_xi + s.bench]) for s in sheets)
    return "xi" + hashlib.sha256(text.encode()).hexdigest()[:8]


def new_seed() -> int:
    """A fresh random seed (recorded in the output so the match can be replayed)."""
    return random.SystemRandom().randrange(1, 2**31)


def automatic_sheets(
    rng: random.Random, rosters: dict[str, TeamRoster], home: str | None, away: str | None
) -> tuple[TeamSheet, TeamSheet]:
    """The clubs and line-ups a match starts from when nobody picks the players."""
    home_id, away_id = select_teams(rng, list(rosters), home, away)
    return build_team_sheet(rosters[home_id], rng), build_team_sheet(rosters[away_id], rng)


def generate_match(
    seed: int | None = None,
    home: str | None = None,
    away: str | None = None,
    *,
    rosters: dict[str, TeamRoster] | None = None,
    team_styles: dict[str, TeamStyle] | None = None,
    home_advantage: float = config.DEFAULT_HOME_ADVANTAGE,
    max_substitutions: int = config.MAX_SUBSTITUTIONS,
    match_id: str | None = None,
    lineups: dict[str, LineupChoice] | None = None,
) -> MatchDocument:
    """Simulate one full match and return the validated MatchDocument.

    Everything random flows from a single ``random.Random(seed)``, so the same
    seed, teams, settings and roster data always produce the same match.

    ``lineups`` maps team IDs to hand-picked line-ups. The automatic ones are
    still drawn, so picking exactly those gives exactly the automatic match.
    Any other choice gives another match, and therefore another match ID.
    """
    if seed is None:
        seed = new_seed()
    rng = random.Random(seed)
    rosters = rosters if rosters is not None else load_all_rosters()
    team_styles = team_styles or {}

    automatic = automatic_sheets(rng, rosters, home, away)
    sheets = tuple(
        build_chosen_sheet(rosters[sheet.team_id], lineups[sheet.team_id]) if lineups and sheet.team_id in lineups else sheet
        for sheet in automatic
    )
    home_sheet, away_sheet = sheets
    home_id, away_id = home_sheet.team_id, away_sheet.team_id
    match_id = match_id or f"sim_{home_id}_{away_id}_{seed}" + ("" if sheets == automatic else f"_{lineup_code(sheets)}")

    def team_state(sheet, is_home: bool) -> TeamState:
        style = team_styles.get(sheet.team_id, TeamStyle())
        return TeamState(
            sheet=sheet,
            style=style,
            attack_multiplier=style.attack * (home_advantage if is_home else 1.0),
            on_pitch=list(sheet.starting_xi),
            bench=list(sheet.bench),
        )

    state = SimulationState(match_id=match_id, home=team_state(home_sheet, True), away=team_state(away_sheet, False))
    kickoff_team_id = rng.choice([home_id, away_id])
    added_time = AddedTime(
        first_half_minutes=rng.choice(config.FIRST_HALF_ADDED_MINUTES_CHOICES),
        second_half_minutes=rng.choice(config.SECOND_HALF_ADDED_MINUTES_CHOICES),
    )
    for team in (state.home, state.away):
        team.sub_windows = plan_substitutions(team, rng, max_substitutions)

    MatchSimulator(state, rng, max_substitutions).run(kickoff_team_id, added_time)

    metadata = MatchMetadata(
        match_id=match_id,
        season=config.SEASON,
        competition=config.COMPETITION,
        roster_version=rosters[home_id].roster_version,
        home_team=home_sheet,
        away_team=away_sheet,
        kickoff_team_id=kickoff_team_id,
        simulation=SimulationSettings(
            seed=seed,
            simulator_version=config.SIMULATOR_VERSION,
            home_advantage=home_advantage,
            team_styles={k: v for k, v in team_styles.items() if k in (home_id, away_id)},
            max_substitutions=max_substitutions,
            team_selection="random" if home is None and away is None else "manual",
        ),
        added_time=added_time,
        final_score=state.score(),
    )
    # Re-validating the whole document runs the cross-event contract checks.
    return MatchDocument.model_validate({"metadata": metadata.model_dump(), "events": [e.model_dump() for e in state.events]})
