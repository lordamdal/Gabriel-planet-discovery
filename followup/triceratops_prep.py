"""Prepare TRICERATOPS input from TESS-SPOC light curves (runs in the main environment).

usage: python triceratops_prep.py TIC PERIOD T0_BTJD DURATION_H OUT.npz [SECTORS] [BIN_MIN]

Reads the cached TESS-SPOC FFI light curves of the star (PDCSAP flux, quality == 0),
detrends each sector with a biweight (0.75 d window, in-transit points masked), folds at the
given ephemeris and bins to BIN_MIN minutes (default 10) within +-0.3 d of mid-transit.
Also stores each sector's photometric aperture (pixels with bit 2 set in the APERTURE
extension, in the same CCD column/row frame TRICERATOPS uses: 1CRV4P/2CRV4P + index).
SECTORS: comma list, default all cached sectors.
"""
import json
import sys
from pathlib import Path

import numpy as np
from astropy.io import fits

from planet_agent.config import default_home
from planet_agent.data import LightCurveData
from planet_agent.detrend import flatten

tic, P, T0, DUR_H, out = int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), Path(sys.argv[5])
want = {int(x) for x in sys.argv[6].split(",")} if len(sys.argv) > 6 and sys.argv[6] else None
BIN = (float(sys.argv[7]) if len(sys.argv) > 7 else 10.0) / 1440.0
dur = DUR_H / 24
files = sorted((default_home() / "cache" / "mast" / "tess-spoc").glob(f"hlsp_tess-spoc_tess_phot_{tic:016d}-s*_lc.fits"))

ph_all, f_all, secs, cad, aps, prov = [], [], [], [], [], []
for fn in files:
    with fits.open(fn) as h:
        sec = int(h[0].header["SECTOR"])
        if want and sec not in want:
            continue
        d = h[1].data
        t, f, q = np.asarray(d["TIME"], float), np.asarray(d["PDCSAP_FLUX"], float), np.asarray(d["QUALITY"])
        ok = np.isfinite(t) & np.isfinite(f) & (q == 0)
        t, f = t[ok], f[ok] / np.nanmedian(f[ok])
        cadence_s = round(float(np.median(np.diff(t))) * 86400)
        ap = h[2].data
        c0, r0 = int(h[2].header["CRVAL1P"]), int(h[2].header["CRVAL2P"])
        rows, cols = np.nonzero(ap & 2)
        pix = np.c_[c0 + cols, r0 + rows]
    phase = (t - T0 + 0.5 * P) % P - 0.5 * P
    intr = np.abs(phase) < 0.75 * dur
    lc = LightCurveData(f"TIC {tic}", t, f, np.full(len(t), 1e-3), np.full(len(t), sec))
    fl, _, _ = flatten(lc, window_days=0.75, mask=intr)
    good = np.isfinite(fl.flux)
    ph_all.append(phase[good]); f_all.append(fl.flux[good])
    secs.append(sec); cad.append(cadence_s); aps.append(pix.tolist())
    prov.append({"sector": sec, "file": fn.name, "cadence_s": cadence_s, "n_points": int(good.sum()),
                 "aperture_pixels": int(len(pix))})

ph, fl = np.concatenate(ph_all), np.concatenate(f_all)
edges = np.arange(-0.3, 0.3 + BIN / 2, BIN)
idx = np.digitize(ph, edges) - 1
keep = (idx >= 0) & (idx < len(edges) - 1)
bt, bf, bn = [], [], []
for k in range(len(edges) - 1):
    m = keep & (idx == k)
    if m.sum() >= 5:
        bt.append(0.5 * (edges[k] + edges[k + 1])); bf.append(np.median(fl[m])); bn.append(int(m.sum()))
bt, bf = np.array(bt), np.array(bf)
oot = np.abs(bt) > 0.75 * dur
bf = bf / np.median(bf[oot])
err = float(np.std(bf[oot]))
intr = np.abs(bt) < 0.4 * dur
depth = float(1 - np.mean(bf[intr]))
np.savez(out, time=bt, flux=bf, n=np.array(bn))
meta = {"tic": tic, "period": P, "t0": T0, "duration_h": DUR_H, "bin_min": BIN * 1440, "flux_err": err,
        "depth_central": depth, "sectors": secs, "cadences_s": sorted(set(cad)), "apertures": aps, "files": prov}
out.with_suffix(".json").write_text(json.dumps(meta, indent=1))
print(f"{len(secs)} sectors {secs}; cadences {sorted(set(cad))} s; {len(bt)} bins of {BIN * 1440:.0f} min; "
      f"out-of-transit scatter {err * 1e6:.0f} ppm; central depth {depth * 1e6:.0f} ppm")
