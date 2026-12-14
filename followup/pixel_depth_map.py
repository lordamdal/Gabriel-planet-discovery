"""Which star dims? Per-pixel transit depths from TESSCut FFI cutouts, with errors from the data.

usage: python pixel_depth_map.py candidate.json [outdir] [n_null]

The first centroid test (tesscut_centroid.py) used per-pixel errors from point-to-point scatter;
those were too small (chi2/dof 4.7), so its position fit followed pixel systematics. Here every
error comes from the same measurement repeated at random phases (fake transits), which carries
red noise, scattered light and pointing jitter with it.

For each sector and pixel: per transit, mean of out-of-transit frames on both sides minus mean
of in-transit frames; averaged over the sector's transits. Each sector's map is divided by the
target's out-of-transit flux (sum of the 3x3 pixels at the TIC position), so maps from different
sectors have the same units: fraction of the target's flux lost.

Then, on a common sky grid (arcsec from the TIC position):
  1. Map of the lost flux, and the same map at n_null random phases -> per-cell significance.
  2. For each candidate source (the target and every Gaia star within 60"), the amplitude of a
     PSF centred there (linear fit of all sectors' pixels), and the same at the random phases.
     The real source gives the most significant amplitude; a source that is not dimming gives a
     smaller amplitude and a worse fit.
  3. Fractional depth in the central pixel vs. the ring around it, split by direction: a dip on a
     neighbour 1-2 pixels away makes the pixels on its side deeper in relative terms.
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
N_NULL = int(sys.argv[3]) if len(sys.argv) > 3 else 60
out.mkdir(parents=True, exist_ok=True)
sig, star = cand["signal"], cand["star"]
P, T0, DUR = float(sig["period"]), float(sig["t0"]), float(sig["duration"])
RA0, DEC0 = float(star["ra"]), float(star["dec"])
target = cand["target"]
COS = np.cos(np.radians(DEC0))
PSF_SIGMA = 14.0       # arcsec, fitted on the out-of-transit images in tesscut_centroid.py
R_FIT = 70.0
CUT = 11
tag = target.replace(" ", "")

cache = default_home() / "cache" / "tesscut"
cache.mkdir(parents=True, exist_ok=True)
# Cutouts already on disk (from tesscut_centroid.py) are read directly: the MAST TESSCut search
# can time out for an hour.
cached = sorted(cache.rglob(f"tess-s*_{RA0:.6f}_{DEC0:.6f}_{CUT}x{CUT}_astrocut.fits"))
tpfs = []
if cached:
    for f in cached:
        try:
            tpfs.append(lk.read(str(f)))
        except Exception as e:  # noqa: BLE001
            print("  could not read", f.name, e, flush=True)
    sr = cached
else:
    for attempt in range(5):
        try:
            sr = lk.search_tesscut(target)
            break
        except Exception as e:  # noqa: BLE001
            print("search_tesscut failed:", e, flush=True)
    else:
        sys.exit("TESSCut search failed")
    for i in range(len(sr)):
        for attempt in range(4):
            try:
                tpfs.append(sr[i].download(cutout_size=CUT, download_dir=str(cache)))
                break
            except Exception as e:  # noqa: BLE001
                print(f"  row {i} attempt {attempt}: {str(e)[:120]}", flush=True)
print(f"{len(tpfs)} of {len(sr)} cutouts", flush=True)

# ---------- per-sector arrays, computed once
SECT = []
for tpf in tpfs:
    q = tpf.quality == 0
    t = tpf.time.value[q]
    f = np.asarray(tpf.flux.value[q], float)
    good = np.isfinite(t) & np.all(np.isfinite(f.reshape(len(t), -1)), axis=1)
    t, f = t[good], f[good]
    if len(t) < 100:
        continue
    rows, cols = np.indices(f.shape[1:])
    sky = tpf.wcs.pixel_to_world(cols.ravel(), rows.ravel())
    dx = ((sky.ra.deg - RA0 + 540) % 360 - 180) * COS * 3600
    dy = (sky.dec.deg - DEC0) * 3600
    r = np.hypot(dx, dy)
    c = int(np.argmin(r))
    cy, cx = np.unravel_index(c, f.shape[1:])
    box = f[:, max(cy - 1, 0):cy + 2, max(cx - 1, 0):cx + 2].sum(axis=(1, 2))
    norm = float(np.median(box))
    if not np.isfinite(norm) or norm <= 0:
        continue
    SECT.append({"sector": tpf.sector, "t": t, "f": f.reshape(len(t), -1), "dx": dx, "dy": dy,
                 "norm": norm, "centre": c, "oot": np.median(f, axis=0).ravel()})
print(f"{len(SECT)} sectors usable", flush=True)


def sector_diff(S, t0):
    """Lost flux per pixel (fraction of target flux) averaged over this sector's transits, or None."""
    t, f = S["t"], S["f"]
    ep = np.round((t - t0) / P)
    ph = t - t0 - ep * P
    ds = []
    for e in np.unique(ep[np.abs(ph) < DUR / 2]):
        m = ep == e
        inn = m & (np.abs(ph) < DUR / 2)
        oot = m & (np.abs(ph) > DUR) & (np.abs(ph) < 3 * DUR)
        if inn.sum() < 2 or oot.sum() < 4 or not ((ph[oot] < 0).any() and (ph[oot] > 0).any()):
            continue
        ds.append(f[oot].mean(0) - f[inn].mean(0))
    if not ds:
        return None, 0
    return np.mean(ds, axis=0) / S["norm"], len(ds)


def psf(dx, dy, x0, y0):
    return np.exp(-((dx - x0) ** 2 + (dy - y0) ** 2) / (2 * PSF_SIGMA ** 2))


def all_diffs(t0):
    return [sector_diff(S, t0) for S in SECT]


def amplitudes(diffs, positions):
    """PSF amplitude at each position: least squares over all sectors' pixels within R_FIT,
    with a free constant per sector. Returns array (n_pos,)."""
    out_a = np.zeros(len(positions))
    for k, (x0, y0) in enumerate(positions):
        num = den = 0.0
        for S, (d, n) in zip(SECT, diffs):
            if d is None:
                continue
            m = np.hypot(S["dx"], S["dy"]) < R_FIT
            p = psf(S["dx"][m], S["dy"][m], x0, y0)
            p = p - p.mean()               # free constant per sector
            y = d[m] - d[m].mean()
            w = n                           # sectors with more transits weigh more
            num += w * (p * y).sum()
            den += w * (p * p).sum()
        out_a[k] = num / den if den > 0 else np.nan
    return out_a


def ring_stats(diffs):
    """Weighted mean fractional depth: centre pixel, and ring pixels (15-45") in 4 sky quadrants."""
    acc = {k: [0.0, 0.0] for k in ("centre", "N", "E", "S", "W")}
    for S, (d, n) in zip(SECT, diffs):
        if d is None:
            continue
        frac = d * S["norm"] / np.maximum(S["oot"], 1.0)   # depth relative to each pixel's own flux
        r = np.hypot(S["dx"], S["dy"])
        ang = np.degrees(np.arctan2(S["dx"], S["dy"])) % 360   # 0 = North, 90 = East
        sel = {"centre": np.arange(len(r)) == S["centre"]}
        ring = (r > 15) & (r < 45)
        sel["N"] = ring & ((ang < 45) | (ang >= 315))
        sel["E"] = ring & (ang >= 45) & (ang < 135)
        sel["S"] = ring & (ang >= 135) & (ang < 225)
        sel["W"] = ring & (ang >= 225) & (ang < 315)
        for k, m in sel.items():
            if m.any():
                acc[k][0] += n * frac[m].mean()
                acc[k][1] += n
    return {k: (v[0] / v[1] if v[1] else np.nan) for k, v in acc.items()}


# ---------- candidate source positions
sources = [{"name": "target (TIC)", "G": None, "dx": 0.0, "dy": 0.0}]
try:
    from astroquery.gaia import Gaia
    Gaia.ROW_LIMIT = 200
    tab = Gaia.cone_search_async(SkyCoord(RA0 * u.deg, DEC0 * u.deg), radius=60 * u.arcsec,
                                 columns=["source_id", "ra", "dec", "phot_g_mean_mag"]).get_results()
    for rr in tab:
        nx = ((float(rr["ra"]) - RA0 + 540) % 360 - 180) * COS * 3600
        ny = (float(rr["dec"]) - DEC0) * 3600
        if np.hypot(nx, ny) < 2:
            continue                         # the target itself
        sources.append({"name": f"Gaia DR3 {rr['source_id']}", "G": round(float(rr["phot_g_mean_mag"]), 2),
                        "dx": round(nx, 1), "dy": round(ny, 1)})
except Exception as e:  # noqa: BLE001
    print("Gaia query failed:", e, flush=True)
pos = [(s["dx"], s["dy"]) for s in sources]

# ---------- real and null
real = all_diffs(T0)
A_real = amplitudes(real, pos)
R_real = ring_stats(real)
rng = np.random.default_rng(7)
shifts = rng.uniform(0.1, 0.9, N_NULL) * P
A_null, R_null = [], []
for i, sh in enumerate(shifts):
    nd = all_diffs(T0 + sh)
    A_null.append(amplitudes(nd, pos))
    R_null.append(ring_stats(nd))
    if (i + 1) % 10 == 0:
        print(f"  null {i + 1}/{N_NULL}", flush=True)
A_null = np.array(A_null)
mu, sd = np.nanmean(A_null, 0), np.nanstd(A_null, 0)

print(f"\nPSF amplitude (fraction of target flux lost, PSF-peak units) at each candidate source;"
      f" significance vs {N_NULL} random phases:")
res_src = []
for s, a, m_, s_ in zip(sources, A_real, mu, sd):
    z = (a - m_) / s_
    rank = float(np.mean(A_null[:, sources.index(s)] >= a))
    s.update({"amplitude": float(a), "null_mean": float(m_), "null_std": float(s_), "z": float(z),
              "sep": round(float(np.hypot(s["dx"], s["dy"])), 1), "null_fraction_ge": rank})
    res_src.append(s)
    print(f"  {s['name']:32s} G={s['G'] if s['G'] is not None else '  -  '}  sep {s['sep']:5.1f}\"  "
          f"amp {a * 1e6:8.1f} ppm  z {z:5.2f}  null>=obs {rank:.3f}", flush=True)

print("\nFractional depth relative to each pixel's own flux (ppm): real vs random phases")
ring = {}
for k in ("centre", "N", "E", "S", "W"):
    nv = np.array([r[k] for r in R_null])
    ring[k] = {"real_ppm": R_real[k] * 1e6, "null_mean_ppm": float(np.nanmean(nv) * 1e6),
               "null_std_ppm": float(np.nanstd(nv) * 1e6)}
    print(f"  {k:6s} {R_real[k] * 1e6:8.1f}   null {np.nanmean(nv) * 1e6:7.1f} +- {np.nanstd(nv) * 1e6:6.1f}", flush=True)

# ---------- stacked sky map (for the plot)
edges = np.arange(-77, 77.1, 14.0)
ctr = 0.5 * (edges[1:] + edges[:-1])


def sky_map(diffs):
    s = np.zeros((len(ctr), len(ctr)))
    w = np.zeros_like(s)
    for S, (d, n) in zip(SECT, diffs):
        if d is None:
            continue
        ix = np.digitize(S["dx"], edges) - 1
        iy = np.digitize(S["dy"], edges) - 1
        ok = (ix >= 0) & (ix < len(ctr)) & (iy >= 0) & (iy < len(ctr))
        np.add.at(s, (iy[ok], ix[ok]), n * d[ok])
        np.add.at(w, (iy[ok], ix[ok]), n)
    return np.where(w > 0, s / np.maximum(w, 1e-9), np.nan)


M_real = sky_map(real)
M_null = np.array([sky_map(all_diffs(T0 + sh)) for sh in shifts[:min(N_NULL, 40)]])
Z = (M_real - np.nanmean(M_null, 0)) / np.nanstd(M_null, 0)

res = {"target": target, "period": P, "t0": T0, "duration_d": DUR, "n_sectors": len(SECT),
       "n_null": N_NULL, "psf_sigma_arcsec": PSF_SIGMA, "sources": res_src, "ring": ring}
fn = out / f"pixeldepth_{tag}.json"
fn.write_text(json.dumps(res, indent=1, default=float))
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(12, 5.2))
    ext = [edges[0], edges[-1], edges[0], edges[-1]]
    im = ax[0].imshow(Z, origin="lower", extent=ext, cmap="RdBu_r", vmin=-5, vmax=5)
    plt.colorbar(im, ax=ax[0], label="lost flux, sigma vs random phases")
    for s in res_src:
        mk = "*" if s["name"].startswith("target") else "o"
        ax[0].plot(s["dx"], s["dy"], mk, mfc="none" if mk == "o" else "k", mec="k", ms=12 if mk == "*" else 8)
        if s["G"] is not None:
            ax[0].annotate(f"G{s['G']:.1f}", (s["dx"], s["dy"]), xytext=(4, 4), textcoords="offset points", fontsize=8)
    ax[0].set(xlabel="East offset (arcsec)", ylabel="North offset (arcsec)", title=f"{target}: where the flux is lost")
    ax[0].invert_xaxis()
    zs = [s["z"] for s in res_src]
    labels = ["target" if s["name"].startswith("target") else f"G{s['G']:.1f} @{s['sep']:.0f}\"" for s in res_src]
    ax[1].barh(range(len(zs)), zs, color=["k" if l == "target" else "0.6" for l in labels])
    ax[1].set_yticks(range(len(zs)), labels)
    ax[1].axvline(0, color="k", lw=0.8)
    ax[1].set(xlabel="PSF amplitude significance (vs random phases)", title="If the dip were on this star")
    fig.tight_layout()
    fig.savefig(out / f"pixeldepth_{tag}.png", dpi=110)
except Exception as e:  # noqa: BLE001
    print("plot failed:", e)
print("wrote", fn, flush=True)
