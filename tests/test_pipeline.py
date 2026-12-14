import copy

from planet_agent.pipeline import run_hunt


def test_pipeline_end_to_end(cfg, planet_lc, eb_lc):
    lc = copy.deepcopy(planet_lc)
    lc.meta["simulated_catalog"] = [{"name": "SYN-P b (simulated)", "period": 2.37}]
    out = run_hunt(["SYN-P", "SYN-E"], cfg, synthetic={"SYN-P": lc, "SYN-E": eb_lc}, plots=True)
    res = {r["target"]: r for r in out["results"]}
    assert res["SYN-P"]["signals_reported"][0]["classification"] == "known_planet_recovered"
    assert res["SYN-E"]["signals_reported"][0]["classification"] == "astrophysical_false_positive"
    html = open(out["report_html"]).read()
    assert "not a confirmed" in html and "data:image/png;base64" in html


def test_injection_grid_smoke(cfg):
    from planet_agent.benchmark import injection_grid
    r = injection_grid(cfg, periods=(2.0,), depths_ppm=(3000,), n_per_cell=1, n_sectors=1,
                       cadence_min=10)
    assert r["recovery_fraction"] == [[1.0]]


def test_score_counts():
    from planet_agent.benchmark import score
    labels = [{"target": "A", "label": "planet", "expected_period": 2.0},
              {"target": "B", "label": "false_positive", "expected_period": 3.0}]
    results = [{"target": "A", "signals_reported": [{"period": 2.001, "classification": "new_candidate"}]},
               {"target": "B", "signals_reported": [{"period": 3.0, "classification": "false_alarm"}]}]
    s = score(results, labels)
    assert s["planet_recall"] == 1.0 and s["false_positive_rejection"] == 1.0


def test_keep_artifacts_flagged_prunes_only_false_alarms(cfg, planet_lc):
    import dataclasses
    import json
    from pathlib import Path

    from planet_agent.synthetic import make_lightcurve

    noise = make_lightcurve("SYN-N", n_sectors=1, cadence_min=10, noise_ppm=500, planets=[], seed=11)
    cfg = dataclasses.replace(cfg, keep_artifacts="flagged", min_sde=0.0)   # make noise peaks reportable
    out = run_hunt(["SYN-P", "SYN-N"], cfg, synthetic={"SYN-P": copy.deepcopy(planet_lc), "SYN-N": noise},
                   plots=True)
    run = Path(out["run_dir"])
    sigs = [dict(s, target=r["target"]) for r in out["results"] for s in r["signals_reported"]]
    kept = [s for s in sigs if s["classification"] != "false_alarm"]
    pruned = [s for s in sigs if s["classification"] == "false_alarm"]
    assert kept and pruned
    for s in kept:
        assert s["plot"] and Path(s["plot"]).is_file()
    for s in pruned:
        assert s["plot"] is None
    left = {p.name for p in (run / "artifacts").glob("*")}
    assert not any(f"_{s['signal_id']}." in n and s["target"].replace(" ", "") in n
                   for s in pruned for n in left)
    events = [json.loads(l) for l in (run / "events.jsonl").read_text().splitlines()]
    assert any(e["kind"] == "artifacts_pruned" for e in events)
    # classifications and candidate records stay
    assert len(list((run / "candidates").glob("*.json"))) == len(sigs)
