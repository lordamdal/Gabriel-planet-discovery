"""Results browser: a small web interface over the run directories.

    planet-agent web                      # serve http://127.0.0.1:8765 (live, re-reads runs)
    planet-agent web --export site.html   # one self-contained file, plots embedded

On a cluster, run it on the login node and tunnel from your laptop:
    ssh -L 8765:localhost:8765 you@login-node

The live server sends a light list first (no per-signal vetting detail) and the page
fetches one signal's detail from /api/record when it is opened. Parsed runs are kept
in memory and re-read only when their files change, so reloading is quick.

Only the standard library is used. The server is read-only and only serves files
from inside the runs directory.
"""

from __future__ import annotations

import base64
import gzip
import json
import threading
import time
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

PAGE = Path(__file__).with_name("webui.html")

MANIFEST_KEYS = ("run_id", "started_utc", "finished_utc", "host", "slurm", "gpu", "backend",
                 "git_commit", "python", "seed")


def _read_json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _rel_plot(run_dir: Path, plot: str | None) -> str | None:
    """Plot paths are stored absolute; turn them into paths inside the run directory."""
    if not plot:
        return None
    p = Path(plot)
    if not p.is_absolute():
        p = run_dir / p
    try:
        return str(p.resolve().relative_to(run_dir.resolve()))
    except ValueError:
        # Run directory was moved: fall back to looking for the file name under artifacts/.
        cand = run_dir / "artifacts" / p.name
        return f"artifacts/{p.name}" if cand.exists() else None


def _candidate_records(run_dir: Path) -> dict[str, dict]:
    out = {}
    for p in sorted((run_dir / "candidates").glob("*.json")):
        d = _read_json(p)
        if isinstance(d, dict) and d.get("target") and d.get("signal_id"):
            out[f"{d['target']}|{d['signal_id']}"] = d
    return out


def _slim_candidate(c: dict | None) -> dict | None:
    """Keep what the detail panel shows; drop bulky arrays."""
    if not c:
        return None
    v = c.get("vetting") or {}
    x = c.get("crossmatch") or {}
    checks = [{k: ch.get(k) for k in ("test", "value", "threshold", "passed", "meaning", "kind")}
              for ch in (v.get("checks") or []) if isinstance(ch, dict)]
    leo = v.get("leo_vetter") or {}
    star = c.get("star") or {}
    return {
        "summary": c.get("summary"),
        "status_statement": c.get("status_statement"),
        "star": {k: vv for k, vv in star.items() if isinstance(vv, (int, float, str, bool)) or vv is None},
        "vetting": {"verdict": v.get("verdict"), "checks": checks, "cautions": v.get("cautions") or [],
                    "notes": v.get("notes") or [],
                    "leo_fails": leo.get("fails"), "leo_error": leo.get("error")},
        "crossmatch": {"is_known": x.get("is_known"), "unavailable": x.get("unavailable"),
                       "summary": x.get("summary"), "checked_utc": x.get("checked_utc"),
                       "simulated": x.get("simulated", False)},
        "centroid": c.get("centroid"),
        "preregistration": bool(c.get("preregistration")),
        "next_steps": c.get("next_steps") or [],
        "data_provenance": c.get("data_provenance"),
        "written_utc": c.get("written_utc"),
    }


def _sector_ranges(secs) -> str:
    """[1, 2, 3, 5, 27, 28] -> '1-3, 5, 27-28'."""
    out, xs = [], sorted({int(x) for x in secs if x is not None and int(x) >= 0})
    i = 0
    while i < len(xs):
        j = i
        while j + 1 < len(xs) and xs[j + 1] == xs[j] + 1:
            j += 1
        out.append(f"{xs[i]}" if i == j else f"{xs[i]}-{xs[j]}")
        i = j + 1
    return ", ".join(out)


def run_sources(run_dir: Path) -> dict:
    """What data a run used, from its events log: archive files (data_provenance events) and
    catalogue look-ups (crossmatch results). Only what the run recorded; nothing is inferred."""
    products: dict[str, dict] = {}
    catalogs: dict[str, dict] = {}
    ev = run_dir / "events.jsonl"
    if not ev.is_file():
        return {"products": [], "catalogs": []}
    with ev.open() as fh:
        for line in fh:
            if '"data_provenance"' not in line and '"crossmatch_signal"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("kind") == "data_provenance":
                for f in e.get("files") or []:
                    if not isinstance(f, dict) or f.get("error"):
                        continue
                    key = f"{f.get('author') or '?'}|{f.get('origin') or '?'}"
                    p = products.setdefault(key, {"author": f.get("author"), "origin": f.get("origin"),
                                                  "n_files": 0, "stars": set(), "sectors": set(),
                                                  "releases": set(), "procver": set(), "cadence_s": set(),
                                                  "sha256": 0})
                    p["n_files"] += 1
                    p["stars"].add(str(e.get("target")))
                    if f.get("sector") is not None:
                        p["sectors"].add(int(f["sector"]))
                    if f.get("data_release") is not None:
                        p["releases"].add(int(f["data_release"]))
                    if f.get("procver"):
                        p["procver"].add("-".join(str(f["procver"]).split("-")[:2]))   # e.g. spoc-5.0.15
                    if f.get("cadence_s"):
                        p["cadence_s"].add(round(float(f["cadence_s"])))
                    p["sha256"] += bool(f.get("sha256"))
            elif e.get("kind") == "tool_result" and e.get("tool") == "crossmatch_signal":
                for name, c in ((e.get("result") or {}).get("catalogs") or {}).items():
                    if not isinstance(c, dict):
                        continue
                    k = catalogs.setdefault(name, {"name": name, "source": None, "checked": 0,
                                                   "unavailable": 0, "last_retrieved": None})
                    if c.get("status") == "checked":
                        k["checked"] += 1
                        k["source"] = c.get("source") or k["source"]
                    else:
                        k["unavailable"] += 1
                        k["source"] = k["source"] or c.get("source")
                    r = c.get("retrieved_utc")
                    if r and (k["last_retrieved"] is None or str(r) > k["last_retrieved"]):
                        k["last_retrieved"] = str(r)
    prods = [{**{k: v for k, v in p.items() if not isinstance(v, set)},
              "stars": sorted(p["stars"]), "sectors": sorted(p["sectors"]),
              "releases": sorted(p["releases"]), "procver": sorted(p["procver"]),
              "cadence_s": sorted(p["cadence_s"])} for p in products.values()]
    return {"products": prods, "catalogs": list(catalogs.values())}


def load_run(run_dir: Path, with_records: bool = True) -> dict | None:
    """One run directory as the page needs it. Without records, each signal carries
    has_record instead of the (bulky) vetting detail; fetch it with load_record()."""
    summary = _read_json(run_dir / "summary.json")
    if not isinstance(summary, dict):
        return None
    manifest = _read_json(run_dir / "manifest.json") or {}
    cands = _candidate_records(run_dir)
    targets, signals = [], []
    for r in summary.get("results", []):
        sigs = r.get("signals_reported") or []
        targets.append({"target": r.get("target"), "status": r.get("status"),
                        "error": r.get("error"), "note": r.get("note"), "n_signals": len(sigs)})
        for s in sigs:
            key = f"{r.get('target')}|{s.get('signal_id')}"
            signals.append({
                "run": run_dir.name, "target": r.get("target"),
                **{k: s.get(k) for k in ("signal_id", "period", "depth_ppm", "snr", "sde", "verdict",
                                         "known", "classification", "failed_tests", "unavailable",
                                         "crossmatch_summary", "radius_earth", "star_assumed",
                                         "duration_hours", "t0", "n_transits")},
                "plot": _rel_plot(run_dir, s.get("plot")),
                **({"record": _slim_candidate(cands.get(key))} if with_records
                   else {"has_record": key in cands}),
            })
    m = {k: manifest.get(k) for k in MANIFEST_KEYS if k in manifest}
    if isinstance(m.get("slurm"), dict):   # the manifest stores the whole SLURM_* environment
        sl = m["slurm"]
        job = sl.get("SLURM_ARRAY_JOB_ID") and f"{sl['SLURM_ARRAY_JOB_ID']}_{sl.get('SLURM_ARRAY_TASK_ID')}"
        m["slurm"] = " · ".join(str(x) for x in (job or sl.get("SLURM_JOB_ID"), sl.get("SLURM_JOB_PARTITION"),
                                                   sl.get("SLURM_JOB_NODELIST")) if x) or None
    cfg = manifest.get("config") or {}
    m["search"] = {k: cfg.get(k) for k in ("search_method", "backend", "author", "min_sde", "min_snr",
                                           "detrend_window_days", "min_period_days", "max_period_days")
                   if k in cfg}
    return {"id": run_dir.name, "title": summary.get("title") or run_dir.name,
            "counts": summary.get("counts") or {}, "manifest": m,
            "targets": targets, "signals": signals, "sources": run_sources(run_dir)}


def load_all(runs_dir: Path, with_records: bool = True) -> dict:
    runs = []
    if runs_dir.exists():
        for d in sorted((p for p in runs_dir.iterdir() if p.is_dir()), reverse=True):
            r = load_run(d, with_records)
            if r:
                runs.append(r)
    return {"runs_dir": str(runs_dir), "runs": runs, "scout": load_scout(runs_dir),
            "followup": load_followup(runs_dir)}


def load_record(runs_dir: Path, run: str, target: str, signal_id: str) -> dict | None:
    """The vetting detail of one signal, or None. run must name a directory inside runs_dir."""
    root = Path(runs_dir).resolve()
    run_dir = (root / run).resolve()
    if run_dir.parent != root or not run_dir.is_dir():
        return None
    return _slim_candidate(_candidate_records(run_dir).get(f"{target}|{signal_id}"))


def load_scout(runs_dir: Path) -> dict | None:
    """Latest 'planet-agent scout sectors' report, kept next to the runs directory."""
    d = _read_json(Path(runs_dir).parent / "scout" / "latest_scout_sectors.json")
    if not isinstance(d, dict):
        return None
    for r in d.get("results", []):
        c = r.get("check") or {}
        c.pop("timing_scan_depth", None), c.pop("timing_scan_hours", None)
    return d


STATUS_ORDER = {"candidate": 0, "signal_of_interest": 1, "dropped": 2, "false_positive": 3}


def load_followup(runs_dir: Path) -> list[dict]:
    """Follow-up records (one JSON per target) kept in <home>/followup next to the runs directory.

    These describe checks run after the search (each test cites the output it came from).
    """
    d = Path(runs_dir).parent / "followup"
    out = []
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        r = _read_json(p)
        if isinstance(r, dict) and r.get("target"):
            out.append(r)
    out.sort(key=lambda r: (STATUS_ORDER.get(r.get("status"), 9), r["target"]))
    return out


def _stamp(run_dir: Path) -> tuple:
    """Changes whenever the files load_run reads change."""
    out = []
    for p in (run_dir / "summary.json", run_dir / "manifest.json", run_dir / "candidates",
              run_dir / "events.jsonl"):
        try:
            st = p.stat()
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


class RunCache:
    """Light (record-free) runs, parsed once and re-read only when their files change."""

    def __init__(self, runs_dir: Path, recheck_s: float = 60.0):
        self.runs_dir = Path(runs_dir)
        self._runs: dict[str, tuple[tuple, dict | None]] = {}
        self._lock = threading.Lock()
        self._plock = threading.Lock()
        self.recheck_s = recheck_s
        self._payload: tuple[float, str, bytes, bytes] | None = None   # (checked, fingerprint, json, gzip)

    def payload(self) -> tuple[bytes, bytes]:
        """The /api/data body as (json, gzip). With many runs on network storage, checking every
        run's files and re-serialising takes seconds, so the finished body is kept and the runs
        are re-checked at most every recheck_s seconds; it is rebuilt only if something changed."""
        with self._plock:
            now = time.time()
            if self._payload and now - self._payload[0] < self.recheck_s:
                return self._payload[2], self._payload[3]
            d = self.data()
            fp = json.dumps([d["runs_dir"], sorted((k, v[0]) for k, v in self._runs.items()),
                             d.get("scout") and d["scout"].get("checked_utc"),
                             [(r.get("target"), r.get("signal_id"), r.get("status"), r.get("tri_fpp"),
                               len(r.get("tests", []))) for r in d.get("followup", [])]], default=str)
            if self._payload and self._payload[1] == fp:
                self._payload = (now,) + self._payload[1:]
            else:
                body = json.dumps(d, default=str).encode()
                self._payload = (now, fp, body, gzip.compress(body, compresslevel=5))
            return self._payload[2], self._payload[3]

    def data(self) -> dict:
        with self._lock:
            runs, seen = [], set()
            dirs = sorted((p for p in self.runs_dir.iterdir() if p.is_dir()), reverse=True) \
                if self.runs_dir.exists() else []
            for d in dirs:
                seen.add(d.name)
                st = _stamp(d)
                hit = self._runs.get(d.name)
                if hit is None or hit[0] != st:
                    hit = (st, load_run(d, with_records=False))
                    self._runs[d.name] = hit
                if hit[1]:
                    runs.append(hit[1])
            for gone in set(self._runs) - seen:
                del self._runs[gone]
            return {"runs_dir": str(self.runs_dir), "runs": runs, "scout": load_scout(self.runs_dir),
                    "followup": load_followup(self.runs_dir)}


class _Handler(BaseHTTPRequestHandler):
    runs_dir: Path = Path(".")
    cache: RunCache | None = None

    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str, pre_gzipped: bytes | None = None):
        gz = (len(body) > 1024 and ("json" in ctype or "html" in ctype)
              and "gzip" in self.headers.get("Accept-Encoding", ""))
        if gz:
            body = pre_gzipped if pre_gzipped is not None else gzip.compress(body, compresslevel=5)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        path = unquote(url.path)
        if path in ("/", "/index.html"):
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/data":
            if self.cache is None:
                type(self).cache = RunCache(self.runs_dir)
            body, gz = self.cache.payload()
            return self._send(200, body, "application/json", pre_gzipped=gz)
        if path == "/api/record":
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            rec = load_record(self.runs_dir, q.get("run", ""), q.get("target", ""), q.get("signal", ""))
            if rec is None:
                return self._send(404, b"null", "application/json")
            return self._send(200, json.dumps(rec, default=str).encode(), "application/json")
        if path.startswith("/followup/"):
            root = (self.runs_dir.parent / "followup" / "img").resolve()
            target = (root / path[len("/followup/"):]).resolve()
            if root not in target.parents or not target.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            return self._send(200, target.read_bytes(), ctype)
        if path.startswith("/file/"):
            root = self.runs_dir.resolve()
            target = (root / path[len("/file/"):]).resolve()
            if root not in target.parents or not target.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            return self._send(200, target.read_bytes(), ctype)
        return self._send(404, b"not found", "text/plain")


def serve(runs_dir: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    handler = type("Handler", (_Handler,), {"runs_dir": Path(runs_dir), "cache": RunCache(Path(runs_dir))})
    httpd = ThreadingHTTPServer((host, port), handler)
    print(f"Serving results from {runs_dir} at http://{host}:{port}  (Ctrl-C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def export(runs_dir: Path, out: Path) -> Path:
    """Write one HTML file with the data and plots embedded (no server needed)."""
    data = load_all(Path(runs_dir))
    for run in data["runs"]:
        for s in run["signals"]:
            if s.get("plot"):
                p = Path(runs_dir) / run["id"] / s["plot"]
                if p.is_file():
                    mime = mimetypes.guess_type(p.name)[0] or "image/png"
                    s["plot_data"] = f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()
    img_dir = Path(runs_dir).parent / "followup" / "img"
    for rec in data["followup"]:
        for t in rec.get("tests", []):
            p = img_dir / str(t.get("image") or "")
            if t.get("image") and p.is_file() and p.parent == img_dir:
                mime = mimetypes.guess_type(p.name)[0] or "image/png"
                t["image_data"] = f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()
    blob = json.dumps(data, default=str).replace("</", "<\\/")
    page = PAGE.read_text(encoding="utf-8").replace("/*__EMBEDDED_DATA__*/null", blob)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out
