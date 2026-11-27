"""Evaluation: injection-recovery, and a blind labelled benchmark (agent vs fixed pipeline).

The labelled benchmark is the paper's main experiment. Targets are known planets
and known false positives (from TOI dispositions). Cross-matching is switched off
("blind"), so neither the pipeline nor the agent can look up the answer. Both
are scored on the same targets with the same tools:

- planet recall: a known planet is promoted ("new_candidate") at its period;
- false-positive rejection: a known false positive is not promoted at its period.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Callable

import numpy as np

from .config import SearchConfig
from .crossmatch import _tap, period_match
from .detrend import flatten
from .provenance import RunLog, sha256_file, utcnow
from .search import search_once
from .synthetic import inject, make_lightcurve

# --------------------------------------------------------------------------- labelled lists


def build_benchmark_list(path: Path, n_planets: int = 25, n_fp: int = 25, seed: int = 1,
                         max_tmag: float = 11.0) -> dict:
    """Draw a reproducible labelled target list from the NASA Exoplanet Archive TOI table.

    planet: TFOPWG disposition CP or KP (confirmed / known planet)
    false_positive: TFOPWG disposition FP (false positive)
    The query text, retrieval time and output checksum are stored next to the list.
    """
    q = ("select tid,toi,pl_orbper,pl_trandep,st_tmag,tfopwg_disp from toi "
         f"where tfopwg_disp in ('CP','KP','FP') and st_tmag < {max_tmag} and pl_orbper > 0.5 "
         "and pl_orbper < 15")
    rows = _tap(q)
    rng = np.random.default_rng(seed)
    out = []
    for label, disps, n in (("planet", ("CP", "KP"), n_planets), ("false_positive", ("FP",), n_fp)):
        pool = [r for r in rows if r.get("tfopwg_disp") in disps]
        seen, pick = set(), []
        for i in rng.permutation(len(pool)):
            r = pool[i]
            if r["tid"] in seen:          # one entry per star keeps scoring unambiguous
                continue
            seen.add(r["tid"])
            pick.append(r)
            if len(pick) >= n:
                break
        for r in pick:
            out.append({"target": f"TIC {r['tid']}", "label": label, "expected_period": r["pl_orbper"],
                        "toi": r["toi"], "disposition": r["tfopwg_disp"],
                        "depth_ppm": r.get("pl_trandep"), "tmag": r.get("st_tmag")})
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    meta = {"query": q, "retrieved_utc": utcnow(), "seed": seed, "n": len(out),
            "source": "NASA Exoplanet Archive TOI table (TAP)", "sha256": sha256_file(path)}
    path.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def read_labels(path: Path) -> list[dict]:
    with open(path) as f:
        rows = [r for r in csv.DictReader(f) if not r["target"].startswith("#")]
    for r in rows:
        r["expected_period"] = float(r["expected_period"]) if r.get("expected_period") else None
    return rows


def score(results: list[dict], labels: list[dict], tol: float = 0.01) -> dict:
    by_t = {r["target"]: r for r in results}
    per, tp, fn, tn, fpos = [], 0, 0, 0, 0
    for lab in labels:
        r = by_t.get(lab["target"], {})
        sigs = r.get("signals_reported", [])
        P = lab.get("expected_period")
        at_p = [s for s in sigs if P and period_match(s["period"], P, tol) == 1.0]
        promoted = [s for s in (at_p if P else sigs) if s["classification"] == "new_candidate"]
        if lab["label"] == "planet":
            ok = bool(promoted)
            tp += ok
            fn += not ok
        else:
            ok = not promoted
            tn += ok
            fpos += not ok
        per.append({"target": lab["target"], "label": lab["label"], "expected_period": P,
                    "found_at_period": bool(at_p), "promoted": bool(promoted), "correct": ok,
                    "classes": [s["classification"] for s in sigs], "status": r.get("status")})
    n_pl, n_fp = tp + fn, tn + fpos
    return {"planet_recall": tp / n_pl if n_pl else None,
            "false_positive_rejection": tn / n_fp if n_fp else None,
            "accuracy": (tp + tn) / len(labels) if labels else None,
            "counts": {"planets": n_pl, "false_positives": n_fp, "tp": tp, "fn": fn, "tn": tn,
                       "fp_promoted": fpos},
            "per_target": per}


def run_labelled(labels_path: Path, cfg: SearchConfig, mode: str = "pipeline",
                 progress: Callable[[str], None] | None = None, agent_kwargs: dict | None = None,
                 limit: int | None = None) -> dict:
    labels = read_labels(Path(labels_path))[:limit]
    targets = [lab["target"] for lab in labels]
    if mode == "pipeline":
        from .pipeline import run_hunt
        out = run_hunt(targets, cfg, name="bench-pipeline", progress=progress, blind=True,
                       title="Blind benchmark: fixed pipeline")
        results = out["results"]
        run_dir = out["run_dir"]
        extra = {}
    elif mode == "agent":
        from .agent import run_agent
        results, extra, run_dirs = [], {"usage": {}, "tool_calls": 0}, []
        for i, t in enumerate(targets, 1):
            if progress:
                progress(f"[{i}/{len(targets)}] agent on {t}")
            a = run_agent(f"Search {t} for transiting planets and classify every significant signal.",
                          cfg, progress=progress, name=f"bench-agent-{t}", blind=True,
                          **(agent_kwargs or {}))
            summ = json.loads((Path(a["run_dir"]) / "summary.json").read_text())
            results += summ["results"] or [{"target": t, "signals_reported": [], "status": "no_report"}]
            run_dirs.append(a["run_dir"])
            extra["tool_calls"] += a["tool_calls"]
            for k, v in a["usage"].items():
                extra["usage"][k] = extra["usage"].get(k, 0) + v
            extra.setdefault("grounding_failures", 0)
            extra["grounding_failures"] += 0 if a["grounding_audit"]["passed"] else 1
        run_dir = run_dirs[-1] if run_dirs else None
        extra["run_dirs"] = run_dirs
    else:
        raise ValueError("mode must be 'pipeline' or 'agent'")
    sc = score(results, labels)
    res = {"mode": mode, "labels": str(labels_path), "labels_sha256": sha256_file(labels_path),
           "n_targets": len(labels), "scores": sc, **extra, "run_dir": run_dir, "finished_utc": utcnow()}
    out_path = Path(cfg.runs_dir) / f"benchmark_{mode}_{Path(labels_path).stem}.json"
    out_path.write_text(json.dumps(res, indent=2, default=str))
    res["output"] = str(out_path)
    return res


# --------------------------------------------------------------------------- injection-recovery


def injection_grid(cfg: SearchConfig, periods=(1.5, 3.0, 6.0, 10.0), depths_ppm=(300, 600, 1200, 2500),
                   n_per_cell: int = 3, noise_ppm: float = 800.0, n_sectors: int = 2,
                   cadence_min: float = 2.0, progress: Callable[[str], None] | None = None) -> dict:
    """Inject box-ish transits into synthetic TESS-like noise and measure recovery."""
    log = RunLog(cfg.runs_dir, "injection-recovery", config=cfg.as_dict(),
                 extra={"mode": "injection", "periods": list(periods), "depths_ppm": list(depths_ppm),
                        "n_per_cell": n_per_cell, "noise_ppm": noise_ppm})
    rng = np.random.default_rng(cfg.seed)
    rows = []
    total = len(periods) * len(depths_ppm) * n_per_cell
    k = 0
    for P in periods:
        for d in depths_ppm:
            for j in range(n_per_cell):
                k += 1
                seed = int(rng.integers(1 << 31))
                base = make_lightcurve(f"INJ-{k}", n_sectors=n_sectors, noise_ppm=noise_ppm,
                                       cadence_min=cadence_min, seed=seed)
                t0 = float(base.time.min() + rng.random() * P)
                dur = float(np.clip(0.1 * (P / 3.0) ** (1 / 3), 0.05, 0.3))   # ~sun-like star
                lc = inject(base, P, t0, dur, d * 1e-6)
                fl, _, _ = flatten(lc, cfg.detrend_window_days, cfg.detrend_method)
                s = search_once(fl, min_period=cfg.min_period_days, max_period=cfg.max_period_days,
                                durations_hours=tuple(cfg.durations_hours), oversample=cfg.oversample,
                                backend=cfg.backend, seed=seed)
                ok = period_match(s["period"], P, 0.01) == 1.0 and s["sde"] >= cfg.min_sde
                row = {"period": P, "depth_ppm": d, "trial": j, "seed": seed, "t0": t0,
                       "duration_days": dur, "found_period": s["period"], "sde": s["sde"],
                       "snr": s.get("snr"), "recovered": bool(ok)}
                rows.append(row)
                log.event("injection", **row)
                if progress:
                    progress(f"injection {k}/{total}: P={P} d, {d} ppm -> "
                             f"{'recovered' if ok else 'missed'} (SDE {s['sde']:.1f})")
    csv_path = log.dir / "injection_recovery.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    grid = np.array([[np.mean([r["recovered"] for r in rows if r["period"] == P and r["depth_ppm"] == d])
                      for P in periods] for d in depths_ppm])
    png = _grid_plot(grid, periods, depths_ppm, log.dir / "injection_recovery.png", noise_ppm)
    summary = {"run_dir": str(log.dir), "csv": str(csv_path), "plot": str(png),
               "recovery_fraction": grid.tolist(), "periods": list(periods),
               "depths_ppm": list(depths_ppm), "n_per_cell": n_per_cell}
    log.write_json("injection_summary.json", summary)
    log.close()
    return summary


def _grid_plot(grid, periods, depths, path, noise_ppm):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(5.5, 4.2), constrained_layout=True)
    im = ax.imshow(grid, origin="lower", vmin=0, vmax=1, cmap="viridis", aspect="auto")
    ax.set_xticks(range(len(periods)), [str(p) for p in periods])
    ax.set_yticks(range(len(depths)), [str(d) for d in depths])
    for i in range(len(depths)):
        for j in range(len(periods)):
            ax.text(j, i, f"{grid[i, j]:.2f}", ha="center", va="center",
                    color="w" if grid[i, j] < 0.6 else "k", fontsize=9)
    ax.set_xlabel("Injected period (d)")
    ax.set_ylabel("Injected depth (ppm)")
    ax.set_title(f"Recovery fraction ({noise_ppm:.0f} ppm noise per 2-min point)")
    fig.colorbar(im, ax=ax, label="fraction recovered")
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path
