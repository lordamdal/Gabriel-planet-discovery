"""Diagnostic plots: one readable page per signal."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402


def _binned(x, y, nbins):
    edges = np.linspace(x.min(), x.max(), nbins + 1)
    idx = np.digitize(x, edges) - 1
    xb, yb = [], []
    for i in range(nbins):
        m = idx == i
        if m.sum() > 2:
            xb.append(x[m].mean())
            yb.append(np.median(y[m]))
    return np.array(xb), np.array(yb)


def signal_summary_plot(raw, trend, flat, signal, vetting=None, path: Path | None = None,
                        dpi: int = 110, title: str | None = None) -> Path:
    P, t0, dur = signal["period"], signal["t0"], signal["duration"]
    fig = plt.figure(figsize=(12, 9.5), constrained_layout=True)
    gs = fig.add_gridspec(4, 3)
    ph = ((flat.time - t0 + 0.5 * P) % P) - 0.5 * P

    ax = fig.add_subplot(gs[0, :])
    ax.plot(raw.time, raw.flux, ".", ms=1, color="0.6", rasterized=True)
    if trend is not None and len(trend) == len(raw.time):
        ax.plot(raw.time, trend, "-", lw=0.8, color="C1", label="trend")
    n = np.round((flat.time - t0) / P)
    tt = np.unique(t0 + n * P)
    for x in tt:
        ax.axvline(x, color="C3", alpha=0.25, lw=0.8)
    ax.set_title(title or f"{raw.target}  signal {signal.get('id')}  (red lines: predicted transits)")
    ax.set_ylabel("Normalised flux")
    ax.set_xlabel("Time (BTJD)")

    ax = fig.add_subplot(gs[1, :])
    ax.plot(flat.time, flat.flux, ".", ms=1, color="0.3", rasterized=True)
    ax.set_ylabel("Detrended flux")
    ax.set_xlabel("Time (BTJD)")

    ax = fig.add_subplot(gs[2, 0])
    spec_p = signal.get("_spectrum", {}).get("period")
    if spec_p is not None:
        ax.plot(spec_p, signal["_spectrum"]["power_detrended"], lw=0.6, color="k")
        ax.axvline(P, color="C3", alpha=0.4)
        ax.set_xscale("log")
    ax.set_xlabel("Period (d)")
    ax.set_ylabel("BLS power")
    ax.set_title(f"P = {P:.5f} d   SDE = {signal.get('sde', float('nan')):.1f}")

    ax = fig.add_subplot(gs[2, 1])
    w = np.abs(ph) < 3 * dur
    x = ph[w] * 24
    ax.plot(x, (flat.flux[w] - 1) * 1e6, ".", ms=1.5, color="0.6", rasterized=True)
    if w.sum() > 20:
        xb, yb = _binned(x, (flat.flux[w] - 1) * 1e6, 40)
        ax.plot(xb, yb, "o", ms=3, color="C0")
    ax.axhline(-signal["depth"] * 1e6, color="C3", lw=0.8, ls="--")
    ax.set_xlabel("Hours from mid-transit")
    ax.set_ylabel("ppm")
    ax.set_title(f"Folded: depth {signal['depth'] * 1e6:.0f} ppm, SNR {signal.get('snr', 0):.1f}")

    ax = fig.add_subplot(gs[2, 2])
    ph2 = ((flat.time - t0 + P) % (2 * P)) - P
    for k, (lab, c) in enumerate((("even", "C0"), ("odd", "C2"))):
        sel = (np.abs(ph2 - k * P) < 3 * dur) if k == 0 else (np.abs(np.abs(ph2) - P) < 3 * dur)
        xx = (ph2[sel] - (0 if k == 0 else np.sign(ph2[sel]) * P)) * 24
        if sel.sum() > 20:
            xb, yb = _binned(xx, (flat.flux[sel] - 1) * 1e6, 30)
            ax.plot(xb, yb, "o-", ms=3, lw=0.8, color=c, label=lab)
    ax.legend(fontsize=8)
    ax.set_xlabel("Hours from mid-transit")
    ax.set_title("Odd vs even transits")

    ax = fig.add_subplot(gs[3, 0])
    phs = (((flat.time - t0) / P) % 1.0)
    sel = np.abs(phs - 0.5) < 3 * dur / P
    if sel.sum() > 20:
        xx = (phs[sel] - 0.5) * P * 24
        ax.plot(xx, (flat.flux[sel] - 1) * 1e6, ".", ms=1.5, color="0.6", rasterized=True)
        xb, yb = _binned(xx, (flat.flux[sel] - 1) * 1e6, 30)
        ax.plot(xb, yb, "o", ms=3, color="C1")
    ax.set_xlabel("Hours from phase 0.5")
    ax.set_ylabel("ppm")
    ax.set_title("Secondary eclipse window")

    ax = fig.add_subplot(gs[3, 1])
    if vetting and vetting.get("individual_events"):
        ev = vetting["individual_events"]
        ax.errorbar([e["epoch"] for e in ev], [e["depth"] * 1e6 for e in ev],
                    yerr=[e["depth_err"] * 1e6 for e in ev], fmt="o", ms=3)
        ax.axhline(signal["depth"] * 1e6, color="C3", lw=0.8, ls="--")
    ax.set_xlabel("Transit number")
    ax.set_ylabel("Depth (ppm)")
    ax.set_title("Individual transit depths")

    ax = fig.add_subplot(gs[3, 2])
    ax.axis("off")
    if vetting:
        lines = [f"Verdict: {vetting['verdict'].replace('_', ' ')}", ""]
        for c in vetting["checks"]:
            mark = "ok " if c["passed"] else ("-- " if c["passed"] is None else "FAIL")
            val = c["value"]
            val = f"{val:.4g}" if isinstance(val, float) else val
            lines.append(f"{mark} {c['test']}: {val}")
        ax.text(0, 1, "\n".join(lines[:20]), va="top", family="monospace", fontsize=7.5)
    path = Path(path or f"{raw.target.replace(' ', '')}_{signal.get('id')}.png")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi)
    plt.close(fig)
    return path
