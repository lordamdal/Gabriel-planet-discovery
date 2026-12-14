"""planet-agent command line.

    planet-agent doctor                 check the install, GPU, network and API key
    planet-agent demo                   one-minute offline demo on synthetic stars
    planet-agent hunt "TIC 261136679"   fixed pipeline on real TESS data, HTML report
    planet-agent agent "Search TIC 261136679 for planets"
    planet-agent prefetch targets.txt   download data on a login node (compute nodes are often offline)
    planet-agent batch targets.txt --chunk 3/50   one slice of a Slurm array
    planet-agent summarize runs/        candidates across many runs
    planet-agent benchmark injection | labelled LIST.csv | build-list
    planet-agent audit RUN_DIR          check the agent's numbers against its tool log
    planet-agent mcp                    MCP server for Claude Code
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import __version__
from .config import DEFAULT_MODEL, SearchConfig, default_home

try:
    from rich.console import Console
    from rich.table import Table
    _con = Console(stderr=True, highlight=False)
except ImportError:          # rich is a dependency, but keep the CLI usable without it
    _con = None

_T0 = time.time()


def say(msg: str, style: str = "") -> None:
    stamp = f"{time.time() - _T0:6.1f}s"
    if _con:
        _con.print(f"[dim]{stamp}[/dim] {msg}", style=style or None, markup=True)
    else:
        print(f"{stamp} {msg}", file=sys.stderr)


def progress(msg: str) -> None:
    say(msg.replace("[", "\\["))


def _cfg(a) -> SearchConfig:
    kw = {}
    if getattr(a, "home", None):
        kw["home"] = str(Path(a.home).resolve())
    for k_cli, k_cfg in (("offline", "offline"), ("backend", "backend"), ("method", "search_method"),
                         ("seed", "seed"), ("max_period", "max_period_days"),
                         ("min_period", "min_period_days"), ("max_signals", "max_signals"),
                         ("min_sde", "min_sde"), ("window", "detrend_window_days"),
                         ("author", "author"), ("exptime", "exptime"),
                         ("keep_artifacts", "keep_artifacts")):
        v = getattr(a, k_cli, None)
        if v is not None and v is not False:   # not `in (None, False)`: 0 == False would drop --exptime 0
            kw[k_cfg] = v
    if getattr(a, "durations", None):
        kw["durations_hours"] = tuple(float(x) for x in a.durations.split(","))
    if os.environ.get("PLANET_AGENT_OFFLINE") == "1":
        kw["offline"] = True
    return SearchConfig(**kw)


def _targets(a) -> list[str]:
    ts = list(getattr(a, "targets", []) or [])
    f = getattr(a, "file", None)
    if f:
        for line in Path(f).read_text().splitlines():
            line = line.split("#")[0].strip()
            if not line or line.lower().startswith("target"):
                continue
            ts.append(line.split(",")[0].strip())
    if not ts:
        raise SystemExit("No targets. Give TIC IDs (e.g. 'TIC 261136679') or --file targets.txt")
    return ts


def _show_results(out: dict) -> None:
    rows = [(r["target"], s) for r in out["results"] for s in r.get("signals_reported", [])]
    quiet = [r for r in out["results"] if not r.get("signals_reported")]
    if _con:
        t = Table(title="Signals", show_lines=False)
        for c in ("Target", "Signal", "Period (d)", "Depth (ppm)", "SNR", "Result"):
            t.add_column(c)
        for tgt, s in rows:
            t.add_row(tgt, s["signal_id"], f"{s['period']:.5f}", f"{s['depth_ppm']:.0f}",
                      f"{(s.get('snr') or 0):.1f}", s["classification"].replace("_", " "))
        for r in quiet:
            t.add_row(r["target"], "–", "–", "–", "–",
                      (r.get("status") or "").replace("_", " ") + (f": {r['error']}" if r.get("error") else ""))
        _con.print(t)
    else:
        for tgt, s in rows:
            print(tgt, s["signal_id"], s["period"], s["classification"])
    say(f"Report: [bold]{out['report_html']}[/bold]")
    if any(s["classification"] == "new_candidate" for _, s in rows):
        say("A 'new candidate' passed automated checks only. It is not a confirmed planet; see "
            "next_steps in its candidates/*.json file.", "yellow")


# --------------------------------------------------------------------------- commands


def cmd_doctor(a) -> int:
    import importlib
    import platform
    ok = True
    say(f"planet-agent {__version__} · Python {platform.python_version()} · {platform.platform()}")
    for mod in ("numpy", "scipy", "astropy", "lightkurve", "astroquery", "wotan", "leo_vetter",
                "matplotlib", "anthropic", "transitleastsquares", "mcp", "torch"):
        try:
            m = importlib.import_module(mod)
            say(f"  ok    {mod} {getattr(m, '__version__', '')}")
        except Exception as e:
            optional = mod in ("transitleastsquares", "mcp", "torch")
            ok &= optional
            say(f"  {'opt ' if optional else 'MISS'}  {mod}: {type(e).__name__}"
                f"{' (optional extra)' if optional else ''}", "yellow" if optional else "red")
    from .bls import get_backend
    say(f"  search backend: {get_backend('auto')[1]}")
    cfg = _cfg(a)
    say(f"  data home: {cfg.home} (set PLANET_AGENT_HOME to change)")
    say(f"  ANTHROPIC_API_KEY: {'set' if os.environ.get('ANTHROPIC_API_KEY') else 'not set (needed only for the agent)'}")
    import requests
    for name, url in (("MAST (light curves)", "https://mast.stsci.edu/"),
                      ("NASA Exoplanet Archive", "https://exoplanetarchive.ipac.caltech.edu/TAP/sync?query=select+top+1+pl_name+from+ps&format=csv"),
                      ("ExoFOP-TESS", "https://exofop.ipac.caltech.edu/tess/"),
                      ("Gaia archive", "https://gea.esac.esa.int/tap-server/tap/availability")):
        try:
            r = requests.get(url, timeout=10)
            good = r.status_code < 400 or (name.startswith("MAST") and r.status_code in (400, 405))
            say(f"  {'ok  ' if good else 'FAIL'}  {name}: HTTP {r.status_code}", "" if good else "red")
        except Exception as e:
            say(f"  FAIL  {name}: {type(e).__name__}", "red")
            good = False
        if not good:
            say("        no network to this service here: run 'planet-agent prefetch' where there "
                "is, then use --offline", "yellow")
    say("Doctor finished." if ok else "Some required packages are missing: pip install -e .",
        "green" if ok else "red")
    return 0 if ok else 1


def cmd_demo(a) -> int:
    from .demo import demo_targets
    from .pipeline import run_hunt
    cfg = _cfg(a)
    cfg.offline = True
    syn = demo_targets()
    say("Demo: three synthetic stars (a planet, an eclipsing binary, a quiet star). No network needed.",
        "bold")
    if a.agent:
        from .agent import run_agent
        out = run_agent("Search SYN-PLANET, SYN-EB and SYN-QUIET for transiting planets and classify "
                        "every significant signal. These are synthetic demo stars.", cfg,
                        model=a.model, progress=progress, synthetic=syn, name="demo-agent",
                        max_turns=a.max_turns)
        print(out["final_text"])
        say(f"Report: [bold]{out['report_html']}[/bold] · grounding audit "
            f"{'passed' if out['grounding_audit']['passed'] else 'FLAGGED numbers, see grounding_audit.json'}")
        return 0
    out = run_hunt(list(syn), cfg, name="demo", progress=progress, synthetic=syn,
                   title="Demo on synthetic stars")
    _show_results(out)
    want = {"SYN-PLANET": "known_planet_recovered", "SYN-EB": "astrophysical_false_positive"}
    got = {r["target"]: [s["classification"] for s in r["signals_reported"]] for r in out["results"]}
    good = all(want[k] in got.get(k, []) for k in want) and not got.get("SYN-QUIET")
    say("Demo result matches the known answers." if good else "Demo result differs from the known answers.",
        "green" if good else "red")
    return 0 if good else 1


def cmd_hunt(a) -> int:
    from .pipeline import run_hunt
    out = run_hunt(_targets(a), _cfg(a), name=a.name or "hunt", progress=progress,
                   plots=not a.no_plots)
    _show_results(out)
    return 0


def cmd_agent(a) -> int:
    from .agent import run_agent
    task = a.task
    if a.targets or a.file:
        task += "\nTargets: " + ", ".join(_targets(a))
    out = run_agent(task, _cfg(a), model=a.model, effort=a.effort, max_turns=a.max_turns,
                    progress=progress, name=a.name or "agent")
    print(out["final_text"])
    au = out["grounding_audit"]
    say(f"Turns {out['turns']} · tool calls {out['tool_calls']} · tokens in/out "
        f"{out['usage'].get('input_tokens', 0)}/{out['usage'].get('output_tokens', 0)}")
    say(f"Grounding audit: {au['numbers_checked']} numbers checked, "
        f"{len(au['ungrounded'])} not found in tool outputs"
        + ("" if au["passed"] else " (see grounding_audit.json)"), "green" if au["passed"] else "yellow")
    say(f"Report: [bold]{out['report_html']}[/bold]")
    return 0 if out["stop_reason"] == "end_turn" else 2


def cmd_prefetch(a) -> int:
    from . import crossmatch as xm
    from .data import fetch_lightcurve, fetch_star, parse_tic, prefetch_stars
    cfg = _cfg(a)
    cfg.offline = False
    bad = 0
    targets = _targets(a)
    if a.stars_only:
        tics = [t for t in (parse_tic(x) for x in targets) if t is not None]
        say(str(prefetch_stars(tics, cfg.cache_dir, progress=progress)))
        return 0
    for i, t in enumerate(targets, 1):
        try:
            lc = fetch_lightcurve(t, cfg.cache_dir, mission=cfg.mission, author=cfg.author,
                                  exptime=cfg.exptime, flux_column=cfg.flux_column, progress=progress)
            star = fetch_star(t, cfg.cache_dir)
            tic = parse_tic(t)
            if tic and not a.no_catalogs:
                for fn in (xm.check_confirmed, xm.check_toi, xm.check_ctoi):
                    try:
                        fn(tic, 1.0, cfg.cache_dir)
                    except Exception as e:
                        say(f"  {t}: {fn.__name__} failed: {e}", "yellow")
            say(f"[{i}/{len(targets)}] {t}: {len(lc.time)} points, sectors {lc.summary()['sectors']}, "
                f"Teff {star.get('Teff')}")
        except Exception as e:
            bad += 1
            say(f"[{i}/{len(targets)}] {t}: {type(e).__name__}: {e}", "red")
    say(f"Prefetched {len(targets) - bad}/{len(targets)} into {cfg.cache_dir}. "
        "Compute nodes can now run with --offline (catalogue look-ups are cached for 24 h).")
    return 0 if bad == 0 else 1


def cmd_batch(a) -> int:
    from .pipeline import run_hunt
    ts = _targets(a)
    if a.chunk:
        i, n = (int(x) for x in a.chunk.split("/"))
    else:
        i = int(os.environ.get("SLURM_ARRAY_TASK_ID", 0))
        n = int(os.environ.get("SLURM_ARRAY_TASK_COUNT", 1))
    part = ts[i::n]
    say(f"Chunk {i}/{n}: {len(part)} of {len(ts)} targets")
    prefix = f"{a.name}-" if a.name else ""
    out = run_hunt(part, _cfg(a), name=f"{prefix}batch-{i:04d}-of-{n:04d}", progress=progress,
                   plots=not a.no_plots)
    _show_results(out)
    return 0


def cmd_summarize(a) -> int:
    rows = []
    for root in a.runs:
        for p in sorted(Path(root).glob("**/summary.json")):
            d = json.loads(p.read_text())
            for r in d.get("results", []):
                for s in r.get("signals_reported", []):
                    rows.append({"run": p.parent.name, "target": r["target"], **{k: s.get(k) for k in (
                        "signal_id", "period", "depth_ppm", "snr", "sde", "verdict", "known",
                        "classification")}})
    order = {"new_candidate": 0, "inconclusive": 1}
    rows.sort(key=lambda r: (order.get(r["classification"], 2), -(r["snr"] or 0)))
    out = Path(a.out)
    import csv
    with open(out, "w", newline="") as f:
        if rows:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    counts = {}
    for r in rows:
        counts[r["classification"]] = counts.get(r["classification"], 0) + 1
    say(f"{len(rows)} signals from {len({r['run'] for r in rows})} runs → {out}")
    for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
        say(f"  {k.replace('_', ' ')}: {v}")
    return 0


def cmd_benchmark(a) -> int:
    from . import benchmark as bm
    cfg = _cfg(a)
    if a.kind == "injection":
        periods = tuple(float(x) for x in a.periods.split(","))
        depths = tuple(float(x) for x in a.depths.split(","))
        r = bm.injection_grid(cfg, periods, depths, a.n, progress=progress)
        say(f"Recovery grid → {r['plot']}")
    elif a.kind == "build-list":
        meta = bm.build_benchmark_list(Path(a.list or "targets/benchmark_toi.csv"), a.n_planets, a.n_fp,
                                       seed=cfg.seed)
        say(f"Wrote {meta['n']} labelled targets (sha256 {meta['sha256'][:12]}…)")
    else:
        if not a.list:
            raise SystemExit("benchmark labelled needs --list LABELS.csv")
        r = bm.run_labelled(Path(a.list), cfg, mode=a.mode, progress=progress, limit=a.limit,
                            agent_kwargs={"model": a.model, "max_turns": a.max_turns})
        s = r["scores"]
        say(f"{a.mode}: planet recall {s['planet_recall']}, false-positive rejection "
            f"{s['false_positive_rejection']}, accuracy {s['accuracy']} → {r['output']}", "bold")
    return 0


def cmd_audit(a) -> int:
    from .grounding import audit_run
    text = Path(a.text).read_text() if a.text else None
    r = audit_run(a.run_dir, text)
    say(f"{r['numbers_checked']} numbers checked; {len(r['ungrounded'])} not found in tool outputs; "
        f"TIC IDs never queried: {r['tic_ids_not_queried'] or 'none'}",
        "green" if r["passed"] else "yellow")
    for u in r["ungrounded"][:30]:
        say(f"  {u['value']}: …{u['context']}…")
    return 0 if r["passed"] else 1


def cmd_web(a) -> int:
    from . import web
    runs = Path(a.runs) if a.runs else Path(a.home or default_home()) / "runs"
    if a.export:
        out = web.export(runs, Path(a.export))
        say(f"Wrote {out} (open it in any browser; plots are embedded)")
        return 0
    web.serve(runs, host=a.host, port=a.port)
    return 0


def cmd_scout(a) -> int:
    """New data for known signals, or new stars to search."""
    from . import scout
    home = Path(a.home or default_home())
    runs = home / "runs"
    cfg = _cfg(a)
    if a.what == "targets":
        if not a.out:
            say("scout targets needs --out", style="red")
            return 2
        r = scout.propose_targets(a.kind, a.n, runs, Path(a.out), progress=progress)
        say(f"{r['n']} stars never searched before -> {r['list']} "
            f"({r['n_already_searched_removed']} already-searched stars removed)")
        say(f"To search them: sbatch slurm/hunt_array.sbatch {r['list']}  (check the partition and size first)")
        return 0
    if a.target:
        if a.period is None or a.t0 is None or a.duration_hours is None:
            say("--target needs --period, --t0 and --duration-hours (and --ra/--dec)", style="red")
            return 2
        from .data import fetch_star
        st = fetch_star(a.target, cfg.cache_dir) if a.ra is None else {"ra": a.ra, "dec": a.dec}
        entries = [{"target": a.target, "ra": st["ra"], "dec": st["dec"], "period": a.period, "t0": a.t0,
                    "duration": a.duration_hours / 24, "depth": a.depth_ppm * 1e-6 if a.depth_ppm else None,
                    "used_sectors": [int(x) for x in a.used.split(",")] if a.used else []}]
    else:
        classes = tuple(a.classes.split(","))
        entries = scout.candidates_from_runs(runs, classes=classes, pattern=a.runs_glob)
        say(f"{len(entries)} signal(s) of class {', '.join(classes)} in {runs}")
    rep = scout.scout_sectors(entries, cfg.cache_dir, check=not a.no_check, progress=progress)
    path = scout.write_report(rep, home)
    for r in rep["results"]:
        c = r.get("check") or {}
        say(f"{r['target']} P={r.get('period')}: {len(r.get('new_sectors') or [])} new sector(s) "
            f"{r.get('new_sectors')}; check: {c.get('status', 'not run')}"
            + (f" (depth {c['depth'] * 1e6:.0f} +- {c['depth_err'] * 1e6:.0f} ppm, "
               f"{c.get('z_vs_random_phases') or 0:.1f} sigma vs random phases, {c.get('n_transits')} transits)"
               if c.get("depth") is not None else ""))
    say(f"Wrote {path}")
    return 0


def cmd_mcp(a) -> int:
    from .mcp_server import main
    main()
    return 0


# --------------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="planet-agent", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, search=True):
        sp.add_argument("--home", help="data and runs directory (default $PLANET_AGENT_HOME or ./planet-agent-data)")
        sp.add_argument("--offline", action="store_true", help="use cached data only")
        if search:
            sp.add_argument("--backend", choices=["auto", "cpu", "gpu"], help="BLS backend (default auto)")
            sp.add_argument("--method", choices=["bls", "tls"], help="search method (default bls)")
            sp.add_argument("--seed", type=int)
            sp.add_argument("--min-period", type=float)
            sp.add_argument("--durations", help="trial durations in hours, comma-separated "
                                                "(default 0.75,1,1.5,2,3,4,6,8)")
            sp.add_argument("--max-period", type=float)
            sp.add_argument("--max-signals", type=int)
            sp.add_argument("--min-sde", type=float)
            sp.add_argument("--window", type=float, help="detrending window in days (default 0.75)")
            sp.add_argument("--author", help="SPOC (default), QLP, TESS-SPOC, Kepler")
            sp.add_argument("--exptime", type=int, help="cadence in seconds (default 120)")
            sp.add_argument("--keep-artifacts", choices=["all", "flagged"],
                            help="'flagged': delete periodograms and plots of plain false alarms "
                                 "after classification to save disk (default all)")

    def targets(sp):
        sp.add_argument("targets", nargs="*", help="e.g. 'TIC 261136679' or 261136679")
        sp.add_argument("--file", help="text/CSV file with one target per line")

    sp = sub.add_parser("doctor", help="check install, GPU, network and API key")
    common(sp, search=False)
    sp.set_defaults(fn=cmd_doctor)

    sp = sub.add_parser("demo", help="offline demo on synthetic stars")
    common(sp)
    sp.add_argument("--agent", action="store_true", help="let Claude do the demo (needs ANTHROPIC_API_KEY)")
    sp.add_argument("--model", default=DEFAULT_MODEL)
    sp.add_argument("--max-turns", type=int, default=40)
    sp.set_defaults(fn=cmd_demo)

    sp = sub.add_parser("hunt", help="fixed pipeline on real data")
    common(sp)
    targets(sp)
    sp.add_argument("--name")
    sp.add_argument("--no-plots", action="store_true")
    sp.set_defaults(fn=cmd_hunt)

    sp = sub.add_parser("agent", help="Claude agent with the same tools")
    common(sp)
    sp.add_argument("task", help="what to do, in plain words")
    sp.add_argument("--targets", nargs="*", default=[])
    sp.add_argument("--file")
    sp.add_argument("--model", default=DEFAULT_MODEL)
    sp.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    sp.add_argument("--max-turns", type=int, default=60)
    sp.add_argument("--name")
    sp.set_defaults(fn=cmd_agent)

    sp = sub.add_parser("prefetch", help="download data for later offline runs")
    common(sp)
    targets(sp)
    sp.add_argument("--no-catalogs", action="store_true")
    sp.add_argument("--stars-only", action="store_true",
                    help="only look up stellar parameters (bulk TIC query) into the cache")
    sp.set_defaults(fn=cmd_prefetch)

    sp = sub.add_parser("batch", help="one chunk of a target list (Slurm arrays)")
    common(sp)
    targets(sp)
    sp.add_argument("--chunk", help="i/n (default from SLURM_ARRAY_TASK_ID/COUNT)")
    sp.add_argument("--name", help="prefix for the run directory names")
    sp.add_argument("--no-plots", action="store_true")
    sp.set_defaults(fn=cmd_batch)

    sp = sub.add_parser("summarize", help="merge results of many runs")
    sp.add_argument("runs", nargs="+")
    sp.add_argument("--out", default="candidates_summary.csv")
    sp.set_defaults(fn=cmd_summarize)

    sp = sub.add_parser("benchmark", help="injection-recovery or blind labelled benchmark")
    common(sp)
    sp.add_argument("kind", choices=["injection", "labelled", "build-list"])
    sp.add_argument("--list", help="labelled CSV (target,label,expected_period)")
    sp.add_argument("--mode", choices=["pipeline", "agent"], default="pipeline")
    sp.add_argument("--limit", type=int)
    sp.add_argument("--periods", default="1.5,3,6,10")
    sp.add_argument("--depths", default="300,600,1200,2500")
    sp.add_argument("--n", type=int, default=3, help="trials per grid cell")
    sp.add_argument("--n-planets", type=int, default=25)
    sp.add_argument("--n-fp", type=int, default=25)
    sp.add_argument("--model", default=DEFAULT_MODEL)
    sp.add_argument("--max-turns", type=int, default=40)
    sp.set_defaults(fn=cmd_benchmark)

    sp = sub.add_parser("audit", help="grounding audit of an agent run")
    sp.add_argument("run_dir")
    sp.add_argument("--text", help="audit this file instead of agent_report.md")
    sp.set_defaults(fn=cmd_audit)

    sp = sub.add_parser("web", help="browse results in a web page (serve or --export one HTML file)")
    sp.add_argument("--home", help="data and runs directory (default $PLANET_AGENT_HOME or ./planet-agent-data)")
    sp.add_argument("--runs", help="runs directory (default HOME/runs)")
    sp.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--export", metavar="FILE.html", help="write one self-contained HTML file instead of serving")
    sp.set_defaults(fn=cmd_web)

    sp = sub.add_parser("scout", help="find new data: new TESS sectors for signals, or new stars to search")
    sp.add_argument("what", choices=("sectors", "targets"))
    sp.add_argument("--home")
    sp.add_argument("--classes", default="new_candidate",
                    help="sectors: candidate classes to re-check (comma-separated)")
    sp.add_argument("--runs-glob", default="*", help="sectors: only runs matching this pattern")
    sp.add_argument("--target", help="sectors: one target instead of the runs' candidates")
    sp.add_argument("--period", type=float)
    sp.add_argument("--t0", type=float, help="BTJD")
    sp.add_argument("--duration-hours", type=float)
    sp.add_argument("--depth-ppm", type=float)
    sp.add_argument("--ra", type=float)
    sp.add_argument("--dec", type=float)
    sp.add_argument("--used", help="sectors already used, comma-separated")
    sp.add_argument("--no-check", action="store_true", help="sectors: list new sectors only")
    sp.add_argument("--kind", choices=("2min", "mdwarf-ffi"), default="2min", help="targets: which builder")
    sp.add_argument("--n", type=int, default=200, help="targets: list size")
    sp.add_argument("--out", help="targets: output list file")
    sp.set_defaults(fn=cmd_scout)

    sp = sub.add_parser("mcp", help="run the MCP server (stdio) for Claude Code")
    sp.set_defaults(fn=cmd_mcp)
    return p


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a) or 0
    except KeyboardInterrupt:
        say("Interrupted.", "red")
        return 130


if __name__ == "__main__":
    sys.exit(main())
