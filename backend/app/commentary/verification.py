"""Deterministic fact checks on commentary text.

``verify`` compares text with the ``FactSheet`` it was written from. Hard issues
(wrong name, score, number, event, participant, unsupported detail) mean the
text must not be shown. Soft issues are style (repetition, length): worth one
retry, not worth losing a factually clean line.

The checker is pattern-based. It catches the common kinds of invention; it does
not understand language, so an unusually worded false claim can get through.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.commentary.models import CommentaryMoment, FactSheet, MatchBook

NUMBER_WORDS = {
    "zero": 0, "nil": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
TENS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
UNITS = "one|two|three|four|five|six|seven|eight|nine"
ORDINALS = {"second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}

# Details the event contract does not record: never true, whatever the context.
UNSUPPORTED = {
    "body part or technique": r"\b(header|headed|heads (?:it|the ball|home|in|wide|over|goalwards)|with (?:his|a) head|volley\w*|half-volley\w*|"
                              r"(?:left|right|weaker|stronger)[- ]foot(?:ed)?|back-?heel\w*|nutmeg\w*|curl\w*|chipp?(?:ed|s) (?:it|the)|"
                              r"overhead|bicycle kick|side-?foot\w*|outside of (?:his|the) (?:foot|boot)|step-?overs?|first[- ]touch|one[- ]touch)\b",
    "physical action": r"((?:<pl_\w+>|\bhe|\bplayer) (?:\w+ )?slip(?:s|ped)\b(?! (?:it|the ball|a pass|in|past|through|up))|\bstumbl\w+|\btrips\b|\btripp\w+|\bflick\w*|\bsprint\w*|\blofts?\b|\bslides? in\b|\b(?:loose|heavy|poor|deft|good) touch\b|\b(?:dives?|dived|diving|weav\w+|throws? (?:himself|his body)|full stretch|"
                       r"leaps?|leaping|fingertips?|celebrat\w+|teammates|turns? (?:his|on his)|spins?|"
                       r"(?:just|narrowly|barely|agonisingly) (?:wide|over|off target|past)|close[- ]range|point[- ]blank|long[- ]range)\b)",
    "individual movement": r"(?:<pl_\w+>|\bhe|\bwho) (?:\w+ly )?(?:surges|drives (?:forward|on|at|into|inside)|bursts|sprints|races|darts|dashes|charges|carries|runs|strides|glides|"
                           r"cuts (?:in|inside|back|across)|breaks (?:through|clear|free|inside|down|away|forward)|slips (?:through|past|in|into|between)|skips|weaves|dances|dribbles|ghosts|steps past|turns|"
                           r"nudges|rolls|launches|lays|chips|lunges|dives)\b",
    "how close it was": r"\b(?:close call|c[ao]mes? close|just off (?:goal|target)|(?:that|it|this) (?:was|is|goes|went) (?:so |very |mighty )?close|so close|(?:from|in) close in|from close|inches away|(?:well|perfectly|beautifully|neatly)[- ]placed)\b",
    "switch of play": r"\b(?:switch(?:es|ing)? (?:sides|play|the play|flanks|wings))\b",
    "time of day": r"\b(?:tonight|this (?:afternoon|evening)|of the (?:night|evening|afternoon))\b",
    "reputation": r"\b(?:knack|known for|renowned|trademark|so often|as (?:he|they) (?:always|so often)|(?:his|their) (?:usual|typical)|all season|in form)\b",
    "off-the-ball play": r"\b(?:(?:hold(?:s|ing)?|keep(?:s|ing)?) (?:their|its|the) shape|(?:closing|closes|close) (?:him |them |it )?down|track(?:s|ing) (?:back|him|the)|"
                         r"defen[cs]e (?:scrambl\w+|stays?|holds?|sits?|drops?|backs?)|scrambl\w+|<\w+> (?:to )?press\b|ready to press|(?:drawing|draws|pulling|pulls) (?:\w+ ){0,2}defenders|<\w+> watching|<pl_\w+> (?:is )?open\b|into (?:his|her|their) path|(?:got|with|has|finds) (?:some |the )?(?:room|space)\b|silence on|defen[cs]e holding|steps (?:inside|away)|clos(?:e|es|ing) in\b(?! on)|pressing\b|bodies (?:in|back|forward)|making (?:a|the) run|runs? in behind|"
                         r"(?:taken|takes it|take it) quickly|quick(?:ly)? taken|(?:shouting|calling|pointing|gestur\w+|frustrat\w+))\b",
    "intended target": r"\b(?:looking|meant|intended|aimed|searching|hunting) for <pl_\w+>|\bpass (?:in)?to <pl_\w+> (?:is|goes|drifts|fizzles|falls|doesn't|does not|runs)\b",
    "pass type": r"\b(through[- ]balls?|cut-?backs?|cross(?:es|ed|ing)? (?:in|into|from|to)|(?:a|the|low|whipped|dangerous) cross|lofted|one-twos?)\b",
    "shot placement": r"\b((?:top|bottom|near|far|side) (?:corner|post|netting)|crossbar|woodwork|posts?|off the bar|over the bar|"
                      r"inches|whiskers?)\b",
    "event type not in the feed": r"\b(corner(?: kick)?|corners|penalt(?:y|ies)(?! area)|spot[- ]kick|offside|var|red card|sent off|second yellow|(?:lose|loses|lost|down) a (?:man|player)|(?:ten|10) men|"
                                  r"injur\w+|(?<!their )(?<!its )own goal(?! area| line| kick)|hand-?ball|drop ball|water break|dribbl\w+)\b",
    "side of the pitch": r"\b(?:(?:switch(?:es)?|swings|goes|moves|passes|out|wide|plays) (?:it |the ball )?(?:left|right)\b(?! back| away| now| here| on| into| to)|(?:left|right)[- ](?:flank|wing|side|channel|touchline|hand side)|(?:down|on|from|to|along) the (?:left|right)\b(?! moment| time| place| man))",
    "exact position": r"\b(winger|full-?back|(?:left|right|centre|center|wing)-?back|number (?:nine|ten|six)|false nine|captain|skipper|playmaker)\b",
    "crowd, venue or staff": r"\b(crowd|supporters|fans|stadium|terraces|the stands|manager|head coach|coach|dugout|faithful|home end|away end|weather|rain|floodlights)\b",
    "outside knowledge": r"\b(season|debut|international|world cup|champions league|former|derby|table|relegation|title race|record signing|transfer|career|last week|history)\b",
    "tactics not in the feed": r"\b(counter-?attack\w*|on the counter|high press|pressing (?:high|trap)|low block|parking the bus|formation|back (?:three|four|five)|overlap\w*|man[- ]mark\w*|\d-\d-\d(?:-\d)?)\b",
    "prediction of the future": r"\b(seal(?:s|ed|ing)? (?:it|the|this|victory|all)|will (?:go on to|win|score|lose|equalise)|is going to (?:win|score)|(?:later|soon) (?:he|they) (?:will|would)|match-?winn(?:er|ing)|"
                                r"(?:minutes|minute) of (?:added|stoppage|injury) time)\b",
}

# Wording -> the signal that must exist. "here" = in this passage; "near" = this passage or just before; "ever" = any time so far.
EVENT_CLAIMS: list[tuple[str, str, str]] = [
    (r"\b(?:shoots|fires|lets fly|unleash\w*|has a go|pulls the trigger|tries (?:his|her|their) luck|takes aim)\b", "shot", "near"),
    (r"\b(?:shot|shots|effort|efforts|chance goes|strike)\b", "shot", "ever"),
    (r"\b(?:saves?|saved|denie[sd]|keeps (?:it|him) out|smothers?)\b", "save", "ever"),
    (r"\b(?:parr(?:y|ies|ied)|spills?|spilled)\b", "parried", "near"),
    (r"\b(?:tackl\w+|dispossess\w*)\b", "tackle", "ever"),
    (r"\bintercept\w*\b", "interception", "near"),
    (r"\bblock(?:s|ed)?\b", "blocked", "ever"),
    (r"\b(?:foul(?:s|ed|ing)?|free[- ]kicks?)\b", "foul", "ever"),
    (r"\b(?:booked|booking|bookings|yellow|cautioned|cautions?)\b", "card", "ever"),
    (r"\b(?:throw-?ins?|out of play|out for a throw)\b", "out_of_play", "near"),
    (r"\bgoal[- ]kicks?\b", "goal_kick", "near"),
    (r"\b(?:kick(?:s|ed)? off|kick-off)\b", "kickoff", "near"),
    (r"\b(?:substitut\w+|comes on|off the bench|fresh legs)\b", "substitution", "ever"),
    (r"\b(?:off target|wide of (?:the )?(?:goal|target|mark)|misses the target)\b", "missed", "ever"),
    (r"\b(?:big chance)\b", "big_chance", "ever-chance"),
    (r"\b(?:in|into|inside) (?:the|(?:<\w+>|their)(?:'s)?) (?:opposition |<\w+>'s )?(?:penalty area|box|area)\b(?! of)", "penalty_area", "here"),
    (r"\bedge of (?:the|<\w+>'s) (?:penalty )?(?:area|box)\b", "near_area", "here"),
    (r"\b(?:final|attacking) third\b", "attacking_third", "here"),
    (r"\bwhat a (?:shot|strike|effort|hit)\b", "shot", "near"),
    (r"\bwhat a (?:save|stop)\b", "save", "near"),
    (r"\b(?:his|their|a|the) (?:effort|attempt) (?:is|goes|falls|flies|drifts|sails)\b", "shot", "near"),
    (r"\b(?:skips|goes|gets|steps|glides|breezes|wriggles) (?:past|by|away from) (?:<|one|two|his|the)|\brides the (?:challenge|tackle)|\bbeats (?:his man|the challenge|<)", "beats_challenge", "near"),
]
GOAL_NOW = (r"\bgoal!|\bgo+a+l\b!|\b(?:it's|it is|and it's) in\b(?=[!.])|(?<!the )\bscores\b(?! (?:are|remain|level|stay))|\bfinds the net\b|"
            r"\bback of the net\b|\b(?:he|they)(?: ha(?:s|ve)|'s|'ve) scored\b|\bbreaks? the deadlock\b(?=[!.])")
ACTOR_VERBS: list[tuple[str, list[str], str]] = [
    (r"(?:shoots|fires|strikes|lets fly|has a go|pulls the trigger|tries his luck|takes aim)", ["shot"], "shot"),
    (r"(?:saves|denies|parries|keeps it out)", ["save"], "save"),
    (r"(?:scores|nets|finds the net|makes it \d)", ["goal"], "goal"),
    (r"(?:tackles|dispossesses|robs)", ["tackle"], "tackle"),
    (r"(?:intercepts|cuts (?:it|that) out)", ["interception"], "interception"),
    (r"(?:blocks)", ["block"], "block"),
    (r"(?:fouls|brings down|is booked|goes into the book|picks up a (?:yellow|booking))", ["foul", "card"], "foul or card"),
]
STAT_WORDS = [
    (r"(?:shots? )?on target", "on target"), (r"big chances?", "big chances"), (r"chances? created", "chances created"),
    (r"shots?|attempts?|efforts?", "shots"), (r"(?:completed |successful |quick |neat )?pass(?:es)?", "passes"), (r"tackles?", "tackles"),
    (r"saves?", "saves"), (r"fouls?", "fouls"), (r"goals?", "goals"), (r"assists?", "assists"),
    (r"yellow cards?|bookings?", "yellow cards"), (r"expected goals|xg", "xg"),
]
SENTENCE_BREAK = re.compile(r"[.!?…:;\"“”—–-]\s*$")
CAPS_ALLOWED = {"A", "An", "And", "But", "He", "His", "It", "It's", "That", "The", "Then", "They", "This", "What", "I", "I'm", "I'd", "I've", "I'll", "Premier", "League", "Oh"}


@dataclass(frozen=True)
class Issue:
    code: str
    detail: str
    hard: bool = True

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


# --- text normalisation -----------------------------------------------------------


def plain(text: str) -> str:
    """Accent-free, straight-quoted text, so 'Ødegaard' and 'Odegaard' compare equal."""
    text = text.translate(str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "ı": "i",
                                         "’": "'", "‘": "'", "æ": "ae", "Æ": "Ae", "ß": "ss"}))
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def team_aliases(book: MatchBook) -> dict[str, str]:
    options: dict[str, set[str]] = {}
    for team in (book.home, book.away):
        words = [w for w in plain(team.name).split() if len(w) > 3]
        names = {plain(team.name), plain(team.short_name), *words}
        if "Manchester" in words:
            names |= {f"Man {words[-1]}"}
            names -= {"Manchester"}
        for name in names:
            options.setdefault(name, set()).add(team.team_id)
    return {name: next(iter(ids)) for name, ids in options.items() if len(ids) == 1}


def digits(text: str) -> str:
    """Number words to digits ('sixty-seven' -> '67'); 'one' stays a word because it is usually not a count."""
    text = re.sub(rf"\b({TENS})[- ]({UNITS})\b", lambda m: str(NUMBER_WORDS[m[1].lower()] + NUMBER_WORDS[m[2].lower()]), text, flags=re.I)
    words = "|".join(w for w in NUMBER_WORDS if w not in ("one", "nil", "zero"))
    return re.sub(rf"\b({words})\b", lambda m: str(NUMBER_WORDS[m[1].lower()]), text, flags=re.I)


class Masker:
    """Replaces names with tags such as ``<pl_123>`` / ``<ARS>`` so patterns can reason about who did what."""

    def __init__(self, book: MatchBook):
        self.aliases: dict[str, str] = dict(team_aliases(book))
        for player in book.players.values():
            self.aliases[plain(player.name)] = player.player_id
            call_name = plain(player.call_name)
            self.aliases[call_name] = player.player_id
            self.aliases[call_name[0].upper() + call_name[1:]] = player.player_id  # "Van den Berg" opening a sentence
        ordered = sorted(self.aliases, key=len, reverse=True)
        self._pattern = re.compile(r"(?<![\w<])(" + "|".join(map(re.escape, ordered)) + r")(?!\w)")
        upper = {name.upper(): tag for name, tag in self.aliases.items() if len(name) > 3}
        self._upper = re.compile(r"(?<![\w<])(" + "|".join(map(re.escape, sorted(upper, key=len, reverse=True))) + r")(?!\w)")
        self._upper_tags = upper

    def mask(self, text: str) -> str:
        text = self._pattern.sub(lambda m: f"<{self.aliases[m[1]]}>", plain(text))
        return self._upper.sub(lambda m: f"<{self._upper_tags[m[1]]}>", text)


def team_scores(masked: str) -> list[tuple[str, str, str, str]]:
    """Scores spoken as 'Hull 1, Brentford 0' or 'Hull one, Brentford nil'."""
    number = r"(\d{1,2}|nil|zero|one|two|three|four|five|six|seven|eight|nine)"
    return re.findall(rf"<(\w+)> {number}\b[,;]? (?:and )?<(\w+)> {number}\b", masked, re.I)


def negated(masked: str, position: int) -> bool:
    """'no shots', '0 fouls', 'without a single shot' are statements of absence, not claims."""
    return bool(re.search(r"\b(?:no|zero|0|nor|without|yet to|not a|few|hasn't|haven't)(?: \w+){0,2} $", masked[:position], re.I))


# --- checks -------------------------------------------------------------------------


# What a player may be said to do. The feed records passes, touches of the ball, duels and shots, so any other
# verb after a player's name is an invention. An approved list also catches wording nobody has seen yet.
PLAYER_VERBS = set("""is has was does gets gives goes loses keeps holds takes makes tries plays passes finds feeds sends moves
picks starts restarts begins receives returns shifts slips slides threads lays taps links combines connects continues controls collects works spreads
swings switches hands offers brings pushes knocks squares rolls misplaces misses fluffs squanders surrenders wastes overhits misfires
wins regains recovers reclaims intercepts tackles steals snatches seizes grabs claims snaps snags nicks pounces reads cuts dispossesses robs stops halts
fouls commits concedes earns draws challenges denies blocks saves parries palms gathers catches keeps thwarts beats stands steps
reacts shoots fires strikes hits lets scores nets equalises equalizes levels finishes converts buries tests forces
comes replaces enters leaves joins remains stays waits sees looks leads tops adds reaches doubles deserves needs wants shows continues
sits already as his this us always perhaps sometimes towards across""".split())
# These need the ball as their object: "moves it on" is a pass, "moves forward" is a run nobody recorded.
NEEDS_BALL = {"moves", "pushes", "rolls", "lays", "slides", "taps", "knocks", "works", "swings", "brings", "cuts", "slips", "switches", "hands"}
BALL_OBJECT = r"(?:it|the ball|possession|a (?:\w+ )?pass|passes|one|on to|onto|to|back to|wide to|out wide to|off to|through to|through|over|out|up|down|<pl_\w+>)\b"


class Verifier:
    def __init__(self, book: MatchBook):
        self.book = book
        self.masker = Masker(book)

    def verify(self, text: str, moment: CommentaryMoment, previous: list[str] | None = None) -> list[Issue]:
        facts = moment.facts
        masked = self.masker.mask(text)
        issues: list[Issue] = []
        if not text.strip():
            return [Issue("empty", "no text")]
        issues += self._names(masked, facts)
        issues += self._unsupported(masked)
        issues += self._scores(masked, moment)
        issues += self._numbers(masked, facts)
        issues += self._events(masked, moment)
        issues += self._participants(masked, facts)
        issues += self._possession(masked, moment)
        issues += self._background(masked, moment)
        issues += self._must_mention(masked, moment)
        issues += self._style(text, masked, moment, previous or [])
        return issues

    def _names(self, masked: str, facts: FactSheet) -> list[Issue]:
        issues = []
        for tag in dict.fromkeys(re.findall(r"<(\w+)>", masked)):
            if tag in self.book.players and tag not in facts.mentionable:
                issues.append(Issue("player_not_involved", f"{self.book.players[tag].call_name} is not in the facts"))
        for match in re.finditer(r"(?<![\w<'])[A-Z][A-Za-z'-]*", masked):
            word = match[0].removesuffix("'s")
            if word.isupper() and len(word) > 1 and word not in ("VAR",):
                continue  # emphasis such as GOAL
            before = masked[:match.start()]
            if word in CAPS_ALLOWED or not before.strip() or SENTENCE_BREAK.search(before):
                continue
            issues.append(Issue("unknown_name", f"'{word}' is not in this match"))
        verbs = "|".join(pattern for pattern, _, _ in ACTOR_VERBS)
        for match in re.finditer(rf"(?:^|[.!?] )([A-Z][a-z]+) (?:{verbs})\b", masked):
            if match[1] not in ("He", "It", "Nobody", "Someone", "Who", "And", "Then", "Now"):
                issues.append(Issue("unknown_name", f"'{match[1]}' is not in this match"))
        for team, player in re.findall(r"<(\w+)>'s? (?:\w+ ){0,1}<(pl_\w+)>", masked):
            if team not in self.book.players and player in self.book.players and self.book.players[player].team_id != team:
                issues.append(Issue("wrong_team", f"{self.book.players[player].call_name} does not play for {self.book.team(team).short_name}"))
        return issues

    def _unsupported(self, masked: str) -> list[Issue]:
        found = []
        for label, pattern in UNSUPPORTED.items():
            match = re.search(pattern, masked, re.I)
            if match:
                found.append(Issue("unsupported_detail", f"'{plain_tags(match[0], self.book)}' ({label}) is not recorded"))
        return found

    def _scores(self, masked: str, moment: CommentaryMoment) -> list[Issue]:
        facts, issues = moment.facts, []
        allowed = {(facts.score.home, facts.score.away)}
        if moment.kind in ("goal", "goal_reaction"):
            allowed.add((facts.score_before.home, facts.score_before.away))
        if moment.kind in ("goal_reaction", "halftime", "full_time") or moment.mode == "analyst":
            allowed |= {(g.score_after.home, g.score_after.away) for g in facts.goals}
        # An earlier score is fine in a sentence that clearly looks back.
        past = {(g.score_after.home, g.score_after.away) for g in facts.goals}
        looks_back = r"\b(?:earlier|made it|making it|back in|minute \d+|had been|was)\b"
        current = " ".join(s for s in split_sentences(masked) if not re.search(looks_back, s, re.I))
        number = r"(\d{1,2}|nil|zero|one|two|three|four|five|six|seven|eight|nine)"
        for first, second in re.findall(r"(?<![\d-])(\d{1,2})\s?[-–]\s?(\d{1,2})(?![\d-])", " ".join(s for s in split_sentences(masked) if s not in current)):
            if (int(first), int(second)) not in allowed | past and (int(second), int(first)) not in allowed | past:
                issues.append(Issue("wrong_score", f"{first}-{second} was never the score"))
        masked_all, masked = masked, current
        pairs = re.findall(rf"(?<![\d-]){number}\s?[-–]\s?{number}(?![\d-])", masked, re.I)
        pairs += re.findall(rf"\b{number} (nil|all)\b", masked, re.I) + re.findall(rf"\b{number}-(all)\b", masked, re.I)

        def value(word: str) -> int:
            return int(word) if word.isdigit() else NUMBER_WORDS[word.lower()]

        for first, second in pairs:
            a = value(first)
            b = a if second.lower() == "all" else value(second)
            if (a, b) not in allowed and (b, a) not in allowed:
                issues.append(Issue("wrong_score", f"{first}-{second}; the score is {facts.score.home}-{facts.score.away}"))
        masked = masked_all
        sides = {self.book.home.team_id: "home", self.book.away.team_id: "away"}
        for a, first, b, second in team_scores(masked):
            if {a, b} == set(sides):
                claim = {sides[a]: value(first), sides[b]: value(second)}
                if (claim["home"], claim["away"]) not in allowed:
                    issues.append(Issue("wrong_score", f"team score {first}, {second}; the score is {facts.score.home}-{facts.score.away}"))
        home, away = facts.score.home, facts.score.away
        # A team that led earlier may be said to have led, in a sentence about the past.
        led = {self.book.home.team_id for g in facts.goals if g.score_after.home > g.score_after.away} | {
            self.book.away.team_id for g in facts.goals if g.score_after.away > g.score_after.home}
        past_tense = " ".join(s for s in split_sentences(masked) if re.search(r"\b(?:took|had|were|was|went|gave|put|putting|giving|scored|led|earlier)\b", s))
        leader = self.book.home.team_id if home > away else self.book.away.team_id if away > home else None
        for team in re.findall(r"<(\w+)>(?:,)? (?:(?:now|still|again|are|have|take|hold|back|the|a|\w+-goal) ){0,4}(?:lead|leads|ahead|in front)\b", masked):
            if team not in self.book.players and team != leader and not (team in led and f"<{team}>" in past_tense):
                issues.append(Issue("wrong_leader", f"{self.book.team(team).short_name} are not leading"))
        for team in re.findall(r"<(\w+)> (?:(?:now|still|are) ){0,2}(?:trail|trailing|behind)\b", masked):
            if team not in self.book.players and (leader is None or team == leader):
                issues.append(Issue("wrong_leader", f"{self.book.team(team).short_name} are not behind"))
        if re.search(r"\b(?:goalless|scoreless|no goals (?:yet|so far))\b", masked, re.I) and home + away:
            issues.append(Issue("wrong_score", "there have been goals"))
        if re.search(r"\b(?:all square|level (?:at|terms)|honou?rs even|deadlock(?:ed)?)\b", masked, re.I) and leader and moment.kind != "goal_reaction":
            if not (moment.kind == "goal" and facts.score_before.home == facts.score_before.away):
                issues.append(Issue("wrong_score", "the scores are not level"))
        if re.search(r"\bequalis\w+|\bequaliz\w+", masked, re.I) and moment.kind in ("goal", "goal_reaction") and leader:
            if not any(g.score_after.home == g.score_after.away for g in facts.goals):
                issues.append(Issue("wrong_score", "this goal is not an equaliser"))
        return issues

    def _numbers(self, masked: str, facts: FactSheet) -> list[Issue]:
        issues = []
        text = digits(masked)
        minutes = {facts.minute, facts.minute - 1} | {g.minute for g in facts.goals} | {g.minute - 1 for g in facts.goals}
        durations = {90 - facts.minute + d for d in (0, 1)} | {45 - facts.minute + d for d in (0, 1)}
        durations |= {facts.minute - g.minute + d for g in facts.goals for d in (-1, 0, 1)} | {facts.minute - 45, facts.minute - 46}
        # Times the model was shown in notes and earlier goals are true statements about the past.
        for line in facts.note_lines + facts.story_lines:
            minutes |= {int(n) for n in re.findall(r"\bminute (\d+)", line)}
            durations |= {int(n) for n in re.findall(r"\b(\d+) minutes\b", line)}
        consumed: list[tuple[int, int]] = []
        for match in re.finditer(r"\b(\d+)(?:st|nd|rd|th)?(?:[- ]|\s)minutes?\b|\bminute (\d+)\b", text, re.I):
            consumed.append(match.span())
            value = int(match[1] or match[2])
            if value not in minutes | durations | {45, 90}:
                issues.append(Issue("wrong_time", f"'{match[0]}'; this is minute {facts.minute}"))
        for pattern, label in STAT_WORDS:
            for match in re.finditer(rf"\b(\d+(?:\.\d+)?) (?:{pattern})\b(?P<each> (?:apiece|each)\b)?", text, re.I):
                if any(start <= match.start() < end for start, end in consumed):
                    continue
                consumed.append(match.span())
                if label == "shots" and re.match(r" (?:to|against) \d+", text[match.end():]):
                    pair_end = re.match(r" (?:to|against) \d+", text[match.end():]).end()
                    consumed.append((match.start(), match.end() + pair_end))
                    continue  # "9 shots to 7" is checked as a pair
                if not self._statistic_is_true(label, float(match[1]), bool(match["each"]), sentence_around(text, match.start()), facts):
                    issues.append(Issue("wrong_statistic", f"'{plain_tags(match[0], self.book)}' does not match the statistics"))
        labelled: dict[str, set[float]] = {}
        for stat in facts.stats:
            labelled.setdefault(stat.label, set()).add(stat.value)
        for match in re.finditer(r"\b(\d+(?:\.\d+)?) ?(?:%|percent|per cent)", text, re.I):
            consumed.append(match.span())
            allowed = labelled.get("possession", set()) | labelled.get("pass completion", set())
            shown = " ".join(facts.story_lines)
            if float(match[1]) not in allowed and f"{match[1]}%" not in shown:
                issues.append(Issue("wrong_statistic", f"'{match[0]}' does not match the statistics"))
        if re.search(r"\bchance of (?:winning|victory)|win probability|likely to win\b", text, re.I) and not re.search(r"\b(?:estimate\w*|model\w*)\b", text, re.I):
            issues.append(Issue("unqualified_estimate", "a win probability must be called a model estimate"))
        shown_numbers = {float(n) for line in facts.happening_lines + facts.recent_lines + facts.story_lines + facts.stat_lines + facts.note_lines
                         for n in re.findall(r"\d+(?:\.\d+)?", line)}
        shown_numbers |= {1.0, 45.0, 90.0} | {float(n) for n in minutes | durations}
        shown_numbers |= {float(len(chain) - 1) for chain in facts.pass_chains}
        shown_numbers |= {float(abs(facts.score.home - facts.score.away)), float(facts.score.home + facts.score.away)}
        cleaned = re.sub(r"\b2 (?:teams|sides|halves|players|men)\b|\b11\b|\d+-\d+", lambda m: " " * len(m[0]), text)
        for match in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?", re.sub(r"<\w+>", lambda m: "x" * len(m[0]), cleaned)):
            if any(start <= match.start() < end for start, end in consumed):
                continue
            if float(match[0]) not in shown_numbers:
                issues.append(Issue("unsupported_number", f"'{match[0]}' is not in the facts"))
        for word in re.findall(rf"\b({'|'.join(ORDINALS)}) (?:goals?|shots?|saves?|bookings?|yellow|substitution|change|assist)\b", text, re.I):
            wanted = float(ORDINALS[word.lower()])
            if wanted not in shown_numbers and wanted not in {s.value for s in facts.stats}:
                issues.append(Issue("wrong_statistic", f"'{word}' count is not in the facts"))
        text = re.sub(r"<\w+>", "NAME", text)
        for pattern, count in ((r"hat[- ]trick", 3), (r"\ba brace\b", 2)):
            scorers = [g.scorer_id for g in facts.goals]
            if re.search(pattern, text, re.I) and not any(scorers.count(s) >= count for s in scorers):
                issues.append(Issue("wrong_statistic", f"nobody has {count} goals"))
        return issues

    def _events(self, masked: str, moment: CommentaryMoment) -> list[Issue]:
        facts, issues = moment.facts, []
        # "goal kick", "free kick" etc. are matched by their own patterns.
        for pattern, signal, scope in EVENT_CLAIMS:
            match = next((m for m in re.finditer(pattern, masked, re.I) if not negated(masked, m.start())), None)
            if match is None:
                continue
            if scope == "ever-chance":
                known = "big_chance" in facts.signals or any(s.label == "big chances" and s.value for s in facts.stats)
            else:
                known = signal in {"here": facts.passage_signals, "near": facts.signals, "ever": facts.match_signals}[scope]
                known = known or (signal == "kickoff" and "restart" in facts.signals)  # the restart after a goal
            if not known:
                issues.append(Issue("event_did_not_happen", f"'{plain_tags(match[0], self.book)}' but there is no {signal.replace('_', ' ')} in the facts"))
        if moment.kind not in ("goal", "goal_reaction"):
            match = re.search(GOAL_NOW, masked, re.I)
            if match and "goal" not in facts.passage_signals:
                issues.append(Issue("event_did_not_happen", f"'{match[0]}' but no goal was scored here"))
        if moment.kind == "chance":
            for signal, pattern in (("save", r"\b(?:is saved|saves (?:it|well|from)|what a save)\b"), ("missed", r"\b(?:off target|wide of)\b")):
                match = re.search(pattern, masked, re.I)
                if match and signal not in facts.signals:
                    issues.append(Issue("wrong_outcome", f"'{match[0]}' contradicts what happened to this shot"))
        ending = re.search(r"\b(?:final whistle|full[- ]time|it's all over|it is all over|final score)\b", masked, re.I)
        if ending and moment.kind != "full_time":
            before = masked[:ending.start()].lower()
            if not re.search(r"(?:before|until|to|towards|till) (?:the )?$", before):
                issues.append(Issue("future_leak", f"'{ending[0]}' but the match is still going on"))
        half = re.search(r"\bhalf[- ]time\b", masked, re.I)
        if half and moment.kind != "halftime" and facts.clock.period == 1:
            if not re.search(r"(?:before|until|to|towards|till|approach\w*|near\w*) (?:the )?$", masked[:half.start()].lower()):
                issues.append(Issue("future_leak", "half-time has not been reached"))
        return issues

    def _participants(self, masked: str, facts: FactSheet) -> list[Issue]:
        issues = []
        call = self.book.call
        known_duels = {frozenset(d) for d in facts.duels}
        for a, verb, b in re.findall(
            r"<(pl_\w+)> (?:(?!and\b|but\b)[a-z']+ ){0,3}?(to|finds|feeds|picks out|into|passes to|plays in) <(pl_\w+)>", masked):
            if a not in self.book.players or b not in self.book.players or a == b:
                continue
            same_team = self.book.players[a].team_id == self.book.players[b].team_id
            linked = any(a in chain and b in chain[chain.index(a) + 1:] for chain in facts.pass_chains)
            assisted = any(g.assist_player_id == a and g.scorer_id == b for g in facts.goals)
            if same_team and not (linked or assisted):
                issues.append(Issue("wrong_participants", f"no pass from {call(a)} to {call(b)}"))
            if not same_team and verb != "to" and verb != "into":
                issues.append(Issue("wrong_participants", f"{call(a)} and {call(b)} are opponents"))
        for a, b in re.findall(r"<(pl_\w+)> (?:tackles|dispossesses|robs|fouls|brings down|denies|blocks) <(pl_\w+)>", masked):
            if frozenset((a, b)) not in known_duels:
                issues.append(Issue("wrong_participants", f"no such duel between {call(a)} and {call(b)}"))
        scorers = {g.scorer_id for g in facts.goals}
        for pattern, signals, label in ACTOR_VERBS:
            allowed = {p for s in signals for p in facts.actors.get(s, [])} | (scorers if label == "goal" else set())
            for player in re.findall(rf"<(pl_\w+)> (?:\w+ly )?{pattern}\b", masked):
                if player not in allowed:
                    issues.append(Issue("wrong_participants", f"{call(player)} did not make the {label}"))
        for player in re.findall(r"\bfouls? (?:drawn|won|suffered) by <(pl_\w+)>", masked):
            if not any(d[1] == player for d in facts.duels) or player in facts.actors.get("foul", []):
                issues.append(Issue("wrong_participants", f"{call(player)} committed the foul"))
        assisters = {g.assist_player_id for g in facts.goals if g.assist_player_id}
        for player in re.findall(r"(?:assist(?:ed)? (?:from|by|goes to)|set up by) <(pl_\w+)>", masked) + re.findall(r"<(pl_\w+)> (?:with the assist|assists|the provider|sets (?:it|him) up)", masked):
            if player not in assisters:
                issues.append(Issue("wrong_participants", f"{call(player)} has no assist"))
        for a, b in re.findall(r"<(pl_\w+)>[^.!?<]{0,45}?\b(?:feeding|finding|releasing|picking out|giving it to|on to|onto) <(pl_\w+)>", masked):
            if a in self.book.players and b in self.book.players and a != b:
                if not any(a in chain and b in chain[chain.index(a) + 1:] for chain in facts.pass_chains):
                    issues.append(Issue("wrong_participants", f"no pass from {call(a)} to {call(b)}"))
        for player in re.findall(r"<(pl_\w+)>'s? (?:\w+ )?(?:effort|attempt|shot|strike)\b", masked):
            if player not in facts.actors.get("shot", []) and player not in scorers:
                issues.append(Issue("wrong_participants", f"{call(player)} did not shoot"))
        return issues

    def _statistic_is_true(self, label: str, value: float, each: bool, sentence: str, facts: FactSheet) -> bool:
        """The number must belong to someone the sentence is about, not merely appear somewhere in the statistics."""
        teams = (self.book.home.team_id, self.book.away.team_id)
        by_subject: dict[str, set[float]] = {}
        for stat in facts.stats:
            if stat.label == label:
                by_subject.setdefault(stat.subject_id, set()).add(stat.value)
        if label == "goals":
            for goal in facts.goals:
                by_subject[goal.scorer_id] = {float(sum(g.scorer_id == goal.scorer_id for g in facts.goals))}
        if each:
            return all(value in by_subject.get(team, set()) for team in teams)
        if value in by_subject.get("passage", set()):
            return True
        # "the last 10 minutes" notes and similar carry their own counts.
        if any(re.search(rf"\b{value:.0f} {label.rstrip('s')}", note) for note in facts.note_lines) and "last" in sentence.lower():
            return True
        named = [tag for tag in re.findall(r"<(\w+)>", sentence) if tag in by_subject or tag in self.book.players or tag in teams]
        total = {sum(max(by_subject.get(team, {0})) for team in teams)}
        if named:
            allowed = set().union(*(by_subject.get(tag, set()) for tag in named))
            return value in allowed or (value in total and bool(re.search(r"\b(?:match|game|between|total|combined)\b", sentence, re.I)))
        return value in total.union(*by_subject.values())

    def _possession(self, masked: str, moment: CommentaryMoment) -> list[Issue]:
        """Who won and lost the ball. A turnover may only be reported if it happened here."""
        facts, issues = moment.facts, []
        gained = {gain for gain, _ in facts.turnovers}
        lost = {lose for _, lose in facts.turnovers}
        losers = {b.player_ids[0] for b in facts.beats if b.kind == "pass_incomplete"} | {b.player_ids[1] for b in facts.beats if b.kind == "tackle_won"}
        lost |= {self.book.players[p].team_id for p in losers}
        name = lambda team: self.book.team(team).short_name
        verbs = (r"(?:win|wins|regain|regains|recover|recovers|reclaim|reclaims|claim|claims|snatch|snatches|steal|steals|seize|seizes|take|takes|get|gets|are|have)")
        for team in re.findall(rf"<(\w+)> (?:\w+ ){{0,1}}?{verbs} (?:\w+ ){{0,2}}?(?:(?:the ball|it|possession|control) back|back (?:the ball|possession|control|on the ball|in possession)|possession|control|over)\b", masked):
            if team in self.book.players:
                continue
            has_ball = facts.ball_line is not None and facts.ball_line.startswith(name(team))
            says_change = re.search(rf"<{team}> (?:\w+ ){{0,1}}?(?:win|regain|recover|reclaim|snatch|steal|seize|get)", masked) or re.search(r"\bback\b", masked)
            if team not in gained and (says_change or not has_ball):
                issues.append(Issue("no_such_turnover", f"{name(team)} did not win the ball here"))
        lose = r"(?:lose|loses|losing|surrender|surrenders|squander|squanders|cough|coughs) (?:it|the ball|possession)|(?:give|gives|giving) (?:(?:it|the ball|possession) (?:straight )?away|away (?:the ball|possession))"
        for who in re.findall(rf"<(\w+)> (?:\w+ ){{0,1}}?(?:{lose})\b", masked):
            if who not in (losers | set(facts.actors.get("loses_ball", [])) if who in self.book.players else lost):
                issues.append(Issue("no_such_turnover", f"{self.book.call(who) if who in self.book.players else name(who)} did not lose the ball here"))
        # Whoever has the ball in the closing sentence must have it when the passage ends.
        closing = re.search(r"<(\w+)> (?:have|has) (?:it|the ball)\b(?: \w+){0,3}[.!…—–-]*[^<]*$", masked)
        if closing and closing[1] not in self.book.players and facts.ball_line and not facts.ball_line.startswith(name(closing[1])):
            issues.append(Issue("no_such_turnover", f"{name(closing[1])} do not have the ball at the end"))
        # A pass arrives with someone who received one: "straight to X" cannot name an opponent or a bystander.
        receivers = {p for chain in facts.pass_chains for p in chain[1:]} | set(facts.actors.get("substitution", []))
        for lead, who in re.findall(r"((?:\w+[ ,]+){0,4})\b(?:straight|back|on|out|out wide|wide|over|across|again|forward|now) to <(pl_\w+)>", masked):
            if who not in receivers and not re.search(r"\b(?:loses?|lost|away|kick|throw|falls|thanks|credit|turns?)\b", lead, re.I):
                issues.append(Issue("wrong_participants", f"no pass reached {self.book.call(who)}"))
        for who, team in re.findall(r"<(pl_\w+)>[^.!?]*?\b(?:disrupting|stopping|denying|frustrating|against) <(\w+)>", masked):
            if team not in self.book.players and self.book.players[who].team_id == team:
                issues.append(Issue("wrong_team", f"{self.book.call(who)} plays for {name(team)}"))
        shots_here = {b.kind for b in facts.beats if b.kind.startswith("shot_")}
        if shots_here == {"shot_blocked"} and re.search(r"\b(?:what a|crucial|great|brilliant|superb) (?:\w+ )?save\b", masked, re.I):
            issues.append(Issue("wrong_outcome", "the shot was blocked, not saved"))
        # Who won it, and who tried to.
        for who, verb, rest in re.findall(r"(<pl_\w+>|\b[Hh]e|\bwho),? (?:(?:now|then|again|just|also|still|\w+ly) )?([a-z]+s)\b(?= ?([^.!?]{0,30}))", masked):
            subject = "a player" if not who.startswith("<") else self.book.call(who[1:-1])
            if verb not in PLAYER_VERBS or (verb in NEEDS_BALL and not re.match(BALL_OBJECT, rest)):
                issues.append(Issue("unsupported_detail", f"'{subject} {verb}': only passes, touches, duels and shots are recorded"))
        winners = {b.player_ids[0] for b in facts.beats if b.kind in ("tackle_won", "interception", "loose_ball")} | {p for signal in ("interception", "tackle", "loose_ball") for p in facts.actors.get(signal, [])}
        for who in re.findall(r"<(pl_\w+)> (?:\w+ )?(?:wins (?:it|the ball|possession)|pounces|snatches|steals|nicks|picks (?:it )?off|picks (?:him|the pass) off|cuts (?:it )?out|reads it)\b", masked):
            if who not in winners:
                issues.append(Issue("wrong_participants", f"{self.book.call(who)} did not win the ball"))
        tacklers = {b.player_ids[0] for b in facts.beats if b.kind in ("tackle_won", "tackle_lost", "foul")} | set(facts.actors.get("tackle", [])) | set(facts.actors.get("foul", []))
        for who in re.findall(r"<(pl_\w+)> (?:tries|attempts|makes|goes in with|puts in|with) (?:a|the) (?:\w+ )?(?:tackle|challenge)\b", masked):
            if who not in tacklers:
                issues.append(Issue("wrong_participants", f"{self.book.call(who)} did not make that tackle"))
        # "A to B, but it is off target / goes astray": the pass that failed is not the one that found B.
        failed = r"(?:is off target|goes astray|off target|goes begging|is misplaced|is cut out|is loose|misses its target|doesn't (?:come off|find))"
        for a, b in re.findall(rf"<(pl_\w+)> (?:[a-z]+ ){{0,3}}?(?:to|finds|feeds|into) <(pl_\w+)>[,—– ]+but (?:it|it's|the ball|the pass|that)(?: is|'s)? ?{failed}", masked):
            if any(x == a and y == b for chain in facts.pass_chains for x, y in zip(chain, chain[1:])):
                issues.append(Issue("no_such_turnover", f"the pass from {self.book.call(a)} to {self.book.call(b)} was completed"))
        return issues

    def _background(self, masked: str, moment: CommentaryMoment) -> list[Issue]:
        """Players and counts from earlier in the match must read as background, not as part of this passage."""
        facts, issues = moment.facts, []
        if moment.kind in ("play", "card") and moment.mode != "analyst":
            for sentence in split_sentences(masked):
                looking_back = re.search(r"\b(?:earlier|already|so far|goal|goals|scored|booked|since|minute|minutes|before|still|today|replaced|off for|on for|replaces|assist\w*)\b", sentence, re.I)
                for tag in re.findall(r"<(pl_\w+)>", sentence):
                    if tag in facts.mentionable and tag not in facts.passage_players and not looking_back:
                        issues.append(Issue("not_in_this_passage", f"{self.book.call(tag)} does nothing in this passage"))
        stats: dict[tuple[str, str], float] = {(s.subject_id, s.label): s.value for s in facts.stats}
        for sentence in split_sentences(masked):
            players = [t for t in re.findall(r"<(pl_\w+)>", sentence)] or [t for t in re.findall(r"<(pl_\w+)>", masked)][:1]
            for pattern, wanted in ((r"\b(?:first|only|sole|one) (shot|goal|effort|chance|attempt)\b", 1), (r"\b(?:doubles|doubled|second) (?:his )?(shot|goal|tally|effort)s?\b", 2),
                                    (r"\b(?:trebles|third) (?:his )?(shot|goal|tally|effort)s?\b", 3)):
                match = re.search(pattern, sentence, re.I)
                if not match:
                    continue
                label = "goals" if match[1].lower() in ("goal", "tally") else "shots"
                teams = [t for t in re.findall(r"<(\w+)>", sentence) if t not in self.book.players]
                known = [stats.get((p, label)) for p in players] + [stats.get((t, label)) for t in teams]
                total = sum(stats.get((t, label), 0) for t in (self.book.home.team_id, self.book.away.team_id))
                if wanted not in known and total != wanted:
                    issues.append(Issue("wrong_statistic", f"'{match[0]}' does not match the statistics"))
            for team, label in re.findall(r"<(\w+)> (?:\w+ ){0,3}?(?:more|most|edge|edging|edged|majority|better|greater) (?:\w+ ){0,3}?(possession|shots|of the ball)\b", sentence):
                other = self.book.away.team_id if team == self.book.home.team_id else self.book.home.team_id
                key = "shots" if label == "shots" else "possession"
                if team not in self.book.players and stats.get((team, key), 0) < stats.get((other, key), 0):
                    issues.append(Issue("wrong_statistic", f"{self.book.team(team).short_name} do not have more {key}"))
            again = re.search(r"\b(?:scores?|scored|strikes|on the scoresheet|nets|finds the net) (?:\w+ )?(?:again|once more|another)\b|\bback[- ]to[- ]back goals\b", sentence, re.I)
            if again and facts.goals:
                goal = facts.goals[-1]
                named = [t for t in re.findall(r"<(\w+)>", sentence[:again.end()])]
                if named and named[-1] not in self.book.players:
                    count = sum(g.team_id == named[-1] for g in facts.goals)
                else:
                    count = sum(g.scorer_id == (named[-1] if named else goal.scorer_id) for g in facts.goals)
                if count < 2:
                    issues.append(Issue("wrong_statistic", f"'{plain_tags(again[0], self.book)}', but this is the first goal"))
            teams_here = [t for t in re.findall(r"<(\w+)>", sentence) if t not in self.book.players]
            chances = [stats.get((t, "big chances"), 0) for t in teams_here or (self.book.home.team_id, self.book.away.team_id)]
            if re.search(r"\bno (?:real|clear|clear-cut|big|proper) (?:goal )?chances?\b", sentence, re.I) and chances and min(chances) > 0:
                issues.append(Issue("wrong_statistic", "there has been a big chance"))
            higher = re.search(r"<(\w+)>(?:'s)? (?:higher|greater|superior|larger) (?:share of )?possession", sentence)
            if higher and higher[1] not in self.book.players:
                other = self.book.away.team_id if higher[1] == self.book.home.team_id else self.book.home.team_id
                if stats.get((higher[1], "possession"), 0) <= stats.get((other, "possession"), 0):
                    issues.append(Issue("wrong_statistic", f"{self.book.team(higher[1]).short_name} do not have more possession"))
            if re.search(r"\b(?:twice as many|double the|twice the)\b", sentence, re.I):
                issues.append(Issue("wrong_statistic", "ratios are not supplied"))
            big = re.search(r"\b(?:first|only|sole) big chance\b", sentence, re.I)
            if big and 1 not in [v for (subject, label), v in stats.items() if label == "big chances" and subject not in self.book.players]:
                issues.append(Issue("wrong_statistic", f"'{big[0]}' does not match the statistics"))
            pair = re.search(r"\b(\d+) shots? (?:to|against) (\d+)\b", digits(sentence))
            if pair:
                counts = sorted(stats.get((t, "shots"), -1) for t in (self.book.home.team_id, self.book.away.team_id))
                if sorted(float(n) for n in pair.groups()) != counts:
                    issues.append(Issue("wrong_statistic", f"'{pair[0]}' does not match the statistics"))
            none = re.search(r"\b(?:no|without a|not a|yet to (?:have|manage|register|take) a|haven't had a|hasn't had a) (?:single )?(shots? on target|shots?|goals?)\b", sentence, re.I)
            if none:
                what = none[1].lower()
                label = "on target" if "target" in what else "goals" if what.startswith("goal") else "shots"
                teams = [t for t in re.findall(r"<(\w+)>", sentence[:none.start()]) if t not in self.book.players] or [self.book.home.team_id, self.book.away.team_id]
                values = [stats[(t, label)] for t in teams if (t, label) in stats]
                recent = any("not been a shot" in n for n in facts.note_lines) and re.search(r"\b(?:for|in)\b.*\bminutes?\b", sentence)
                if values and min(values) > 0 and not recent:
                    issues.append(Issue("wrong_statistic", f"'{none[0]}' is not true"))
            if moment.clock.period == 2 and re.search(r"\d+ (?:\w+ ){0,3}(?:this half|since half-time|since the break|in the second half)\b", digits(sentence)):
                issues.append(Issue("wrong_statistic", "statistics cover the whole match, not this half"))
        return issues

    def _must_mention(self, masked: str, moment: CommentaryMoment) -> list[Issue]:
        facts, kind = moment.facts, moment.kind
        needed = {"goal": "goal", "chance": "shot", "card": "card"}.get(kind)
        issues = []
        if needed:
            who = [p for p in facts.actors.get(needed, [])]
            if who and not any(f"<{p}>" in masked for p in who):
                issues.append(Issue("missing_key_fact", f"must name {self.book.call(who[0])}"))
        if kind in ("goal", "goal_reaction", "halftime", "full_time"):
            home, away = facts.score.home, facts.score.away
            words = {0: "nil", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}
            forms = [f"{a}-{b}" for a, b in ((home, away), (away, home))]
            forms += [f"{words.get(a)}[- ]{words.get(b)}" for a, b in ((home, away), (away, home))]
            if home == away:
                forms += [f"{words.get(home)}[- ]all", "goalless", "level", "all square", "equalis", "square", "back on terms"] + (["no goals"] if not home else [])
            if kind != "goal_reaction" and not team_scores(masked) and not re.search("|".join(forms), masked.replace("–", "-"), re.I):
                issues.append(Issue("missing_key_fact", f"must give the score {home}-{away}"))
        if kind == "goal" and not re.search(r"\b(?:goa+l|scor\w+|net|makes it|it's in|equalis\w+)\b", masked, re.I):
            issues.append(Issue("missing_key_fact", "must say that a goal was scored"))
        return issues

    def _style(self, text: str, masked: str, moment: CommentaryMoment, previous: list[str]) -> list[Issue]:
        issues = []
        words = text.split()
        if len(words) > moment.max_words * 1.25:
            issues.append(Issue("too_long", f"{len(words)} words; the limit is {moment.max_words}", hard=False))
        if not previous:
            return issues

        def opening(value: str) -> str:
            return " ".join(re.sub(r"<\w+>", "NAME", value).lower().split()[:3]).strip(",.!")

        recent = [self.masker.mask(p) for p in previous[-12:]]
        first = opening(masked)
        if first in {opening(p) for p in recent[-3:]}:
            issues.append(Issue("repeated_opening", f"starts like a recent line ('{' '.join(words[:3])}')", hard=False))
        shared = word_ngrams(masked, 5) & set().union(*(word_ngrams(p, 5) for p in recent))
        if shared:
            issues.append(Issue("repeated_phrase", f"reuses '{' '.join(sorted(shared)[0])}'", hard=False))
        return issues


def split_sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?…])\s+", text.strip()) if part]


def sentence_around(text: str, position: int) -> str:
    start = max(text.rfind(mark, 0, position) for mark in ".!?") + 1
    ends = [i for i in (text.find(mark, position) for mark in (". ", "! ", "? ")) if i >= 0]
    return text[start:min(ends, default=len(text))]


def plain_tags(text: str, book: MatchBook) -> str:
    return re.sub(r"<(\w+)>", lambda m: book.call(m[1]) if m[1] in book.players else book.team(m[1]).short_name, text)


def drop_false_sentences(text: str, moment: CommentaryMoment, verifier: Verifier) -> tuple[str, list[str]] | None:
    """Keep a good draft that has one bad sentence. Returns the shorter text and what was removed.

    A sentence is removed only if the draft is clean without it, and only if most of
    the draft survives, so what is left still reads as commentary.
    """
    sentences = split_sentences(text)
    if len(sentences) < 2:
        return None
    kept, removed = list(sentences), []
    while len(removed) < 2:
        if not any(i.hard for i in verifier.verify(" ".join(kept), moment)):
            break
        before = sum(i.hard for i in verifier.verify(" ".join(kept), moment))
        scores = [(sum(i.hard for i in verifier.verify(" ".join(kept[:n] + kept[n + 1:]), moment)), n) for n in range(len(kept))]
        best, index = min(scores)
        if best >= before or len(kept) == 1:
            return None
        removed.append(kept.pop(index))
        # "He..." would now point at the wrong player.
        while index < len(kept) and re.match(r"(?:He|His|Him|This|That|These|But soon after|Shortly after|Moments later|Soon after|That (?:move|goal|shot|pass))\b", kept[index]):
            removed.append(kept.pop(index))
    if not kept:
        return None
    result = " ".join(kept)
    words = len(result.split())
    if not removed or any(i.hard for i in verifier.verify(result, moment)) or words < 8 or words < 0.45 * len(text.split()):
        return None
    return result, removed


OUTCOME_WORDS = r"\b(?:off target|(?<!out )wide|misses|missed|saved?|saves|stop(?:s|ped)?|den(?:y|ies|ied)|keeps? (?:it|him) out|block(?:s|ed)?)\b"


def add_outcome(text: str, moment: CommentaryMoment, book: MatchBook) -> str:
    """A chance must say how it ended, also after a sentence was removed."""
    if moment.kind != "chance" or re.search(OUTCOME_WORDS, text, re.I):
        return text
    for beat in reversed(moment.facts.beats):
        if beat.kind == "shot_missed":
            return f"{text} Off target."
        if beat.kind == "shot_blocked":
            return f"{text} Blocked by {book.call(beat.player_ids[1])}."
        if beat.kind == "save":
            return f"{text} Saved by {book.call(beat.player_ids[0])}!"
    return text


# True of any passage and therefore worth nothing. Harmless, so it is trimmed rather than rejected.
FILLER = re.compile(r"\b(?:prob(?:e|es|ing)|(?:looking|look|looks|aiming|trying|seeking|hoping) (?:to|for)|waiting for|for (?:an|a) (?:opening|gap|moment)|"
                    r"options? opening|feel(?:ing)? each other out|as (?:the )?(?:teams?|play|clock|half|match) (?:reset|resets|ticks?|creeps?|winds?|edges?)|steadying)\b", re.I)


def trim_filler(text: str, moment: CommentaryMoment) -> str:
    """Drop closing sentences (or closing clauses) that say nothing, while enough remains to speak."""
    if moment.mode != "broadcast" or moment.kind not in ("play", "goal_reaction"):
        return text
    sentences = split_sentences(text)
    while len(sentences) > 1 and FILLER.search(sentences[-1]) and not re.search(r"\d", sentences[-1]):
        clause = re.split(r"(?:, | — |—| – )(?=[^,—–]*$)", sentences[-1])
        # "The ball's with Hall now, probing." keeps its first half.
        if len(clause) == 2 and FILLER.search(clause[1]) and not FILLER.search(clause[0]) and len(clause[0].split()) >= 4:
            sentences[-1] = clause[0] + "."
            break
        if len(" ".join(sentences[:-1]).split()) < 8:
            break
        sentences.pop()
    return " ".join(sentences)


def add_missing_facts(text: str, moment: CommentaryMoment, book: MatchBook, issues: list[Issue]) -> str | None:
    """A good call that only forgot the score, or the word 'goal', is completed with the true fact instead of thrown away."""
    hard = [issue for issue in issues if issue.hard]
    if not hard or any(i.code != "missing_key_fact" or i.detail.startswith("must name") for i in hard):
        return None
    score = moment.facts.score
    if any("goal was scored" in i.detail for i in hard):
        text = f"Goal! {text}"
    if any("must give the score" in i.detail for i in hard):
        high, low = max(score.home, score.away), min(score.home, score.away)
        leader = book.home if score.home > score.away else book.away
        text = f"{text} It's {high}-{low}" + ("." if high == low else f" to {leader.short_name}.")
    return text


def word_ngrams(masked: str, size: int) -> set[tuple[str, ...]]:
    """Word runs without names, so 'X to Y' passages do not count as repetition."""
    runs = re.split(r"<\w+>|[.,;:!?]", masked.lower())
    grams = set()
    for run in runs:
        words = re.findall(r"[a-z']+", run)
        grams |= {tuple(words[i:i + size]) for i in range(len(words) - size + 1)}
    return grams
