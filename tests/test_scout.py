"""Finding new data: ephemeris checks on data never used, candidate listing, tool wiring (no network)."""

import json

from planet_agent import scout
from planet_agent.agent import BLIND_HIDDEN, _tool_defs
from planet_agent.synthetic import make_lightcurve
from planet_agent.tools import TOOL_SPECS

P, T0, DUR, DEPTH = 3.1, 2000.6, 0.1, 1.5e-3


def test_dip_seen_at_predicted_times():
    lc = make_lightcurve("SYN-NEW", n_sectors=1, cadence_min=10, noise_ppm=600,
                         planets=[{"period": P, "t0": T0, "duration": DUR, "depth": DEPTH}], seed=11)
    r = scout.check_ephemeris(lc, P, T0, DUR, expected_depth=DEPTH, n_null=80)
    assert r["status"] == "dip_at_predicted_time", r
    assert abs(r["best_offset_hours"]) <= 0.5
    assert r["z_vs_random_phases"] > 3


def test_expected_dip_absent_is_reported():
    lc = make_lightcurve("SYN-FLAT", n_sectors=1, cadence_min=10, noise_ppm=600, planets=[], seed=12)
    r = scout.check_ephemeris(lc, P, T0, DUR, expected_depth=DEPTH, n_null=80)
    assert r["status"] == "expected_dip_not_seen", r


def test_wrong_ephemeris_is_not_a_detection():
    lc = make_lightcurve("SYN-SHIFT", n_sectors=1, cadence_min=10, noise_ppm=600,
                         planets=[{"period": P, "t0": T0, "duration": DUR, "depth": DEPTH}], seed=13)
    r = scout.check_ephemeris(lc, P, T0 + 0.4 * P, DUR, expected_depth=DEPTH, n_null=80)
    assert r["status"] != "dip_at_predicted_time", r


def test_candidates_and_searched_targets_from_runs(tmp_path):
    run = tmp_path / "runs" / "20261213T000000Z-x"
    (run / "candidates").mkdir(parents=True)
    (run / "summary.json").write_text(json.dumps({"results": [{"target": "TIC 5"}, {"target": "TIC 7"}]}))
    rec = {"target": "TIC 5", "signal_id": "s1", "classification": "new_candidate",
           "signal": {"period": 4.0, "t0": 1500.0, "duration": 0.08, "depth": 9e-4},
           "star": {"ra": 10.0, "dec": -60.0},
           "data_provenance": [{"sector": 1}, {"sector": 3}, {"sector": 9, "error": "x"}]}
    (run / "candidates" / "TIC5_s1.json").write_text(json.dumps(rec))
    (run / "candidates" / "TIC5_s2.json").write_text(json.dumps({**rec, "signal_id": "s2",
                                                                "classification": "false_alarm"}))
    c = scout.candidates_from_runs(tmp_path / "runs")
    assert len(c) == 1 and c[0]["used_sectors"] == [1, 3] and c[0]["period"] == 4.0
    assert scout.searched_targets(tmp_path / "runs") == {"TIC 5", "TIC 7"}


def test_new_tools_are_registered_and_hidden_when_blind():
    for name in ("list_candidates", "list_new_sectors", "check_new_data", "propose_targets"):
        assert name in TOOL_SPECS
    names = {t["name"] for t in _tool_defs(blind=True)}
    assert not names & BLIND_HIDDEN
    assert "check_new_data" in {t["name"] for t in _tool_defs(blind=False)}
