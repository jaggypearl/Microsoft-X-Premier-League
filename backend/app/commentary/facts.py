"""Turn accepted events and snapshots into bounded facts (no model, no look-ahead).

Every function works only from the ``PipelineStep`` boundaries it is given.
Match metadata (which holds the final score, seed and added time) never enters.
"""

from __future__ import annotations

from app.analytics.models import MatchAnalyticsSnapshot
from app.commentary.models import Beat, BookPlayer, BookTeam, FactSheet, GoalFact, MatchBook, Mode, StatValue
from app.importance.models import CommentaryTrigger, EventBoundary
from app.models.match import referenced_player_ids
from app.state.models import LiveMatchState, MatchClock

SURNAME_STARTERS = {"van", "de", "di", "den", "der", "mac", "le", "ta", "smith", "strand"}
PENALTY_AREA_X = 100 * (1 - 16.5 / 105)
PENALTY_AREA_HALF_WIDTH = 100 * (20.16 / 68)
CAUSE_SIGNAL = {
    "interception": "interception", "out_of_play": "out_of_play", "goal_kick": "goal_kick",
    "loose_ball": "loose_ball", "goalkeeper_save": "caught", "tackle": "tackle", "kickoff_after_goal": "restart",
}


# --- names --------------------------------------------------------------------


def surname(name: str) -> str:
    parts = name.split()
    for index, part in enumerate(parts[1:], start=1):
        if part.lower() in SURNAME_STARTERS and index < len(parts) - 1:
            return " ".join(parts[index:])
    return parts[-1]


def build_book(state: LiveMatchState) -> MatchBook:
    entries = [(team.team_id, p) for team in (state.home, state.away) for p in team.starting_xi + team.bench]
    surnames = [surname(p.display_name).lower() for _, p in entries]
    players = {}
    for team_id, p in entries:
        short = surname(p.display_name)
        players[p.player_id] = BookPlayer(
            player_id=p.player_id, team_id=team_id, name=p.display_name,
            call_name=short if surnames.count(short.lower()) == 1 else p.display_name,
        )

    def team(t) -> BookTeam:
        return BookTeam(team_id=t.team_id, name=t.name, short_name=t.short_name, side=t.side)

    return MatchBook(
        match_id=state.match_id, home=team(state.home), away=team(state.away), players=players,
    )


# --- small helpers --------------------------------------------------------------


def football_minute(clock) -> int:
    return clock.minute + 1


def clock_phrase(clock: MatchClock) -> str:
    limit = 45 if clock.period == 1 else 90
    half = "first half" if clock.period == 1 else "second half"
    if clock.period is None:
        return "before kick-off"
    if clock.minute >= limit:
        return f"added time at the end of the {half}"
    return f"minute {football_minute(clock)}, {half}"


def area(x: float, y: float) -> str:
    """Location in the acting team's frame. Left/right is undefined in the contract, so never stated."""
    if x >= PENALTY_AREA_X and abs(y - 50) <= PENALTY_AREA_HALF_WIDTH:
        return "inside the opposition penalty area"
    third = "in their own third" if x < 100 / 3 else "in midfield" if x < 200 / 3 else "in the attacking third"
    return third + (", out wide" if abs(y - 50) > 30 else "")


# --- event lines ----------------------------------------------------------------


class EventDigest:
    """Lines plus structured facts for a run of consecutive accepted events."""

    def __init__(self, book: MatchBook, boundaries: list[EventBoundary]):
        self.book = book
        self.lines: list[str] = []
        self.signals: list[str] = []
        self.chains: list[list[str]] = []
        self.duels: list[list[str]] = []
        self.actors: dict[str, list[str]] = {}
        self.players: list[str] = []
        self.beats: list[Beat] = []
        self.turnovers: list[list[str]] = []
        self._chain: list = []
        for boundary in boundaries:
            self._add(boundary)
        self._close_chain()

    def _signal(self, name: str, actor: str | None = None) -> None:
        if name not in self.signals:
            self.signals.append(name)
        if actor and actor not in self.actors.setdefault(name, []):
            self.actors[name].append(actor)

    def _locate(self, point) -> None:
        """Record how close to goal play got, so the text cannot claim more."""
        if point.x >= PENALTY_AREA_X and abs(point.y - 50) <= PENALTY_AREA_HALF_WIDTH:
            self._signal("penalty_area")
        if point.x >= 75:
            self._signal("near_area")
        if point.x >= 200 / 3:
            self._signal("attacking_third")

    def _team(self, team_id: str) -> str:
        return self.book.team(team_id).short_name

    def _close_chain(self) -> None:
        if not self._chain:
            return
        events, self._chain = self._chain, []
        ids = [events[0].player_id] + [e.details.recipient_id for e in events]
        self.chains.append(ids)
        start, end = events[0].coordinates, events[-1].details.end_coordinates
        self.beats.append(Beat(kind="passes", team_id=events[0].team_id, player_ids=ids, detail=area(end.x, end.y)))
        route = " to ".join(self.book.call(i) for i in ids)
        where = f", starting {area(start.x, start.y)}" if start else ""
        self.lines.append(f"{self._team(events[0].team_id)} {len(events)} completed pass{'es' * (len(events) > 1)}: "
                          f"{route}{where}, ending {area(end.x, end.y)}.")

    def _add(self, boundary: EventBoundary) -> None:
        event = boundary.event
        kind, details, call = event.event_type, event.details, self.book.call
        if event.coordinates and kind in ("pass", "shot"):
            self._locate(event.coordinates)
        if kind == "pass":
            self._locate(details.end_coordinates)
        for player_id in referenced_player_ids(event):
            if player_id not in self.players:
                self.players.append(player_id)
        if kind == "pass" and details.outcome == "complete":
            self._signal("pass", event.player_id)
            if self._chain and self._chain[-1].details.recipient_id != event.player_id:
                self._close_chain()
            self._chain.append(event)
            return
        self._close_chain()
        team = self._team(event.team_id) if event.team_id else ""
        who = call(event.player_id)
        at = event.coordinates
        where = f" {area(at.x, at.y)}" if at else ""
        self.beats.append(Beat(
            kind=details.cause if kind == "possession_change" else f"{kind}_{details.outcome}" if kind in ("shot", "tackle", "pass") else kind,
            team_id=event.team_id, player_ids=list(dict.fromkeys(referenced_player_ids(event))), detail=where.strip()))
        if kind == "pass":
            self._signal("misplaced_pass", event.player_id)
            self._signal("loses_ball", event.player_id)
            self.lines.append(f"{who} ({team}) misplaces a pass{where}.")
        elif kind == "possession_change":
            self._signal(CAUSE_SIGNAL[details.cause], event.player_id)
            self._signal("turnover", event.player_id)
            if details.cause != "kickoff_after_goal":
                self.turnovers.append([details.gaining_team_id, details.losing_team_id])
            text = {
                "interception": f"{who} intercepts and {team} have the ball{where}.",
                "out_of_play": f"The ball goes out of play: throw-in to {team}, {who} on the ball.",
                "tackle": f"{team} have the ball through {who}{where}.",
                "goalkeeper_save": f"{team} goalkeeper {who} has the ball.",
                "goal_kick": f"Goal kick to {team}.",
                "loose_ball": f"{who} is first to the loose ball for {team}.",
                "kickoff_after_goal": f"{team} restart from the centre spot.",
            }[details.cause]
            # A won tackle was already described by the tackle event just before.
            if not (details.cause == "tackle" and self.lines and self.lines[-1].endswith("with a tackle.")):
                self.lines.append(text)
        elif kind == "tackle":
            loser = call(details.tackled_player_id)
            if details.outcome == "won":
                self._signal("tackle", event.player_id)
                self._signal("loses_ball", details.tackled_player_id)
                self.duels.append([event.player_id, details.tackled_player_id])
                self.lines.append(f"{who} ({team}) wins the ball from {loser} with a tackle.")
            else:
                self._signal("tackle", event.player_id)
                self._signal("beats_challenge", details.tackled_player_id)
                self.duels.append([details.tackled_player_id, event.player_id])
                self.lines.append(f"{who} ({team}) attempts a tackle but {loser} keeps the ball.")
        elif kind == "foul":
            self._signal("foul", event.player_id)
            self.duels.append([event.player_id, details.fouled_player_id])
            other = self._team(self.book.players[details.fouled_player_id].team_id)
            self.lines.append(f"Foul by {who} ({team}) on {call(details.fouled_player_id)}: free kick to {other}.")
        elif kind == "yellow_card":
            self._signal("card", event.player_id)
            self.lines.append(f"YELLOW CARD: {who} ({team}) is booked for the foul.")
        elif kind == "substitution":
            self._signal("substitution", details.player_in_id)
            self._signal("substitution", details.player_out_id)
            self.lines.append(f"{team} substitution: {call(details.player_in_id)} on for {call(details.player_out_id)}.")
        elif kind == "shot":
            self._signal("shot", event.player_id)
            result = {"missed": "off target", "saved": "on target", "goal": "on target"}.get(details.outcome)
            self._signal({"missed": "missed", "blocked": "blocked"}.get(details.outcome, "on_target"), event.player_id)
            if details.outcome == "blocked":
                self.actors.setdefault("block", []).append(details.blocked_by_player_id)
                self.duels.append([details.blocked_by_player_id, event.player_id])
                result = f"blocked by {call(details.blocked_by_player_id)}"
            big = next((c.big_chance for c in reversed(boundary.analytics_after.chances)
                        if c.shot_event_id == event.event_id), None) if boundary.analytics_after else None
            if big:
                self._signal("big_chance", event.player_id)
            self.lines.append(f"SHOT by {who} ({team}) from {area(at.x, at.y).removeprefix('in ')}: {result}."
                              + (" It was a big chance." if big else ""))
        elif kind == "save":
            self._signal("save", event.player_id)
            self._signal("parried" if details.result == "parried" else "caught", event.player_id)
            self.duels.append([event.player_id, details.shooter_id])
            how = "but does not hold it" if details.result == "parried" else "and holds it"
            self.lines.append(f"SAVE by {who}, the {team} goalkeeper, from {call(details.shooter_id)}, {how}.")
        elif kind == "goal":
            self._signal("goal", event.player_id)
            assist = f", assisted by {call(details.assist_player_id)}" if details.assist_player_id else " (no assist)"
            self.lines.append(f"GOAL for {team}! Scored by {who}{assist}. {score_phrase(self.book, details.score_after)}")
        elif kind in ("kickoff", "second_half_kickoff"):
            self._signal("kickoff", event.player_id)
            half = "The match" if kind == "kickoff" else "The second half"
            self.lines.append(f"{half} is under way. {team} kick off through {who}.")
        elif kind in ("halftime", "full_time"):
            self._signal(kind)
            self.lines.append(f"{'HALF-TIME' if kind == 'halftime' else 'FULL-TIME'}. {score_phrase(self.book, details.score)}")


def score_phrase(book: MatchBook, score) -> str:
    text = f"Score: {book.home.short_name} {score.home}-{score.away} {book.away.short_name}"
    if score.home == score.away:
        return text + " (level)."
    return text + f" ({(book.home if score.home > score.away else book.away).short_name} lead)."


# --- fact sheet -----------------------------------------------------------------

TEAM_STATS = {
    "goals": "goals", "shots": "shots", "on target": "shots_on_target", "big chances": "big_chances",
    "passes": "passes_completed", "tackles": "tackles", "fouls": "fouls_committed", "saves": "saves",
    "yellow cards": "yellow_cards", "xg": "xg", "possession": "possession_estimate_percentage",
    "pass completion": "pass_completion_percentage",
}
PLAYER_STATS = {
    "goals": "goals", "assists": "assists", "shots": "shots", "on target": "shots_on_target",
    "chances created": "chances_created", "passes": "passes_completed", "tackles": "tackles",
    "fouls": "fouls_committed", "saves": "saves", "xg": "xg",
}
TEAM_LINE_LABELS: dict[Mode, list[str]] = {
    "broadcast": ["shots", "on target", "possession"],
    "casual": ["shots", "possession"],
    "analyst": ["shots", "on target", "big chances", "xg", "possession", "pass completion", "tackles", "fouls"],
}
PLAYER_LINE_LABELS = ["goals", "assists", "shots", "on target", "chances created", "tackles", "saves"]


def stat_value(source, attribute: str) -> float | None:
    value = getattr(source, attribute)
    if value is None:
        return None
    return round(value, 1) if attribute == "xg" else float(round(value))


def show(label: str, value: float) -> str:
    if label == "xg":
        return f"{value:.1f} expected goals (estimate)"
    if label in ("possession", "pass completion"):
        return f"{value:.0f}% {label}"
    if label == "on target":
        return f"{value:.0f} on target"
    singular = {"passes": "pass"}.get(label, label.removesuffix("s"))
    return f"{value:.0f} {singular if value == 1 else label}"


def key_players(analytics: MatchAnalyticsSnapshot, limit: int = 3) -> list[str]:
    """Most involved players so far, by a simple transparent count."""
    def involvement(p):
        return 5 * p.goals + 3 * p.assists + p.shots + 2 * p.chances_created + p.saves + 0.5 * p.tackles
    ranked = sorted(analytics.players.values(), key=lambda p: (-involvement(p), p.player_id))
    return [p.player_id for p in ranked[:limit] if involvement(p) >= 3]


def minutes_ago(state: LiveMatchState, minute: int, second: int) -> int:
    return (state.clock.minute * 60 + state.clock.second - minute * 60 - second) // 60


def player_notes(book: MatchBook, state: LiveMatchState, analytics: MatchAnalyticsSnapshot | None, players: list[str]) -> list[str]:
    """Unambiguous background sentences: counts are totals for the match, including this passage."""
    notes = []
    for player_id in players:
        who, facts = book.call(player_id), []
        came_on = next((s for s in state.substitutions if s.player_in_id == player_id), None)
        if came_on and minutes_ago(state, came_on.minute, came_on.second) >= 1:
            facts.append(f"came on as a substitute in minute {came_on.minute + 1}")
        card = next((c for c in state.cards if c.player_id == player_id), None)
        if card:
            facts.append(f"was booked in minute {card.minute + 1}")
        if analytics is not None:
            stats = analytics.players[player_id]
            if stats.shots:
                facts.append("has had exactly 1 shot" if stats.shots == 1 else f"has had {stats.shots} shots")
            if stats.goals:
                facts.append(f"has scored {stats.goals} goal{'s' * (stats.goals > 1)}")
            if stats.tackles >= 3:
                facts.append(f"has made {stats.tackles} tackles")
            if stats.saves >= 2:
                facts.append(f"has made {stats.saves} saves")
        if facts:
            joined = ", ".join(facts[:-1]) + " and " + facts[-1] if len(facts) > 1 else facts[0]
            notes.append((len(facts), f"{who} {joined} (whole match)."))
    return [text for _, text in sorted(notes, key=lambda n: -n[0])][:2]


def team_notes(book: MatchBook, state: LiveMatchState, analytics: MatchAnalyticsSnapshot | None) -> list[str]:
    """How the match has been developing: shots in the last ten minutes, or how long since the last one."""
    if analytics is None or state.status not in ("first_half", "second_half") or not analytics.chances:
        return []
    recent = [c for c in analytics.chances if c.period == state.clock.period and minutes_ago(state, c.minute, c.second) < 10]
    elapsed = state.clock.minute * 60 + state.clock.second - (2700 if state.clock.period == 2 else 0)
    counts = {t.team_id: sum(c.team_id == t.team_id for c in recent) for t in (book.home, book.away)}
    for team, other in ((book.home, book.away), (book.away, book.home)):
        if elapsed >= 600 and counts[team.team_id] >= 3 and not counts[other.team_id]:
            return [f"{team.short_name} have had all {counts[team.team_id]} shots of the last 10 minutes."]
    last = analytics.chances[-1]
    quiet = minutes_ago(state, last.minute, last.second)
    if last.period == state.clock.period and quiet >= 6:
        return [f"There has not been a shot for {quiet} minutes."]
    return []


def ball_line(book: MatchBook, state: LiveMatchState, event) -> str | None:
    team_id, player_id = state.possession.team_id, state.possession.player_id
    if event.event_type == "tackle" and event.details.outcome == "won":
        team_id, player_id = event.team_id, event.player_id  # the possession change is the next event in the feed
    if team_id is None:
        return None
    holder = f", with {book.call(player_id)}" if player_id in book.players else ""
    return f"{book.team(team_id).short_name} have the ball{holder}. Nothing has happened after this."


def build_facts(book: MatchBook, mode: Mode, passage: list[EventBoundary], recent: list[EventBoundary],
                trigger: CommentaryTrigger | None = None, stats_players: list[str] | None = None) -> FactSheet:
    """Facts as known immediately after the last passage event."""
    last = passage[-1]
    state, analytics = last.state_after, last.analytics_after
    now = EventDigest(book, passage)
    before = EventDigest(book, recent)
    stats: list[StatValue] = []
    stat_lines: list[str] = []
    players = [p for p in now.players if p in book.players]
    passage_players = list(players)
    # Whoever was on the ball as the passage began may also be named as acting in it.
    just_before = [p for b in recent[-1:] for p in referenced_player_ids(b.event) if p in book.players]

    if analytics is not None:
        played = analytics.home.passes_attempted + analytics.away.passes_attempted >= 20
        for team in (analytics.home, analytics.away):
            shown = []
            for label, attribute in TEAM_STATS.items():
                value = stat_value(team, attribute)
                if value is None:
                    continue
                stats.append(StatValue(label=label, subject_id=team.team_id, value=value))
                if label in TEAM_LINE_LABELS[mode]:
                    shown.append(show(label, value))
            if played and shown:
                stat_lines.append(f"{book.team(team.team_id).short_name} so far: {', '.join(shown)}.")
        focus = [p for signal in ("goal", "shot", "save") for p in now.actors.get(signal, [])]
        focus += stats_players or []
        for player_id in dict.fromkeys(focus):
            player = analytics.players[player_id]
            shown = []
            for label, attribute in PLAYER_STATS.items():
                value = stat_value(player, attribute)
                stats.append(StatValue(label=label, subject_id=player_id, value=value))
                if label in PLAYER_LINE_LABELS and value:
                    shown.append(show(label, value))
            if shown:
                stat_lines.append(f"{book.call(player_id)} ({book.team(player.team_id).short_name}) so far: {', '.join(shown)}.")
                players.append(player_id)
        for player_id in passage_players:  # known to the verifier; shown to the model only through notes
            if player_id not in focus:
                stats += [StatValue(label=label, subject_id=player_id, value=stat_value(analytics.players[player_id], attribute))
                          for label, attribute in PLAYER_STATS.items()]
    for chain in now.chains + before.chains:
        stats.append(StatValue(label="passes", subject_id="passage", value=len(chain) - 1))
    for team_id in (book.home.team_id, book.away.team_id):
        total = sum(len(c) - 1 for c in now.chains if book.players[c[0]].team_id == team_id)
        stats.append(StatValue(label="passes", subject_id="passage", value=total))

    goals = [GoalFact(team_id=g.team_id, scorer_id=g.scorer_id, assist_player_id=g.assist_player_id,
                      minute=g.minute + 1, score_after=g.score_after) for g in state.goals]
    story = []
    for goal in goals:
        story.append(f"Earlier goal: {book.call(goal.scorer_id)} ({book.team(goal.team_id).short_name}), minute {goal.minute}, "
                     f"making it {goal.score_after.home}-{goal.score_after.away}.")
        players += [p for p in (goal.scorer_id, goal.assist_player_id) if p]
    if "goal" in now.signals and story:
        story.pop()  # this goal is described in the passage itself
    if analytics is not None and state.status in ("first_half", "second_half"):
        momentum = analytics.momentum
        if abs(momentum.score) >= 25 and max(momentum.home_pressure, momentum.away_pressure) >= 4:
            leader = book.home if momentum.score > 0 else book.away
            story.append(f"{leader.short_name} have had more of the attacking pressure in the last few minutes.")
    if trigger is not None and mode == "analyst" and trigger.supporting_facts.win_probability is not None:
        after = trigger.supporting_facts.win_probability.after
        if trigger.category in ("goal", "win_probability_shift"):
            story.append(
                f"Simple model estimate of the result (not a prediction; must be called an estimate): "
                f"{book.home.short_name} win {after.home_win:.0%}, draw {after.draw:.0%}, {book.away.short_name} win {after.away_win:.0%}.")

    signals = list(dict.fromkeys(now.signals + before.signals))
    actors: dict[str, list[str]] = {}
    for source in (now.actors, before.actors):
        for signal, ids in source.items():
            actors.setdefault(signal, []).extend(i for i in ids if i not in actors.get(signal, []))
    ever = set(signals)
    if goals:
        ever.add("goal")
    if state.cards:
        ever.add("card")
    if state.substitutions:
        ever.add("substitution")
    if analytics is not None:
        for name, attribute in (("shot", "shots"), ("save", "saves"), ("foul", "fouls_committed"), ("on_target", "shots_on_target"),
                                ("missed", "shots_off_target"), ("blocked", "shots_blocked"), ("tackle", "tackles")):
            if getattr(analytics.home, attribute) or getattr(analytics.away, attribute):
                ever.add(name)
    return FactSheet(
        clock=state.clock, minute=football_minute(state.clock), score=state.score, score_before=passage[0].state_before.score,
        happening_lines=now.lines, ball_line=None if last.event.event_type in ("shot", "save", "goal") or getattr(last.event.details, "outcome", "") == "incomplete" else ball_line(book, state, last.event),
        note_lines=player_notes(book, state, analytics, passage_players) + team_notes(book, state, analytics),
        passage_players=list(dict.fromkeys(passage_players + just_before)), beats=now.beats,
        turnovers=now.turnovers + (before.turnovers[-1:] if recent and recent[-1].event.event_type == "possession_change" else []), recent_lines=before.lines[-4:], story_lines=story, stat_lines=stat_lines,
        mentionable=list(dict.fromkeys(players + [p for p in before.players if p in book.players])),
        signals=signals, passage_signals=now.signals, match_signals=sorted(ever),
        pass_chains=now.chains + before.chains, duels=now.duels + before.duels, actors=actors, goals=goals, stats=stats,
    )
