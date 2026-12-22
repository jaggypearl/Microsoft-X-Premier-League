"""Prompt templates. Change PROMPT_VERSION whenever wording changes (it is part of the cache key)."""

from __future__ import annotations

import re
from collections import Counter

from app.commentary.facts import clock_phrase, score_phrase
from app.commentary.models import CommentaryMoment, FactSheet, MatchBook, Mode

PROMPT_VERSION = "commentary_v8"
PREVIOUS_LINES = 4

STYLE: dict[Mode, str] = {
    "broadcast": """You are the lead commentator on a live football broadcast. You speak; you do not write. Present tense, natural spoken grammar.
- Tell the listener what is happening to the ball and why it is interesting. Pick the thread: a long list of names is not commentary.
- Follow on from your last line like one continuous voice. Connect with "and", "but", "still", "this time", or simply carry on.
- Match the moment: easy and dry when nothing is on, quicker and shorter as the ball nears goal, full voice only for goals and big saves.
- End where the ball is. No closing summary or moral.
- Plain, vivid words of your own. Never quote or imitate a real commentator.
- No filler about what a team "looks to" do, is "probing" for or "trying to" find, and no remarks on the clock ticking.
How it should sound (another match, invented names):
"Vale. Okoro. Back to Vale... nobody in a hurry here."
"Lindqvist gives it away! And Reyes, of all people, already booked, is the one who picks it up. Now then. Rovers have it in the middle of the pitch."
"Four passes, five... Rovers are enjoying this. Okoro has it on the edge of the box!"
"Free kick. Sato on Reyes, no arguments. Eleven shots to three, by the way. You would not know it from the score.\"""",
    "analyst": """You are the analyst beside the commentator. You explain; you do not call the action.
- One insight per passage: what the evidence shows, one or two supplied numbers, what it means.
- Mark interpretation as interpretation ("that suggests"). Expected goals and win chances are model estimates: say so.
- Calm, exact, conversational. No exclamation marks, no play-by-play, no "what a goal".""",
    "casual": """You are a friendly guide for someone who rarely watches football.
- Say what just happened and why it matters, in everyday words. Short sentences. Warm, a little playful.
- One idea at a time; skip most player names. Explain any football term in a few words.
- No statistics beyond a simple count.""",
}

RULES = """FACTS: a checker removes anything untrue.
1. Use only the facts supplied, in their order. Little happened? Say little.
2. Players in this passage can only do what the facts say: pass, receive, lose the ball, win it, tackle, intercept, foul, shoot, save, score, come on. Do not add how they move, run, turn or touch the ball, whom a failed pass was meant for, or what players off the ball are doing.
3. The ball changes hands only when a fact says so. Trust the BALL line for who has it at the end.
4. "A to B" is a completed pass from A to B, in that direction.
5. Numbers: copy them with their owner. They are match totals, including this passage.
6. Never mention: headers, volleys, feet, crosses, through balls, where a shot went or how close it was, left or right, corners, penalties, offside, VAR, injuries, formations, pressing, counter-attacks, crowd, stadium, weather, managers, the season, or added time remaining.
7. Feeling, rhythm and metaphor about the match or a team are welcome ("Hull are living on their nerves") as long as nobody could take them for an event."""

KIND_TASK = {
    "kickoff": "Open the coverage: the two teams, and we are off. No form, no history, no preview.",
    "chance": "Call this chance: one breath of build-up, the shot, then exactly what became of it. Name the shooter.",
    "goal": "Call the GOAL. Let the build-up run in a few quick words, then the shot, then release. Name the scorer, say it is a goal (their first unless the notes say otherwise), and give the new score in figures, like 2-1. Short bursts.",
    "goal_reaction": "Seconds after your goal call, lower the voice. Do not call the goal again. Tell the small story: how the move came about, what the notes say about the scorer, and what the score now asks of both teams.",
    "card": "Call the yellow card. Name the booked player and whom they fouled.",
    "momentum": "Say how the pressure has shifted, using the facts.",
    "probability": "Explain what has changed in the balance of the match, using the facts.",
    "halftime": "Half-time. Give the score in figures and tell the story of the half from the facts.",
    "second_half_kickoff": "Welcome listeners back: the score, and the second half is under way.",
    "full_time": "Full time. Give the final score in figures and tell the story of the match from the facts, goals first.",
}

# The analyst answers a question; retelling the play is the commentator's job.
ANALYST_QUESTIONS = [
    "Which team is creating the better chances? Compare shots with expected goals or big chances.",
    "Does possession match the threat? Set each team's share of the ball against its shots.",
    "Which one player's numbers stand out, and what do they suggest about how this match is being played?",
    "How accurate is the finishing? Compare shots with shots on target, and say what that means for the score.",
    "What does the midfield contest look like? Use tackles, fouls or pass completion.",
]
ANALYST_TASK = {
    "chance": "In half a sentence say who shot and what happened. Then the insight: what this adds to the balance of chances, with one or two numbers.",
    "goal": "Say it is a goal, who scored and the new score in figures. Then the insight: was it coming, judging by the chances so far?",
    "card": "Name the booked player. Then what the foul count or the player's own numbers suggest.",
    "halftime": "Half-time. Give the score in figures, then answer: who had the better of the half on the evidence, and what has been missing?",
    "full_time": "Full time. Give the final score in figures and who scored, then answer: did the result reflect the chances?",
    "probability": "Give the model's estimate for the result, call it an estimate, and explain it from the score and the time left.",
    "momentum": "Say which team has had the pressure lately and whether their chances back it up.",
}
CASUAL_PLAY = "Choose the ONE thing in this passage a newcomer should notice, say it, and explain in plain words why it matters. Leave the rest out: no list of passes and mistakes."
DECISIVE = ("SHOT", "SAVE", "GOAL", "YELLOW", "HALF-TIME", "FULL-TIME")

# Rotated by passage number so neighbouring lines are built differently.
OPENINGS = [
    "Open with the team that has the ball.",
    "Open with a single name, on its own.",
    "Open with a two or three word reaction, then the detail.",
    "Open with where on the pitch this is.",
    "Open with a player's name and what they did.",
    "Open by carrying on from your last line ('And...', 'Still...', 'But...').",
]
COMMON_WORDS = set("""about after again against ahead all already also and another are area around away back ball been before being but
can come comes down first for from game get gets give gives goes going half has have here him his holds how in into its just keep keeps
last long lose loses lost make makes match midfield minute more move moves much near next nil now off one onto opposition out over own pass passes
penalty play player possession score second shot side space still take takes team than that the their them then there they third this through time
too try trying two under until upfield was way what when where who will win wins with work works yet you goal kick throw free wide""".split())


def passage_direction(facts: FactSheet) -> str:
    """What kind of ordinary play this is, decided from the facts rather than left to the model."""
    signals = set(facts.passage_signals)
    longest = max((len(b.player_ids) - 1 for b in facts.beats if b.kind == "passes"), default=0)
    turnovers = len(facts.turnovers)
    if facts.ball_line and signals & {"penalty_area", "near_area"} and turnovers <= 1:
        return "An attack is developing. Quicker, shorter phrases, voice rising, and stop with it unresolved."
    if turnovers >= 3:
        return "Scrappy: nobody can keep it. Be brisk or wry about it instead of listing every error."
    if longest >= 5:
        return "A long spell on the ball. Name three players at most and give the sense of the spell."
    if signals & {"foul", "substitution"}:
        return "Play has paused. Say why, then use one of the notes or statistics to fill the pause."
    if signals & {"out_of_play", "goal_kick"}:
        return "A lull. Keep it short, or link to something from the notes or the story so far."
    return "Ordinary play. Light, short, conversational."


def overused_words(previous: list[str], book: MatchBook, limit: int = 12) -> list[str]:
    """Colourful words already used in more than one of the recent lines."""
    names = {w.lower() for p in book.players.values() for w in p.name.split()} | {
        w.lower() for t in (book.home, book.away) for w in (t.name + " " + t.short_name).split()}
    counts = Counter(w for line in previous for w in set(re.findall(r"[a-z]{4,}", line.lower())))
    return [w for w, n in counts.most_common() if n >= 2 and w not in COMMON_WORDS and w not in names][:limit]


def recent_openings(previous: list[str]) -> list[str]:
    return [" ".join(line.split()[:3]).strip(",.!—") for line in previous[-4:]]


def energy(moment: CommentaryMoment) -> str:
    if moment.kind == "goal":
        return "maximum"
    if moment.kind == "chance":
        return "high"
    return "low" if moment.intensity < 0.35 else "medium" if moment.intensity < 0.65 else "high"


def system_prompt(book: MatchBook, mode: Mode) -> str:
    """Identical for a whole match and mode, so it can be reused as a cached prefix."""
    return (f"{STYLE[mode]}\n\n{RULES}\n\nMATCH (fictional, simulated)\n{book.home.name} (home, call them {book.home.short_name}) v "
            f"{book.away.name} (away, call them {book.away.short_name})\n\n"
            "OUTPUT: JSON with `text` (spoken words only, no labels or emoji) and `emotion` (calm, building, excited, explosive or reflective).")


def user_prompt(book: MatchBook, moment: CommentaryMoment, previous: list[str]) -> str:
    facts = moment.facts
    sections = [f"NOW: {clock_phrase(facts.clock)}. {score_phrase(book, facts.score)}"]

    def add(title: str, lines: list[str]) -> None:
        if lines:
            sections.append(f"{title}\n" + "\n".join(f"- {line}" for line in lines))

    add("STATISTICS (match totals)", facts.stat_lines)
    add("NOTES (background you may use)", facts.note_lines + facts.story_lines)
    add("YOU JUST SAID", previous[-PREVIOUS_LINES:])
    if moment.mode == "analyst":
        decisive = [line for line in facts.happening_lines if line.startswith(DECISIVE) or "substitution" in line]
        add("SINCE YOU LAST SPOKE (viewers saw it: do not retell it)", decisive or ["Ordinary play, no shots."])
    else:
        add("WHAT HAPPENED SINCE, in order (this is your passage)", facts.happening_lines)
    if moment.mode != "analyst" and facts.ball_line and moment.kind in ("play", "momentum"):
        sections.append(f"BALL: {facts.ball_line}")
    avoid = []
    if previous:
        avoid.append("do not open like " + "; ".join(f"'{o}...'" for o in recent_openings(previous)))
    worn = overused_words(previous, book)
    if worn:
        avoid.append("worn-out words: " + ", ".join(worn))
    if avoid:
        sections.append("AVOID: " + ". ".join(avoid) + ".")
    number = int(moment.moment_id[-4:])
    if moment.mode != "analyst" and moment.kind == "play" and len(facts.happening_lines) == 1 and "pass" not in facts.passage_signals:
        sections.append("TASK: Only one thing happened. Say it in one short sentence, add at most one supplied note or statistic, then stop. At most 22 words.")
        return "\n\n".join(sections)
    if moment.mode == "analyst" and moment.kind not in ("kickoff", "second_half_kickoff"):
        task = ANALYST_TASK.get(moment.kind) or ANALYST_QUESTIONS[number % len(ANALYST_QUESTIONS)]
    elif moment.kind == "play":
        task = passage_direction(facts) if moment.mode == "broadcast" else CASUAL_PLAY
        if moment.mode == "broadcast":
            task += " " + OPENINGS[number % len(OPENINGS)]
            task += " Say it aloud: fragments and short sentences, in the order it happened, no written-report phrasing."
    else:
        task = KIND_TASK[moment.kind]
    sections.append(f"TASK: {task} Energy: {energy(moment)}. About {moment.target_words} words, never more than {moment.max_words}.")
    return "\n\n".join(sections)


def build_messages(book: MatchBook, moment: CommentaryMoment, previous: list[str], feedback: str | None = None) -> list[dict[str, str]]:
    messages = [
        {"role": "system", "content": system_prompt(book, moment.mode)},
        {"role": "user", "content": user_prompt(book, moment, previous)},
    ]
    if feedback:
        messages[1]["content"] += f"\n\nYOUR LAST DRAFT WAS REJECTED\n{feedback}\nWrite a new line that fixes this."
    return messages
