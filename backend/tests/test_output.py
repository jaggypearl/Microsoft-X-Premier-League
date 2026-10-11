"""Complete-match JSON round trip, JSONL playback and the CLI."""

import io
import json

from app.models.events import parse_event
from app.simulator import cli
from app.simulator.output import load_match, pause_seconds, play_events, save_match


def test_json_output_can_be_loaded_and_validated_again(one_match, tmp_path):
    path = save_match(one_match, tmp_path / "match.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert set(raw) == {"schema_version", "event_schema_version", "metadata", "events"}
    reloaded = load_match(path)
    assert reloaded == one_match


def test_live_playback_preserves_event_order(one_match):
    buffer = io.StringIO()
    count = play_events(one_match.events, buffer, speed=0)
    lines = buffer.getvalue().splitlines()
    assert count == len(lines) == len(one_match.events)
    replayed = [parse_event(line) for line in lines]  # every line is a valid event
    assert [e.sequence_number for e in replayed] == list(range(1, len(lines) + 1))
    assert replayed == list(one_match.events)


def test_paced_playback_waits_according_to_match_time(one_match):
    waits: list[float] = []
    play_events(one_match.events, io.StringIO(), speed=60, sleep=waits.append)
    events = one_match.events
    first_half = [e for e in events if e.period == 1]
    second_half = [e for e in events if e.period == 2]
    expected = (
        first_half[-1].clock_seconds() - first_half[0].clock_seconds()
        + second_half[-1].clock_seconds() - second_half[0].clock_seconds()
    ) / 60
    assert abs(sum(waits) - expected) < 1e-6
    assert all(w > 0 for w in waits)


def test_instant_playback_never_sleeps(one_match):
    def fail(_):
        raise AssertionError("instant playback must not sleep")

    play_events(one_match.events, io.StringIO(), speed=0, sleep=fail)
    assert pause_seconds(None, one_match.events[0], speed=1) == 0


def test_cli_simulate_stream_writes_clean_jsonl(capsys, tmp_path):
    output = tmp_path / "cli_match.json"
    exit_code = cli.main(["simulate", "--home", "CHE", "--away", "NEW", "--seed", "11", "--output", str(output), "--stream"])
    captured = capsys.readouterr()
    assert exit_code == 0
    lines = captured.out.splitlines()
    events = [parse_event(line) for line in lines]  # stdout contains only events
    saved = load_match(output)
    assert events == list(saved.events)  # both output modes share the same data
    assert "CHE" in captured.err or "Chelsea" in captured.err  # summary goes to stderr


def test_cli_replay_matches_saved_file(capsys, one_match, tmp_path):
    path = save_match(one_match, tmp_path / "m.json")
    assert cli.main(["replay", str(path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [parse_event(line) for line in lines] == list(one_match.events)


def test_cli_rejects_same_team_twice(capsys):
    assert cli.main(["simulate", "--home", "ARS", "--away", "ARS", "--no-save"]) == 2
    assert "different" in capsys.readouterr().err
