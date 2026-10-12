"""The developer terminal match viewer (`python -m app.viewer`)."""

import io
import json
import re

import pytest

from app.models.events import EVENT_TYPES
from app.simulator.output import save_match
from app.viewer import cli
from app.viewer.formatting import EVENT_LABELS, MatchView, Painter, format_event
from app.viewer.playback import (
    IMPORTANT_EVENT_TYPES,
    InvalidMatchError,
    ViewOptions,
    load_match_for_viewing,
    play_match,
    prepare_document,
)


def render(document, sleeps=None, **options) -> str:
    """Play a match into a string. `sleeps` collects requested delays instead of waiting."""
    out = io.StringIO()
    recorder = sleeps.append if sleeps is not None else (lambda seconds: None)
    play_match(prepare_document(document), out, ViewOptions(**options), sleep=recorder)
    return out.getvalue()


def event_lines(text: str) -> list[str]:
    """Main event lines: they start with a 3-char marker and a period like '1H'."""
    return [line for line in text.splitlines() if re.match(r"^.{3} [12]H \d{2,3}:\d{2} \| ", line)]


def first_match_with(sample_matches, event_type):
    return next(m for m in sample_matches if any(e.event_type == event_type for e in m.events))


# ---------------------------------------------------------------------------
# Loading and the header
# ---------------------------------------------------------------------------


def test_replay_of_saved_file_shows_header_events_and_final_score(capsys, one_match, tmp_path):
    path = save_match(one_match, tmp_path / "m.json")
    assert cli.main(["replay", str(path), "--speed", "0", "--color", "never"]) == 0
    out = capsys.readouterr().out
    meta = one_match.metadata
    for text in (meta.match_id, f"Seed        : {meta.simulation.seed}", meta.home_team.name, meta.away_team.name, meta.home_team.formation, "SYNTHETIC MATCH"):
        assert text in out
    for player in meta.home_team.starting_xi + meta.home_team.bench + meta.away_team.starting_xi + meta.away_team.bench:
        assert player.display_name in out
    final = meta.final_score
    assert f"FINAL SCORE: {meta.home_team.name} {final.home}–{final.away} {meta.away_team.name}" in out
    assert len(event_lines(out)) == len(one_match.events)


def test_live_simulates_and_plays(capsys):
    assert cli.main(["live", "--home", "ARS", "--away", "LIV", "--seed", "7", "--speed", "0", "--color", "never"]) == 0
    out = capsys.readouterr().out
    assert "sim_ARS_LIV_7" in out and "FINAL SCORE: Arsenal" in out


def test_player_ids_are_resolved_to_names(one_match):
    out = render(one_match, detailed=True)
    assert "pl_" not in out  # every player ID was translated
    view = MatchView.from_metadata(one_match.metadata)
    complete_pass = next(e for e in one_match.events if e.event_type == "pass" and e.details.outcome == "complete")
    line = format_event(complete_pass, view)
    assert f"{view.player(complete_pass.player_id)} → {view.player(complete_pass.details.recipient_id)}" in line


def test_events_are_shown_in_order(one_match):
    out = render(one_match, detailed=True)
    sequence_numbers = [int(n) for n in re.findall(r"^\s+seq (\d+) ·", out, flags=re.MULTILINE)]
    assert sequence_numbers == [e.sequence_number for e in one_match.events]


# ---------------------------------------------------------------------------
# Event formatting
# ---------------------------------------------------------------------------


def test_every_event_type_has_a_label():
    assert set(EVENT_LABELS) == set(EVENT_TYPES)


def test_goal_line(sample_matches):
    match = first_match_with(sample_matches, "goal")
    view = MatchView.from_metadata(match.metadata)
    goal = next(e for e in match.events if e.event_type == "goal")
    line = format_event(goal, view)
    after = goal.details.score_after
    home, away = match.metadata.home_team.team_id, match.metadata.away_team.team_id
    assert line.startswith("***") and "| GOAL!" in line
    assert view.player(goal.player_id) in line
    assert f"Score: {home} {after.home}–{after.away} {away}" in line
    if goal.details.assist_player_id:
        assert f"Assisted by {view.player(goal.details.assist_player_id)}" in line
    else:
        assert "Assisted by" not in line


def test_substitution_line(sample_matches):
    match = first_match_with(sample_matches, "substitution")
    view = MatchView.from_metadata(match.metadata)
    sub = next(e for e in match.events if e.event_type == "substitution")
    line = format_event(sub, view)
    assert line.startswith("<->") and "| SUB" in line
    assert f"{view.player(sub.details.player_out_id)} OFF → {view.player(sub.details.player_in_id)} ON" in line


def test_period_markers_stand_out(one_match):
    out = render(one_match)
    for label in ("KICK-OFF", "HALF-TIME", "2ND HALF", "FULL-TIME"):
        assert any(line.startswith("===") and f"| {label}" in line for line in out.splitlines())


# ---------------------------------------------------------------------------
# Display options
# ---------------------------------------------------------------------------


def test_compact_mode_is_one_line_per_event_without_coordinates(one_match):
    out = render(one_match)
    assert len(event_lines(out)) == len(one_match.events)
    assert "seq " not in out and " → (" not in out


def test_detailed_mode_adds_coordinates_ids_and_score(one_match):
    out = render(one_match, detailed=True)
    first_pass = next(e for e in one_match.events if e.event_type == "pass")
    start, end = first_pass.coordinates, first_pass.details.end_coordinates
    assert f"({start.x:g}, {start.y:g}) → ({end.x:g}, {end.y:g})" in out
    assert first_pass.event_id in out
    assert "score " in out and "related " in out
    assert len(event_lines(out)) == len(one_match.events)


def test_important_only_filter(one_match):
    out = render(one_match, important_only=True)
    expected = [e for e in one_match.events if e.event_type in IMPORTANT_EVENT_TYPES]
    lines = event_lines(out)
    assert len(lines) == len(expected)
    assert not any(f"| {label}" in line for line in lines for label in ("PASS", "POSSESSION", "TACKLE", "FOUL"))
    assert f"Events shown: {len(expected)} of {len(one_match.events)}" in out


def test_colour_on_and_off(one_match):
    view = MatchView.from_metadata(one_match.metadata)
    kickoff = one_match.events[0]
    assert "\033[" in format_event(kickoff, view, painter=Painter(enabled=True))
    assert "\033[" not in format_event(kickoff, view, painter=Painter(enabled=False))
    assert "\033[" not in render(one_match)


# ---------------------------------------------------------------------------
# Playback pacing
# ---------------------------------------------------------------------------


def test_speed_zero_never_sleeps(one_match):
    sleeps = []
    render(one_match, sleeps, speed=0)
    assert sleeps == []


def test_speed_n_follows_event_timestamps(one_match):
    sleeps = []
    render(one_match, sleeps, speed=60)
    # Expected: the clock gaps inside each half (the half-time break is skipped), divided by the speed.
    expected = sum(
        (b.clock_seconds() - a.clock_seconds()) / 60
        for a, b in zip(one_match.events, one_match.events[1:])
        if a.period == b.period
    )
    assert all(s > 0 for s in sleeps)
    assert sum(sleeps) == pytest.approx(expected)


# ---------------------------------------------------------------------------
# Validation integration
# ---------------------------------------------------------------------------


def corrupt_file(one_match, tmp_path, change) -> str:
    data = one_match.model_dump(mode="json")
    change(data)
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_invalid_match_is_reported_not_shown(capsys, one_match, tmp_path):
    path = corrupt_file(one_match, tmp_path, lambda d: d["events"][4].update(player_id="pl_nobody"))
    assert cli.main(["replay", path, "--color", "never"]) == 1
    captured = capsys.readouterr()
    assert "INVALID" in captured.err and "unknown_player" in captured.err
    assert captured.out == ""  # nothing displayed
    with pytest.raises(InvalidMatchError):
        load_match_for_viewing(path)


def test_force_shows_invalid_match_with_rejected_events_marked(capsys, one_match, tmp_path):
    path = corrupt_file(one_match, tmp_path, lambda d: d["events"][4].update(player_id="pl_nobody"))
    assert cli.main(["replay", path, "--force", "--color", "never"]) == 1
    captured = capsys.readouterr()
    flagged = [line for line in captured.out.splitlines() if line.startswith("!!!")]
    # The corrupted event is flagged first; later events can be knock-on rejections (validator policy).
    assert flagged and "pl_nobody (not in squads)" in flagged[0]
    assert "REJECTED by validator: [rule/unknown_player]" in captured.out
    assert len(event_lines(captured.out)) == len(one_match.events)  # nothing hidden
    assert "--force: showing it anyway" in captured.err


def test_final_score_mismatch_is_caught(capsys, one_match, tmp_path):
    path = corrupt_file(one_match, tmp_path, lambda d: d["metadata"]["final_score"].update(home=d["metadata"]["final_score"]["home"] + 1))
    assert cli.main(["replay", path]) == 1
    assert "final_score_mismatch" in capsys.readouterr().err


def test_not_json_file_is_handled(capsys, tmp_path):
    path = tmp_path / "junk.json"
    path.write_text("not json", encoding="utf-8")
    assert cli.main(["replay", str(path)]) == 1
    assert "invalid_json" in capsys.readouterr().err
    assert cli.main(["replay", str(path), "--force"]) == 1
    assert "Cannot be shown, even with --force" in capsys.readouterr().err
    assert cli.main(["replay", str(path), "--no-validate"]) == 2  # contract load fails; no traceback
    assert "Error" in capsys.readouterr().err


def test_missing_file_is_a_usage_error(capsys, tmp_path):
    assert cli.main(["replay", str(tmp_path / "nope.json")]) == 2
    assert "Error" in capsys.readouterr().err


def test_negative_speed_is_rejected(capsys):
    with pytest.raises(SystemExit):
        cli.main(["live", "--speed", "-1"])
    assert "must be 0 or more" in capsys.readouterr().err
