"""Binned box-least-squares (BLS) that runs on numpy (CPU) or torch (GPU).

The algorithm is the standard one (Kovács, Zucker & Mazeh 2002): for each trial
period, fold and bin the light curve, then slide boxes of each trial duration
over the binned phase curve and keep the best delta-chi-square. GPU BLS is not
new (e.g. the TESS QLP pipeline); this module exists so large Slurm batches run
fast, and its results are checked against astropy's BLS in the test suite.
"""

from __future__ import annotations

import math

import numpy as np


def frequency_grid(baseline: float, min_period: float, max_period: float,
                   min_duration: float, oversample: int = 5) -> np.ndarray:
    """Period grid (days) whose phase drift over the baseline is < duration/oversample."""
    fmax, fmin = 1.0 / min_period, 1.0 / max_period
    ratio = 1.0 - min_duration / (oversample * max(baseline, 1e-3))
    ratio = min(max(ratio, 0.5), 1 - 1e-7)
    n = int(math.ceil(math.log(fmin / fmax) / math.log(ratio))) + 1
    freqs = fmax * ratio ** np.arange(n)
    freqs = freqs[freqs >= fmin]
    return np.sort(1.0 / freqs)


def get_backend(name: str = "auto"):
    """Return (xp, device_name). xp is numpy or torch."""
    if name in ("auto", "gpu"):
        try:
            import torch
            if torch.cuda.is_available():
                return torch, f"cuda:{torch.cuda.current_device()} ({torch.cuda.get_device_name()})"
            if name == "gpu":
                raise RuntimeError("backend='gpu' requested but torch cannot see a CUDA device")
        except ImportError:
            if name == "gpu":
                raise RuntimeError("backend='gpu' requested but torch is not installed "
                                   "(pip install 'planet-agent[gpu]')")
    return np, "cpu (numpy)"


MAX_DUTY_CYCLE = 0.15   # longest transit allowed, as a fraction of the period


def bls_binned(time, flux, flux_err, periods, durations, n_bins: int | None = None,
               backend: str = "auto", chunk: int | None = None, max_duty: float = MAX_DUTY_CYCLE):
    """Return dict with per-period best power, depth, duration and t0.

    power is delta chi-square of a box dip relative to a flat line (dips only).
    A duration is only tried at periods where it is at most ``max_duty`` of the orbit,
    so short trial periods do not force long durations out of the whole search.
    """
    xp, device = get_backend(backend)
    t = np.asarray(time, float)
    y = np.asarray(flux, float)
    w = 1.0 / np.asarray(flux_err, float) ** 2
    tref = float(t.min())
    y = y - np.sum(w * y) / np.sum(w)
    periods = np.asarray(periods, float)
    durations = np.asarray(sorted(durations), float)
    if n_bins is None:
        # bin width ~ shortest duration / 3 at the longest period, capped for memory
        n_bins = int(min(max(periods.max() / (durations.min() / 3), 200), 20000))
    n_bins = int(n_bins)
    W = float(w.sum())

    if xp is np:
        T = t - tref
        Y, Wt = y, w
        to_np = lambda a: a  # noqa: E731
    else:
        dev = "cuda"
        T = xp.as_tensor(t - tref, dtype=xp.float64, device=dev)
        Y = xp.as_tensor(y, dtype=xp.float64, device=dev)
        Wt = xp.as_tensor(w, dtype=xp.float64, device=dev)
        to_np = lambda a: a.detach().cpu().numpy()  # noqa: E731

    n = len(t)
    if chunk is None:
        if xp is np:
            budget = 2.5e7                       # elements per chunk
        else:
            # Peak use is about 40 bytes per (period, point) element (phase, bin index and their
            # temporaries). Size chunks from the memory actually free on this GPU, so long
            # multi-sector light curves fit on 24 GB cards as well as 48 GB ones.
            free, _ = xp.cuda.mem_get_info()
            budget = min(4e8, 0.5 * free / 40)
        chunk = max(1, int(budget // max(n, n_bins * 4)))
    best_power = np.zeros(len(periods))
    best_depth = np.zeros(len(periods))
    best_dur = np.zeros(len(periods))
    best_t0 = np.zeros(len(periods))

    c0 = 0
    while c0 < len(periods):
        P = periods[c0:c0 + chunk]
        m = len(P)
        if xp is not np:
            try:
                pw, dp, du, t0 = _chunk_gpu(xp, T, Y, Wt, P, n, n_bins, durations, W, tref, max_duty)
            except xp.cuda.OutOfMemoryError:
                if chunk == 1:
                    raise
                # Same periods, smaller pieces: the result does not depend on the chunk size.
                chunk = max(1, chunk // 2)
                xp.cuda.empty_cache()
                continue
        else:
            Pt = P[:, None]
            phase = np.mod(T[None, :] / Pt, 1.0)
            idx = np.minimum((phase * n_bins).astype(np.int64), n_bins - 1)
            rows = np.repeat(np.arange(m), n)
            flat = (rows * n_bins + idx.ravel())
            sw = np.bincount(flat, weights=np.tile(Wt, m), minlength=m * n_bins).reshape(m, n_bins)
            swy = np.bincount(flat, weights=np.tile(Wt * Y, m), minlength=m * n_bins).reshape(m, n_bins)
            # wrap so boxes can straddle phase 0
            sw2 = np.concatenate([sw, sw], axis=1)
            swy2 = np.concatenate([swy, swy], axis=1)
            cw = np.concatenate([np.zeros((m, 1)), np.cumsum(sw2, axis=1)], axis=1)
            cwy = np.concatenate([np.zeros((m, 1)), np.cumsum(swy2, axis=1)], axis=1)
            j = np.arange(n_bins)[None, :]
            pw = np.zeros(m); dp = np.zeros(m); du = np.zeros(m); t0 = np.zeros(m)
            for d in durations:
                k = np.maximum(np.round(d / P * n_bins).astype(np.int64), 1)[:, None]
                Win = np.take_along_axis(cw, j + k, 1) - cw[:, :n_bins]
                Sin = np.take_along_axis(cwy, j + k, 1) - cwy[:, :n_bins]
                valid = (Win > 0) & (Win < W) & (Sin < 0) & (d <= max_duty * Pt)
                with np.errstate(divide="ignore", invalid="ignore"):
                    power = np.where(valid, Sin ** 2 / (Win * (1 - Win / W)), 0.0)
                jb = power.argmax(axis=1)
                pb = power[np.arange(m), jb]
                better = pb > pw
                kk = k[:, 0]
                pw = np.where(better, pb, pw)
                dp = np.where(better, -Sin[np.arange(m), jb] / Win[np.arange(m), jb], dp)
                du = np.where(better, d, du)
                t0 = np.where(better, tref + P * ((jb + kk / 2.0) / n_bins), t0)
        sl = slice(c0, c0 + m)
        best_power[sl] = to_np(pw)
        best_depth[sl] = to_np(dp)
        best_dur[sl] = to_np(du)
        best_t0[sl] = to_np(t0)
        c0 += m
    return {"period": periods, "power": best_power, "depth": best_depth,
            "duration": best_dur, "t0": best_t0, "device": device, "n_bins": n_bins}


def _chunk_gpu(xp, T, Y, Wt, P, n, n_bins, durations, W, tref, max_duty):
    """Box search for one chunk of trial periods on the GPU (see bls_binned)."""
    m = len(P)
    Pt = xp.as_tensor(P, dtype=xp.float64, device="cuda")[:, None]
    phase = xp.remainder(T[None, :] / Pt, 1.0)
    idx = xp.clamp((phase * n_bins).long(), max=n_bins - 1)
    sw = xp.zeros((m, n_bins), dtype=xp.float64, device="cuda")
    swy = xp.zeros((m, n_bins), dtype=xp.float64, device="cuda")
    sw.scatter_add_(1, idx, Wt.expand(m, n))
    swy.scatter_add_(1, idx, (Wt * Y).expand(m, n))
    sw2 = xp.cat([sw, sw], 1)
    swy2 = xp.cat([swy, swy], 1)
    z = xp.zeros((m, 1), dtype=xp.float64, device="cuda")
    cw = xp.cat([z, xp.cumsum(sw2, 1)], 1)
    cwy = xp.cat([z, xp.cumsum(swy2, 1)], 1)
    j = xp.arange(n_bins, device="cuda")[None, :]
    ar = xp.arange(m, device="cuda")
    pw = xp.zeros(m, dtype=xp.float64, device="cuda")
    dp = xp.zeros_like(pw); du = xp.zeros_like(pw); t0 = xp.zeros_like(pw)
    Pc = Pt[:, 0]
    for d in durations:
        k = xp.clamp(xp.round(d / Pc * n_bins).long(), min=1)[:, None]
        Win = xp.gather(cw, 1, j + k) - cw[:, :n_bins]
        Sin = xp.gather(cwy, 1, j + k) - cwy[:, :n_bins]
        valid = (Win > 0) & (Win < W) & (Sin < 0) & (d <= max_duty * Pt)
        power = xp.where(valid, Sin ** 2 / (Win * (1 - Win / W)).clamp(min=1e-300),
                         xp.zeros_like(Sin))
        pb, jb = power.max(1)
        better = pb > pw
        kk = k[:, 0].double()
        pw = xp.where(better, pb, pw)
        dp = xp.where(better, -Sin[ar, jb] / Win[ar, jb], dp)
        du = xp.where(better, xp.full_like(pw, float(d)), du)
        t0 = xp.where(better, tref + Pc * ((jb.double() + kk / 2.0) / n_bins), t0)
    return pw, dp, du, t0
