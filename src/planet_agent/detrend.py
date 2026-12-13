"""Cleaning and detrending. Uses wotan (Hippke et al. 2019) when available."""

from __future__ import annotations

import numpy as np

from .data import LightCurveData


def clean(lc: LightCurveData, sigma_upper: float = 4.0) -> tuple[LightCurveData, dict]:
    """Drop non-finite points and upward outliers (flares, cosmic rays).

    Only *upward* outliers are clipped, so transits are never removed here.
    """
    good = np.isfinite(lc.time) & np.isfinite(lc.flux) & np.isfinite(lc.flux_err) & (lc.flux_err > 0)
    f = lc.flux[good]
    med = np.median(f)
    mad = 1.4826 * np.median(np.abs(f - med))
    keep = f < med + sigma_upper * mad if mad > 0 else np.ones_like(f, bool)
    idx = np.flatnonzero(good)[keep]
    out = LightCurveData(lc.target, lc.time[idx], lc.flux[idx], lc.flux_err[idx], lc.sector[idx],
                         provenance=lc.provenance, meta=dict(lc.meta))
    info = {"n_in": int(len(lc.time)), "n_nonfinite": int((~good).sum()),
            "n_upper_outliers": int((~keep).sum()), "n_out": int(len(idx))}
    return out, info


def _running_median(t, f, window):
    trend = np.empty_like(f)
    j0 = 0
    j1 = 0
    n = len(t)
    for i in range(n):
        while t[j0] < t[i] - window / 2:
            j0 += 1
        while j1 < n and t[j1] <= t[i] + window / 2:
            j1 += 1
        trend[i] = np.median(f[j0:j1])
    return trend


def flatten(lc: LightCurveData, window_days: float = 0.75, method: str = "biweight",
            mask: np.ndarray | None = None) -> tuple[LightCurveData, np.ndarray, dict]:
    """Remove stellar variability and instrumental trends.

    The window should be about three times longer than the longest transit you
    want to keep (0.75 d keeps transits up to ~6 h). ``mask`` marks known
    in-transit points that should not influence the trend.
    """
    used = method
    try:
        from wotan import flatten as wflatten
        if mask is not None and mask.any():
            # fit the trend without the masked (in-transit) points, then interpolate across them
            t_in, f_in = lc.time[~mask], lc.flux[~mask]
            _, tr = wflatten(t_in, f_in, method=method, window_length=window_days,
                             return_trend=True, break_tolerance=0.5)
            trend = np.interp(lc.time, t_in[np.isfinite(tr)], tr[np.isfinite(tr)])
            flat = lc.flux / trend
        else:
            flat, trend = wflatten(lc.time, lc.flux, method=method, window_length=window_days,
                                   return_trend=True, edge_cutoff=0.0, break_tolerance=0.5)
    except ImportError:
        used = "running_median (wotan not installed)"
        trend = _running_median(lc.time, lc.flux, window_days)
        flat = lc.flux / trend
    good = np.isfinite(flat) & np.isfinite(trend)
    err = lc.flux_err[good] / trend[good]
    err, scales = calibrate_errors(flat[good], err, lc.sector[good])
    out = LightCurveData(lc.target, lc.time[good], flat[good], err,
                         lc.sector[good], provenance=lc.provenance, meta=dict(lc.meta))
    info = {"method": used, "window_days": window_days, "n_dropped_edges": int((~good).sum()),
            "flat_scatter_ppm": round(float(np.std(flat[good]) * 1e6), 1),
            "error_scale_per_sector": scales}
    return out, trend, info


def calibrate_errors(flux, err, sector):
    """Scale each sector's flux errors up to the measured point-to-point scatter.

    Pipeline errors are often smaller than the real scatter of the detrended flux, which
    inflates every SNR. The scatter is a robust MAD, so transits barely affect it. Errors
    are only ever increased, never reduced.
    """
    err = err.copy()
    scales = {}
    for s in np.unique(sector):
        m = sector == s
        if m.sum() < 100:
            continue
        f = flux[m]
        scatter = 1.4826 * np.median(np.abs(f - np.median(f)))
        med = np.median(err[m])
        k = float(scatter / med) if med > 0 else 1.0
        k = max(1.0, k) if np.isfinite(k) else 1.0
        err[m] *= k
        scales[str(int(s))] = round(k, 3)
    return err, scales
