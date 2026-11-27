"""Experiment log that a paper can cite.

Each run gets its own folder::

    runs/<UTC timestamp>-<slug>/
        manifest.json     software versions, config, seed, host, Slurm job, git commit
        events.jsonl      one line per step: tool calls, results, agent messages, decisions
        artifacts/        plots, periodograms, candidate reports, pre-registrations

Events are append-only and numbered, so a reader can replay what happened.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

import numpy as np

TRACKED_PACKAGES = [
    "planet-agent", "numpy", "scipy", "astropy", "lightkurve", "astroquery", "wotan",
    "leo-vetter", "transitleastsquares", "torch", "anthropic", "mcp", "matplotlib",
]


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def sha256_file(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def package_versions() -> dict[str, str | None]:
    out = {}
    for name in TRACKED_PACKAGES:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = None
    return out


def git_commit() -> str | None:
    here = Path(__file__).resolve().parent
    try:
        r = subprocess.run(["git", "-C", str(here), "rev-parse", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            return None
        dirty = subprocess.run(["git", "-C", str(here), "status", "--porcelain"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return r.stdout.strip() + ("-dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return None


def to_jsonable(obj: Any) -> Any:
    """Convert numpy and other objects into plain JSON types."""
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return None if not np.isfinite(v) else v
    if isinstance(obj, float):
        return None if not np.isfinite(obj) else obj
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, np.ndarray):
        return to_jsonable(obj.tolist())
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "model_dump"):
        return to_jsonable(obj.model_dump())
    return obj


def slugify(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return s[:40] or "run"


class RunLog:
    """Append-only, numbered event log for one run."""

    def __init__(self, runs_dir: str | Path, name: str, config: dict | None = None,
                 extra: dict | None = None):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        base = Path(runs_dir) / f"{stamp}-{slugify(name)}"
        path = base
        i = 1
        while path.exists():
            i += 1
            path = Path(f"{base}-{i}")
        self.dir = path
        self.artifacts = self.dir / "artifacts"
        self.artifacts.mkdir(parents=True, exist_ok=True)
        self.events_path = self.dir / "events.jsonl"
        self._seq = 0
        self._t0 = time.time()
        manifest = {
            "run_id": self.dir.name,
            "name": name,
            "started_utc": utcnow(),
            "python": sys.version,
            "platform": platform.platform(),
            "host": socket.gethostname(),
            "argv": sys.argv,
            "git_commit": git_commit(),
            "packages": package_versions(),
            "slurm": {k: v for k, v in os.environ.items() if k.startswith("SLURM_")},
            "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
            "config": config or {},
        }
        if extra:
            manifest.update(extra)
        self.write_json("manifest.json", manifest)

    @property
    def run_id(self) -> str:
        return self.dir.name

    def write_json(self, relpath: str, obj: Any) -> Path:
        p = self.dir / relpath
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(to_jsonable(obj), indent=2, sort_keys=False))
        return p

    def event(self, kind: str, **payload: Any) -> dict:
        self._seq += 1
        rec = {"seq": self._seq, "utc": utcnow(), "elapsed_s": round(time.time() - self._t0, 3),
               "kind": kind, **to_jsonable(payload)}
        with open(self.events_path, "a") as f:
            f.write(json.dumps(rec) + "\n")
        return rec

    def update_manifest(self, **fields: Any) -> None:
        p = self.dir / "manifest.json"
        m = json.loads(p.read_text())
        m.update(to_jsonable(fields))
        p.write_text(json.dumps(m, indent=2))

    def close(self, status: str = "finished", **fields: Any) -> None:
        self.update_manifest(finished_utc=utcnow(), status=status, **fields)


def read_events(run_dir: str | Path) -> list[dict]:
    p = Path(run_dir) / "events.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]
