"""The tool layer shared by the fixed pipeline, the Claude agent and the MCP server.

Every call goes through :meth:`Workspace.call`, which validates arguments, runs
the tool, and writes both the call and a compact copy of the result to the run's
``events.jsonl``. The agent cannot touch data any other way, so the log is a
complete record of what it did.
"""

from __future__ import annotations

import csv
import json
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import crossmatch as xm
from .centroid import centroid_test as _centroid
from .config import SearchConfig
from .data import (DataUnavailable, LightCurveData, canonical_target, fetch_lightcurve, fetch_star,
                   load_lightcurve_file)
from .detrend import clean, flatten
from .plots import signal_summary_plot
from .provenance import RunLog, sha256_file, to_jsonable, utcnow
from .search import iterative_search, refine_stats, search_once, transit_mask
from .synthetic import inject
from .vetting import vet_signal

CLASSIFICATIONS = ("new_candidate", "known_planet_recovered", "known_toi_or_ctoi_recovered",
                   "astrophysical_false_positive", "false_alarm", "inconclusive")


@dataclass
class TargetState:
    name: str
    raw: LightCurveData | None = None
    clean: LightCurveData | None = None
    flat: LightCurveData | None = None
    trend: np.ndarray | None = None
    star: dict | None = None
    signals: dict = field(default_factory=dict)
    vetting: dict = field(default_factory=dict)
    crossmatch: dict = field(default_factory=dict)
    centroid: dict = field(default_factory=dict)
    plots: dict = field(default_factory=dict)
    reports: dict = field(default_factory=dict)
    preregistrations: dict = field(default_factory=dict)
    n_user_signals: int = 0


def _public(sig: dict) -> dict:
    return {k: v for k, v in sig.items() if not k.startswith("_")}


class ToolError(Exception):
    pass


class Workspace:
    def __init__(self, cfg: SearchConfig, runlog: RunLog, progress: Callable[[str], None] | None = None,
                 synthetic: dict[str, LightCurveData] | None = None, blind: bool = False):
        self.cfg = cfg
        self.blind = blind                    # blind benchmark: no catalogue look-ups
        self.log = runlog
        self.targets: dict[str, TargetState] = {}
        self.progress = progress or (lambda msg: None)
        self.synthetic = synthetic or {}      # name -> LightCurveData, for demos and tests

    # ------------------------------------------------------------------ helpers
    def _t(self, target: str, need: str | None = None) -> TargetState:
        name = canonical_target(target)
        st = self.targets.get(name)
        if st is None:
            if need:
                raise ToolError(f"{name} has no light curve yet. Call fetch_light_curve first.")
            st = self.targets[name] = TargetState(name)
        if need in ("raw", "flat") and st.raw is None:
            raise ToolError(f"{name} has no light curve yet. Call fetch_light_curve first.")
        if need == "flat" and st.flat is None:
            raise ToolError(f"{name} is not detrended yet. Call detrend first.")
        return st

    def _sig(self, st: TargetState, signal_id: str) -> dict:
        if signal_id not in st.signals:
            raise ToolError(f"Unknown signal '{signal_id}' for {st.name}. Known: {list(st.signals)}")
        return st.signals[signal_id]

    def call(self, name: str, args: dict | None = None, caller: str = "pipeline") -> dict:
        args = dict(args or {})
        spec = TOOL_SPECS.get(name)
        if spec is None:
            res = {"ok": False, "error": f"unknown tool {name}"}
            self.log.event("tool_error", tool=name, args=args, caller=caller, result=res)
            return res
        missing = [k for k in spec["input_schema"].get("required", []) if k not in args]
        if missing:
            res = {"ok": False, "error": f"missing required argument(s): {missing}"}
            self.log.event("tool_error", tool=name, args=args, caller=caller, result=res)
            return res
        self.log.event("tool_call", tool=name, args=args, caller=caller)
        t0 = time.time()
        try:
            out = getattr(self, "tool_" + name)(**args)
            res = {"ok": True, **to_jsonable(out)}
        except (ToolError, DataUnavailable, ValueError) as e:
            res = {"ok": False, "error": str(e)}
        except Exception as e:  # keep the agent alive; record the traceback
            res = {"ok": False, "error": f"{type(e).__name__}: {e}",
                   "traceback": traceback.format_exc(limit=4)}
        res["runtime_s"] = round(time.time() - t0, 2)
        self.log.event("tool_result", tool=name, caller=caller, result=res)
        return res

    # ------------------------------------------------------------------ tools
    def tool_fetch_light_curve(self, target: str, sectors: list[int] | None = None,
                               author: str | None = None, exptime: int | None = None,
                               mission: str | None = None) -> dict:
        st = self._t(target)
        self.progress(f"{st.name}: fetching light curves")
        if st.name in self.synthetic:
            lc = self.synthetic[st.name]
        else:
            lc = fetch_lightcurve(st.name, self.cfg.cache_dir, mission=mission or self.cfg.mission,
                                  author=author or self.cfg.author,
                                  exptime=exptime if exptime is not None else self.cfg.exptime,
                                  sectors=sectors, flux_column=self.cfg.flux_column,
                                  offline=self.cfg.offline,
                                  progress=lambda m: self.progress(f"{st.name}: {m}"))
        st.raw = lc
        st.flat = st.trend = None
        st.signals.clear(); st.vetting.clear(); st.crossmatch.clear(); st.centroid.clear()
        if st.name in self.synthetic:
            st.star = lc.meta.get("star") or fetch_star(None, self.cfg.cache_dir, offline=True)
        else:
            st.star = fetch_star(st.name, self.cfg.cache_dir, offline=self.cfg.offline)
        c, info = clean(lc, self.cfg.sigma_clip_upper)
        st.clean = c
        self.log.event("data_provenance", target=st.name, files=lc.provenance, meta=lc.meta)
        return {"light_curve": c.summary(), "cleaning": info, "star": st.star}

    def tool_load_local_light_curve(self, path: str, target: str | None = None) -> dict:
        lc = load_lightcurve_file(path, target)
        st = self._t(lc.target)
        st.raw = lc
        st.star = fetch_star(lc.target, self.cfg.cache_dir, offline=self.cfg.offline)
        st.clean, info = clean(lc, self.cfg.sigma_clip_upper)
        self.log.event("data_provenance", target=st.name, files=lc.provenance)
        return {"light_curve": st.clean.summary(), "cleaning": info, "star": st.star}

    def tool_detrend(self, target: str, window_days: float | None = None,
                     method: str | None = None) -> dict:
        st = self._t(target, need="raw")
        if st.clean is None:
            raise ToolError("no light curve loaded")
        self.progress(f"{st.name}: detrending")
        w = window_days or self.cfg.detrend_window_days
        m = method or self.cfg.detrend_method
        # keep any already-found transits out of the trend fit
        mask = np.zeros(len(st.clean.time), bool)
        for s in st.signals.values():
            mask |= transit_mask(st.clean.time, s["period"], s["t0"], s["duration"], 1.5)
        flat, trend, info = flatten(st.clean, w, m, mask=mask if mask.any() else None)
        st.flat, st.trend = flat, trend
        info["masked_points"] = int(mask.sum())
        return {"detrend": info, "light_curve": flat.summary()}

    def tool_search_transits(self, target: str, min_period: float | None = None,
                             max_period: float | None = None, method: str | None = None,
                             max_signals: int | None = None, durations_hours: list[float] | None = None
                             ) -> dict:
        st = self._t(target, need="flat")
        self.progress(f"{st.name}: transit search")
        sigs = iterative_search(
            st.flat, max_signals=max_signals or self.cfg.max_signals, min_sde=self.cfg.min_sde,
            save_dir=self.log.artifacts, prefix="s",
            min_period=min_period or self.cfg.min_period_days,
            max_period=max_period or self.cfg.max_period_days,
            durations_hours=tuple(durations_hours or self.cfg.durations_hours),
            oversample=self.cfg.oversample, method=method or self.cfg.search_method,
            backend=self.cfg.backend, seed=self.cfg.seed)
        for s in sigs:
            st.signals[s["id"]] = s
        return {"n_signals": len(sigs), "detection_threshold_sde": self.cfg.min_sde,
                "signals": [_summ(s) for s in sigs]}

    def tool_fold_at_period(self, target: str, period: float, t0: float | None = None,
                            duration_hours: float | None = None) -> dict:
        """Evaluate a user- or agent-specified ephemeris (e.g. 2x or 0.5x a found period)."""
        st = self._t(target, need="flat")
        if t0 is None or duration_hours is None:
            s = search_once(st.flat, min_period=period * 0.999, max_period=period * 1.001,
                            durations_hours=tuple(self.cfg.durations_hours), oversample=20,
                            backend="cpu")
            t0 = s["t0"] if t0 is None else t0
            duration_hours = s["duration_hours"] if duration_hours is None else duration_hours
            sde = s["sde"]
        else:
            sde = None
        dur = duration_hours / 24
        stats = refine_stats(st.flat, period, t0, dur)
        st.n_user_signals += 1
        sid = f"u{st.n_user_signals}"
        sig = {"id": sid, "method": "fold", "period": period, "t0": t0, "duration": dur,
               "duration_hours": duration_hours, "sde": sde if sde is not None else float("nan"),
               **stats}
        st.signals[sid] = sig
        return {"signal": _summ(sig), "note": "sde is from a narrow search around this period and "
                "is not comparable to a full-search SDE" if sde is not None else
                "sde not computed for a fully specified ephemeris"}

    def tool_vet_signal(self, target: str, signal_id: str) -> dict:
        st = self._t(target, need="flat")
        sig = self._sig(st, signal_id)
        self.progress(f"{st.name}: vetting {signal_id}")
        v = vet_signal(st.clean, st.flat, sig, st.star, self.cfg)
        st.vetting[signal_id] = v
        compact = {k: v[k] for k in ("signal_id", "verdict", "failed_false_alarm_tests",
                                     "failed_false_positive_tests", "cautions", "implied_radius_earth",
                                     "notes")}
        compact["checks"] = [{k: c[k] for k in ("test", "value", "threshold", "passed")}
                             for c in v["checks"]]
        compact["leo_vetter"] = {"fails": v["leo_vetter"].get("fails"),
                                 "error": v["leo_vetter"].get("error"),
                                 "available": v["leo_vetter"].get("available")}
        compact["n_individual_events"] = len(v["individual_events"])
        return compact

    def tool_crossmatch_signal(self, target: str, signal_id: str) -> dict:
        if self.blind:
            raise ToolError("cross-match is disabled in this blind benchmark run; judge the signal "
                            "from the data alone")
        st = self._t(target, need="flat")
        sig = self._sig(st, signal_id)
        self.progress(f"{st.name}: cross-matching {signal_id}")
        if st.name in self.synthetic:
            r = simulated_crossmatch(st.name, sig, self.synthetic[st.name].meta.get("simulated_catalog", []))
        else:
            r = xm.crossmatch(st.name, sig, st.star or {}, self.cfg.cache_dir, offline=self.cfg.offline)
        st.crossmatch[signal_id] = r
        cats = {}
        for k, v in r.get("catalogs", {}).items():
            cats[k] = {kk: v.get(kk) for kk in ("status", "source", "retrieved_utc", "error",
                                                "matches", "n_known_in_system", "n_tois_on_star",
                                                "n_ctois_on_star", "in_catalog",
                                                "n_possible_blend_sources",
                                                "flux_fraction_from_neighbors", "dispositions")
                       if v.get(kk) is not None}
        return {"is_known": r.get("is_known"), "core_catalogs_checked": r.get("core_catalogs_checked"),
                "unavailable": r.get("unavailable"), "summary": r.get("summary"), "catalogs": cats}

    def tool_centroid_test(self, target: str, signal_id: str) -> dict:
        st = self._t(target, need="flat")
        sig = self._sig(st, signal_id)
        if st.name in self.synthetic:
            r = {"status": "unavailable", "error": "synthetic target has no pixel data"}
        else:
            self.progress(f"{st.name}: centroid test {signal_id}")
            r = _centroid(st.name, sig, self.cfg.cache_dir, offline=self.cfg.offline)
        st.centroid[signal_id] = r
        return r

    def tool_injection_test(self, target: str, period: float, depth_ppm: float,
                            duration_hours: float = 2.0, n_trials: int = 5) -> dict:
        """Inject fake transits into this star's own data and see if the search finds them."""
        st = self._t(target, need="raw")
        rng = np.random.default_rng(self.cfg.seed)
        rec = []
        for i in range(int(min(n_trials, 20))):
            t0 = float(st.clean.time.min() + rng.random() * period)
            lc = inject(st.clean, period, t0, duration_hours / 24, depth_ppm * 1e-6)
            fl, _, _ = flatten(lc, self.cfg.detrend_window_days, self.cfg.detrend_method)
            s = search_once(fl, min_period=self.cfg.min_period_days,
                            max_period=self.cfg.max_period_days,
                            durations_hours=tuple(self.cfg.durations_hours),
                            oversample=self.cfg.oversample, backend=self.cfg.backend)
            ok = (xm.period_match(s["period"], period, 0.01) == 1.0 and s["sde"] >= self.cfg.min_sde)
            rec.append({"trial": i, "t0": t0, "found_period": s["period"], "sde": s["sde"],
                        "recovered": bool(ok)})
            self.progress(f"{st.name}: injection {i + 1}/{n_trials}")
        frac = float(np.mean([r["recovered"] for r in rec])) if rec else 0.0
        return {"injected": {"period": period, "depth_ppm": depth_ppm,
                             "duration_hours": duration_hours},
                "recovery_fraction": frac, "trials": rec}

    def tool_plot_signal(self, target: str, signal_id: str) -> dict:
        st = self._t(target, need="flat")
        sig = self._sig(st, signal_id)
        p = signal_summary_plot(st.clean, st.trend, st.flat, sig, st.vetting.get(signal_id),
                                path=self.log.artifacts / f"{st.name.replace(' ', '')}_{signal_id}.png")
        st.plots[signal_id] = str(p)
        return {"plot_path": str(p), "_image_path": str(p)}

    def tool_preregister_transits(self, target: str, signal_id: str, start_btjd: float,
                                  end_btjd: float) -> dict:
        """Freeze predicted transit times before new data are examined (pre-registration)."""
        st = self._t(target, need="flat")
        sig = self._sig(st, signal_id)
        P, t0, dur = sig["period"], sig["t0"], sig["duration"]
        snr = max(sig.get("snr", 1.0), 1.0)
        span = max((st.flat.time.max() - st.flat.time.min()) / P, 1.0)
        sig_t0 = dur / (2 * snr)                       # rough timing precision of the fold
        sig_p = np.sqrt(2) * sig_t0 / span
        n0 = int(np.ceil((start_btjd - t0) / P))
        n1 = int(np.floor((end_btjd - t0) / P))
        if n1 - n0 > 2000:
            raise ToolError("window too long (more than 2000 transits)")
        rows = [{"epoch": n, "mid_btjd": t0 + n * P, "mid_bjd_tdb": t0 + n * P + 2457000.0,
                 "sigma_days": float(np.hypot(sig_t0, n * sig_p)), "duration_hours": dur * 24}
                for n in range(n0, n1 + 1)]
        out_dir = self.log.dir / "preregistration"
        out_dir.mkdir(exist_ok=True)
        stem = f"{st.name.replace(' ', '')}_{signal_id}"
        csv_path = out_dir / f"{stem}_predictions.csv"
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["epoch"])
            w.writeheader()
            w.writerows(rows)
        digest = sha256_file(csv_path)
        meta = {"target": st.name, "signal_id": signal_id, "frozen_utc": utcnow(),
                "ephemeris": {"period": P, "t0_btjd": t0, "duration_hours": dur * 24},
                "window_btjd": [start_btjd, end_btjd], "n_predicted": len(rows),
                "predictions_file": csv_path.name, "predictions_sha256": digest,
                "uncertainty_note": "sigma is a rough estimate (duration / 2 SNR); fit the "
                                    "transits for publication-grade ephemerides",
                "data_used": sorted(set(int(s) for s in np.unique(st.flat.sector)))}
        (out_dir / f"{stem}_registration.json").write_text(json.dumps(to_jsonable(meta), indent=2))
        st.preregistrations[signal_id] = meta
        return meta

    def tool_report_candidate(self, target: str, signal_id: str, classification: str,
                              summary: str) -> dict:
        """Write the final record for a signal. Refuses claims the evidence does not support."""
        st = self._t(target, need="flat")
        sig = self._sig(st, signal_id)
        if classification not in CLASSIFICATIONS:
            raise ToolError(f"classification must be one of {CLASSIFICATIONS}")
        v = st.vetting.get(signal_id)
        x = st.crossmatch.get(signal_id)
        problems = []
        if v is None:
            problems.append("vet_signal has not been run for this signal")
        if x is None and not self.blind:
            problems.append("crossmatch_signal has not been run for this signal")
        if self.blind and classification.startswith("known_"):
            problems.append("known_* classifications need a cross-match, which is off in blind mode")
        if classification == "new_candidate":
            if v is not None and v["verdict"] != "passes_automated_vetting":
                problems.append(f"vetting verdict is '{v['verdict']}', not passes_automated_vetting")
            if x is not None and x.get("is_known") is not False:
                problems.append("cross-match did not establish the signal is unknown "
                                f"(is_known={x.get('is_known')}, unavailable={x.get('unavailable')})")
        if classification == "known_planet_recovered" and x is not None:
            if not (x.get("catalogs", {}).get("confirmed_planets", {}).get("matches")):
                problems.append("no confirmed planet in the archive matches this period")
        if problems:
            raise ToolError("report refused: " + "; ".join(problems))
        record = {
            "schema": "planet-agent/candidate-report/v1",
            "blind_benchmark": self.blind,
            "status_statement": ("This is a transit-signal report produced by automated software. "
                                 "It is not a confirmed or validated planet."),
            "target": st.name, "signal_id": signal_id, "classification": classification,
            "summary": summary, "signal": _public(sig), "star": st.star,
            "vetting": v, "crossmatch": x, "centroid": st.centroid.get(signal_id),
            "preregistration": st.preregistrations.get(signal_id),
            "data_provenance": st.raw.provenance if st.raw else None,
            "plot": st.plots.get(signal_id), "run_id": self.log.run_id, "written_utc": utcnow(),
            "next_steps": NEXT_STEPS.get(classification, []),
        }
        p = self.log.write_json(f"candidates/{st.name.replace(' ', '')}_{signal_id}.json", record)
        st.reports[signal_id] = record
        return {"report_file": str(p), "classification": classification}

    # ------------------------------------------------------------------ finding new data
    def _radec(self, target: str) -> tuple[float, float]:
        st = self._t(target)
        star = st.star
        if not star or star.get("ra") is None:
            star = fetch_star(st.name, self.cfg.cache_dir, offline=self.cfg.offline)
        if star.get("ra") is None:
            raise ToolError(f"No coordinates for {st.name} in the TIC.")
        return float(star["ra"]), float(star["dec"])

    def tool_list_candidates(self, classes: list[str] | None = None) -> dict:
        from . import scout
        cl = tuple(classes or ["new_candidate"])
        bad = [c for c in cl if c not in CLASSIFICATIONS]
        if bad:
            raise ToolError(f"unknown classes {bad}; use {list(CLASSIFICATIONS)}")
        items = scout.candidates_from_runs(self.cfg.runs_dir, classes=cl)
        for it in items:
            it["depth_ppm"] = round(it.pop("depth") * 1e6, 1)
            it["duration_hours"] = round(it.pop("duration") * 24, 3)
        return {"runs_dir": str(self.cfg.runs_dir), "classes": list(cl), "n": len(items), "signals": items}

    def tool_list_new_sectors(self, target: str, used_sectors: list[int] | None = None) -> dict:
        from . import scout
        st = self._t(target)
        ra, dec = self._radec(st.name)
        if used_sectors is None and st.raw is not None:
            used_sectors = sorted({int(x) for x in np.unique(st.raw.sector) if x >= 0})
        avail = scout.ffi_sectors(ra, dec)
        used = set(used_sectors or [])
        return {"target": st.name, "source": "MAST TESSCut sector list (released FFI sectors)",
                "ffi_sectors": avail, "used_sectors": sorted(used),
                "new_sectors": [x for x in avail if x not in used],
                "note": "used_sectors come from the loaded light curve or the argument; with neither, "
                        "every released sector is listed as new."}

    def tool_check_new_data(self, target: str, period: float, t0: float, duration_hours: float,
                            used_sectors: list[int], depth_ppm: float | None = None) -> dict:
        from . import scout
        st = self._t(target)
        ra, dec = self._radec(st.name)
        new = [x for x in scout.ffi_sectors(ra, dec) if x not in set(used_sectors)]
        if not new:
            return {"target": st.name, "new_sectors": [], "status": "no_new_sectors"}
        self.progress(f"{st.name}: checking the ephemeris in {len(new)} new sector(s)")
        lc = scout.new_sector_lightcurve(st.name, new, ra, dec, self.cfg.cache_dir,
                                         progress=lambda m: self.progress(m))
        self.log.event("data_provenance", target=st.name, files=lc.provenance, purpose="check_new_data")
        chk = scout.check_ephemeris(lc, period, t0, duration_hours / 24,
                                    depth_ppm * 1e-6 if depth_ppm else None)
        for k in ("depth", "depth_err", "null_depth_mean", "null_depth_std", "expected_depth"):
            if chk.get(k) is not None:
                chk[k + "_ppm"] = round(chk.pop(k) * 1e6, 1)
        chk.pop("timing_scan_depth", None); chk.pop("timing_scan_hours", None)
        return {"target": st.name, "new_sectors": new, "data": lc.provenance, **chk}

    def tool_propose_targets(self, kind: str, n: int) -> dict:
        from . import scout
        if not 1 <= int(n) <= 2000:
            raise ToolError("n must be between 1 and 2000")
        out = self.log.dir / f"proposed_{kind}_{int(n)}.txt"
        r = scout.propose_targets(kind, int(n), self.cfg.runs_dir, out, progress=self.progress)
        r["note"] = ("List written only. Searching it is a separate GPU job that a person submits "
                     "(slurm/hunt_array.sbatch).")
        return r

    def tool_target_status(self, target: str) -> dict:
        st = self._t(target)
        return {"target": st.name, "has_light_curve": st.raw is not None, "detrended": st.flat is not None,
                "signals": {k: {"period": s["period"], "sde": s.get("sde"),
                                "vetted": k in st.vetting,
                                "verdict": st.vetting.get(k, {}).get("verdict"),
                                "crossmatched": k in st.crossmatch,
                                "is_known": st.crossmatch.get(k, {}).get("is_known"),
                                "reported": k in st.reports} for k, s in st.signals.items()}}


def simulated_crossmatch(target: str, sig: dict, catalog: list[dict]) -> dict:
    """Cross-match for synthetic demo targets against a made-up catalogue.

    It is labelled 'simulated' everywhere, and it never counts as a real check, so a
    synthetic signal can be called a known (simulated) planet but never a new candidate.
    """
    matches = [dict(c, harmonic=xm.period_match(sig["period"], c["period"])) for c in catalog]
    matches = [m for m in matches if m["harmonic"] is not None]
    return {"target": target, "signal_id": sig.get("id"), "period": sig["period"],
            "is_known": True if matches else None, "core_catalogs_checked": False,
            "unavailable": ["toi", "ctoi", "tess_eclipsing_binaries", "gaia_neighbors"],
            "summary": ([f"simulated catalogue: {m['name']} (period ratio {m['harmonic']:.3g})"
                         for m in matches] or ["synthetic target: no real catalogue can be checked"]),
            "catalogs": {"confirmed_planets": {"status": "simulated",
                                               "source": "simulated demo catalogue (not real)",
                                               "matches": [{"pl_name": m["name"], "pl_orbper": m["period"],
                                                            "harmonic": m["harmonic"]} for m in matches]}},
            "checked_utc": utcnow(), "simulated": True}


NEXT_STEPS = {
    "new_candidate": [
        "Check ExoFOP-TESS by hand for any notes on the star.",
        "Run TRICERATOPS for a false-positive probability.",
        "Inspect pixel data and high-resolution imaging for nearby stars.",
        "Fit the transits (e.g. juliet/exoplanet) for a publication-grade ephemeris.",
        "If it survives, submit a CTOI via ExoFOP and request follow-up (SG1 photometry, RVs).",
    ],
    "inconclusive": ["More sectors or better detrending may settle it; re-run when new data arrive."],
}


def _summ(s: dict) -> dict:
    keys = ("id", "method", "period", "t0", "duration_hours", "depth", "depth_err", "snr", "sde",
            "n_transits_observed", "above_threshold", "duplicate_of", "backend", "n_periods_searched",
            "runtime_s")
    out = {k: s.get(k) for k in keys if k in s}
    if "depth" in out and out["depth"] is not None:
        out["depth_ppm"] = round(out["depth"] * 1e6, 1)
    return to_jsonable(out)


def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


T = {"type": "string", "description": "Target, e.g. 'TIC 261136679'"}
SID = {"type": "string", "description": "Signal id returned by search_transits or fold_at_period, e.g. 's1'"}
NUM = {"type": "number"}

TOOL_SPECS: dict[str, dict] = {
    "fetch_light_curve": {
        "description": "Download (or read from cache) all TESS/Kepler light curves of a star, clean "
                       "them, and look up stellar parameters in the TESS Input Catalog. Call first.",
        "input_schema": _obj({"target": T,
                              "sectors": {"type": "array", "items": {"type": "integer"},
                                          "description": "Optional subset of sectors"},
                              "author": {"type": "string", "description": "SPOC (default), QLP, TESS-SPOC, Kepler"},
                              "exptime": {"type": "integer", "description": "Cadence in seconds (120 default)"},
                              "mission": {"type": "string"}}, ["target"])},
    "load_local_light_curve": {
        "description": "Load a light curve from a local FITS or CSV (time,flux,flux_err) file.",
        "input_schema": _obj({"path": {"type": "string"}, "target": {"type": "string"}}, ["path"])},
    "detrend": {
        "description": "Remove stellar variability with a robust sliding filter (wotan). The window "
                       "should be ~3x the longest transit you care about. Already-found transits are "
                       "masked from the trend fit.",
        "input_schema": _obj({"target": T, "window_days": NUM,
                              "method": {"type": "string", "description": "biweight (default), median, ..."}},
                             ["target"])},
    "search_transits": {
        "description": "Search the detrended light curve for periodic transits (BLS or TLS), masking "
                       "each signal and searching again. Returns signals with period, depth, SNR, SDE.",
        "input_schema": _obj({"target": T, "min_period": NUM, "max_period": NUM,
                              "method": {"type": "string", "enum": ["bls", "tls"]},
                              "max_signals": {"type": "integer"},
                              "durations_hours": {"type": "array", "items": NUM}}, ["target"])},
    "fold_at_period": {
        "description": "Evaluate a specific ephemeris (for example twice a found period, to test "
                       "for an eclipsing binary). Creates a new signal id that can be vetted.",
        "input_schema": _obj({"target": T, "period": NUM, "t0": NUM, "duration_hours": NUM},
                             ["target", "period"])},
    "vet_signal": {
        "description": "Run automated vetting: detection strength, single-event dominance, odd/even, "
                       "secondary eclipse, radius, duration vs stellar density, V-shape, known "
                       "systematic periods, and LEO-Vetter flux-level tests.",
        "input_schema": _obj({"target": T, "signal_id": SID}, ["target", "signal_id"])},
    "crossmatch_signal": {
        "description": "Check the NASA Exoplanet Archive (confirmed planets, TOIs), ExoFOP CTOIs, the "
                       "TESS eclipsing-binary catalogue and Gaia DR3 neighbours. is_known is null when "
                       "a catalogue could not be checked.",
        "input_schema": _obj({"target": T, "signal_id": SID}, ["target", "signal_id"])},
    "centroid_test": {
        "description": "Difference-image centroid test on TESS pixel data: is the dimming on the "
                       "target star or a neighbour? Downloads target pixel files (slow).",
        "input_schema": _obj({"target": T, "signal_id": SID}, ["target", "signal_id"])},
    "injection_test": {
        "description": "Inject fake transits into this star's data and report how often the search "
                       "recovers them (sensitivity check; use to judge non-detections).",
        "input_schema": _obj({"target": T, "period": NUM, "depth_ppm": NUM, "duration_hours": NUM,
                              "n_trials": {"type": "integer"}}, ["target", "period", "depth_ppm"])},
    "plot_signal": {
        "description": "Make the diagnostic plot for a signal (light curve, periodogram, fold, odd/"
                       "even, secondary window, individual transits). The image is shown to you.",
        "input_schema": _obj({"target": T, "signal_id": SID}, ["target", "signal_id"])},
    "preregister_transits": {
        "description": "Freeze predicted transit times in a time window (BTJD) and record their "
                       "SHA-256, before any data from that window are examined.",
        "input_schema": _obj({"target": T, "signal_id": SID, "start_btjd": NUM, "end_btjd": NUM},
                             ["target", "signal_id", "start_btjd", "end_btjd"])},
    "report_candidate": {
        "description": "Write the final record for a signal. classification must be one of "
                       + ", ".join(CLASSIFICATIONS) + ". Refused unless vetting and cross-match have "
                       "been run, and 'new_candidate' is refused unless vetting passed and every core "
                       "catalogue was checked with no match.",
        "input_schema": _obj({"target": T, "signal_id": SID,
                              "classification": {"type": "string", "enum": list(CLASSIFICATIONS)},
                              "summary": {"type": "string", "description": "2-5 sentences citing the "
                                          "tool results that support the classification"}},
                             ["target", "signal_id", "classification", "summary"])},
    "target_status": {
        "description": "What has been done so far for a target.",
        "input_schema": _obj({"target": T}, ["target"])},
    "list_candidates": {
        "description": "Signals recorded by earlier runs in this project's runs directory, with "
                       "ephemeris, star coordinates and the sectors that were used. Default class: "
                       "new_candidate.",
        "input_schema": _obj({"classes": {"type": "array", "items": {"type": "string"},
                                          "description": "classifications to list"}}, [])},
    "list_new_sectors": {
        "description": "Released TESS full-frame-image sectors covering the star (MAST TESSCut), "
                       "and which of them were not used yet.",
        "input_schema": _obj({"target": T, "used_sectors": {"type": "array", "items": {"type": "integer"}}},
                             ["target"])},
    "check_new_data": {
        "description": "Fold ONLY the sectors not used before (official light curves, or aperture "
                       "photometry on TESSCut cutouts where none exist) at the predicted transit times. "
                       "Returns the depth there, its significance against random phases, a timing "
                       "offset and status dip_at_predicted_time / expected_dip_not_seen / "
                       "inconclusive. A consistency check, never a confirmation. Slow (downloads).",
        "input_schema": _obj({"target": T, "period": NUM, "t0": NUM, "duration_hours": NUM,
                              "used_sectors": {"type": "array", "items": {"type": "integer"}},
                              "depth_ppm": NUM},
                             ["target", "period", "t0", "duration_hours", "used_sectors"])},
    "propose_targets": {
        "description": "Write a list of n stars never searched in any run (kind '2min': SPOC 2-min "
                       "stars; 'mdwarf-ffi': M dwarfs with FFI light curves). TOIs, CTOIs and known "
                       "planet hosts are excluded. Only writes the list; does not start a search.",
        "input_schema": _obj({"kind": {"type": "string", "enum": ["2min", "mdwarf-ffi"]},
                              "n": {"type": "integer"}}, ["kind", "n"])},
}
