"""Split a scout ephemeris check by time range: does the dip appear at the predicted time, or
drift, within groups of new sectors? usage: python scout_split.py TARGET P T0 DUR_H DEPTH_PPM RA DEC"""
import json
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
from pathlib import Path

import os

from planet_agent.config import default_home

from planet_agent import scout
from planet_agent.data import LightCurveData

target, P, T0, DUR, DEPTH, RA, DEC = sys.argv[1], *map(float, sys.argv[2:8])
DUR /= 24
DEPTH *= 1e-6
cache = default_home() / "cache"
OUT = Path(os.environ.get("FOLLOWUP_OUT", "followup-out"))
groups = {"sector 2 (inside original span)": [2],
          "sectors 61-67 (inside original span)": [61, 62, 63, 64, 66, 67],
          "sectors 87-98 (after original span)": [87, 88, 89, 90, 93, 94, 95, 96, 97, 98]}
allsec = sorted(s for g in groups.values() for s in g)
lc = scout.new_sector_lightcurve(target, allsec, RA, DEC, cache)
print(json.dumps(lc.provenance, default=str)[:600], flush=True)
out = {}
for name, secs in list(groups.items()) + [("all new sectors", allsec)]:
    m = np.isin(lc.sector, secs)
    if m.sum() < 100:
        print(name, ": no data"); continue
    sub = LightCurveData(target, lc.time[m], lc.flux[m], lc.flux_err[m], lc.sector[m])
    r = scout.check_ephemeris(sub, P, T0, DUR, DEPTH, n_null=300)
    scan = list(zip(r.get("timing_scan_hours", []), r.get("timing_scan_depth", [])))
    i0 = min(range(len(scan)), key=lambda i: abs(scan[i][0])) if scan else None
    print(f"\n== {name}: {r.get('n_transits')} transits, epochs {r.get('epochs')}")
    if r.get("depth") is None:
        print("  ", r.get("status"), r.get("note")); continue
    print(f"   at predicted time: {r['depth'] * 1e6:.0f} +- {r['depth_err'] * 1e6:.0f} ppm "
          f"(random-phase std {r['null_depth_std'] * 1e6:.0f}); z {r['z_vs_random_phases']:.2f}; "
          f"status {r['status']}")
    print(f"   deepest in +-{3 * DUR * 24:.1f} h: {max(d for _, d in scan) * 1e6:.0f} ppm at "
          f"{r['best_offset_hours']:+.2f} h")
    print("   scan (h: ppm):", ", ".join(f"{h:+.1f}:{d * 1e6:.0f}" for h, d in scan[::3]))
    out[name] = {k: v for k, v in r.items()}
OUT.mkdir(parents=True, exist_ok=True)
(OUT / f"scout_split_{target.replace(' ', '')}.json").write_text(
    json.dumps(out, indent=1, default=float))
