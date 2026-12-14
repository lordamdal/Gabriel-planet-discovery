"""All data together: original TESS-SPOC light curves plus TESSCut photometry for every sector
without one. Search a narrow period window with free period and T0; report where the best
signal lands and compare the original ephemeris with the refit, per time range.
usage: python joint_search.py candidate.json"""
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
from planet_agent.search import transit_mask

c = json.load(open(sys.argv[1]))
target, s, st = c["target"], c["signal"], c["star"]
P0, T00, D, DEP = float(s["period"]), float(s["t0"]), float(s["duration"]), float(s["depth"])
cache = default_home() / "cache"
orig = fetch_lightcurve(target, cache, author="TESS-SPOC", exptime=0)
used = sorted({int(x) for x in np.unique(orig.sector) if x >= 0})
new = [x for x in scout.ffi_sectors(st["ra"], st["dec"]) if x not in used]
nl = scout.new_sector_lightcurve(target, new, st["ra"], st["dec"], cache)
print("original sectors", used)
print("new data:", [(p["sector"], p.get("error", "ok")[:40]) for p in nl.provenance])


def flat_of(lc):
    out = []
    for sec in np.unique(lc.sector):
        m = lc.sector == sec
        sub = LightCurveData(target, lc.time[m], lc.flux[m] / np.nanmedian(lc.flux[m]), lc.flux_err[m], lc.sector[m])
        f, _, _ = flatten(sub, window_days=0.75)
        out.append(f)
    return LightCurveData(target, np.concatenate([o.time for o in out]), np.concatenate([o.flux for o in out]),
                          np.concatenate([o.flux_err for o in out]), np.concatenate([o.sector for o in out]))


A = flat_of(orig)
B = flat_of(nl)
# per-point errors from each sector's scatter, so the noisier TESSCut sectors weigh less
for L in (A, B):
    for sec in np.unique(L.sector):
        m = L.sector == sec
        L.flux_err[m] = 1.4826 * np.median(np.abs(L.flux[m] - np.median(L.flux[m])))
ALL = LightCurveData(target, np.r_[A.time, B.time], np.r_[A.flux, B.flux], np.r_[A.flux_err, B.flux_err],
                     np.r_[A.sector, B.sector])
o = np.argsort(ALL.time)
ALL = LightCurveData(target, ALL.time[o], ALL.flux[o], ALL.flux_err[o], ALL.sector[o])
base = ALL.time.max() - ALL.time.min()


def bls_window(L, label):
    bls = BoxLeastSquares(L.time, L.flux, L.flux_err)
    # frequency step so the phase drifts < duration/4 over the baseline
    df = (D / 4) / (L.time.max() - L.time.min()) ** 2
    periods = 1 / np.arange(1 / (P0 * 1.01), 1 / (P0 * 0.99), df)[::-1]
    r = bls.power(periods, [D * 0.75, D, D * 1.5], objective="snr")
    i = int(np.argmax(r.power))
    st0 = bls.compute_stats(P0, D, T00)
    at0 = (st0["depth"][0], st0["depth"][1])
    print(f"\n== {label}: {len(L.time)} points, baseline {L.time.max() - L.time.min():.0f} d")
    print(f"   at original ephemeris: depth {at0[0] * 1e6:.0f} +- {at0[1] * 1e6:.0f} ppm (SNR {at0[0] / at0[1]:.1f})")
    print(f"   best in P0 +-1%: P {r.period[i]:.6f} d, T0 {r.transit_time[i]:.4f}, dur {r.duration[i] * 24:.2f} h, "
          f"depth {r.depth[i] * 1e6:.0f} +- {r.depth_err[i] * 1e6:.0f} ppm, SNR {r.depth_snr[i]:.1f}")
    top = np.argsort(r.power)[::-1]
    shown, uniq = 0, []
    for j in top:
        if all(abs(r.period[j] - u) > 0.002 for u in uniq):
            uniq.append(r.period[j])
            print(f"     peak {len(uniq)}: P {r.period[j]:.6f}  SNR {r.depth_snr[j]:.1f}  depth {r.depth[j] * 1e6:.0f}")
        if len(uniq) >= 5:
            break
    return r.period[i], r.transit_time[i], r.duration[i]


bls_window(A, "original data only (TESS-SPOC)")
Pb, Tb, Db = bls_window(ALL, "all data (TESS-SPOC + TESSCut new sectors)")


# per-range depth at original vs refit ephemeris
def depth_at(L, P, T, Dd, m):
    if m.sum() < 50:
        return None
    bls = BoxLeastSquares(L.time[m], L.flux[m], L.flux_err[m])
    ph = ((L.time[m] - T + 0.5 * P) % P) - 0.5 * P
    if not (np.abs(ph) < Dd / 2).any():
        return None
    st_ = bls.compute_stats(P, Dd, T)
    return st_["depth"][0] * 1e6, st_["depth"][1] * 1e6


print("\nper time range: depth (ppm) at original ephemeris | at all-data best ephemeris")
for lab, lo, hi in (("S1-13", 0, 14), ("S27-39", 27, 40), ("S61-69", 61, 70), ("S87-98", 87, 99)):
    m = (ALL.sector >= lo) & (ALL.sector < hi)
    a = depth_at(ALL, P0, T00, D, m)
    b = depth_at(ALL, Pb, Tb, Db, m)
    f = lambda x: "  -  " if x is None else f"{x[0]:6.0f} +- {x[1]:4.0f}"
    print(f"  {lab:7s} {f(a)} | {f(b)}")
