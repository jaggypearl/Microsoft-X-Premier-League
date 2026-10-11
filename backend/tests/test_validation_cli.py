"""The `python -m app.validation` command line (check and stream)."""

import io
import json

from app.models.events import parse_event
from app.simulator.output import save_match
from app.validation import cli


def test_check_valid_file(capsys, one_match, tmp_path):
    path = save_match(one_match, tmp_path / "m.json")
    assert cli.main(["check", str(path)]) == 0
    assert capsys.readouterr().out.startswith("VALID")


def test_check_invalid_file_lists_issues_and_json_report(capsys, one_match, tmp_path):
    data = one_match.model_dump(mode="json")
    data["metadata"]["final_score"]["home"] += 1
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    assert cli.main(["check", str(path)]) == 1
    assert "final_score_mismatch" in capsys.readouterr().out

    assert cli.main(["check", str(path), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert [issue["code"] for issue in report["issues"]] == ["final_score_mismatch"]


def test_stream_passes_accepted_events_and_reports_rejections(capsys, one_match, tmp_path):
    match_path = save_match(one_match, tmp_path / "m.json")
    lines = [event.model_dump_json() for event in one_match.events]
    lines.insert(3, "{ not json")  # an extra malformed line in the stream
    stdin = io.StringIO("\n".join(lines) + "\n")

    assert cli.main(["stream", "--metadata", str(match_path)], stdin=stdin) == 1
    captured = capsys.readouterr()
    passed = [parse_event(line) for line in captured.out.splitlines()]  # stdout = only valid events
    assert passed == list(one_match.events)
    assert "REJECTED [schema/invalid_json] #4" in captured.err


def test_stream_from_file_with_no_problems(capsys, one_match, tmp_path):
    match_path = save_match(one_match, tmp_path / "m.json")
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("".join(e.model_dump_json() + "\n" for e in one_match.events), encoding="utf-8")
    assert cli.main(["stream", "--metadata", str(match_path), "--input", str(events_path)]) == 0
    assert f"{len(one_match.events)} accepted, 0 rejected" in capsys.readouterr().err


def test_missing_file_is_a_usage_error(capsys, tmp_path):
    assert cli.main(["check", str(tmp_path / "nope.json")]) == 2
    assert "Error" in capsys.readouterr().err
