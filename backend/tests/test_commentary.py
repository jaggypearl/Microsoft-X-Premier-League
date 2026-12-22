"""Phase 5 commentary: scheduling, causality, fact checks, writing, playback. No network access."""

import asyncio
import json
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import pairwise

import pytest

from app.commentary.azure_client import GenerationError, ModelReply
from app.commentary.cli import main
from app.commentary.delivery import build_timetable
from app.commentary.evaluation import clock_gaps, schedule_metrics
from app.commentary.live import LiveWriter, play_live
from app.commentary.models import MODES
from app.commentary.pipeline import CommentaryPlanner, LineWriter, load_recording, plan_document, plan_match, render, save_recording
from app.commentary.prompts import build_messages
from app.commentary.speech import spoken_text, to_ssml
from app.commentary.verification import Verifier
from tests.importance_scripts import MatchScript


class ScriptedModel:
    """Stands in for Azure: returns queued texts (or raises queued errors) and records prompts."""

    def __init__(self, replies, delay=0.0):
        self.replies, self.delay, self.prompts, self.priorities = list(replies), delay, [], []

    async def generate(self, messages, priority=4, max_tokens=200):
        self.prompts.append(messages[-1]["content"])
        self.priorities.append(priority)
        await asyncio.sleep(self.delay)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return ModelReply(text=reply, emotion="calm", model="test", cached=False, latency_seconds=1.0)


@pytest.fixture(scope="module")
def plans(sample_matches):
    with ProcessPoolExecutor(max_workers=4) as pool:  # independent matches: about four times faster
        return list(pool.map(partial(plan_document, modes=MODES), sample_matches[:20]))


@pytest.fixture(scope="module")
def scripted(one_match):
    """Kick-off, a pass, a saved shot, a goal, a card, half-time, second half, full time."""
    script = MatchScript(one_match.metadata)
    script.kickoff()
    script.pass_(60, script.H)
    script.shot(70, script.H, "saved")
    script.pass_(200, script.H)
    script.shot(205, script.H, "goal")
    script.card(400, script.A)
    script.halftime()
    script.second_half()
    script.full_time()
    metadata, events = script.build()
    return script, plan_match(metadata, events, MODES)


def moment_of(plan, kind, mode="broadcast"):
    return next(m for m in plan.moments[mode] if m.kind == kind)


def hard(plan, text, moment):
    return {issue.code for issue in Verifier(plan.book).verify(text, moment) if issue.hard}


# --- scheduling ---------------------------------------------------------------------


def test_broadcast_is_near_continuous_over_twenty_matches(plans):
    for plan in plans:
        broadcast = schedule_metrics(plan, plan.moments["broadcast"])
        assert broadcast["max_gap_seconds"] <= 120
        assert broadcast["median_gap_seconds"] <= 40
        assert broadcast["major_event_coverage"] == 1.0
        assert broadcast["ordinary_event_coverage"] >= 0.95


def test_modes_differ_in_frequency_but_share_goals(plans):
    for plan in plans:
        counts = {mode: len(plan.moments[mode]) for mode in MODES}
        assert counts["broadcast"] > counts["casual"] > counts["analyst"]
        goals = [{m.to_sequence for m in plan.moments[mode] if m.kind == "goal"} for mode in MODES]
        assert goals[0] == goals[1] == goals[2]
        for sequence in goals[0]:
            scores = {(m.facts.score.home, m.facts.score.away) for mode in MODES for m in plan.moments[mode] if m.to_sequence == sequence}
            assert len(scores) == 1


def test_routine_actions_are_grouped_and_ordered(plans):
    for plan in plans:
        for mode in MODES:
            moments = plan.moments[mode]
            assert all(a.to_sequence <= b.to_sequence for a, b in pairwise(moments))
            assert len({m.moment_id for m in moments}) == len(moments)
        play = [m for m in plan.moments["broadcast"] if m.kind == "play"]
        assert sum(len(m.event_ids) for m in play) / len(play) > 2


def test_intense_play_is_covered_more_often(plans):
    calm, busy = [], []
    for plan in plans:
        for before, after in pairwise(plan.moments["broadcast"]):
            if after.kind == "play" and before.clock.period == after.clock.period and before.kind != "goal_reaction":
                (busy if after.intensity > 0.6 else calm if after.intensity < 0.25 else []).extend(clock_gaps([before, after]))
    assert sum(busy) / len(busy) < sum(calm) / len(calm)


def test_goal_moment_is_top_priority_with_reaction(scripted):
    script, plan = scripted
    kinds = [m.kind for m in plan.moments["broadcast"]]
    assert kinds[kinds.index("goal") + 1] == "goal_reaction"
    goal = moment_of(plan, "goal")
    assert (goal.priority, goal.interrupts) == (1, True)
    assert goal.trigger_id and goal.facts.goals[-1].scorer_id == script.outfield[script.H][-1]
    assert "goal_reaction" not in [m.kind for m in plan.moments["casual"]]


def test_rejected_and_duplicate_events_never_reach_commentary(one_match):
    events = [e.model_dump() for e in one_match.events[:60]]
    clean = plan_match(one_match.metadata, events, ("broadcast",))
    bad = {**events[10], "event_id": "bogus", "player_id": "pl_0"}
    noisy = plan_match(one_match.metadata, events[:30] + [events[29], bad] + events[30:], ("broadcast",))
    assert (noisy.duplicates, noisy.rejected) == (1, 1)
    assert noisy.moments == clean.moments


# --- causality ------------------------------------------------------------------------


@pytest.mark.parametrize("cut", [40, 250, 500, 800])
def test_future_events_cannot_change_earlier_prompts(one_match, cut):
    """Prompts from a truncated feed with a false final score equal the full-match prompts up to that point."""
    metadata = one_match.metadata.model_copy(deep=True)
    metadata.final_score.home, metadata.final_score.away = 9, 8
    metadata.added_time.second_half_minutes = 14
    metadata.simulation.seed = 987654321
    partial = plan_match(metadata, list(one_match.events[:cut]), MODES)
    full = plan_document(one_match, MODES)
    for mode in MODES:
        seen = partial.moments[mode]
        assert seen and all(m.to_sequence <= cut for m in seen)
        for early, whole in zip(seen, full.moments[mode]):
            assert build_messages(partial.book, early, []) == build_messages(full.book, whole, [])


def test_facts_contain_only_goals_already_scored(plans):
    for plan in plans:
        goal_sequence = [e.sequence_number for e in plan.events if e.event_type == "goal"]
        for mode in MODES:
            for moment in plan.moments[mode]:
                assert len(moment.facts.goals) == sum(s <= moment.to_sequence for s in goal_sequence)
                assert moment.facts.score.home + moment.facts.score.away == len(moment.facts.goals)


def test_prompt_never_shows_identifiers_or_pending_results(scripted):
    _, plan = scripted
    for mode in MODES:
        for moment in plan.moments[mode]:
            text = json.dumps(build_messages(plan.book, moment, []))
            assert plan.book.match_id not in text and "final_score" not in text and "seed" not in text
            if moment.kind != "full_time":
                assert "FULL-TIME" not in text


# --- fact checks ------------------------------------------------------------------------


def test_fallback_text_always_passes_the_fact_check(plans):
    for plan in plans:
        verifier = Verifier(plan.book)
        lines = asyncio.run(render(plan, None))
        for mode in MODES:
            for line, moment in zip(lines[mode], plan.moments[mode]):
                assert line.source == "fallback"
                assert [str(i) for i in verifier.verify(line.text, moment) if i.hard] == [], line.text


def test_true_goal_call_is_accepted(scripted):
    script, plan = scripted
    call = plan.book.call
    scorer, passer = call(script.outfield[script.H][-1]), call(script.outfield[script.H][2])
    text = f"{passer} to {scorer}... shoots... goal! {scorer} scores, and it's 1-0 to {plan.book.home.short_name}!"
    goal = moment_of(plan, "goal")
    assert hard(plan, text, goal) == set()
    assert hard(plan, f"Goal! {scorer}! {plan.book.home.short_name} 1, {plan.book.away.short_name} 0!", goal) == set()


@pytest.mark.parametrize("text, code", [
    ("{scorer} scores! Goal! It is 2-0 now.", "wrong_score"),
    ("{scorer} scores! Goal! Two-nil!", "wrong_score"),
    ("Goal! {scorer}! {home} 1, {away} 2.", "wrong_score"),
    ("Goal! {scorer}! {home} nil, {away} one.", "wrong_score"),
    ("{keeper} scores! Goal, 1-0, and {scorer} watches.", "wrong_participants"),
    ("Goal! {scorer} makes it 1-0 and {away} lead.", "wrong_leader"),
    ("Goal! {scorer} makes it 1-0 with a header.", "unsupported_detail"),
    ("Goal! {scorer} makes it 1-0, top corner.", "unsupported_detail"),
    ("Goal! {scorer} makes it 1-0 and the crowd erupts.", "unsupported_detail"),
    ("Goal! {scorer} makes it 1-0, set up by {passer}.", "wrong_participants"),
    ("Goal! {scorer} makes it 1-0 from the pass by Maradona.", "unknown_name"),
    ("Goal! {scorer} makes it 1-0 in the 60th minute.", "wrong_time"),
    ("Goal! {scorer} makes it 1-0, a hat-trick!", "wrong_statistic"),
    ("Goal! {scorer} makes it 1-0 after 9 shots.", "wrong_statistic"),
    ("Goal! {scorer} makes it 1-0 at the final whistle.", "future_leak"),
    ("Goal! It is 1-0!", "missing_key_fact"),
    ("Goal! {scorer} makes it 1-0, the match-winner.", "unsupported_detail"),
    ("Goal! {scorer} makes it 1-0 past {bench}.", "player_not_involved"),
])
def test_invented_facts_are_rejected(scripted, text, code):
    script, plan = scripted
    call = plan.book.call
    filled = text.format(scorer=call(script.outfield[script.H][-1]), passer=call(script.outfield[script.H][2]),
                         keeper=call(script.keeper[script.A]), home=plan.book.home.short_name,
                         away=plan.book.away.short_name, bench=call(script.bench[script.A][0]))
    assert code in hard(plan, filled, moment_of(plan, "goal"))


def test_event_claims_need_the_event(scripted):
    script, plan = scripted
    kickoff = moment_of(plan, "kickoff")
    home = plan.book.home.short_name
    for claim in ("a foul already", "and he is booked", "a superb save", "It's in!", "a shot on target", "out for a throw-in"):
        assert "event_did_not_happen" in hard(plan, f"{home} kick off, {claim}", kickoff), claim
    assert hard(plan, f"{home} get us started. No shots yet, no fouls yet.", kickoff) == set()


def test_pass_direction_between_named_players_is_checked(scripted):
    script, plan = scripted
    chance = moment_of(plan, "chance")
    passer, shooter = (plan.book.call(script.outfield[script.H][i]) for i in (2, -1))
    assert "wrong_participants" in hard(plan, f"{shooter} finds {passer}, then {shooter} shoots, saved!", chance)
    assert hard(plan, f"{passer} finds {shooter}, he shoots, saved!", chance) == set()


def test_accents_do_not_matter(plans):
    plan = next(p for p in plans if any(not x.call_name.isascii() for x in p.book.players.values()))
    player = next(x for x in plan.book.players.values() if not x.call_name.isascii())
    from app.commentary.verification import Masker, plain
    assert f"<{player.player_id}>" in Masker(plan.book).mask(plain(player.call_name) + " again")


# --- writing ----------------------------------------------------------------------------


def write(plan, moment, model, drafts=2):
    return asyncio.run(LineWriter(plan.book, model, drafts).write(moment, 1))


def test_rejected_draft_is_retried_with_feedback(scripted):
    _, plan = scripted
    kickoff = moment_of(plan, "kickoff")
    good = f"{plan.book.home.short_name} get us under way."
    model = ScriptedModel(["The crowd roars!", good])
    line = write(plan, kickoff, model)
    assert (line.text, line.source, line.verification.drafts) == (good, "azure", 2)
    assert "crowd" in line.verification.findings[0] and "REJECTED" in model.prompts[1]


def test_forgotten_score_is_added_without_another_request(scripted):
    script, plan = scripted
    model = ScriptedModel([f"{plan.book.call(script.outfield[script.H][-1])} finds the net!"])
    line = write(plan, moment_of(plan, "goal"), model)
    assert line.source == "azure" and line.text.endswith(f"It's 1-0 to {plan.book.home.short_name}.") and len(model.prompts) == 1


def test_wording_seen_in_real_replies(plans):
    """Regressions from the first live evaluation: false alarms and misses."""
    plan = next(p for p in plans if any(x.call_name[0].islower() for x in p.book.players.values()))
    player = next(x for x in plan.book.players.values() if x.call_name[0].islower())
    moment = moment_of(plan, "play")
    facts = moment.facts.model_copy(update={"mentionable": [player.player_id], "passage_players": [player.player_id]})
    moment = moment.model_copy(update={"facts": facts})
    name = player.call_name[0].upper() + player.call_name[1:]
    assert hard(plan, f"{name} again, and the pass slips away.", moment) == set()
    for text in (f"{name} slips.", "A close-range look.", "A loose touch."):
        assert "unsupported_detail" in hard(plan, text, moment), text


def test_persistent_invention_and_model_failure_use_fallback(scripted):
    _, plan = scripted
    kickoff = moment_of(plan, "kickoff")
    invented = write(plan, kickoff, ScriptedModel(["The crowd roars!"]))
    assert invented.source == "fallback" and "fact check" in invented.verification.failure and "crowd" not in invented.text
    broken = write(plan, kickoff, ScriptedModel([GenerationError("QUOTA")]))
    assert (broken.source, broken.verification.failure, broken.verification.drafts) == ("fallback", "QUOTA", 0)


def test_style_only_problem_keeps_the_clean_draft(scripted):
    _, plan = scripted
    text = f"{plan.book.home.short_name} get us under way. " + "And on it goes. " * 40
    line = write(plan, moment_of(plan, "kickoff"), ScriptedModel([text]))
    assert line.source == "azure" and "too_long" in line.verification.findings[0]


def test_previous_lines_reach_the_next_prompt(scripted):
    _, plan = scripted
    model = ScriptedModel([f"{plan.book.home.short_name} get us under way."])
    asyncio.run(render(type(plan)(book=plan.book, moments={"broadcast": plan.moments["broadcast"][:2]}), model))
    assert "get us under way" in model.prompts[1]


def test_recording_round_trip_drops_duplicates(scripted, tmp_path):
    _, plan = scripted
    lines = asyncio.run(render(plan, None))
    paths = save_recording(tmp_path, lines)
    paths[0].write_text(paths[0].read_text(encoding="utf-8") * 2, encoding="utf-8")
    assert load_recording(paths[0]) == lines["broadcast"]


def test_segments_do_not_change_order_or_facts(plans):
    whole, parts = (asyncio.run(render(plans[0], None, segments=n)) for n in (1, 4))
    assert [(l.order, l.text) for l in whole["broadcast"]] == [(l.order, l.text) for l in parts["broadcast"]]


# --- playback ----------------------------------------------------------------------------


def timed(line, order, second, latency=1.0, words=40, **changes):
    speech = line.speech.model_copy(update={"estimated_seconds": words / 2.5, "pause_after_seconds": 0.5})
    flags = {k: changes.pop(k) for k in ("interrupts",) if k in changes}
    playback = line.playback.model_copy(update={**flags, "interruptible": changes["priority"] >= 3, "expires_after_seconds": 25.0 if changes["priority"] == 4 else None})
    clock = line.clock.model_copy(update={"period": 1, "minute": second // 60, "second": second % 60})
    return line.model_copy(update={"commentary_id": f"x{order}", "order": order, "clock": clock, "latency_seconds": latency, "speech": speech, "playback": playback, **changes})


def test_goal_cuts_off_and_replaces_routine_lines(scripted):
    _, plan = scripted
    base = asyncio.run(render(plan, None))["broadcast"][0]
    routine = {"kind": "play", "priority": 4, "interrupts": False}
    lines = [timed(base, 1, 10, **routine), timed(base, 2, 12, **routine), timed(base, 3, 20, kind="goal", priority=1, interrupts=True)]
    table = build_timetable(lines + [lines[0]])  # a repeated delivery is ignored
    assert [item.status for item in table] == ["interrupted", "superseded", "played"]
    assert table[0].end == table[2].start == 21.0
    heard = [item for item in table if item.heard]
    assert all(a.end <= b.start for a, b in pairwise(heard))


def test_routine_line_that_waited_too_long_is_dropped(scripted):
    _, plan = scripted
    base = asyncio.run(render(plan, None))["broadcast"][0]
    lines = [timed(base, 1, 10, words=200, priority=2, interrupts=False), timed(base, 2, 12, kind="play", priority=4, interrupts=False)]
    assert [item.status for item in build_timetable(lines)] == ["played", "stale"]


def test_live_goal_abandons_the_routine_line_being_written(scripted):
    _, plan = scripted
    goal = moment_of(plan, "goal")
    play = goal.model_copy(update={"moment_id": "routine_0001", "kind": "play", "priority": 4, "interrupts": False})

    async def scenario():
        published = []
        writer = LiveWriter(LineWriter(plan.book, ScriptedModel([GenerationError("x")], delay=0.05)), lambda line, delay: published.append(line))
        task = asyncio.create_task(writer.run())
        writer.submit(play)
        await asyncio.sleep(0.01)
        writer.submit(goal)
        writer.close()
        await asyncio.wait_for(task, 5)
        return published, writer.superseded

    published, superseded = asyncio.run(scenario())
    assert [line.kind for line in published] == ["goal"] and superseded == ["routine_0001"]


def test_live_playback_matches_the_plan(one_match):
    published = []
    asyncio.run(asyncio.wait_for(play_live(one_match, ("broadcast",), None, lambda line, delay: published.append(line), speed=2000, to_minute=10), 30))
    planned = [m for m in plan_document(one_match, ("broadcast",)).moments["broadcast"] if m.clock.minute < 10]
    assert {line.commentary_id for line in published} <= {m.moment_id for m in planned}
    assert [line.order for line in published] == list(range(1, len(published) + 1))


# --- speech and CLI -----------------------------------------------------------------------


@pytest.mark.parametrize("text, spoken", [
    ("It is 2-0.", "It is two nil."), ("1-1 now", "one all now"), ("0-0", "nil nil"), ("55% and 0.4 xG", "55 percent and 0.4 expected goals"),
])
def test_spoken_text(text, spoken):
    assert spoken_text(text) == spoken


def test_ssml_escapes_text(scripted):
    _, plan = scripted
    line = asyncio.run(render(plan, None))["broadcast"][0]
    line = line.model_copy(update={"speech": line.speech.model_copy(update={"text": "A & B <c>"})})
    assert "A &amp; B &lt;c&gt;" in to_ssml(line, "en-GB-RyanNeural")


def test_offline_cli_writes_recording_and_report(tmp_path, capsys):
    assert main(["generate", "--seed", "42", "--offline", "--to-minute", "3", "--output", str(tmp_path)]) == 0
    lines = load_recording(tmp_path / "broadcast.jsonl")
    assert lines and all(line.source == "fallback" and line.data_origin == "synthetic" for line in lines)
    assert "FALLBACK" in capsys.readouterr().out
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["azure_usage"] is None


def test_planner_accepts_a_stream_one_event_at_a_time(one_match):
    planner = CommentaryPlanner(one_match.metadata, ("broadcast",))
    streamed = [m for e in one_match.events[:200] for m in planner.ingest(e.model_dump())[1]]
    assert streamed == plan_match(one_match.metadata, list(one_match.events[:200]), ("broadcast",)).moments["broadcast"]
