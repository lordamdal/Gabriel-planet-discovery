"""Automated vetting of a transit signal.

Two layers:
1. Our own transparent checks (each returns value, threshold, pass/fail, and a
   plain-language explanation).
2. LEO-Vetter (Kunimoto et al. 2025), run unchanged with its published default
   thresholds, when it is installed.

Passing automated vetting does not make a signal a planet. It only means none
of these tests found a reason to reject it.
"""

from __future__ import annotations

import contextlib
import io
import warnings

import numpy as np

from .data import LightCurveData
from .provenance import to_jsonable
from .search import transit_mask

R_SUN_IN_R_EARTH = 109.076
R_JUP_IN_R_EARTH = 11.209
TESS_ORBIT_DAYS = 13.7


def _phase(time, period, t0):
    return ((time - t0 + 0.5 * period) % period) - 0.5 * period


def _wmean(f, e):
    w = 1 / e ** 2
    return float(np.sum(w * f) / np.sum(w)), float(np.sqrt(1 / np.sum(w)))


def max_duration_days(period, rho_star_solar, rp_over_rs=0.0):
    """Central-transit duration of a circular orbit for the given stellar density."""
    # a/R* = (G rho P^2 / 3pi)^(1/3); rho_sun = 1.41 g/cc
    G = 6.674e-8
    rho = rho_star_solar * 1.41
    a_rs = (G * rho * (period * 86400) ** 2 / (3 * np.pi)) ** (1 / 3)
    x = (1 + rp_over_rs) / a_rs
    return float(period / np.pi * np.arcsin(min(x, 1.0)))


def red_noise_beta(lc, duration, period=None, t0=None):
    """Time-averaging beta factor (Pont, Zucker & Queloz 2006).

    Out-of-transit flux is averaged in bins one transit duration long. With white noise the
    scatter of the bin means is median(err)/sqrt(n); correlated noise (stellar variability,
    systematics left by detrending) makes it larger. beta = observed / expected, at least 1.
    Multiplying a transit-length box uncertainty by beta makes it honest about red noise.
    """
    t, f, e = lc.time, lc.flux, lc.flux_err
    if period is not None and t0 is not None:
        keep = np.abs(_phase(t, period, t0)) > duration
        t, f, e = t[keep], f[keep], e[keep]
    if len(t) < 50 or duration <= 0:
        return 1.0
    idx = np.floor((t - t.min()) / duration).astype(np.int64)
    n = np.bincount(idx)
    s = np.bincount(idx, weights=f)
    good = n >= max(3, 0.5 * np.median(n[n > 0]))
    if good.sum() < 10:
        return 1.0
    means = s[good] / n[good]
    observed = 1.4826 * np.median(np.abs(means - np.median(means)))
    expected = np.median(np.median(e) / np.sqrt(n[good]))
    if not np.isfinite(observed) or expected <= 0:
        return 1.0
    return float(max(1.0, observed / expected))


def individual_events(lc, period, t0, duration, beta: float = 1.0):
    ph = _phase(lc.time, period, t0)
    inn = np.abs(ph) < duration / 2
    near = (np.abs(ph) > duration) & (np.abs(ph) < 3 * duration)
    ep = np.round((lc.time - t0) / period).astype(int)
    out = []
    for e in np.unique(ep[inn]):
        mi = inn & (ep == e)
        mo = near & (ep == e)
        if mi.sum() < 3 or mo.sum() < 3:
            continue
        fi, ei = _wmean(lc.flux[mi], lc.flux_err[mi])
        fo, eo = _wmean(lc.flux[mo], lc.flux_err[mo])
        d = fo - fi
        de = np.hypot(ei, eo) * beta
        out.append({"epoch": int(e), "mid_time": float(t0 + e * period), "depth": d,
                    "depth_err": de, "snr": d / de, "n_points": int(mi.sum())})
    return out


def secondary_search(lc, period, t0, duration):
    """Deepest box dip at any phase away from the primary transit.

    Each trial depth is compared with the scatter of depths over all trial phases
    (a robust, data-driven noise level that includes correlated noise), not only with the
    formal photometric error, which shrinks with the number of points and ignores red noise.
    """
    ph = _phase(lc.time, period, t0) / period          # -0.5..0.5
    q = duration / period
    centres = np.arange(-0.5, 0.5, q / 2)
    trials = []
    for c in centres:
        if abs(c) < 1.5 * q or abs(abs(c) - 1) < 1.5 * q:
            continue
        d = np.abs(((ph - c + 0.5) % 1) - 0.5)
        mi = d < q / 2
        mo = (d > q) & (d < 3 * q)
        if mi.sum() < 5 or mo.sum() < 5:
            continue
        fi, ei = _wmean(lc.flux[mi], lc.flux_err[mi])
        fo, eo = _wmean(lc.flux[mo], lc.flux_err[mo])
        trials.append((float(c % 1), fo - fi, float(np.hypot(ei, eo))))
    best = {"phase": None, "depth": 0.0, "depth_err": None, "snr": 0.0, "n_trials": len(trials),
            "empirical_sigma": None, "formal_err_median": None}
    if not trials:
        return best
    ph_, dep_, err_ = (np.array(x) for x in zip(*trials))
    centre = float(np.median(dep_))
    emp = float(1.4826 * np.median(np.abs(dep_ - centre))) if len(dep_) >= 8 else 0.0
    eff = np.maximum(err_, emp)
    snr = (dep_ - centre) / eff
    i = int(np.argmax(snr))
    best.update({"empirical_sigma": emp, "formal_err_median": float(np.median(err_)),
                 "baseline_depth": centre})
    if snr[i] > 0:
        best.update({"phase": float(ph_[i]), "depth": float(dep_[i] - centre), "depth_err": float(eff[i]),
                     "snr": float(snr[i])})
    return best


def look_elsewhere_threshold(sigma: float, n_trials: int) -> float:
    """Single-trial threshold raised for searching many phases (Gaussian tail approximation)."""
    return float(np.sqrt(sigma ** 2 + 2 * np.log(max(n_trials, 1))))


def shape_ratio(lc, period, t0, duration):
    """Mean depth in the outer half of the transit divided by the inner half. ~1 box, ~0.3 V."""
    ph = np.abs(_phase(lc.time, period, t0))
    oot = (ph > duration) & (ph < 3 * duration)
    inner = ph < duration / 4
    outer = (ph >= duration / 4) & (ph < duration / 2)
    if inner.sum() < 5 or outer.sum() < 5 or oot.sum() < 5:
        return None, None
    base, be = _wmean(lc.flux[oot], lc.flux_err[oot])
    di, ei = _wmean(lc.flux[inner], lc.flux_err[inner])
    do, eo = _wmean(lc.flux[outer], lc.flux_err[outer])
    din, dout = base - di, base - do
    if din <= 0:
        return None, None
    r = dout / din
    err = abs(r) * np.hypot(np.hypot(eo, be) / max(dout, 1e-12), np.hypot(ei, be) / din)
    return float(r), float(err)


def _pair(v):
    """[value, error] with None (from JSON) turned into NaN."""
    if not v:
        return [np.nan, np.nan]
    return [np.nan if x is None else float(x) for x in list(v)[:2]]


def _check(name, value, threshold, passed, meaning, kind):
    return {"test": name, "value": value, "threshold": threshold,
            "passed": None if passed is None else bool(passed), "meaning": meaning, "kind": kind}


LEO_BIN_MINUTES = 10.0


def bin_for_leo(time, raw, flux, flux_err, minutes: float = LEO_BIN_MINUTES):
    """Average 2-minute cadences into 10-minute bins for LEO-Vetter.

    LEO-Vetter's thresholds were calibrated on 10-minute / 200-second full-frame-image
    light curves, and its SES/MES step is a Python loop over every cadence, so multi-year
    2-minute light curves (~4e5 points) take minutes per signal. Binning keeps it in its
    calibrated regime and makes it ~25x faster. Our own tests still use the unbinned data.
    """
    w = minutes / 1440.0
    idx = np.floor((time - time[0]) / w).astype(np.int64)
    n = np.bincount(idx)
    ok = n > 0
    full = n[ok].max() if ok.any() else 0
    keep = n >= max(1, 0.5 * full)
    def mean(x):
        return np.bincount(idx, weights=x)[keep] / n[keep]
    err = np.sqrt(np.bincount(idx, weights=flux_err ** 2)[keep]) / n[keep]
    return mean(time), mean(raw), mean(flux), err


def run_leo_vetter(raw_lc: LightCurveData, flat_lc: LightCurveData, signal: dict, star: dict):
    try:
        from leo_vetter import thresholds as th
        from leo_vetter.main import TCELightCurve
    except ImportError:
        return {"available": False, "reason": "leo-vetter not installed"}
    try:
        from leo_vetter.stellar import quadratic_ldc
        u1, u2 = quadratic_ldc(star.get("Teff", 5772.0), star.get("logg", 4.44))
        st = {"tic": star.get("tic") or 0, "Teff": star["Teff"], "e_Teff": star["e_Teff"],
              "rad": star["rad"], "e_rad": star["e_rad"], "mass": star["mass"],
              "e_mass": star["e_mass"], "rho": star["rho"], "u1": float(u1), "u2": float(u2)}
        # align raw flux to the flattened cadences
        raw = np.interp(flat_lc.time, raw_lc.time, raw_lc.flux)
        lt, lf, le = flat_lc.time, flat_lc.flux, flat_lc.flux_err
        cadence_min = float(np.median(np.diff(lt)) * 1440) if len(lt) > 1 else 0.0
        binned = cadence_min < 0.9 * LEO_BIN_MINUTES and len(lt) > 20000
        if binned:
            lt, raw, lf, le = bin_for_leo(lt, raw, lf, le)
        tce = TCELightCurve(st["tic"], lt, raw, lf, le,
                            signal["period"], signal["t0"], signal["duration"])
        with contextlib.redirect_stdout(io.StringIO()), np.errstate(all="ignore"), \
                warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tce.compute_flux_metrics(st, verbose=False)
        m = tce.metrics
        fails = {"false_alarm": [], "false_positive": []}
        fa_tests = [th.weak, th.invalid_transits, th.bad_shape, th.non_unique, th.chases, th.dmm,
                    th.single_event, th.bad_fit, th.sinusoidal, th.unphysical_duration,
                    th.asymmetric, th.chi, th.data_gapped]
        fp_tests = [th.odd_even, th.vshaped, th.large, th.secondary]
        for group, tests in (("false_alarm", fa_tests), ("false_positive", fp_tests)):
            for t in tests:
                try:
                    flag, msg = t(m, th._default_thresholds)
                except Exception as e:  # a single metric may be undefined
                    fails[group].append({"test": t.__name__, "error": str(e)})
                    continue
                if bool(flag):
                    fails[group].append({"test": t.__name__, "message": msg})
        keep = ["MES", "SHP", "MS1", "MS2", "MS3", "CHI", "SWEET", "ASYM", "DMM", "V_shape",
                "Rp", "Rp_err", "N_transit", "chases", "max_SES"]
        return to_jsonable({"available": True, "thresholds": "LEO-Vetter defaults",
                            "input_cadence_minutes": LEO_BIN_MINUTES if binned else round(cadence_min, 2),
                            "n_points": int(len(lt)),
                            "fails": fails, "metrics": {k: m.get(k) for k in keep if k in m}})
    except Exception as e:
        return {"available": True, "error": f"LEO-Vetter could not run: {e}"}


def vet_signal(raw_lc: LightCurveData, flat_lc: LightCurveData, signal: dict, star: dict,
               cfg=None, use_leo: bool = True) -> dict:
    P, t0, dur = signal["period"], signal["t0"], signal["duration"]
    min_sde = getattr(cfg, "min_sde", 9.0)
    min_snr = getattr(cfg, "min_snr", 7.1)
    min_tr = getattr(cfg, "min_transits", 3)
    oe_sig = getattr(cfg, "odd_even_sigma", 3.0)
    sec_sig = getattr(cfg, "secondary_sigma", 3.0)
    max_rj = getattr(cfg, "max_radius_rjup", 2.0)
    checks = []

    checks.append(_check("sde", signal.get("sde"), min_sde, signal.get("sde", 0) >= min_sde,
                         "Peak stands out from the periodogram noise", "false_alarm"))
    checks.append(_check("snr", signal.get("snr"), min_snr, signal.get("snr", 0) >= min_snr,
                         "Folded transit depth over its uncertainty", "false_alarm"))
    checks.append(_check("n_transits", signal.get("n_transits_observed"), min_tr,
                         signal.get("n_transits_observed", 0) >= min_tr,
                         "Number of separate transits with data", "false_alarm"))

    beta = red_noise_beta(flat_lc, dur, P, t0)
    birge = 1.0
    events = individual_events(flat_lc, P, t0, dur, beta=beta)
    if events:
        snr2 = np.array([max(e["snr"], 0) ** 2 for e in events])
        frac = float(snr2.max() / snr2.sum()) if snr2.sum() > 0 else 1.0
        checks.append(_check("single_event_dominance", round(frac, 3), 0.5, frac < 0.5,
                             "Share of total signal from the strongest single event (one glitch "
                             "can fake a periodic signal)", "false_alarm"))
        depths = np.array([e["depth"] for e in events])
        errs = np.array([e["depth_err"] for e in events])
        mean_d = np.sum(depths / errs ** 2) / np.sum(1 / errs ** 2)
        chi2 = float(np.sum(((depths - mean_d) / errs) ** 2) / max(len(depths) - 1, 1))
        # Excess scatter of transit depths around separate odd and even means (Birge ratio).
        # Sector-to-sector systematics (e.g. different crowding corrections) inflate it; a real
        # odd/even difference does not, because each parity has its own mean.
        par = np.array([e["epoch"] % 2 for e in events])
        if len(events) >= 6 and (par == 0).sum() >= 2 and (par == 1).sum() >= 2:
            resid = np.empty_like(depths)
            for k in (0, 1):
                m = par == k
                mu = np.sum(depths[m] / errs[m] ** 2) / np.sum(1 / errs[m] ** 2)
                resid[m] = (depths[m] - mu) / errs[m]
            birge = float(max(1.0, np.sqrt(np.sum(resid ** 2) / (len(depths) - 2))))
        checks.append(_check("depth_consistency_chi2", round(chi2, 2), 3.0, chi2 < 3.0,
                             "Reduced chi-square of individual transit depths, errors scaled by "
                             f"the red-noise factor beta={beta:.2f} (should agree; disagreement "
                             "points to systematics or a binary)", "caution"))

    do, deo = _pair(signal.get("depth_odd"))
    de, dee = _pair(signal.get("depth_even"))
    if np.isfinite([do, deo, de, dee]).all() and deo > 0 and dee > 0:
        s = abs(do - de) / (np.hypot(deo, dee) * beta * birge)
        checks.append(_check("odd_even_depth_sigma", round(float(s), 2), oe_sig, s < oe_sig,
                             f"Odd and even transits differ (errors scaled by red-noise beta={beta:.2f} "
                             f"and transit-to-transit excess scatter {birge:.2f}): sign of an "
                             "eclipsing binary at twice the period", "false_positive"))

    sec = secondary_search(flat_lc, P, t0, dur)
    dp = np.array(_pair(signal.get("depth_phased_secondary")))
    if np.isfinite(dp).all() and dp[1] > 0:
        err05 = max(dp[1], sec.get("empirical_sigma") or 0.0)
        s05 = (dp[0] - (sec.get("baseline_depth") or 0.0)) / err05
        checks.append(_check("secondary_at_phase_0.5_sigma", round(float(s05), 2), sec_sig,
                             s05 < sec_sig,
                             "Dip half an orbit after the transit (circular orbit), over the larger "
                             "of its formal error and the scatter of dips at all phases; a "
                             "significant one suggests an eclipsing binary", "false_positive"))
    thr = look_elsewhere_threshold(sec_sig, sec["n_trials"])
    checks.append(_check("secondary_any_phase_sigma", round(float(sec["snr"]), 2), round(thr, 2),
                         sec["snr"] < thr,
                         f"Deepest dip at any other phase (best phase {sec['phase']}, "
                         f"{sec['n_trials']} phases tried, threshold raised for the number of "
                         "tries); suggests an eccentric eclipsing binary", "false_positive"))

    dh = np.array(_pair(signal.get("depth_half_period")))
    if np.isfinite(dh).all() and dh[1] > 0 and signal.get("depth", 0) > 0:
        ratio = dh[0] / signal["depth"]
        checks.append(_check("half_period_alias", round(float(ratio), 2), 0.75,
                             not (ratio > 0.75 and dh[0] / dh[1] > min_snr),
                             "Depth when folded at half the period; if similar, the true period "
                             "may be P/2", "info"))

    depth = max(signal.get("depth", 0), 0)
    rp = np.sqrt(depth) * star["rad"] * R_SUN_IN_R_EARTH
    checks.append(_check("radius_earth", round(float(rp), 2), round(max_rj * R_JUP_IN_R_EARTH, 1),
                         rp < max_rj * R_JUP_IN_R_EARTH,
                         "Implied radius (no dilution correction); too large means a star",
                         "false_positive"))
    tmax = max_duration_days(P, star["rho"], np.sqrt(depth))
    ratio = dur / tmax if tmax > 0 else np.inf
    checks.append(_check("duration_vs_stellar_density", round(float(ratio), 2), 1.5, ratio < 1.5,
                         "Transit duration over the longest possible for this star; much longer "
                         "suggests a wrong star or a blend", "false_positive"))

    r, rerr = shape_ratio(flat_lc, P, t0, dur)
    if r is not None:
        vflag = (r + 2 * rerr) < 0.5
        checks.append(_check("v_shape_ratio", round(r, 2), 0.5, not vflag,
                             "Outer/inner transit depth; V-shaped (low) eclipses are typical of "
                             "grazing binaries", "false_positive"))

    near_orbit = any(abs(P - TESS_ORBIT_DAYS * k) / (TESS_ORBIT_DAYS * k) < 0.02 for k in (0.5, 1, 2))
    near_day = abs(P - round(P)) / P < 0.005 and round(P) >= 1
    checks.append(_check("near_known_systematic_period", round(P, 4), "13.7 d, 1 d",
                         not (near_orbit or near_day),
                         "Period close to TESS orbit or a whole number of days", "info"))

    leo = run_leo_vetter(raw_lc, flat_lc, signal, star) if use_leo else {"available": False}

    fa = [c["test"] for c in checks if c["kind"] == "false_alarm" and c["passed"] is False]
    fp = [c["test"] for c in checks if c["kind"] == "false_positive" and c["passed"] is False]
    leo_fa = []
    if leo.get("fails"):
        leo_fa = [f"leo:{x['test']}" for x in leo["fails"]["false_alarm"] if "message" in x]
        fp += [f"leo:{x['test']}" for x in leo["fails"]["false_positive"] if "message" in x]
    cautions = [c["test"] for c in checks if c["kind"] in ("caution", "info") and c["passed"] is False]
    # Our detection tests first; then astrophysical false positives (a clear eclipsing binary
    # is reported as such even if LEO-Vetter also flags it); then LEO-Vetter false alarms.
    if fa:
        verdict = "likely_false_alarm"
    elif fp:
        verdict = "likely_astrophysical_false_positive"
    elif leo_fa:
        verdict = "likely_false_alarm"
    else:
        verdict = "passes_automated_vetting"
    fa = fa + leo_fa
    notes = []
    if star.get("assumed"):
        notes.append("Stellar parameters are assumed solar; radius and duration checks are approximate.")
    notes.append("Pixel-level (centroid) vetting is a separate step: run centroid_test.")
    return to_jsonable({
        "signal_id": signal.get("id"), "verdict": verdict, "failed_false_alarm_tests": fa,
        "failed_false_positive_tests": fp, "cautions": cautions, "checks": checks, "leo_vetter": leo,
        "implied_radius_earth": rp, "secondary": sec, "red_noise_beta": beta,
        "depth_scatter_birge": birge, "individual_events": events, "notes": notes,
    })
