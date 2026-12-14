"""Where on the sky does the dip come from? Multi-sector difference-image fit on TESSCut FFI cutouts.

usage: python tesscut_centroid.py candidate.json [outdir]

For every sector: per-pixel flux from an 11x11 TESSCut cutout; for each transit, the mean of
nearby out-of-transit frames minus the mean of in-transit frames (local differencing removes
slow trends and background). Transits are averaged per sector, giving a difference image with
per-pixel errors from the pixel's own scatter. Every pixel is placed on a common sky grid
(arcsec from the TIC position) with the cutout WCS, so sectors with different roll angles
combine. A Gaussian PSF (width fitted on the out-of-transit images) with a free sky position,
and a free amplitude and background per sector, is fitted on a grid of positions: chi2 map,
best position, 1-sigma region, and delta-chi2 at the target and at each Gaia neighbour.

Null test: the same fit at random phases (fake epochs) gives the scatter of best positions when
there is no signal.
"""
import json
import sys
import warnings
from pathlib import Path

from planet_agent.config import default_home

import numpy as np

warnings.filterwarnings("ignore")
import astropy.units as u
import lightkurve as lk
from astropy.coordinates import SkyCoord

cand = json.load(open(sys.argv[1]))
out = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
out.mkdir(parents=True, exist_ok=True)
sig, star = cand["signal"], cand["star"]
P, T0, DUR = float(sig["period"]), float(sig["t0"]), float(sig["duration"])
RA0, DEC0 = float(star["ra"]), float(star["dec"])
target = cand["target"]
COS = np.cos(np.radians(DEC0))
R_MAX = 75.0           # arcsec: pixels used in the fit (about 3.5 TESS pixels)
CUT = 11

# ---------- data
cache = default_home() / "cache" / "tesscut"
cache.mkdir(parents=True, exist_ok=True)
sr = lk.search_tesscut(target)
print(f"{len(sr)} TESSCut sectors", flush=True)
tpfs = []
for i in range(len(sr)):
    for attempt in range(3):
        try:
            tpfs.append(sr[i].download(cutout_size=CUT, download_dir=str(cache)))
            break
        except Exception as e:  # noqa: BLE001
            print(f"  sector row {i} attempt {attempt}: {e}", flush=True)
print(f"{len(tpfs)} cutouts downloaded", flush=True)


def sector_images(tpf, t0_shift=0.0):
    """Difference image (oot - in), its error, the oot image, and sky offsets of each pixel."""
    q = (tpf.quality == 0)
    t = tpf.time.value[q]
    f = np.asarray(tpf.flux.value[q], float)
    ok = np.isfinite(t) & np.all(np.isfinite(f.reshape(len(t), -1)), axis=1)
    t, f = t[ok], f[ok]
    if len(t) < 50:
        return None
    dt = np.median(np.diff(t))
    # point-to-point noise per pixel (robust)
    sig_pt = 1.4826 * np.median(np.abs(np.diff(f, axis=0) - np.median(np.diff(f, axis=0), axis=0)), axis=0) / np.sqrt(2)
    t0 = T0 + t0_shift
    ep = np.round((t - t0) / P)
    ph = t - t0 - ep * P
    diffs, ws = [], []
    for e in np.unique(ep[np.abs(ph) < DUR / 2]):
        m = ep == e
        inn = m & (np.abs(ph) < DUR / 2)
        oot = m & (np.abs(ph) > DUR) & (np.abs(ph) < 3 * DUR)
        if inn.sum() < 2 or oot.sum() < 4:
            continue
        # gaps: require oot on both sides
        if not ((ph[oot] < 0).any() and (ph[oot] > 0).any()):
            continue
        d = f[oot].mean(0) - f[inn].mean(0)
        var = sig_pt ** 2 * (1 / inn.sum() + 1 / oot.sum())
        diffs.append(d)
        ws.append(1 / var)
    if not diffs:
        return None
    diffs, ws = np.array(diffs), np.array(ws)
    D = (diffs * ws).sum(0) / ws.sum(0)
    E = 1 / np.sqrt(ws.sum(0))
    O = np.median(f, axis=0)
    rows, cols = np.indices(O.shape)
    sky = tpf.wcs.pixel_to_world(cols.ravel(), rows.ravel())
    dx = ((sky.ra.deg - RA0 + 540) % 360 - 180) * COS * 3600
    dy = (sky.dec.deg - DEC0) * 3600
    return {"D": D.ravel(), "E": E.ravel(), "O": O.ravel(), "dx": dx, "dy": dy,
            "n_tr": len(diffs), "sector": tpf.sector, "cadence_s": round(dt * 86400)}


def psf(dx, dy, x0, y0, s):
    return np.exp(-((dx - x0) ** 2 + (dy - y0) ** 2) / (2 * s * s))


def fit_sector_lin(img, err, prof):
    """Best amplitude and background for a fixed profile (weighted linear LSQ); returns chi2, amp."""
    w = 1 / err ** 2
    A = np.vstack([prof, np.ones_like(prof)]).T
    Aw = A * w[:, None]
    coef = np.linalg.lstsq(Aw.T @ A, Aw.T @ img, rcond=None)[0]
    r = img - A @ coef
    return float((r * r * w).sum()), coef


def chi2_map(secs, s, grid):
    X, Y = np.meshgrid(grid, grid)
    C = np.zeros_like(X)
    for j in range(X.shape[0]):
        for k in range(X.shape[1]):
            tot = 0.0
            for d in secs:
                m = d["sel"]
                tot += fit_sector_lin(d["D"][m], d["E"][m], psf(d["dx"][m], d["dy"][m], X[j, k], Y[j, k], s))[0]
            C[j, k] = tot
    return X, Y, C


def chi2_at(secs, s, x0, y0):
    tot, amps = 0.0, []
    for d in secs:
        m = d["sel"]
        c, coef = fit_sector_lin(d["D"][m], d["E"][m], psf(d["dx"][m], d["dy"][m], x0, y0, s))
        tot += c
        amps.append(coef[0])
    return tot, amps


def prepare(shift=0.0):
    secs = []
    for tpf in tpfs:
        d = sector_images(tpf, shift)
        if d is None:
            continue
        d["sel"] = (np.hypot(d["dx"], d["dy"]) < R_MAX) & np.isfinite(d["D"]) & (d["E"] > 0)
        secs.append(d)
    return secs


secs = prepare()
print(f"{len(secs)} sectors with usable transits: " +
      ", ".join(f"s{d['sector']}({d['n_tr']}tr,{d['cadence_s']}s)" for d in secs), flush=True)

# ---------- PSF width from the out-of-transit images (target dominates: 97% of flux in 42")
best_s, best_c = None, np.inf
for s in np.arange(8.0, 30.1, 1.0):
    c = 0.0
    for d in secs:
        m = d["sel"]
        c += fit_sector_lin(d["O"][m], np.sqrt(np.abs(d["O"][m]) + 10.0), psf(d["dx"][m], d["dy"][m], 0, 0, s))[0]
    if c < best_c:
        best_s, best_c = s, c
S = float(best_s)
# where does the out-of-transit light peak? (checks the WCS/method: should be ~0,0)
g = np.arange(-30, 30.1, 2.0)
Xo, Yo = np.meshgrid(g, g)
Co = np.zeros_like(Xo)
for j in range(Xo.shape[0]):
    for k in range(Xo.shape[1]):
        Co[j, k] = sum(fit_sector_lin(d["O"][d["sel"]], np.sqrt(np.abs(d["O"][d["sel"]]) + 10.0),
                                      psf(d["dx"][d["sel"]], d["dy"][d["sel"]], Xo[j, k], Yo[j, k], S))[0]
                       for d in secs)
jo = np.unravel_index(np.argmin(Co), Co.shape)
oot_pos = (float(Xo[jo]), float(Yo[jo]))
print(f"PSF sigma {S:.0f} arcsec; out-of-transit light centred at {oot_pos} arcsec from TIC position", flush=True)

# ---------- difference-image fit
grid = np.arange(-60, 60.1, 1.5)
X, Y, C = chi2_map(secs, S, grid)
j = np.unravel_index(np.argmin(C), C.shape)
bx, by, cmin = float(X[j]), float(Y[j]), float(C[j])
in1 = C - cmin <= 2.30
r1 = float(np.max(np.hypot(X[in1] - bx, Y[in1] - by))) if in1.any() else None
c_t, amps_t = chi2_at(secs, S, 0.0, 0.0)
n_pix = int(sum(d["sel"].sum() for d in secs))
dof = n_pix - 2 * len(secs) - 2
print(f"best source position: dx={bx:+.1f}\" dy={by:+.1f}\" (offset {np.hypot(bx, by):.1f}\"), "
      f"1-sigma radius ~{r1}\"; delta-chi2 at target {c_t - cmin:.2f}; chi2_min/dof {cmin:.0f}/{dof}", flush=True)
amp_sum = float(np.sum(amps_t))
print(f"difference-image amplitude at target, summed over sectors: {amp_sum:.1f} (positive = dimming)", flush=True)

# ---------- Gaia neighbours
neigh = []
try:
    from astroquery.gaia import Gaia
    Gaia.ROW_LIMIT = 200
    tab = Gaia.cone_search_async(SkyCoord(RA0 * u.deg, DEC0 * u.deg), radius=60 * u.arcsec,
                                 columns=["source_id", "ra", "dec", "phot_g_mean_mag"]).get_results()
    for r in tab:
        nx = ((float(r["ra"]) - RA0 + 540) % 360 - 180) * COS * 3600
        ny = (float(r["dec"]) - DEC0) * 3600
        c_n, _ = chi2_at(secs, S, nx, ny)
        neigh.append({"source_id": str(r["source_id"]), "G": round(float(r["phot_g_mean_mag"]), 2),
                      "dx": round(nx, 1), "dy": round(ny, 1), "sep": round(float(np.hypot(nx, ny)), 1),
                      "delta_chi2": round(c_n - cmin, 2)})
    neigh.sort(key=lambda n: n["sep"])
except Exception as e:  # noqa: BLE001
    print("Gaia query failed:", e)
for n in neigh:
    print(f"  Gaia {n['source_id']} G={n['G']:5.2f} sep {n['sep']:5.1f}\"  delta-chi2 {n['delta_chi2']:8.2f}", flush=True)

# ---------- null: same fit at random phases
rng = np.random.default_rng(1)
null = []
for shift in rng.uniform(0.15, 0.85, 30) * P:
    ns = prepare(shift)
    if not ns:
        continue
    gn = np.arange(-60, 60.1, 4.0)
    Xn, Yn, Cn = chi2_map(ns, S, gn)
    jn = np.unravel_index(np.argmin(Cn), Cn.shape)
    c0, _ = chi2_at(ns, S, 0.0, 0.0)
    null.append({"dx": float(Xn[jn]), "dy": float(Yn[jn]), "dchi2_best_vs_target": float(c0 - Cn[jn]),
                 "amp_at_target": float(np.sum(chi2_at(ns, S, 0.0, 0.0)[1]))})
na = np.array([n["amp_at_target"] for n in null])
print(f"null (30 random phases): amplitude at target mean {na.mean():.1f} std {na.std():.1f}; "
      f"observed {amp_sum:.1f} -> {(amp_sum - na.mean()) / na.std():.1f} sigma", flush=True)

res = {"target": target, "period": P, "t0": T0, "duration_d": DUR, "psf_sigma_arcsec": S,
       "oot_light_centre_arcsec": oot_pos,
       "sectors": [{"sector": d["sector"], "n_transits": d["n_tr"], "cadence_s": d["cadence_s"]} for d in secs],
       "best_offset_arcsec": [bx, by], "best_offset_total_arcsec": float(np.hypot(bx, by)),
       "one_sigma_radius_arcsec": r1, "delta_chi2_at_target": c_t - cmin, "chi2_min": cmin, "dof": dof,
       "amplitude_at_target": amp_sum, "null": null, "gaia": neigh}
fn = out / f"centroid_{target.replace(' ', '')}.json"
fn.write_text(json.dumps(res, indent=1))

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(11, 5))
    im = ax[0].contourf(X, Y, np.minimum(C - cmin, 60), 30, cmap="viridis_r")
    ax[0].contour(X, Y, C - cmin, [2.3, 6.18, 11.8], colors="w", linewidths=1)
    plt.colorbar(im, ax=ax[0], label="delta chi2 (capped at 60)")
    ax[0].plot(0, 0, "r*", ms=14, label="target (TIC)")
    for n in neigh[1:]:
        ax[0].plot(n["dx"], n["dy"], "o", mfc="none", mec="orange", ms=8)
        ax[0].annotate(f"G{n['G']:.1f}", (n["dx"], n["dy"]), color="orange", fontsize=8)
    ax[0].plot(bx, by, "wx", ms=10, label="best fit")
    ax[0].set(xlabel="East offset (arcsec)", ylabel="North offset (arcsec)", title=f"{target}: transit source position")
    ax[0].invert_xaxis()
    ax[0].legend(loc="lower left", fontsize=8)
    ax[1].hist(na, bins=12, color="gray", label="random phases")
    ax[1].axvline(amp_sum, color="r", label="at transit")
    ax[1].set(xlabel="difference-image amplitude at target", title="null test")
    ax[1].legend()
    fig.tight_layout()
    fig.savefig(out / f"centroid_{target.replace(' ', '')}.png", dpi=110)
except Exception as e:  # noqa: BLE001
    print("plot failed:", e)
print("wrote", fn)
