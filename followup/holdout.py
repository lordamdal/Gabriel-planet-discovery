"""Out-of-sample test: fit P and T0 on data up to sector 69 only (TESS-SPOC + TESSCut 61-67),
then measure sectors 87-98 at the predicted times without refitting, against random phases.
usage: python holdout.py candidate.json [TRAIN_MAX_SECTOR=69] [TEST_MIN_SECTOR=87] [spoc]
With "spoc", the fit uses only the TESS-SPOC light curves (the data the search used), not our
TESSCut photometry of sectors <= TRAIN_MAX, so a glitch in that photometry cannot steer the fit.
(sectors whose photometry is broken are dropped by scout.new_sector_lightcurve)"""
import json
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
from pathlib import Path

from planet_agent.config import default_home

from astropy.timeseries import BoxLeastSquares

from planet_agent import scout
from planet_agent.data import LightCurveData, fetch_lightcurve
from planet_agent.detrend import flatten

c = json.load(open(sys.argv[1]))
TRAIN_MAX = int(sys.argv[2]) if len(sys.argv) > 2 else 69
TEST_MIN = int(sys.argv[3]) if len(sys.argv) > 3 else 87
SPOC_ONLY = len(sys.argv) > 4 and sys.argv[4] == "spoc"
target, s, st = c["target"], c["signal"], c["star"]
P0, T00, D = float(s["period"]), float(s["t0"]), float(s["duration"])
cache = default_home() / "cache"
orig = fetch_lightcurve(target, cache, author="TESS-SPOC", exptime=0)
used = sorted({int(x) for x in np.unique(orig.sector) if x >= 0})
new = [x for x in scout.ffi_sectors(st["ra"], st["dec"]) if x not in used]
nl = scout.new_sector_lightcurve(target, new, st["ra"], st["dec"], cache)


def flat_of(lc):
    out = []
    for sec in np.unique(lc.sector):
        m = lc.sector == sec
        sub = LightCurveData(target, lc.time[m], lc.flux[m] / np.nanmedian(lc.flux[m]), lc.flux_err[m], lc.sector[m])
        f, _, _ = flatten(sub, window_days=0.75)
        f.flux_err[:] = 1.4826 * np.median(np.abs(f.flux - np.median(f.flux)))
        out.append(f)
    return LightCurveData(target, *[np.concatenate([getattr(o, k) for o in out]) for k in ("time", "flux", "flux_err", "sector")])


A, B = flat_of(orig), flat_of(nl)
ALL = LightCurveData(target, *[np.r_[getattr(A, k), getattr(B, k)] for k in ("time", "flux", "flux_err", "sector")])
o = np.argsort(ALL.time)
ALL = LightCurveData(target, *[getattr(ALL, k)[o] for k in ("time", "flux", "flux_err", "sector")])
train = ALL.sector <= TRAIN_MAX
if SPOC_ONLY:
    train &= np.isin(ALL.sector, used)
test = ALL.sector >= TEST_MIN
print(f"train: sectors {sorted(set(ALL.sector[train].tolist()))}")
print(f"test:  sectors {sorted(set(ALL.sector[test].tolist()))}")

bt = BoxLeastSquares(ALL.time[train], ALL.flux[train], ALL.flux_err[train])
base = np.ptp(ALL.time[train])
df = (D / 4) / base ** 2
periods = 1 / np.arange(1 / (P0 * 1.003), 1 / (P0 * 0.997), df)[::-1]
r = bt.power(periods, [D * 0.75, D, D * 1.5], objective="snr")
i = int(np.argmax(r.power))
P, T, Dd = float(r.period[i]), float(r.transit_time[i]), float(r.duration[i])
# period uncertainty: width of the peak (half max of SNR) as a rough guide
pk = r.depth_snr
half = pk >= pk[i] - 1.0
lo, hi = float(r.period[half].min()), float(r.period[half].max())
print(f"TRAIN fit: P {P:.6f} d (SNR-1 range {lo:.6f}-{hi:.6f}), T0 {T:.4f}, dur {Dd * 24:.2f} h, "
      f"depth {r.depth[i] * 1e6:.0f} +- {r.depth_err[i] * 1e6:.0f} ppm, SNR {pk[i]:.1f}")
tm = ALL.time[test]
ep = np.round((tm - T) / P)
print(f"prediction spans epochs {int(ep.min())}-{int(ep.max())}; timing uncertainty from the SNR-1 range: "
      f"+-{(hi - lo) / 2 * ep.max() * 24:.1f} h at the last epoch")

test_lc = LightCurveData(target, *[getattr(ALL, k)[test] for k in ("time", "flux", "flux_err", "sector")])
res = scout.check_ephemeris(test_lc, P, T, Dd, expected_depth=float(r.depth[i]), n_null=500)
scan = list(zip(res["timing_scan_hours"], res["timing_scan_depth"]))
print(f"\nTEST (sectors >= {TEST_MIN}, never used for the fit): {res['n_transits']} transits")
print(f"  at predicted times: {res['depth'] * 1e6:.0f} +- {res['depth_err'] * 1e6:.0f} ppm; random-phase std "
      f"{res['null_depth_std'] * 1e6:.0f}; z {res['z_vs_random_phases']:.2f}; fraction of random phases as deep "
      f"{res['fraction_random_ge']:.3f}; status {res['status']}")
print(f"  deepest within +-{3 * Dd * 24:.1f} h: {np.nanmax([d for _, d in scan]) * 1e6:.0f} ppm at {res['best_offset_hours']:+.2f} h")
print("  scan (h: ppm):", ", ".join(f"{h:+.1f}:{d * 1e6:.0f}" for h, d in scan[::3]))
