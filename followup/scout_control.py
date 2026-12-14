"""Control for the TESSCut aperture photometry: run it on sectors where the official TESS-SPOC
light curve shows the dip, and check the dip comes back at the predicted time.
usage: python scout_control.py TARGET P T0 DUR_H DEPTH_PPM RA DEC SECTORS(comma)"""
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
from pathlib import Path

from planet_agent.config import default_home

from planet_agent import scout
from planet_agent.data import LightCurveData

target, P, T0, DUR, DEPTH, RA, DEC = sys.argv[1], *map(float, sys.argv[2:8])
secs = [int(x) for x in sys.argv[8].split(",")]
DUR /= 24
DEPTH *= 1e-6
dest = default_home() / "cache"  # cached cutouts are found recursively
T, F, E, S = [], [], [], []
for s in secs:
    try:
        t, f, info = scout.tesscut_photometry(target, s, RA, DEC, dest)
    except Exception as e:  # noqa: BLE001
        print("sector", s, "failed:", e, flush=True)
        continue
    sig = 1.4826 * np.median(np.abs(np.diff(f) - np.median(np.diff(f)))) / np.sqrt(2)
    T.append(t); F.append(f); E.append(np.full(len(t), sig)); S.append(np.full(len(t), s))
    print("sector", s, info["n_points"], "points, cadence", info["cadence_s"], "s, point scatter",
          round(sig * 1e6), "ppm", flush=True)
t = np.concatenate(T); o = np.argsort(t)
lc = LightCurveData(target, t[o], np.concatenate(F)[o], np.concatenate(E)[o], np.concatenate(S)[o])
r = scout.check_ephemeris(lc, P, T0, DUR, DEPTH, n_null=300)
scan = list(zip(r["timing_scan_hours"], r["timing_scan_depth"]))
print(f"\nCONTROL TESSCut photometry, sectors {secs}: {r['n_transits']} transits")
print(f"  at predicted time: {r['depth'] * 1e6:.0f} +- {r['depth_err'] * 1e6:.0f} ppm (random-phase std "
      f"{r['null_depth_std'] * 1e6:.0f}); z {r['z_vs_random_phases']:.2f}; status {r['status']}")
print(f"  deepest: {max(d for _, d in scan) * 1e6:.0f} ppm at {r['best_offset_hours']:+.2f} h")
print("  scan (h: ppm):", ", ".join(f"{h:+.1f}:{d * 1e6:.0f}" for h, d in scan[::3]))
