"""Independent consistency checks for a marginal signal at a fixed ephemeris.

usage: python deepcheck.py candidate.json [outdir]

1. Split the data into independent observing seasons (gaps > 100 d); measure depth and SNR
   in each with empirical (red-noise-aware) errors. A real transit appears in every season
   with consistent depth (SNR scaling ~ sqrt(N_transits)).
2. Repeat on SAP flux (no PDC correction): a PDC artefact disappears, a real dip stays.
3. Depth at random phases (same box) gives the empirical false-alarm distribution: how
   often noise alone reaches the observed depth in this light curve.
Writes a PNG with per-season folds.
"""
import json
import sys
from pathlib import Path

import numpy as np

from planet_agent.config import SearchConfig
from planet_agent.data import fetch_lightcurve
from planet_agent.detrend import clean, flatten
from planet_agent.vetting import red_noise_beta

c = json.load(open(sys.argv[1]))
out = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
s = c["signal"]
P, t0, dur, depth = s["period"], s["t0"], s["duration"], s["depth"]
target = c["target"]
prov = c.get("data_provenance") or []
author = (prov[0].get("author") if prov else None) or "SPOC"
exptime = 120 if author == "SPOC" else None
cfg = SearchConfig()


def phase(t):
    return ((t - t0 + 0.5 * P) % P) - 0.5 * P


def box_depth(lc, shift=0.0):
    ph = ((lc.time - (t0 + shift) + 0.5 * P) % P) - 0.5 * P
    inn = np.abs(ph) < dur / 2
    near = (np.abs(ph) > dur) & (np.abs(ph) < 3 * dur)
    if inn.sum() < 5 or near.sum() < 5:
        return np.nan, np.nan, 0
    w_i, w_o = 1 / lc.flux_err[inn] ** 2, 1 / lc.flux_err[near] ** 2
    fi = np.sum(w_i * lc.flux[inn]) / w_i.sum()
    fo = np.sum(w_o * lc.flux[near]) / w_o.sum()
    err = np.hypot(1 / np.sqrt(w_i.sum()), 1 / np.sqrt(w_o.sum()))
    ntr = len(np.unique(np.round((lc.time[inn] - t0) / P)))
    return fo - fi, err, ntr


def sub(lc, m):
    from planet_agent.data import LightCurveData
    return LightCurveData(lc.target, lc.time[m], lc.flux[m], lc.flux_err[m], lc.sector[m],
                          provenance=lc.provenance, meta=lc.meta)


results = {"target": target, "signal_id": c["signal_id"], "period": P, "depth_ppm": depth * 1e6}
for col in ("pdcsap_flux", "sap_flux"):
    raw = fetch_lightcurve(target, cfg.cache_dir, author=author, exptime=exptime, flux_column=col)
    cl, _ = clean(raw)
    fl, _, _ = flatten(cl, window_days=cfg.detrend_window_days)
    beta = red_noise_beta(fl, dur, P, t0)
    d, e, n = box_depth(fl)
    res = {"all": {"depth_ppm": d * 1e6, "snr_beta": d / (e * beta), "n_transits": n}, "beta": beta}
    # seasons: split at gaps > 100 d
    t = fl.time
    cuts = np.flatnonzero(np.diff(t) > 100)
    edges = [t[0] - 1] + [t[i] + 1e-6 for i in cuts] + [t[-1] + 1]
    seasons = []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (t > a) & (t <= b)
        ss = sub(fl, m)
        bb = red_noise_beta(ss, dur, P, t0)
        d2, e2, n2 = box_depth(ss)
        secs = sorted(set(int(x) for x in ss.sector))
        seasons.append({"sectors": f"{secs[0]}-{secs[-1]}", "n_transits": n2, "depth_ppm": d2 * 1e6,
                        "err_ppm": e2 * bb * 1e6, "snr_beta": d2 / (e2 * bb) if e2 else np.nan})
    res["seasons"] = seasons
    # empirical false-alarm: same box at 400 random phases away from the transit
    rng = np.random.default_rng(1)
    shifts = rng.uniform(3 * dur, P - 3 * dur, 400)
    null = np.array([box_depth(fl, sh)[0] for sh in shifts])
    null = null[np.isfinite(null)]
    res["null_depths_ppm"] = {"median": float(np.median(null) * 1e6), "std": float(np.std(null) * 1e6),
                              "max": float(null.max() * 1e6),
                              "fraction_at_or_above_observed": float(np.mean(null >= d))}
    results[col] = res
    if col == "pdcsap_flux":
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(1, len(seasons) + 1, figsize=(4 * (len(seasons) + 1), 3.2), sharey=True)
        segs = [(t > a) & (t <= b) for a, b in zip(edges[:-1], edges[1:])]
        for ax, m, lab in zip(axes, [np.ones_like(t, bool)] + segs, ["all"] + [x["sectors"] for x in seasons]):
            ph = phase(t[m]) * 24
            k = np.abs(ph) < 4 * dur * 24
            bins = np.linspace(-4 * dur * 24, 4 * dur * 24, 33)
            idx = np.digitize(ph[k], bins)
            yb = [np.median(fl.flux[m][k][idx == i]) for i in range(1, len(bins))]
            ax.plot(0.5 * (bins[1:] + bins[:-1]), (np.array(yb) - 1) * 1e6, "o-", ms=3)
            ax.axhline(-depth * 1e6, ls="--", c="r", lw=0.8)
            ax.axvspan(-dur * 12, dur * 12, color="0.9")
            ax.set_title(f"{lab}"); ax.set_xlabel("hours")
        axes[0].set_ylabel("ppm")
        fig.suptitle(f"{target} {c['signal_id']} P={P:.5f} d: fold by season (PDCSAP)")
        fig.tight_layout()
        fig.savefig(out / f"deepcheck_{target.replace(' ', '')}_{c['signal_id']}.png", dpi=90)

print(json.dumps(results, indent=1, default=lambda x: round(float(x), 3)))
