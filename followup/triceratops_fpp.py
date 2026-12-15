"""Statistical validation with TRICERATOPS (Giacalone et al. 2021). Run in its own environment:
TRICERATOPS pins old numpy/scipy/astropy, so install it in a separate venv, not the main one.

usage: python triceratops_fpp.py PREP.npz N_RUNS [N_DRAWS]

PREP.npz/.json come from triceratops_prep.py. Uses the cached TESSCut cutouts in
$PLANET_AGENT_HOME/cache (any */tesscut/ folder) instead of searching MAST again, uses the
real TESS-SPOC apertures, and repeats calc_probs N_RUNS times (the FPP scatters from run to
run; report mean and spread). Without high-resolution imaging (no contrast curve) the result
cannot validate a planet by the usual standard (FPP < 0.015 and NFPP < 0.001 *with* imaging);
it says which scenarios the TESS data alone allow.
Writes PREP_triceratops.json next to the input.
"""
import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
import os  # noqa: E402

import lightkurve  # noqa: E402
import triceratops.triceratops as tr  # noqa: E402

prep = Path(sys.argv[1])
n_runs = int(sys.argv[2])
n_draws = int(sys.argv[3]) if len(sys.argv) > 3 else 1_000_000
d = np.load(prep)
meta = json.loads(prep.with_suffix(".json").read_text())
home = Path(os.environ.get("PLANET_AGENT_HOME", "planet-agent-data"))
cutouts = list(home.joinpath("cache").rglob("tess-s*_astrocut.fits"))


class _Local:
    def __init__(self, path):
        self.path = path

    def download_all(self, **kw):
        return [lightkurve.TessTargetPixelFile(str(self.path))]


def local_search_tesscut(target, sector):
    ra, dec = target.ra.deg, target.dec.deg
    for p in cutouts:
        if p.name.startswith(f"tess-s{int(sector):04d}-") and f"_{ra:.6f}_{dec:.6f}_" in p.name:
            return _Local(p)
    print(f"sector {sector}: no cached cutout, asking MAST", flush=True)
    try:
        return _orig_search(target=target, sector=sector)
    except Exception:
        # TRICERATOPS catches this and silently skips the sector; remember it so the aperture
        # list can be kept in step with target.pix_coords
        FAILED.add(int(sector))
        raise


FAILED: set = set()


_orig_search = lightkurve.search_tesscut
tr.lightkurve.search_tesscut = local_search_tesscut

# Pixel positions and aperture flux ratios barely change between sectors, and every sector
# costs a 12-34 MB cutout download. Use at most MAX_AP_SECTORS (env, default 4) sectors, spread
# over the data, for the field model; the light curve itself uses every sector.
max_ap = int(os.environ.get("MAX_AP_SECTORS", "4"))
idx = np.unique(np.linspace(0, len(meta["sectors"]) - 1, min(max_ap, len(meta["sectors"]))).round().astype(int))
ap_sectors = [meta["sectors"][i] for i in idx]
ap_pixels = [meta["apertures"][i] for i in idx]
print(f"field model from sectors {ap_sectors} (of {len(meta['sectors'])})", flush=True)
t0 = time.time()
target = tr.target(ID=meta["tic"], sectors=np.array(ap_sectors), search_radius=10)
stars = target.stars
near = stars[stars["sep (arcsec)"] < 60] if "sep (arcsec)" in stars else stars.head(10)
print(near[[c for c in ("ID", "Tmag", "ra", "dec", "sep (arcsec)", "PA (deg)") if c in near]].to_string(), flush=True)

# sanity check: the target sits inside (or next to) each sector's aperture
aps = [np.array(a) for a in ap_pixels]
if FAILED:
    print(f"cutout download failed for sectors {sorted(FAILED)}; left out of the field model", flush=True)
    keep = [i for i, sec in enumerate(ap_sectors) if sec not in FAILED]
    ap_sectors = [ap_sectors[i] for i in keep]
    aps = [aps[i] for i in keep]
if len(aps) != len(target.pix_coords):
    sys.exit(f"{len(aps)} apertures but {len(target.pix_coords)} sectors in the field model; stop.")
bad = []
for sec, ap, pc in zip(ap_sectors, aps, target.pix_coords):
    dist = np.min(np.hypot(ap[:, 0] - pc[0, 0], ap[:, 1] - pc[0, 1]))
    if dist > 1.0:
        print(f"sector {sec}: target at {pc[0]} is {dist:.1f} px from the aperture; frames disagree; "
              "sector left out", flush=True)
        bad.append(sec)
if bad:
    good = [i for i, sec in enumerate(ap_sectors) if sec not in bad]
    if not good:
        sys.exit("no sector where the aperture and the target line up; stop.")
    ap_sectors = [ap_sectors[i] for i in good]
    aps = [aps[i] for i in good]
    target = tr.target(ID=meta["tic"], sectors=np.array(ap_sectors), search_radius=10)
    for sec, ap, pc in zip(ap_sectors, aps, target.pix_coords):
        if np.min(np.hypot(ap[:, 0] - pc[0, 0], ap[:, 1] - pc[0, 1])) > 1.0:
            sys.exit(f"sector {sec} still disagrees after rebuilding; stop.")
print(f"apertures line up with the target in sectors {ap_sectors}", flush=True)

target.calc_depths(tdepth=meta["depth_central"], all_ap_pixels=aps)
cols = [c for c in ("ID", "Tmag", "sep (arcsec)", "fluxratio", "tdepth") if c in target.stars]
print(target.stars[cols].head(12).to_string(), flush=True)
possible = target.stars[target.stars["tdepth"] > 0]
print(f"stars that could produce the dip (implied eclipse depth <= 100%): {len(possible)}", flush=True)

fpp, nfpp, tables = [], [], []
for k in range(n_runs):
    target.calc_probs(time=d["time"], flux_0=d["flux"], flux_err_0=meta["flux_err"], P_orb=meta["period"],
                      exptime=meta["bin_min"] / 1440.0, N=n_draws, parallel=True, verbose=0)
    fpp.append(float(target.FPP)); nfpp.append(float(target.NFPP))
    tables.append(target.probs[["ID", "scenario", "prob"]].to_dict("records"))
    print(f"run {k + 1}/{n_runs}: FPP {target.FPP:.4g}  NFPP {target.NFPP:.4g}  ({time.time() - t0:.0f} s)", flush=True)

scen = {}
for tab in tables:
    for r in tab:
        scen.setdefault(f"{r['scenario']}|{r['ID']}", []).append(float(r["prob"]))
top = sorted(((k, float(np.mean(v))) for k, v in scen.items()), key=lambda x: -x[1])[:10]
res = {"input": str(prep), "triceratops": "1.1.0", "n_runs": n_runs, "n_draws": n_draws,
       "contrast_curve": None, "period": meta["period"], "depth_central": meta["depth_central"],
       "sectors": meta["sectors"], "field_model_sectors": ap_sectors, "field_model_sectors_dropped": bad, "cutout_failed": sorted(FAILED), "bin_min": meta["bin_min"], "flux_err": meta["flux_err"],
       "FPP": fpp, "NFPP": nfpp, "FPP_mean": float(np.mean(fpp)), "FPP_std": float(np.std(fpp)),
       "NFPP_mean": float(np.mean(nfpp)), "NFPP_std": float(np.std(nfpp)),
       "top_scenarios": [{"scenario": k.split("|")[0], "ID": k.split("|")[1], "prob": p} for k, p in top],
       "n_stars_possible_source": int(len(possible)),
       "stars": target.stars[cols].head(20).to_dict("records")}
out = prep.with_name(prep.stem + "_triceratops.json")
out.write_text(json.dumps(res, indent=1, default=str))
print(f"\nFPP {res['FPP_mean']:.4g} +- {res['FPP_std']:.2g}; NFPP {res['NFPP_mean']:.4g} +- {res['NFPP_std']:.2g}")
print("most probable scenarios (mean over runs):")
for s in res["top_scenarios"]:
    print(f"  {s['scenario']:6s} TIC {s['ID']}: {s['prob']:.4g}")
print("wrote", out)
