"""Everything an observing proposal or a follow-up request needs about one candidate, from public data.

usage: python candidate_packet.py candidate.json OUTDIR [N_STEPS=4000] [P_DAYS T0_BTJD DURATION_H]
(the optional ephemeris replaces the search's, e.g. when a later search of all data refined the period)

1. Transit fit (batman + emcee) of all TESS data: TESS-SPOC light curves plus our TESSCut photometry of
   sectors without them, with a free depth ratio for the TESSCut part (its dilution can differ). Gives
   P, T0, Rp/R*, b, a/R*, stellar density, T14 with uncertainties. Limb darkening fixed from Teff.
2. Stellar density from the transit shape vs. the TIC value: a large mismatch points to a blend or a
   binary (or an eccentric orbit).
3. Gaia DR3: binarity flags of the target (RUWE, non_single_star, RV scatter, multi-peak image) and every
   source within 150" with the eclipse depth it would need to cause the signal (for seeing-limited checks).
4. Frozen transit predictions for 2027 (JSON + SHA-256) and, for the first half of 2027, which transits are
   observable at night from southern observatories.
5. Finder chart and a phase-folded plot with the fit.
Writes OUTDIR/<TIC>_packet.json, <TIC>_fit.png, <TIC>_finder.png, <TIC>_predictions_2027.json(.sha256),
<TIC>_windows_2027H1.csv.
"""
import csv
import hashlib
import json
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")

from planet_agent import scout  # noqa: E402
from planet_agent.config import default_home  # noqa: E402
from planet_agent.data import LightCurveData, fetch_lightcurve  # noqa: E402
from planet_agent.detrend import flatten  # noqa: E402

c = json.load(open(sys.argv[1]))
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
NSTEP = int(sys.argv[3]) if len(sys.argv) > 3 else 4000
target, s, st = c["target"], c["signal"], c["star"]
tic = int(st["tic"])
key = f"TIC{tic}"
P0, T00, D0 = float(s["period"]), float(s["t0"]), float(s["duration"])
if len(sys.argv) > 6:
    P0, T00, D0 = float(sys.argv[4]), float(sys.argv[5]), float(sys.argv[6]) / 24
cache = default_home() / "cache"
pk = {"target": target, "signal_id": c["signal_id"], "made_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
      "candidate_file": str(sys.argv[1]), "ephemeris_override": len(sys.argv) > 6, "search": {"period_d": P0, "t0_btjd": T00, "duration_h": D0 * 24,
                                                     "depth_ppm": s["depth"] * 1e6, "snr": s.get("snr")},
      "star_tic": {k: st.get(k) for k in ("Teff", "e_Teff", "rad", "e_rad", "mass", "e_mass", "rho", "logg", "Tmag", "ra", "dec", "gaia_id")}}

# ---------------------------------------------------------------- data
orig = fetch_lightcurve(target, cache, author="TESS-SPOC", exptime=0)
used = sorted({int(x) for x in np.unique(orig.sector) if x >= 0})
new = [x for x in scout.ffi_sectors(st["ra"], st["dec"]) if x not in used]
nl = scout.new_sector_lightcurve(target, new, st["ra"], st["dec"], cache) if new else None
win = max(0.75, 3.5 * D0)


def flat_of(lc):
    out = []
    for sec in np.unique(lc.sector):
        m = lc.sector == sec
        sub = LightCurveData(target, lc.time[m], lc.flux[m] / np.nanmedian(lc.flux[m]), lc.flux_err[m], lc.sector[m])
        ph = ((sub.time - T00 + 0.5 * P0) % P0) - 0.5 * P0
        f, _, _ = flatten(sub, window_days=win, mask=np.abs(ph) < 1.0 * D0)
        ok = np.isfinite(f.flux)
        f = LightCurveData(target, f.time[ok], f.flux[ok], f.flux_err[ok], f.sector[ok])
        f.flux_err[:] = 1.4826 * np.median(np.abs(f.flux - np.median(f.flux)))
        out.append(f)
    return [np.concatenate([getattr(o, k) for o in out]) for k in ("time", "flux", "flux_err", "sector")]


tA, fA, eA, sA = flat_of(orig)
parts = [(tA, fA, eA, sA, np.zeros(len(tA), bool))]
if nl is not None and len(nl.time):
    tB, fB, eB, sB = flat_of(nl)
    parts.append((tB, fB, eB, sB, np.ones(len(tB), bool)))
t, f, e, sec, isB = [np.concatenate([p[i] for p in parts]) for i in range(5)]
ph = ((t - T00 + 0.5 * P0) % P0) - 0.5 * P0
near = np.abs(ph) < 2.5 * D0
t, f, e, sec, isB = t[near], f[near], e[near], sec[near], isB[near]
pk["data"] = {"tess_spoc_sectors": used, "tesscut_sectors": sorted({int(x) for x in np.unique(sec[isB])}),
              "n_points_fit": int(len(t))}
print(f"{key}: {len(t)} points near transit; SPOC {used}; TESSCut {pk['data']['tesscut_sectors']}", flush=True)

# ---------------------------------------------------------------- model
import batman  # noqa: E402
import emcee  # noqa: E402
from scipy.optimize import minimize  # noqa: E402

teff = st.get("Teff") or 5500
# quadratic limb darkening in the TESS band, rough interpolation of Claret (2017) for logg ~4.5, [Fe/H] 0
LD_T = [3000, 3500, 4000, 4500, 5000, 5500, 6000, 6500, 7000]
LD_1 = [0.20, 0.25, 0.38, 0.42, 0.41, 0.37, 0.32, 0.28, 0.25]
LD_2 = [0.40, 0.35, 0.25, 0.22, 0.21, 0.22, 0.23, 0.25, 0.26]
u = [float(np.interp(teff, LD_T, LD_1)), float(np.interp(teff, LD_T, LD_2))]
nmid = int(np.round((np.median(t) - T00) / P0))
TREF0 = T00 + nmid * P0
G = 6.674e-8


def exp_of(sector):
    return 1800.0 if sector <= 26 else (600.0 if sector <= 55 else 200.0)


groups = []
for ex in (1800.0, 600.0, 200.0):
    m = np.array([exp_of(int(x)) == ex for x in sec])
    if not m.any():
        continue
    pm = batman.TransitParams()
    pm.t0, pm.per, pm.rp, pm.a, pm.inc, pm.ecc, pm.w, pm.u, pm.limb_dark = TREF0, P0, 0.03, 15.0, 89.0, 0.0, 90.0, u, "quadratic"
    nss = {1800.0: 15, 600.0: 5, 200.0: 1}[ex]
    tm = batman.TransitModel(pm, t[m], supersample_factor=nss, exp_time=ex / 86400.0) if nss > 1 else batman.TransitModel(pm, t[m])
    groups.append((m, pm, tm))


def a_of(logrho, P):
    return ((G * 10 ** logrho * (P * 86400.0) ** 2) / (3 * np.pi)) ** (1 / 3)


def model(th):
    T0, P, rp, b, logrho, k = th
    a = a_of(logrho, P)
    out = np.empty_like(t)
    for m, pm, tm in groups:
        pm.t0, pm.per, pm.rp, pm.a = T0, P, rp, a
        pm.inc = np.degrees(np.arccos(min(b / a, 1.0)))
        out[m] = tm.light_curve(pm)
    out[isB] = 1.0 + k * (out[isB] - 1.0)
    return out


def lnp(th):
    T0, P, rp, b, logrho, k = th
    if not (0.001 < rp < 0.5 and 0 <= b < 1 + rp and -2.5 < logrho < 1.7 and 0 < k < 3
            and abs(P - P0) < 0.01 * P0 and abs(T0 - TREF0) < 0.5 * D0):
        return -np.inf
    if a_of(logrho, P) <= 1 + rp:
        return -np.inf
    r = (f - model(th)) / e
    return -0.5 * np.sum(r * r)


rho_tic = st.get("rho") or 1.0
x0 = np.array([TREF0, P0, np.sqrt(max(s["depth"], 1e-5)), 0.3, np.log10(rho_tic), 1.0])
best = minimize(lambda x: -lnp(x), x0, method="Nelder-Mead", options={"maxiter": 4000, "xatol": 1e-7, "fatol": 1e-3})
xb = best.x if np.isfinite(lnp(best.x)) else x0
print(f"start lnp {lnp(x0):.1f} -> {lnp(xb):.1f}", flush=True)
nw = 32
scale = np.array([D0 / 50, P0 * 1e-6, 0.002, 0.05, 0.05, 0.05])
p0 = []
while len(p0) < nw:
    q = xb + scale * np.random.randn(6)
    q[3] = abs(q[3])
    if np.isfinite(lnp(q)):
        p0.append(q)
from multiprocessing import Pool  # noqa: E402

with Pool(int(__import__("os").environ.get("SLURM_CPUS_PER_TASK", "4"))) as pool:
    sm = emcee.EnsembleSampler(nw, 6, lnp, pool=pool)
    sm.run_mcmc(np.array(p0), NSTEP, progress=False)
burn = NSTEP // 2
ch = sm.get_chain(discard=burn, thin=10, flat=True)
try:
    tau = [float(x) for x in sm.get_autocorr_time(discard=burn, quiet=True)]
except Exception:
    tau = None
names = ["T0_btjd", "period_d", "rp_rs", "b", "log10_rho_gcc", "tesscut_depth_ratio"]


def q(x):
    lo, me, hi = np.percentile(x, [16, 50, 84])
    return {"median": float(me), "minus": float(me - lo), "plus": float(hi - me)}


fit = {n: q(ch[:, i]) for i, n in enumerate(names)}
rho = 10 ** ch[:, 4]
aR = a_of(ch[:, 4], ch[:, 1])
inc = np.arccos(np.clip(ch[:, 3] / aR, 0, 1))
arg = np.sqrt(np.clip((1 + ch[:, 2]) ** 2 - ch[:, 3] ** 2, 0, None)) / (aR * np.sin(inc))
t14 = ch[:, 1] / np.pi * np.arcsin(np.clip(arg, 0, 1)) * 24
arg23 = np.sqrt(np.clip((1 - ch[:, 2]) ** 2 - ch[:, 3] ** 2, 0, None)) / (aR * np.sin(inc))
t23 = ch[:, 1] / np.pi * np.arcsin(np.clip(arg23, 0, 1)) * 24
t12 = (t14 - t23) / 2
with np.errstate(divide="ignore", invalid="ignore"):
    dm = 2.5 * np.log10((t12 / (t14 - t12)) ** 2 / ch[:, 2] ** 2)
dm = np.where(np.isfinite(dm) & (t23 > 0), dm, np.inf)
DM_MAX = float(np.quantile(dm, 0.997, method="higher"))  # inf (no limit) if >0.3% of samples are grazing
fit["delta_mag_max_blend"] = {"value_99.7pct": DM_MAX, "median": float(np.quantile(dm, 0.5, method="higher")),
                              "fraction_grazing_no_limit": float(np.mean(~np.isfinite(dm))),
                              "rule": "Vanderburg et al. 2019: a blended source fainter than this cannot make the transit shape"}
fit["rho_star_gcc"] = q(rho)
fit["a_rs"] = q(aR)
fit["inc_deg"] = q(np.degrees(inc))
fit["t14_h"] = q(t14)
fit["rp_rs_squared_ppm"] = q(ch[:, 2] ** 2 * 1e6)
# observed transit depth: 1 - flux at mid-transit of the limb-darkened model, for 400 posterior samples
_pm = batman.TransitParams()
_pm.t0, _pm.per, _pm.ecc, _pm.w, _pm.u, _pm.limb_dark = 0.0, 1.0, 0.0, 90.0, u, "quadratic"
_pm.rp, _pm.a, _pm.inc = 0.03, 10.0, 90.0
_tm = batman.TransitModel(_pm, np.array([0.0]))
_dd = []
for j in np.random.choice(len(ch), min(400, len(ch)), replace=False):
    _pm.per, _pm.rp, _pm.a = ch[j, 1], ch[j, 2], aR[j]
    _pm.inc = np.degrees(inc[j])
    _dd.append((1 - _tm.light_curve(_pm)[0]) * 1e6)
fit["depth_ppm_approx"] = q(np.array(_dd))
fit["depth_note"] = "depth_ppm_approx = 1 - model flux at mid-transit (limb darkened), TESS-SPOC scale"
R = st.get("rad")
if R:
    Rs = R + (st.get("e_rad") or 0.05 * R) * np.random.randn(len(ch))
    fit["r_planet_earth"] = q(ch[:, 2] * Rs * 109.076)
fit["acceptance"] = float(np.mean(sm.acceptance_fraction))
fit["autocorr_steps"] = tau
fit["n_steps"], fit["burn"], fit["n_walkers"] = NSTEP, burn, nw
fit["limb_darkening_fixed"] = u
pk["fit"] = fit
# stellar density check
rt, ert = st.get("rho"), None
if st.get("mass") and st.get("rad"):
    ms = st["mass"] + (st.get("e_mass") or 0.1 * st["mass"]) * np.random.randn(20000)
    rs = st["rad"] + (st.get("e_rad") or 0.05 * st["rad"]) * np.random.randn(20000)
    rr = 1.41 * ms / rs ** 3
    rt, ert = float(np.median(rr)), float(np.std(rr))
if rt:
    lr = np.log10(rho)
    d = (np.median(lr) - np.log10(rt)) / np.hypot(np.std(lr), (ert or 0.2 * rt) / rt / np.log(10))
    pk["density_check"] = {"rho_tic_gcc": rt, "rho_tic_err": ert, "rho_transit_gcc": fit["rho_star_gcc"],
                           "difference_sigma_log": float(d),
                           "note": "circular orbit assumed; |difference| > 3 sigma points to a blend, a binary or an eccentric orbit"}
print(json.dumps({k: fit[k] for k in ("period_d", "rp_rs", "b", "rho_star_gcc", "t14_h", "tesscut_depth_ratio")}), flush=True)

# ---------------------------------------------------------------- plot of the fit
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

thm = np.median(ch, axis=0)
mod = model(thm)
fig, axs = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
for ax, m, lab in ((axs[0], ~isB, "TESS-SPOC"), (axs[1], isB, "TESSCut (our photometry)")):
    if not m.any():
        ax.set_title(lab + ": no data")
        continue
    x = (((t[m] - thm[0] + 0.5 * thm[1]) % thm[1]) - 0.5 * thm[1]) * 24
    o = np.argsort(x)
    ax.plot(x, (f[m] - 1) * 1e6, ".", ms=1, color="0.7", rasterized=True)
    bins = np.linspace(-2.5 * D0 * 24, 2.5 * D0 * 24, 41)
    idx = np.digitize(x, bins)
    bx = [x[idx == i].mean() for i in range(1, len(bins)) if (idx == i).sum() > 5]
    by = [np.median(f[m][idx == i] - 1) * 1e6 for i in range(1, len(bins)) if (idx == i).sum() > 5]
    ax.plot(bx, by, "o", color="k", ms=4)
    ax.plot(x[o], (mod[m][o] - 1) * 1e6, "-", color="C3", lw=1.5)
    ax.set_title(lab)
    ax.set_xlabel("hours from mid-transit")
axs[0].set_ylabel("flux - 1 (ppm)")
lim = max(4 * fit["depth_ppm_approx"]["median"], 600)
axs[0].set_ylim(-lim, 0.6 * lim)
fig.suptitle(f"{target}: P = {fit['period_d']['median']:.5f} d, Rp/R* = {fit['rp_rs']['median']:.4f}, "
             f"b = {fit['b']['median']:.2f}  (candidate, not a confirmed planet)", fontsize=10)
fig.tight_layout()
fig.savefig(OUT / f"{key}_fit.png", dpi=130)
plt.close(fig)

# ---------------------------------------------------------------- frozen predictions for 2027
from astropy.time import Time  # noqa: E402

made = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
b0, b1 = Time("2027-01-01").jd - 2457000, Time("2028-01-01").jd - 2457000
n0, n1 = int(np.ceil((b0 - thm[0]) / thm[1])), int(np.floor((b1 - thm[0]) / thm[1]))
preds = []
for n in range(n0, n1 + 1):
    tc = ch[:, 0] + n * ch[:, 1]
    m_ = float(np.median(tc))
    preds.append({"epoch": n, "btjd": round(m_, 5), "bjd_tdb": round(m_ + 2457000, 5),
                  "sigma_hours": round(float(np.std(tc)) * 24, 2),
                  "utc": Time(m_ + 2457000, format="jd").iso[:16]})
pre = {"kind": "frozen transit predictions (made before the data exist)", "target": target, "made_utc": made,
       "ephemeris": {"t0_btjd": fit["T0_btjd"]["median"], "period_d": fit["period_d"]["median"],
                     "period_sigma_d": (fit["period_d"]["minus"] + fit["period_d"]["plus"]) / 2,
                     "t0_sigma_d": (fit["T0_btjd"]["minus"] + fit["T0_btjd"]["plus"]) / 2,
                     "duration_h": fit["t14_h"]["median"], "depth_ppm_expected": fit["depth_ppm_approx"]["median"],
                     "source": f"followup/candidate_packet.py MCMC on TESS-SPOC {used} + TESSCut {pk['data']['tesscut_sectors']}"},
       "note": "Times are BJD_TDB; the UTC column ignores the barycentric correction (up to ~8 min).",
       "predictions": preds}
pf = OUT / f"{key}_predictions_2027.json"
pf.write_text(json.dumps(pre, indent=1))
(OUT / (pf.name + ".sha256")).write_text(hashlib.sha256(pf.read_bytes()).hexdigest() + "  " + pf.name + "\n")
pk["predictions_2027"] = {"file": pf.name, "n": len(preds),
                          "sigma_hours_range": [preds[0]["sigma_hours"], preds[-1]["sigma_hours"]] if preds else None}

# ---------------------------------------------------------------- observability, first half of 2027
from astropy.coordinates import AltAz, EarthLocation, SkyCoord, get_sun  # noqa: E402
from astropy.utils import iers  # noqa: E402
import astropy.units as U  # noqa: E402

iers.conf.auto_download = False
iers.conf.iers_degraded_accuracy = "ignore"
SITES = {"CTIO / Cerro Pachon (Chile: SOAR, Gemini South, LCO)": (-30.17, -70.81, 2200),
         "SAAO Sutherland (South Africa: LCO)": (-32.38, 20.81, 1760),
         "Siding Spring (Australia: LCO, iTelescope)": (-31.27, 149.07, 1150)}
co = SkyCoord(st["ra"] * U.deg, st["dec"] * U.deg)
T14d = fit["t14_h"]["median"] / 24
rows = []
h1 = Time("2027-07-01").jd - 2457000
for p in preds:
    if p["btjd"] > h1:
        break
    sg = p["sigma_hours"] / 24
    w0, w1 = p["btjd"] - T14d / 2 - 1 / 24 - sg, p["btjd"] + T14d / 2 + 1 / 24 + sg
    tt = Time(np.arange(w0, w1, 5 / 1440) + 2457000, format="jd", scale="tdb")
    core = np.abs(tt.jd - 2457000 - p["btjd"]) <= T14d / 2
    sun_cache = get_sun(tt)
    row = {"epoch": p["epoch"], "mid_utc": p["utc"], "mid_bjd_tdb": p["bjd_tdb"], "sigma_h": p["sigma_hours"],
           "window_utc": f"{Time(w0 + 2457000, format='jd').iso[:16]} - {Time(w1 + 2457000, format='jd').iso[:16]}"}
    for name, (la, lo, el) in SITES.items():
        loc = EarthLocation(lat=la * U.deg, lon=lo * U.deg, height=el * U.m)
        fr = AltAz(obstime=tt, location=loc)
        ok = (co.transform_to(fr).alt.deg > 30) & (sun_cache.transform_to(fr).alt.deg < -12)
        row[name.split(" (")[0] + " frac"] = round(float(ok.mean()), 2)
        row[name.split(" (")[0] + " full"] = bool(ok.all())
        row[name.split(" (")[0] + " core"] = bool(ok[core].all()) if core.any() else False
    rows.append(row)
wf = OUT / f"{key}_windows_2027H1.csv"
if rows:
    with open(wf, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
pk["windows_2027H1"] = {"file": wf.name, "n_transits": len(rows),
                        "n_full_any_site": sum(any(r[k] for k in r if k.endswith(" full")) for r in rows),
                        "n_core_any_site": sum(any(r[k] for k in r if k.endswith(" core")) for r in rows),
                        "rule": "window = ingress - 1 h - 1 sigma to egress + 1 h + 1 sigma; target altitude > 30 deg, Sun < -12 deg",
                        "sites": SITES}

# ---------------------------------------------------------------- Gaia DR3
gaia = {"status": "not_checked"}
try:
    from astroquery.gaia import Gaia

    Gaia.ROW_LIMIT = -1
    cols = ("source_id, ra, dec, phot_g_mean_mag, bp_rp, parallax, parallax_error, ruwe, non_single_star, "
            "ipd_frac_multi_peak, ipd_gof_harmonic_amplitude, duplicated_source, radial_velocity, radial_velocity_error, "
            "rv_nb_transits, rv_amplitude_robust, rv_chisq_pvalue, rv_renormalised_gof, phot_variable_flag")
    qy = (f"SELECT {cols}, DISTANCE(POINT(ra, dec), POINT({st['ra']}, {st['dec']}))*3600 AS sep "
          f"FROM gaiadr3.gaia_source WHERE 1=CONTAINS(POINT(ra, dec), CIRCLE({st['ra']}, {st['dec']}, {150 / 3600})) ORDER BY sep")
    tb = Gaia.launch_job(qy).get_results()
    rec = [{k: (None if np.ma.is_masked(r[k]) else (r[k].item() if hasattr(r[k], "item") else r[k])) for k in tb.colnames} for r in tb]
    tgt = next((x for x in rec if str(x["source_id"]) == str(st.get("gaia_id"))), rec[0] if rec else None)
    depth = fit["depth_ppm_approx"]["median"] * 1e-6
    flags = []
    if tgt:
        if (tgt.get("ruwe") or 0) > 1.4:
            flags.append(f"RUWE {tgt['ruwe']:.2f} > 1.4 (possible unresolved companion)")
        if (tgt.get("non_single_star") or 0) > 0:
            flags.append(f"Gaia non_single_star = {tgt['non_single_star']}")
        if (tgt.get("ipd_frac_multi_peak") or 0) > 2:
            flags.append(f"ipd_frac_multi_peak {tgt['ipd_frac_multi_peak']}% (double image in some scans)")
        if tgt.get("rv_chisq_pvalue") is not None and (tgt.get("rv_nb_transits") or 0) >= 10 and tgt["rv_chisq_pvalue"] < 0.01 \
                and (tgt.get("rv_renormalised_gof") or 0) > 4:
            flags.append(f"RV variable (p {tgt['rv_chisq_pvalue']:.1e}, amplitude {tgt.get('rv_amplitude_robust')} km/s)")
    nb = []
    for x in rec:
        if tgt and x["source_id"] == tgt["source_id"]:
            continue
        if x.get("phot_g_mean_mag") is None or not tgt or tgt.get("phot_g_mean_mag") is None:
            continue
        need = depth * 10 ** (0.4 * (x["phot_g_mean_mag"] - tgt["phot_g_mean_mag"]))
        nb.append({"source_id": str(x["source_id"]), "sep_arcsec": round(x["sep"], 1), "G": round(x["phot_g_mean_mag"], 2),
                   "delta_G": round(x["phot_g_mean_mag"] - tgt["phot_g_mean_mag"], 2), "ra": x["ra"], "dec": x["dec"],
                   "eclipse_depth_needed": round(need, 4),
                   "could_cause_signal": bool(need <= 1.0 and x["phot_g_mean_mag"] - tgt["phot_g_mean_mag"] <= DM_MAX)})
    gaia = {"status": "checked", "radius_arcsec": 150, "target": tgt, "binarity_flags": flags, "n_sources": len(nb),
            "n_could_cause": sum(n["could_cause_signal"] for n in nb), "neighbours": nb,
            "n_need_le_100pct": sum(n["eclipse_depth_needed"] <= 1 for n in nb), "delta_mag_max": DM_MAX,
            "depth_rule": "could cause: needed eclipse depth (transit depth x F_target / F_neighbour, G band as proxy "
                          "for TESS) <= 100% and Delta G <= the transit-shape limit delta_mag_max"}
except Exception as ex:  # keep the packet usable without Gaia
    gaia = {"status": f"error: {str(ex)[:200]}"}
pk["gaia"] = gaia

# ---------------------------------------------------------------- TIC magnitudes for proposals
try:
    from astroquery.mast import Catalogs

    tt_ = Catalogs.query_criteria(catalog="TIC", ID=[tic])
    r = tt_[0]
    pk["tic_mags"] = {k: (None if np.ma.is_masked(r[k]) else float(r[k])) for k in ("Tmag", "Vmag", "Gmag", "Jmag", "Hmag", "Kmag", "d")
                      if k in tt_.colnames}
except Exception as ex:
    pk["tic_mags"] = {"status": f"error: {str(ex)[:200]}"}

# ---------------------------------------------------------------- finder chart
if gaia.get("status") == "checked":
    fig, ax = plt.subplots(figsize=(6.4, 6.4))
    cd = np.cos(np.radians(st["dec"]))
    for n in gaia["neighbours"]:
        dx, dy = -(n["ra"] - st["ra"]) * cd * 3600, (n["dec"] - st["dec"]) * 3600
        ax.scatter(dx, dy, s=max(4, (21 - n["G"]) * 12), color="k", zorder=3)
        if n["could_cause_signal"]:
            ax.add_patch(plt.Circle((dx, dy), 6, fill=False, color="C3", lw=1.5, zorder=4))
            if n["sep_arcsec"] < 60 or n["delta_G"] < 3:
                ax.annotate(f"G={n['G']}", (dx, dy), xytext=(5, 5), textcoords="offset points", fontsize=7, color="C3")
    ax.scatter(0, 0, s=200, marker="+", color="C0", zorder=5, lw=2)
    ax.add_patch(plt.Rectangle((-10.5, -10.5), 21, 21, fill=False, color="C0", ls="--"))
    ax.set_xlim(150, -150)
    ax.set_ylim(-150, 150)
    ax.set_aspect("equal")
    ax.set_xlabel('arcsec East (+) of target')
    ax.set_ylabel('arcsec North')
    ax.set_title(f"{target}  RA {st['ra']:.5f} Dec {st['dec']:.5f} (J2016 Gaia)\n"
                 f"red: Gaia stars that could cause the dip ({gaia['n_could_cause']}, dG <= {DM_MAX:.1f}); dashed: one TESS pixel", fontsize=9)
    ax.text(140, -140, "N up, E left", fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / f"{key}_finder.png", dpi=130)
    plt.close(fig)

(OUT / f"{key}_packet.json").write_text(json.dumps(pk, indent=1, default=str))
print(f"wrote {OUT / (key + '_packet.json')}")
