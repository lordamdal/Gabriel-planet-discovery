"""Re-detrend with other windows/methods and re-search from scratch; see if a signal is recovered."""
import sys, json
from planet_agent.config import SearchConfig
from planet_agent.provenance import RunLog
from planet_agent.tools import Workspace
target, P0 = sys.argv[1], float(sys.argv[2])
author = sys.argv[3] if len(sys.argv) > 3 else "SPOC"
for window in (0.75, 1.5, 2.5):
    cfg = SearchConfig(backend="gpu", max_signals=3, author=author, exptime=120 if author == "SPOC" else None,
                       detrend_window_days=window)
    ws = Workspace(cfg, RunLog(cfg.runs_dir, f"redetrend-{target.replace(' ', '')}-w{window}", config=cfg.as_dict()))
    ws.call("fetch_light_curve", {"target": target})
    ws.call("detrend", {"target": target, "window_days": window})
    r = ws.call("search_transits", {"target": target})
    sigs = [(round(s["period"], 5), round(s["depth_ppm"]), round(s["snr"], 1), round(s["sde"], 1)) for s in r["signals"]]
    hit = [s for s in r["signals"] if abs(s["period"] / P0 - 1) < 0.002]
    f = ws.call("fold_at_period", {"target": target, "period": P0})
    print(json.dumps({"window_d": window, "signals": sigs, "recovered_P0": bool(hit),
                      "fold_at_P0": {k: (f.get("signal") or {}).get(k) for k in ("period", "depth_ppm", "snr", "sde", "duration_hours")}}), flush=True)
