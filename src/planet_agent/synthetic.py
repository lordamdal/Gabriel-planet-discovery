"""Synthetic light curves for tests, demos and injection-recovery benchmarks."""

from __future__ import annotations

import numpy as np

from .data import LightCurveData


def transit_model(t, period, t0, duration, depth, ingress_frac=0.15, limb=0.4):
    """Trapezoid transit with a mild limb-darkened bottom. duration = total (T14) in days."""
    phase = ((t - t0 + 0.5 * period) % period) - 0.5 * period
    x = np.abs(phase) / (duration / 2)            # 0 at centre, 1 at contact 1/4
    tin = max(ingress_frac, 1e-3)
    model = np.zeros_like(t)
    full = x <= 1 - tin
    edge = (x > 1 - tin) & (x < 1)
    # curved bottom: deeper in the middle
    model[full] = depth * (1 - limb * (x[full] / (1 - tin)) ** 2) / (1 - limb / 3)
    bottom_edge = depth * (1 - limb) / (1 - limb / 3)
    model[edge] = bottom_edge * (1 - x[edge]) / tin
    return 1.0 - model


def tess_like_time(n_sectors=2, cadence_min=2.0, start=2000.0, rng=None):
    rng = rng or np.random.default_rng(0)
    ts, secs = [], []
    for s in range(n_sectors):
        t0 = start + s * 27.4
        t = np.arange(t0, t0 + 27.0, cadence_min / 1440)
        gap = (t > t0 + 13.0) & (t < t0 + 14.2)     # orbit downlink gap
        t = t[~gap]
        drop = rng.random(len(t)) < 0.02            # scattered bad cadences
        ts.append(t[~drop])
        secs.append(np.full((~drop).sum(), s + 1))
    return np.concatenate(ts), np.concatenate(secs)


def make_lightcurve(target="SYN-1", n_sectors=2, noise_ppm=800.0, cadence_min=2.0,
                    planets=(), eclipsing_binary=None, variability_ppm=2000.0,
                    variability_period=4.3, seed=0) -> LightCurveData:
    """planets: iterable of dicts with period, t0, duration (days), depth (fraction).

    eclipsing_binary: dict with period, t0, duration, depth_primary, depth_secondary
    and optional depth_odd_factor (makes alternate eclipses unequal).
    """
    rng = np.random.default_rng(seed)
    t, sec = tess_like_time(n_sectors, cadence_min, rng=rng)
    flux = np.ones_like(t)
    flux *= 1 + variability_ppm * 1e-6 * np.sin(2 * np.pi * t / variability_period + rng.random() * 6)
    flux *= 1 + 0.3 * variability_ppm * 1e-6 * np.sin(2 * np.pi * t / (variability_period * 2.7))
    for p in planets:
        flux *= transit_model(t, p["period"], p["t0"], p["duration"], p["depth"])
    if eclipsing_binary:
        eb = eclipsing_binary
        P = eb["period"]
        f_odd = eb.get("depth_odd_factor", 1.0)
        n = np.round((t - eb["t0"]) / P)
        dep = np.where(n % 2 == 0, eb["depth_primary"], eb["depth_primary"] * f_odd)
        prim = 1 - (1 - transit_model(t, P, eb["t0"], eb["duration"], 1.0, ingress_frac=0.5, limb=0.0)) * dep
        sec_ = transit_model(t, P, eb["t0"] + P / 2, eb["duration"], eb["depth_secondary"],
                             ingress_frac=0.5, limb=0.0)
        flux *= prim * sec_
    err = np.full_like(t, noise_ppm * 1e-6)
    flux = flux + rng.normal(0, noise_ppm * 1e-6, len(t))
    return LightCurveData(target, t, flux, err, sec,
                          provenance=[{"synthetic": True, "seed": seed, "planets": list(planets),
                                       "eclipsing_binary": eclipsing_binary,
                                       "noise_ppm": noise_ppm}],
                          meta={"synthetic": True})


def inject(lc: LightCurveData, period, t0, duration, depth) -> LightCurveData:
    f = lc.flux * transit_model(lc.time, period, t0, duration, depth)
    prov = list(lc.provenance) + [{"injected": {"period": period, "t0": t0, "duration": duration,
                                                 "depth": depth}}]
    return LightCurveData(lc.target, lc.time.copy(), f, lc.flux_err.copy(), lc.sector.copy(),
                          provenance=prov, meta=dict(lc.meta, injected=True))
