"""Periodic transit search: BLS (CPU via astropy, or binned numpy/torch) and optional TLS."""

from __future__ import annotations

import time as _time
from pathlib import Path

import numpy as np

from .bls import bls_binned, frequency_grid, get_backend
from .data import LightCurveData
from .provenance import to_jsonable


def _sde(power: np.ndarray) -> tuple[float, np.ndarray]:
    """Signal detection efficiency after removing the slow trend of the spectrum."""
    p = np.asarray(power, float)
    n = len(p)
    win = max(51, (n // 200) | 1)
    if n > win:
        from scipy.ndimage import median_filter
        base = median_filter(p, size=win, mode="nearest")
    else:
        base = np.median(p)
    r = p - base
    std = np.std(r)
    if std == 0:
        return 0.0, r
    return float((r.max() - r.mean()) / std), r


def transit_mask(time, period, t0, duration, factor=1.5):
    phase = ((time - t0 + 0.5 * period) % period) - 0.5 * period
    return np.abs(phase) < factor * duration / 2


def refine_stats(lc: LightCurveData, period, t0, duration) -> dict:
    """Depth, odd/even depths and per-transit info from astropy's BLS statistics."""
    from astropy.timeseries import BoxLeastSquares
    bls = BoxLeastSquares(lc.time, lc.flux, lc.flux_err)
    st = bls.compute_stats(period, duration, t0)
    in_tr = transit_mask(lc.time, period, t0, duration, factor=1.0)
    epochs = np.round((lc.time[in_tr] - t0) / period)
    n_obs = int(len(np.unique(epochs)))
    depth, depth_err = float(st["depth"][0]), float(st["depth"][1])
    return {
        "depth": depth, "depth_err": depth_err,
        "snr": depth / depth_err if depth_err > 0 else 0.0,
        "depth_odd": [float(x) for x in st["depth_odd"]],
        "depth_even": [float(x) for x in st["depth_even"]],
        "depth_half_period": [float(x) for x in st["depth_half"]],
        "depth_phased_secondary": [float(x) for x in st["depth_phased"]],
        "harmonic_delta_log_likelihood": float(st["harmonic_delta_log_likelihood"]),
        "n_transits_observed": n_obs,
        "n_in_transit_points": int(in_tr.sum()),
        "transit_times_predicted": int(len(st["transit_times"])),
        "per_transit_count": [int(x) for x in st["per_transit_count"]],
    }


def search_once(lc: LightCurveData, min_period=0.5, max_period=None, durations_hours=(1, 2, 4, 8),
                oversample=5, method="bls", backend="auto", seed=0) -> dict:
    t0_clock = _time.time()
    baseline = lc.baseline
    if max_period is None:
        max_period = min(baseline / 2.0, 40.0)
    max_period = min(max_period, baseline)          # cannot find longer periods
    from .bls import MAX_DUTY_CYCLE
    # Each duration is only tried at periods where it is physically plausible (bls_binned);
    # here we just drop durations too long for every period in the range.
    durations = np.array([h / 24 for h in durations_hours if h / 24 <= MAX_DUTY_CYCLE * max_period])
    if len(durations) == 0:
        durations = np.array([min_period * 0.1])
    if max_period <= min_period:
        raise ValueError(f"max_period ({max_period:.2f} d) must exceed min_period ({min_period} d); "
                         f"baseline is {baseline:.1f} d")

    if method == "tls":
        return _search_tls(lc, min_period, max_period, seed, t0_clock)

    periods = frequency_grid(baseline, min_period, max_period, durations.min(), oversample)
    xp, device = get_backend(backend)
    if xp is np and backend in ("auto", "cpu") and durations.max() < min_period * MAX_DUTY_CYCLE:
        from astropy.timeseries import BoxLeastSquares
        bls = BoxLeastSquares(lc.time, lc.flux, lc.flux_err)
        res = bls.power(periods, durations, objective="likelihood")
        power = np.asarray(res.power)
        k = int(np.argmax(power))
        best = {"period": float(res.period[k]), "t0": float(res.transit_time[k]),
                "duration": float(res.duration[k]), "depth_raw": float(res.depth[k])}
        used = "astropy BoxLeastSquares (cpu)"
    else:
        r = bls_binned(lc.time, lc.flux, lc.flux_err, periods, durations, backend=backend)
        power = r["power"]
        k = int(np.argmax(power))
        best = {"period": float(r["period"][k]), "t0": float(r["t0"][k]),
                "duration": float(r["duration"][k]), "depth_raw": float(r["depth"][k])}
        used = f"binned BLS on {r['device']}"
    sde, resid = _sde(power)
    # fold t0 to the first transit inside the data
    P = best["period"]
    best["t0"] = float(best["t0"] - np.floor((best["t0"] - lc.time.min()) / P) * P)
    stats = refine_stats(lc, P, best["t0"], best["duration"])
    return to_jsonable({
        "method": "BLS", "backend": used, "period": P, "t0": best["t0"],
        "duration": best["duration"], "duration_hours": best["duration"] * 24,
        "sde": sde, **stats,
        "n_periods_searched": int(len(periods)), "period_range": [min_period, max_period],
        "durations_hours": [float(d * 24) for d in durations],
        "runtime_s": round(_time.time() - t0_clock, 2),
        "_spectrum": {"period": periods, "power": power, "power_detrended": resid},
    })


def _search_tls(lc, min_period, max_period, seed, t0_clock):
    try:
        from transitleastsquares import transitleastsquares
    except ImportError as e:
        raise RuntimeError("TLS is not installed: pip install 'planet-agent[tls]'") from e
    np.random.seed(seed)
    model = transitleastsquares(lc.time, lc.flux, lc.flux_err, verbose=False)
    r = model.power(period_min=min_period, period_max=max_period, show_progress_bar=False,
                    use_threads=1)
    stats = refine_stats(lc, r.period, r.T0, r.duration)
    return to_jsonable({
        "method": "TLS", "backend": "transitleastsquares (cpu)", "period": float(r.period),
        "t0": float(r.T0), "duration": float(r.duration), "duration_hours": float(r.duration) * 24,
        "sde": float(r.SDE), "tls_snr": float(r.snr), **stats,
        "n_periods_searched": int(len(r.periods)), "period_range": [min_period, max_period],
        "runtime_s": round(_time.time() - t0_clock, 2),
        "_spectrum": {"period": np.asarray(r.periods), "power": np.asarray(r.power),
                      "power_detrended": np.asarray(r.power)},
    })


def decimate_spectrum(spec: dict, n_keep: int = 20000) -> dict:
    """Shrink a periodogram for storage, keeping the highest point in each of n_keep bins.

    Full spectra of multi-year light curves have millions of periods (~30 MB each). Peaks,
    which are all that plots and later inspection use, are kept exactly; the full spectrum
    can be recomputed from the cached light curve and the run's settings.
    """
    period = np.asarray(spec["period"], float)
    n = len(period)
    if n <= 2 * n_keep:
        return {k: np.asarray(v) for k, v in spec.items()}
    power = np.asarray(spec["power"], float)
    edges = np.linspace(0, n, n_keep + 1).astype(int)
    idx = np.array([a + int(np.argmax(power[a:b])) for a, b in zip(edges[:-1], edges[1:]) if b > a])
    out = {"period": period[idx]}
    for k, v in spec.items():
        if k != "period":
            out[k] = np.asarray(v)[idx].astype(np.float32)
    out["n_original"] = np.array(n)
    return out


def iterative_search(lc: LightCurveData, max_signals=3, min_sde=9.0, save_dir: Path | None = None,
                     prefix="s", mask_factor: float = 3.0, **kw) -> list[dict]:
    """Find up to ``max_signals`` signals, masking each one before searching again.

    A signal at the same period as an earlier one (or a simple multiple of it) is
    residue of that signal, not a new one; it is marked ``duplicate_of``.
    """
    from .crossmatch import period_match
    signals = []
    work = lc
    for i in range(max_signals):
        if len(work.time) < 100:
            break
        sig = search_once(work, **kw)
        sig["id"] = f"{prefix}{i + 1}"
        spec = sig.pop("_spectrum")
        if save_dir is not None:
            save_dir.mkdir(parents=True, exist_ok=True)
            p = save_dir / f"periodogram_{lc.target.replace(' ', '')}_{sig['id']}.npz"
            np.savez_compressed(p, **decimate_spectrum(spec))
            sig["periodogram_file"] = str(p)
        sig["_spectrum"] = spec
        sig["above_threshold"] = bool(sig["sde"] >= min_sde)
        dup = next((s["id"] for s in signals if period_match(sig["period"], s["period"]) is not None), None)
        if dup:
            sig["duplicate_of"] = dup
        signals.append(sig)
        if not sig["above_threshold"]:
            break
        m = transit_mask(work.time, sig["period"], sig["t0"], sig["duration"], factor=mask_factor)
        work = LightCurveData(work.target, work.time[~m], work.flux[~m], work.flux_err[~m],
                              work.sector[~m], provenance=work.provenance, meta=work.meta)
    return signals
