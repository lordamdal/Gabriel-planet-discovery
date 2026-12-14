"""The fixed (non-agent) pipeline. It is the baseline the agent is compared with.

fetch -> clean -> detrend -> iterative BLS/TLS -> vet -> cross-match -> plot ->
classify -> report, using exactly the same tools the agent gets.
"""

from __future__ import annotations

from pathlib import Path

from typing import Callable

from .config import SearchConfig
from .data import LightCurveData, canonical_target
from .provenance import RunLog, utcnow
from .report import write_run_report
from .tools import Workspace


def classify(vetting: dict | None, xmatch: dict | None) -> str:
    """Rule-based classification used by the baseline pipeline (and as a reference for the agent)."""
    cats = (xmatch or {}).get("catalogs", {})
    if cats.get("confirmed_planets", {}).get("matches"):
        return "known_planet_recovered"
    if cats.get("toi", {}).get("matches") or cats.get("ctoi", {}).get("matches"):
        return "known_toi_or_ctoi_recovered"
    if cats.get("nearby_known", {}).get("matches"):
        return "astrophysical_false_positive"     # a known signal from a neighbouring star (blend)
    verdict = (vetting or {}).get("verdict")
    if verdict == "likely_false_alarm":
        return "false_alarm"
    if verdict == "likely_astrophysical_false_positive":
        return "astrophysical_false_positive"
    if cats.get("tess_eclipsing_binaries", {}).get("matches"):
        return "astrophysical_false_positive"
    if verdict == "passes_automated_vetting" and (xmatch or {}).get("is_known") is False:
        return "new_candidate"
    return "inconclusive"


def classify_blind(vetting: dict | None) -> str:
    """Blind benchmark: no catalogues, so 'new_candidate' just means 'promoted by vetting'."""
    return {"passes_automated_vetting": "new_candidate", "likely_false_alarm": "false_alarm",
            "likely_astrophysical_false_positive": "astrophysical_false_positive"
            }.get((vetting or {}).get("verdict"), "inconclusive")


def _known_label(x: dict | None) -> str:
    k = (x or {}).get("is_known")
    if x and x.get("simulated"):
        return "yes (simulated)" if k else "unknown (simulated)"
    return {True: "yes", False: "no", None: "not all checked"}[k]


def summarize_signal(ws: Workspace, target: str, sid: str, classification: str) -> dict:
    st = ws.targets[target]
    s, v, x = st.signals[sid], st.vetting.get(sid, {}), st.crossmatch.get(sid, {})
    return {
        "signal_id": sid, "period": s["period"], "t0": s["t0"], "duration_hours": s["duration_hours"],
        "depth_ppm": round(s["depth"] * 1e6, 1), "snr": s.get("snr"), "sde": s.get("sde"),
        "verdict": v.get("verdict"), "known": _known_label(x), "classification": classification,
        "failed_tests": (v.get("failed_false_alarm_tests", []) + v.get("failed_false_positive_tests", [])),
        "crossmatch_summary": x.get("summary", []), "unavailable": x.get("unavailable", []),
        "radius_earth": v.get("implied_radius_earth"),
        "star_assumed": bool((st.star or {}).get("assumed")), "plot": st.plots.get(sid),
    }


def _periodogram(ws: Workspace, target: str, sid: str) -> Path:
    # same name search.search_signals uses when it saves the spectrum
    return ws.log.artifacts / f"periodogram_{target.replace(' ', '')}_{sid}.npz"


def _prune(ws: Workspace, target: str, sid: str, files: list) -> None:
    """Delete a signal's periodogram/plot files (keep_artifacts='flagged'); the deletion is logged."""
    gone = []
    for f in files:
        if f and Path(f).is_file():
            Path(f).unlink()
            gone.append(Path(f).name)
    if gone:
        ws.log.event("artifacts_pruned", target=target, signal_id=sid, files=gone,
                     reason="keep_artifacts=flagged: plain false alarm or sub-threshold signal")


def hunt_target(ws: Workspace, target: str, crossmatch: bool = True, plots: bool = True) -> dict:
    name = canonical_target(target)
    out = {"target": name, "signals_reported": [], "signals_below_threshold": [], "signals_duplicate": []}
    r = ws.call("fetch_light_curve", {"target": name})
    if not r["ok"]:
        return {**out, "status": "error", "error": r["error"]}
    out["light_curve"] = r["light_curve"]
    r = ws.call("detrend", {"target": name})
    if not r["ok"]:
        return {**out, "status": "error", "error": r["error"]}
    r = ws.call("search_transits", {"target": name})
    if not r["ok"]:
        return {**out, "status": "error", "error": r["error"]}
    for s in r["signals"]:
        if not s.get("above_threshold"):
            out["signals_below_threshold"].append(s)
            continue
        if s.get("duplicate_of"):         # residue of an earlier signal at the same period
            out["signals_duplicate"].append(s)
            continue
        sid = s["id"]
        ws.call("vet_signal", {"target": name, "signal_id": sid})
        if crossmatch and not ws.blind:
            ws.call("crossmatch_signal", {"target": name, "signal_id": sid})
        if plots:
            ws.call("plot_signal", {"target": name, "signal_id": sid})
        st = ws.targets[name]
        cls = (classify_blind(st.vetting.get(sid)) if ws.blind
               else classify(st.vetting.get(sid), st.crossmatch.get(sid)))
        if crossmatch or ws.blind:
            rep = ws.call("report_candidate", {"target": name, "signal_id": sid, "classification": cls,
                                               "summary": f"Baseline pipeline rule-based classification: {cls}."})
            if not rep["ok"]:        # should not happen with the rule above; keep it visible if it does
                cls = "inconclusive"
                ws.call("report_candidate", {"target": name, "signal_id": sid, "classification": cls,
                                             "summary": "Rule-based classification was refused: "
                                                        + rep["error"]})
        out["signals_reported"].append(summarize_signal(ws, name, sid, cls))
        if ws.cfg.keep_artifacts == "flagged" and cls == "false_alarm":
            _prune(ws, name, sid, [_periodogram(ws, name, sid), st.plots.get(sid)])
            out["signals_reported"][-1]["plot"] = None
    if ws.cfg.keep_artifacts == "flagged":
        for s in out["signals_below_threshold"] + out["signals_duplicate"]:
            _prune(ws, name, s["id"], [_periodogram(ws, name, s["id"])])
    out["status"] = "searched" if out["signals_reported"] else "no_significant_signal"
    if not out["signals_reported"]:
        out["note"] = (f"No signal above SDE {ws.cfg.min_sde}. Strongest: "
                       + (f"P={r['signals'][0]['period']:.4f} d, SDE {r['signals'][0]['sde']:.1f}"
                          if r["signals"] else "none"))
    return out


def run_hunt(targets: list[str], cfg: SearchConfig, name: str = "hunt",
             progress: Callable[[str], None] | None = None,
             synthetic: dict[str, LightCurveData] | None = None, crossmatch: bool = True,
             plots: bool = True, title: str | None = None, blind: bool = False) -> dict:
    from .bls import get_backend
    try:
        backend = get_backend(cfg.backend)[1] if cfg.search_method == "bls" else "TLS (CPU)"
    except Exception as e:      # explicit --backend gpu without a GPU
        raise SystemExit(str(e))
    log = RunLog(cfg.runs_dir, name, config=cfg.as_dict(),
                 extra={"mode": "pipeline", "targets": list(targets), "backend": backend,
                        "blind": blind})
    ws = Workspace(cfg, log, progress=progress, synthetic=synthetic, blind=blind)
    results = []
    for i, t in enumerate(targets, 1):
        if progress:
            progress(f"[{i}/{len(targets)}] {canonical_target(t)}")
        try:
            results.append(hunt_target(ws, t, crossmatch=crossmatch, plots=plots))
        except Exception as e:     # one bad star never kills a batch
            log.event("target_error", target=t, error=f"{type(e).__name__}: {e}")
            results.append({"target": canonical_target(t), "status": "error", "error": str(e),
                            "signals_reported": []})
    meta = {"run_id": log.run_id, "started_utc": utcnow(), "backend": backend}
    html_path, md_path = write_run_report(log.dir, results, title or f"Transit search: {name}", meta)
    log.close("finished", n_targets=len(targets), report=str(html_path))
    return {"run_dir": str(log.dir), "report_html": str(html_path), "report_md": str(md_path),
            "results": results}
