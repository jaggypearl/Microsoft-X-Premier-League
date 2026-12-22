"""Deterministic commentary used when the model is unavailable or keeps failing the fact check.

Every sentence restates a recorded beat. Wording rotates with the position in the
match (never randomly), so the same match always gives the same text.
"""

from __future__ import annotations

from app.commentary.models import Beat, CommentaryMoment, Emotion, MatchBook

EMOTION: dict[str, Emotion] = {"goal": "explosive", "chance": "excited", "goal_reaction": "reflective",
                               "halftime": "reflective", "full_time": "reflective"}


def pick(options: tuple[str, ...], number: int) -> str:
    return options[number % len(options)]


def say_passes(beat: Beat, book: MatchBook, n: int) -> str:
    names = [book.call(i) for i in beat.player_ids]
    team, first, last = book.team(beat.team_id).short_name, names[0], names[-1]
    if len(names) == 2:
        return pick((f"{first} to {last}.", f"{first} finds {last}.", f"{team} play it from {first} to {last}.", f"{first}, and on to {last}."), n)
    if len(names) == 3:
        return pick((f"{first}, {names[1]}, {last}.", f"{first} to {names[1]}, and then {last}.", f"{team} with it: {first}, {names[1]}, {last}."), n)
    count = len(names) - 1
    middle = next((x for x in names[len(names) // 2:] + names if x not in (first, last)), names[1])
    if first == last:
        return pick((f"{count} passes from {team}, and it comes back round to {last}.", f"{team} keep it, {count} passes, starting and ending with {last}."), n)
    return pick((f"{team} string {count} passes together, {first} at the start and {last} at the end.",
                 f"{count} passes from {team}, and it is {last} who has it.",
                 f"{first} starts it, {middle} is involved, and {team} get it to {last}.",
                 f"{team} keep the ball for {count} passes, as far as {last}."), n)


def say_beat(beat: Beat, book: MatchBook, n: int) -> str | None:
    names = [book.call(i) for i in beat.player_ids]
    team = book.team(beat.team_id).short_name if beat.team_id else ""
    who = names[0] if names else ""
    kind = beat.kind
    if kind == "passes":
        return say_passes(beat, book, n)
    if kind == "pass_incomplete":
        return pick((f"{who} gives it away.", f"The pass from {who} goes astray.", f"{who} cannot find a way through.", f"Loose from {who}."), n)
    if kind == "interception":
        return pick((f"{who} cuts it out for {team}.", f"{who} reads it, and {team} have the ball.", f"Intercepted by {who}."), n)
    if kind == "out_of_play":
        return pick((f"Throw-in to {team}.", f"Out of play, and {team} have the throw.", f"{team} will restart with a throw-in."), n)
    if kind == "goal_kick":
        return pick((f"Goal kick to {team}.", f"{team} restart with a goal kick."), n)
    if kind == "loose_ball":
        return pick((f"{who} is first to the loose ball.", f"{team} get there first through {who}."), n)
    if kind == "goalkeeper_save":
        return f"{who} has it safely."
    if kind == "kickoff_after_goal":
        return pick((f"{team} get the match going again.", f"{team} restart from the centre."), n)
    if kind == "tackle_won":
        return pick((f"{who} wins it from {names[1]}.", f"Good tackle, {who} on {names[1]}."), n)
    if kind == "tackle_lost":
        return pick((f"{who} challenges, but {names[1]} keeps it.", f"{names[1]} holds off the tackle from {who}."), n)
    if kind == "foul":
        other = book.team(book.players[beat.player_ids[1]].team_id).short_name
        return pick((f"{who} fouls {names[1]}, free kick to {other}.", f"Foul by {who} on {names[1]}. {other} have the free kick."), n)
    if kind == "yellow_card":
        return pick((f"Yellow card for {who}.", f"And {who} is booked."), n)
    if kind == "substitution":
        return pick((f"{team} make a change: {names[0]} on for {names[1]}.", f"{names[0]} replaces {names[1]} for {team}."), n)
    if kind == "shot_missed":
        return pick((f"{who} shoots! Off target.", f"{who} has a go, and it misses the target."), n)
    if kind == "shot_blocked":
        return pick((f"{who} shoots! Blocked by {names[1]}.", f"{names[1]} blocks the shot from {who}."), n)
    if kind == "shot_saved":
        return pick((f"{who} shoots!", f"Here is {who}, and the shot is on target!"), n)
    if kind == "save":
        return pick((f"Saved by {who}!", f"{who} makes the save!"), n)
    return None  # possession change after a tackle: already said


def fallback_text(book: MatchBook, moment: CommentaryMoment) -> tuple[str, Emotion]:
    facts, kind, n = moment.facts, moment.kind, moment.to_sequence
    home, away = book.home.short_name, book.away.short_name
    score = f"{home} {facts.score.home}, {away} {facts.score.away}"
    dash = f"{facts.score.home}-{facts.score.away}"
    parts: list[str] = []
    if kind == "goal":
        goal = facts.goals[-1]
        scorer, team = book.call(goal.scorer_id), book.team(goal.team_id).short_name
        parts = [pick((f"Goal for {team}! {scorer} scores!", f"{scorer} shoots... goal! {team} have scored!", f"Goal! {scorer} for {team}!"), n)]
        if goal.assist_player_id:
            parts.append(f"The assist from {book.call(goal.assist_player_id)}.")
        parts.append(f"It is {dash}. {score}.")
    elif kind == "goal_reaction":
        goal = facts.goals[-1]
        parts = [f"{book.call(goal.scorer_id)} with the goal in minute {goal.minute}.", f"The score now: {score}."] + facts.stat_lines[:2]
    elif kind in ("halftime", "full_time"):
        parts = [f"{'Half-time' if kind == 'halftime' else 'Full-time'}, and it is {dash}. {score}."] + facts.stat_lines[:2]
    elif kind == "kickoff":
        parts = [f"We are under way: {home} against {away}."]
    elif kind == "second_half_kickoff":
        parts = [f"The second half is under way. It is {dash}. {score}."]
    elif kind in ("momentum", "probability") and any("pressure" in line or "estimate" in line for line in facts.story_lines):
        parts = [next(line for line in facts.story_lines if "pressure" in line or "estimate" in line)]
    elif moment.mode == "analyst" and kind == "play":
        parts = facts.stat_lines[:2]
    if not parts:
        parts = [text for index, beat in enumerate(facts.beats) if (text := say_beat(beat, book, n + index))]
        if moment.mode == "analyst" and kind == "chance":
            parts = parts[-2:] + facts.stat_lines[:2]
            return " ".join(parts), "calm"
        # A single thin beat gets one true piece of background instead of silence.
        if kind == "play" and len(" ".join(parts).split()) < 9:
            background = facts.note_lines + facts.story_lines[-1:] + facts.stat_lines
            parts += [background[n % len(background)]] if background else []
        while len(parts) > 1 and len(" ".join(parts).split()) > moment.target_words + 6:
            parts.pop(0)  # the latest action matters most
    parts = [part.replace(" (whole match)", "").replace("exactly 1 shot", "one shot") for part in parts]
    return " ".join(part[0].upper() + part[1:] for part in parts), EMOTION.get(kind, "calm")
