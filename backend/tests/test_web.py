"""The website's data bundle and its local server. Offline: no Azure, no outside network."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from app.analytics.replay import replay_match_document
from app.simulator.engine import generate_match
from app.web import bundle as web_bundle
from app.web.server import make_server


@pytest.fixture(scope="module")
def match():
    return generate_match(seed=5, home="ARS", away="LIV")


@pytest.fixture(scope="module")
def bundle():
    return web_bundle.build_bundle("ARS", "LIV", 5)


@pytest.fixture(scope="module")
def address():
    server = make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_events_are_the_simulators_events(bundle, match):
    assert bundle["events"] == [e.model_dump(mode="json") for e in match.events]
    assert bundle["data_origin"] == "synthetic"


def test_the_result_is_not_in_the_match_information(bundle):
    assert "final_score" not in json.dumps(bundle["metadata"])


def test_last_statistics_equal_the_analytics_engine(bundle, match):
    snapshot = replay_match_document(match).analytics
    last = bundle["analytics"][-1]
    assert last["score"] == [snapshot.score.home, snapshot.score.away] == [match.metadata.final_score.home, match.metadata.final_score.away]
    assert last["home"] == web_bundle.team_numbers(snapshot.home)
    assert [f["sequence"] for f in bundle["analytics"]] == list(range(len(match.events) + 1))


def test_no_line_is_shown_before_its_event(bundle):
    clocks = {e["sequence_number"]: (e["period"], e["minute"] * 60 + e["second"] - (2700 if e["period"] == 2 else 0)) for e in bundle["events"]}
    assert set(bundle["commentary"]) == set(web_bundle.MODES)
    for lines in bundle["commentary"].values():
        assert lines
        for line in lines:
            period, happened = clocks[line["to_sequence"]]
            assert line["period"] == period and line["start"] >= happened


def test_a_recording_that_does_not_fit_the_match_is_refused(match):
    plan = web_bundle.plan_document(match, web_bundle.MODES)
    lines = web_bundle.asyncio.run(web_bundle.render(plan, None))
    assert web_bundle.recording_fits(match, lines)
    assert not web_bundle.recording_fits(generate_match(seed=6, home="ARS", away="LIV"), lines)


def test_demo_is_the_recorded_match():
    demo = web_bundle.make_match(**web_bundle.DEMO)
    assert web_bundle.is_demo(demo) and demo.metadata.simulation.team_selection == "random"


@pytest.mark.parametrize("home, away, seed", [("ARS", "ARS", 1), ("ARS", "XXX", 1), ("ARS", "LIV", 0), ("../x", "LIV", 1)])
def test_bad_requests_are_refused(home, away, seed):
    with pytest.raises(web_bundle.BundleError):
        web_bundle.build_bundle(home, away, seed)


def as_text(lineup):
    return ";".join([lineup["formation"], ",".join(lineup["starting_xi"]), ",".join(lineup["bench"])])


@pytest.fixture(scope="module")
def squads():
    return web_bundle.list_squads("ARS", "LIV", 5)


def test_suggested_lineups_are_the_ones_the_match_would_use(squads, bundle):
    for side in ("home", "away"):
        sheet = bundle["metadata"][f"{side}_team"]
        assert squads[side]["lineup"] == {"formation": sheet["formation"], "starting_xi": [p["player_id"] for p in sheet["starting_xi"]],
                                          "bench": [p["player_id"] for p in sheet["bench"]]}
    assert web_bundle.build_bundle("ARS", "LIV", 5, as_text(squads["home"]["lineup"]), as_text(squads["away"]["lineup"])) == bundle


def test_the_demo_keeps_its_recording_when_its_lineups_are_sent_back():
    demo = web_bundle.list_squads(**web_bundle.DEMO)
    lineups = {web_bundle.DEMO[side]: web_bundle.parse_lineup(as_text(demo[side]["lineup"])) for side in ("home", "away")}
    assert web_bundle.make_match(**web_bundle.DEMO, lineups=lineups) == web_bundle.make_match(**web_bundle.DEMO)


def test_a_chosen_lineup_plays_under_its_own_match_id(squads, bundle):
    lineup, players = squads["home"]["lineup"], squads["home"]["players"]
    keeper = lineup["starting_xi"][0]
    other = next(p["player_id"] for p in players if p["position"] == "GK" and p["player_id"] != keeper)
    chosen = {**lineup, "starting_xi": [other] + lineup["starting_xi"][:0:-1], "bench": [p for p in lineup["bench"] if p != other]}
    result = web_bundle.build_bundle("ARS", "LIV", 5, as_text(chosen))
    sheet = result["metadata"]["home_team"]
    assert {p["player_id"] for p in sheet["starting_xi"]} == set(chosen["starting_xi"])
    places = [p["player_id"] for p in sheet["starting_xi"] if p["position"] == "DEF"]
    assert places == [i for i in chosen["starting_xi"] if i in places]   # the chosen places are kept
    assert result["metadata"]["match_id"].startswith("sim_ARS_LIV_5_xi")
    assert result["metadata"]["away_team"] == bundle["metadata"]["away_team"]
    subs = [e["details"]["player_in_id"] for e in result["events"] if e["event_type"] == "substitution" and e["team_id"] == "ARS"]
    assert subs and set(subs) <= set(chosen["bench"])


def test_lineups_that_cannot_play_are_refused(squads):
    good = squads["home"]["lineup"]
    xi, bench = good["starting_xi"], good["bench"]
    bad = ["nonsense", "4-3-3;;", as_text({**good, "formation": "2-3-5"}), as_text({**good, "starting_xi": xi[:10]}),
           as_text({**good, "starting_xi": xi[:10] + xi[:1]}), as_text({**good, "bench": xi[:1]}),
           as_text({**good, "bench": squads["away"]["lineup"]["bench"]}),
           as_text({**good, "bench": bench + [p["player_id"] for p in squads["home"]["players"] if p["player_id"] not in xi + bench][:1]})]
    for text in bad:
        with pytest.raises(web_bundle.BundleError):
            web_bundle.build_bundle("ARS", "LIV", 5, text)


def test_server_answers(address):
    teams = json.load(urllib.request.urlopen(f"{address}/api/teams"))
    assert len(teams["teams"]) == 20
    squads = json.load(urllib.request.urlopen(f"{address}/api/squads?home=ARS&away=LIV&seed=5"))
    assert len(squads["home"]["lineup"]["starting_xi"]) == 11
    match = json.load(urllib.request.urlopen(f"{address}/api/match?home=ARS&away=LIV&seed=5"))
    assert match["metadata"]["match_id"] == "sim_ARS_LIV_5"


@pytest.mark.parametrize("path, status", [("/api/match?home=ARS", 400), ("/api/match?home=ARS&away=LIV&seed=x", 400),
                                          ("/api/match?home=ARS&away=ARS&seed=1", 400), ("/api/nothing", 404),
                                          ("/api/squads?home=ARS&away=ARS&seed=1", 400), ("/api/match?home=ARS&away=LIV&seed=5&home_lineup=x", 400)])
def test_server_refuses_politely(address, path, status):
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(address + path)
    assert error.value.code == status and json.load(error.value)["error"]
