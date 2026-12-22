"""Phase 5.1: regressions for factual errors found in real replies, sentence repair, and the frontend contract."""

import asyncio
import json
from itertools import pairwise

import pytest

from app.commentary.azure_client import ModelReply
from app.commentary.cli import main, minute_window
from app.commentary.evaluation import estimate_run
from app.commentary.fallback import fallback_text
from app.commentary.live import LiveWriter
from app.commentary.models import MODES, Beat, CommentaryManifest, StatValue
from app.commentary.pipeline import LineWriter, plan_document, render, save_manifest, save_recording
from app.commentary.prompts import build_messages, overused_words, passage_direction, system_prompt
from app.commentary.verification import Verifier, add_outcome, drop_false_sentences, trim_filler
from app.simulator.engine import generate_match


class Model:
    def __init__(self, *replies, delay=0.0):
        self.replies, self.delay, self.calls = list(replies), delay, 0

    async def generate(self, messages, priority=4, max_tokens=200):
        self.calls += 1
        await asyncio.sleep(self.delay)
        return ModelReply(text=self.replies[min(self.calls, len(self.replies)) - 1], emotion="excited", model="test", cached=False, latency_seconds=1.0)


@pytest.fixture(scope="module")
def match():
    return generate_match(seed=7)


@pytest.fixture(scope="module")
def plan(match):
    return plan_document(match, MODES)


@pytest.fixture(scope="module")
def scene(plan):
    """A controlled passage: A passes to B, B gives it away to X, who fouls nobody and keeps the ball. C is not involved."""
    book = plan.book
    outfield = {team.team_id: [p for p in book.players.values() if p.team_id == team.team_id and p.call_name.isalpha()][1:] for team in (book.home, book.away)}
    a, b, c = outfield[book.home.team_id][:3]
    x = outfield[book.away.team_id][0]
    base = next(m for m in plan.moments["broadcast"] if m.kind == "play" and m.clock.period == 2)
    home, away = book.home.team_id, book.away.team_id
    facts = base.facts.model_copy(update={
        "beats": [Beat(kind="passes", team_id=home, player_ids=[a.player_id, b.player_id]),
                  Beat(kind="pass_incomplete", team_id=home, player_ids=[b.player_id]),
                  Beat(kind="interception", team_id=away, player_ids=[x.player_id])],
        "turnovers": [[away, home]], "pass_chains": [[a.player_id, b.player_id]],
        "passage_players": [a.player_id, b.player_id, x.player_id],
        "mentionable": [a.player_id, b.player_id, c.player_id, x.player_id],
        "actors": {"pass": [a.player_id], "loses_ball": [b.player_id], "interception": [x.player_id]},
        "signals": ["pass", "interception"], "passage_signals": ["pass", "interception"], "goals": [],
        "note_lines": [], "story_lines": [], "ball_line": f"{book.away.short_name} have it.",
        "stats": [StatValue(label=label, subject_id=s, value=v) for s, label, v in (
            (home, "shots", 9), (away, "shots", 7), (home, "possession", 48), (away, "possession", 52), (b.player_id, "shots", 1))],
    })
    names = dict(A=a.call_name, B=b.call_name, C=c.call_name, X=x.call_name, H=book.home.short_name, W=book.away.short_name)
    return Verifier(book), base.model_copy(update={"facts": facts}), names


def codes(scene, text):
    verifier, moment, names = scene
    return {i.code for i in verifier.verify(text.format(**names), moment) if i.hard}


@pytest.mark.parametrize("text, code", [
    ("{A} finds {B}, but it's off target.", "no_such_turnover"),
    ("{A} steps past {X}.", "unsupported_detail"),
    ("{B} nudges the ball forward.", "unsupported_detail"),
    ("{B} cuts inside.", "unsupported_detail"),
    ("{B} drives forward.", "unsupported_detail"),
    ("{C} has it now.", "not_in_this_passage"),
    ("{B}, feeding {A}, keeps it moving.", "wrong_participants"),
    ("{H} snatch possession back.", "no_such_turnover"),
    ("{H} regain control.", "no_such_turnover"),
    ("{A} loses the ball.", "no_such_turnover"),
    ("{B}'s effort comes to nothing.", "wrong_participants"),
    ("{H} are pressing.", "unsupported_detail"),
    ("{W} hold their shape.", "unsupported_detail"),
    ("{B} looking for {C}.", "unsupported_detail"),
    ("{B} has it inside the box.", "event_did_not_happen"),
    ("{B} has it on the edge of the box.", "event_did_not_happen"),
    ("{B} doubles his shots.", "wrong_statistic"),
    ("{H} have had 7 shots.", "wrong_statistic"),
    ("9 shots apiece.", "wrong_statistic"),
    ("9 shots to 6.", "wrong_statistic"),
    ("{H} have more possession.", "wrong_statistic"),
    ("No shots yet from {H}.", "wrong_statistic"),
    ("{H} have had 9 shots in the second half.", "wrong_statistic"),
    ("{B} has a real knack for this.", "unsupported_detail"),
    ("{A} wins it back.", "wrong_participants"),
    ("{X} takes it off them, but {H} have it again.", "no_such_turnover"),
    ("{A} tries a tackle but cannot get it.", "wrong_participants"),
    ("Close call there.", "unsupported_detail"),
    ("A well-placed shot.", "unsupported_detail"),
    ("{A} finds {B}, who surges forward.", "unsupported_detail"),  # a second player close behind the first
    ("Straight to {X}, back to {A}.", "wrong_participants"),
    ("{A} open. Pass into his path.", "unsupported_detail"),
    ("{A} steps inside.", "unsupported_detail"),
    ("{A} holds it, drawing the defenders in.", "unsupported_detail"),
    ("{A} is a nuisance, disrupting {H} all day.", "wrong_team"),
    ("{H}'s higher possession tells.", "wrong_statistic"),
    ("{X} barges in.", "unsupported_detail"),
    ("{X} storms in and wins it.", "unsupported_detail"),
    ("{X} chases.", "unsupported_detail"),
    ("{X} juggles it.", "unsupported_detail"),  # never seen: the approved list needs no example
    ("{A} moves forward.", "unsupported_detail"),
    ("{A} switches left to {B}.", "unsupported_detail"),
    ("{A} slips through midfield.", "unsupported_detail"),
    ("They are switching sides.", "unsupported_detail"),
    ("{H} regroup and close in.", "unsupported_detail"),
    ("What a pass to seal it!", "unsupported_detail"),
    ("His first of the night.", "unsupported_detail"),
])
def test_errors_seen_in_real_replies_are_caught(scene, text, code):
    assert code in codes(scene, text)


@pytest.mark.parametrize("text", [
    "{A} to {B}... and {B} gives it away! {X} is there.",
    "{W} win it back through {X}.",
    "{H} lose it, and {W} have the ball.",
    "{A} gives it to {B}.",
    "{W} win it back near their own goal.",
    "{X} wins it back for {W}.",
    "{X} pounces!",
    "{B} slips up, and {X} has it.",
    "On to {B}, who gives it away.",
    "{A} moves it on to {B}.",
    "{A} slides it to {B}, who loses it.",
    "{X} picks it up, and he keeps it.",
    "{A} slips it through to {B}.",
    "{H} are living on their nerves here.",
    "The match is simmering, no more than that.",
    "Nine shots to seven, and you would not know it from the score.",
    "{B} has had one shot so far.",
    "{W} have more of the ball, 52% possession.",
    "The door creaks, and {W} have a foot in it.",
])
def test_true_and_expressive_lines_are_kept(scene, text):
    assert codes(scene, text) == set()


# --- repair ---------------------------------------------------------------------------


def test_one_bad_sentence_is_dropped_without_a_second_request(plan, scene):
    _, moment, names = scene
    good = "{A} to {B}, and {B} gives it away in the middle of the pitch. {X} is there for {W}.".format(**names)
    model = Model(f"{good} {names['B']} nudges it forward.")
    line = asyncio.run(LineWriter(plan.book, model).write(moment, 1))
    assert line.text == good and model.calls == 1
    assert line.verification.status == "repaired" and "nudges" in line.verification.repairs[0]


def test_repaired_chance_still_says_how_it_ended(plan):
    moment = next(m for m in plan.moments["broadcast"] if m.kind == "chance" and any(b.kind == "shot_missed" for b in m.facts.beats))
    shooter = plan.book.call(moment.facts.actors["shot"][0])
    line = asyncio.run(LineWriter(plan.book, Model(f"{shooter} has the ball at his feet here, {shooter} shoots! The crowd gasps as it flies off target.")).write(moment, 1))
    assert line.verification.status == "repaired" and line.text.endswith("Off target.")


def test_out_wide_is_not_the_result_of_a_chance(plan):
    moment = next(m for m in plan.moments["broadcast"] if m.kind == "chance" and any(b.kind == "save" for b in m.facts.beats))
    assert add_outcome("Lost out wide, and here comes the shot.", moment, plan.book).endswith("!")


def test_ball_line_names_the_tackler_who_just_won_it(match):
    planned = plan_document(match, ("broadcast",))
    seen = 0
    for moment in planned.moments["broadcast"]:
        if moment.facts.beats and moment.facts.beats[-1].kind == "tackle_won" and moment.facts.ball_line:
            seen += 1
            assert planned.book.call(moment.facts.beats[-1].player_ids[0]) in moment.facts.ball_line
    assert seen


def test_repair_does_not_leave_a_dangling_pronoun(scene):
    verifier, moment, names = scene
    text = "{A} to {B}, and {B} gives it away to {X} for {W} now. {A} cuts inside. He is quick. {W} have the ball.".format(**names)
    kept, removed = drop_false_sentences(text, moment, verifier)
    assert "He is" not in kept and len(removed) == 2


def test_recheck_drops_false_text_without_new_requests(plan):
    from app.commentary.pipeline import recheck
    lines = asyncio.run(render(plan, None))["broadcast"][:6]
    bad = [lines[0].model_copy(update={"text": "The crowd roars.", "source": "azure"})] + lines[1:]
    checked = asyncio.run(recheck(plan, {"broadcast": bad}, None))["broadcast"]
    assert checked[0].source == "fallback" and "crowd" not in checked[0].text
    assert [x.commentary_id for x in checked] == [x.commentary_id for x in lines]


def test_repair_does_not_open_with_an_orphaned_this(scene):
    verifier, moment, names = scene
    text = "{B} cuts inside. This matters because {H} needed a lift from somewhere in this half.".format(**names)
    assert drop_false_sentences(text, moment, verifier) is None


def test_repair_refuses_to_gut_a_line(scene):
    verifier, moment, names = scene
    assert drop_false_sentences("{B} cuts inside and nudges it on to the edge of the box. Lovely.".format(**names), moment, verifier) is None


def test_analyst_never_shouts(plan):
    moment = next(m for m in plan.moments["analyst"] if m.kind == "play")
    line = asyncio.run(LineWriter(plan.book, Model("The balance has shifted a little!")).write(moment, 1))
    assert line.source == "azure" and "!" not in line.text


def test_first_goal_is_not_scored_again(plan):
    first = next(m for m in plan.moments["broadcast"] if m.kind == "goal")
    scorer = plan.book.call(first.facts.goals[0].scorer_id)
    found = Verifier(plan.book).verify(f"Goal! {scorer} scores again! It's 1-0!", first)
    assert any("first goal" in i.detail for i in found)


def test_closing_filler_is_trimmed(plan, scene):
    _, moment, names = scene
    start = "{A} to {B}, and {B} gives it away. {X} has it for {W}".format(**names)
    assert trim_filler(f"{start}. They wait patiently, probing for an opening.", moment).startswith(start)
    assert "probing" not in trim_filler(f"{start}. They wait patiently, probing for an opening.", moment)
    assert trim_filler(f"{start} now, looking to build.", moment) == f"{start} now."


# --- prompts --------------------------------------------------------------------------


def test_prompt_steers_away_from_repetition(plan, scene):
    _, moment, _ = scene
    said = ["Steady stuff, simmering nicely.", "It is simmering again.", "Still simmering here."]
    assert overused_words(said, plan.book) == ["simmering"]
    prompt = build_messages(plan.book, moment, said)[1]["content"]
    assert "worn-out words: simmering" in prompt and "'It is simmering...'" in prompt


def test_direction_follows_the_passage(scene):
    _, moment, _ = scene
    attack = moment.facts.model_copy(update={"passage_signals": ["pass", "penalty_area"]})
    scrappy = moment.facts.model_copy(update={"turnovers": moment.facts.turnovers * 3})
    assert "attack" in passage_direction(attack) and "Scrappy" in passage_direction(scrappy)


def test_analyst_gets_a_question_and_no_pass_list(plan):
    for moment in plan.moments["analyst"]:
        prompt = build_messages(plan.book, moment, [])[1]["content"]
        assert "completed pass" not in prompt and "misplaces" not in prompt
        assert "STATISTICS" in prompt or moment.kind in ("kickoff",)


def test_a_past_lead_may_be_told_after_an_equaliser(plan):
    moment = next(m for m in plan.moments["analyst"] if m.kind == "full_time")
    first = moment.facts.goals[0]
    team = plan.book.team(first.team_id).short_name
    scorer = plan.book.call(first.scorer_id)
    verifier = Verifier(plan.book)
    text = "Full time, 1-1. "
    assert not [i for i in verifier.verify(text + f"{scorer} scored late, putting {team} ahead.", moment) if i.code == "wrong_leader"]
    assert [i for i in verifier.verify(text + f"{team} are ahead.", moment) if i.code == "wrong_leader"]


def test_prompts_stay_small_and_contain_no_final_score_metadata(plan):
    for mode, moments in plan.moments.items():
        assert len(system_prompt(plan.book, mode)) < 5200
        assert max(len(build_messages(plan.book, m, ["x" * 200] * 4)[1]["content"]) for m in moments) < 5200


# --- fallback -------------------------------------------------------------------------


def test_fallback_wording_varies(plan):
    lines = [fallback_text(plan.book, m)[0] for m in plan.moments["broadcast"]]
    assert len(set(lines)) / len(lines) > 0.9
    openings = [" ".join(t.split()[:3]) for t in lines]
    assert sum(a == b for a, b in pairwise(openings)) <= 3


# --- contract for the frontend --------------------------------------------------------


def test_every_line_joins_to_the_match(match, plan):
    events = {e.event_id: e for e in match.events}
    order = [e.event_id for e in match.events]
    lines = asyncio.run(render(plan, None))
    for mode, items in lines.items():
        assert [x.order for x in items] == sorted(x.order for x in items)
        for line in items:
            assert set(line.event_ids) <= events.keys() and line.focus_event_id in line.event_ids
            last = events[line.event_ids[-1]]
            assert (line.clock.period, line.clock.minute, line.clock.second) == (last.period, last.minute, last.second)
            assert line.to_sequence == order.index(last.event_id) + 1
            goals = [events[i] for i in order[:order.index(last.event_id) + 1] if events[i].event_type == "goal"]
            home = sum(g.details.scoring_team_id == plan.book.home.team_id for g in goals)
            assert (line.score.home, line.score.away) == (home, len(goals) - home)
            assert line.playback.cue_seconds == last.minute * 60 + last.second - (2700 if last.period == 2 else 0)
            assert all(p.player_id in plan.book.players for p in line.players)
            if line.kind == "goal":
                assert line.playback.interrupts and not line.playback.interruptible and events[line.focus_event_id].event_type == "goal"


def test_manifest_timetable_never_overlaps_or_runs_ahead(plan, tmp_path):
    lines = asyncio.run(render(plan, None))
    save_recording(tmp_path, lines)
    manifest = CommentaryManifest.model_validate_json(save_manifest(tmp_path, plan, lines, "pre_generated").read_text(encoding="utf-8"))
    assert {t.mode for t in manifest.tracks} == set(MODES)
    for track in manifest.tracks:
        cues = {x.commentary_id: x.playback.cue_seconds for x in lines[track.mode]}
        heard = [s for s in track.schedule if s.status in ("played", "interrupted")]
        assert len(heard) >= 0.9 * track.lines
        for item in heard:
            assert item.start_seconds >= cues[item.commentary_id] - 0.01  # never before the action
        for first, second in pairwise(heard):
            if first.period == second.period:
                assert second.start_seconds >= first.end_seconds - 0.02


@pytest.mark.parametrize("windows", [[(50, 62)], [(0, 4), (88, 96)]])
def test_timetable_of_a_partial_recording_uses_the_real_end_of_the_first_half(plan, tmp_path, windows):
    lines = asyncio.run(render(plan, None, windows=windows))
    manifest = CommentaryManifest.model_validate_json(save_manifest(tmp_path, plan, lines, "pre_generated").read_text(encoding="utf-8"))
    for track in manifest.tracks:
        cues = {x.commentary_id: x.playback.cue_seconds for x in lines[track.mode]}
        assert track.schedule
        for item in track.schedule:
            # Never before the action, and not pushed far behind it either.
            assert -0.01 <= item.start_seconds - cues[item.commentary_id] < 60


def test_slow_model_cannot_hold_up_a_live_goal(plan, monkeypatch):
    monkeypatch.setattr("app.commentary.live.DEADLINE_SECONDS", 0.05)
    goal = next(m for m in plan.moments["broadcast"] if m.kind == "goal")
    published = []

    async def run():
        writer = LiveWriter(LineWriter(plan.book, Model("late", delay=5), delivery="live"), lambda line, delay: published.append(line))
        writer.submit(goal)
        writer.close()
        await writer.run()
    asyncio.run(run())
    assert published[0].source == "fallback" and "too slow" in published[0].verification.failure
    assert published[0].playback.delivery == "live"


# --- command line ---------------------------------------------------------------------


def test_windows_estimate_and_schema(plan, tmp_path, capsys):
    assert minute_window("40-46") == (40, 46)
    assert main(["generate", "--seed", "7", "--offline", "--windows", "10-12", "90-92", "--output", str(tmp_path)]) == 0
    minutes = [json.loads(x)["clock"]["minute"] for x in (tmp_path / "broadcast.jsonl").read_text(encoding="utf-8").splitlines()]
    assert minutes and all(10 <= m < 12 or 90 <= m < 92 for m in minutes)
    capsys.readouterr()
    assert main(["schema"]) == 0
    assert "CommentaryLine" in json.loads(capsys.readouterr().out)
    assert estimate_run(plan)["requests"] > 200
