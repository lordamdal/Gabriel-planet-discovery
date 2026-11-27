"""Number-grounding audit.

Every number the agent writes in its final report should be traceable to a tool
result in the run's event log (or to the user's request). Numbers that cannot be
traced are listed so a human can check them. This catches invented periods,
depths or SNRs, the most damaging kind of error in a discovery claim.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .provenance import read_events

NUM_RE = re.compile(r"(?<![A-Za-z_])[-+]?(?:\d+\.\d+|\d+)(?:[eE][-+]?\d+)?")
TIC_RE = re.compile(r"\bTIC[\s_-]*(\d{3,})", re.I)


def _walk(obj, out: list[float]):
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        if math.isfinite(obj):
            out.append(float(obj))
    elif isinstance(obj, str):
        for m in NUM_RE.findall(obj):
            try:
                out.append(float(m))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _walk(v, out)


def _decimals(tok: str) -> int:
    t = tok.lower().split("e")[0]
    return len(t.split(".")[1]) if "." in t else 0


def _matches(value: float, tok: str, pool: list[float], rel_tol: float) -> bool:
    half_ulp = 0.5 * 10 ** (-_decimals(tok))
    for p in pool:
        for scale in (1.0, 1e6, 1e-6, 24.0, 1 / 24.0, 100.0):   # ppm, hours, percent
            q = p * scale
            if abs(q - value) <= max(half_ulp * 1.0001, rel_tol * abs(q)):
                return True
    return False


def audit_text(text: str, events: list[dict], extra_sources: list[str] = (), rel_tol: float = 0.005,
               ignore_small_ints: int = 12) -> dict:
    pool: list[float] = []
    targets: set[int] = set()
    for e in events:
        if e.get("kind") in ("tool_result", "tool_call", "run_start", "user_prompt"):
            _walk(e.get("result", {}), pool)
            _walk(e.get("args", {}), pool)
            _walk(e.get("prompt", ""), pool)
            for m in TIC_RE.findall(json.dumps(e.get("args", {}))):
                targets.add(int(m))
    for s in extra_sources:
        _walk(s, pool)
    # TIC numbers are checked separately
    tic_tokens = {m.group(1) for m in TIC_RE.finditer(text)}
    unknown_tics = sorted(int(t) for t in tic_tokens if int(t) not in targets)
    clean = TIC_RE.sub(" ", text)
    checked, ungrounded = 0, []
    for m in NUM_RE.finditer(clean):
        tok = m.group(0)
        v = float(tok)
        if _decimals(tok) == 0 and abs(v) <= ignore_small_ints:
            continue              # counts like "3 transits", list numbering
        if _decimals(tok) == 0 and 1900 <= v <= 2100:
            continue              # years
        checked += 1
        if not _matches(v, tok, pool, rel_tol):
            ctx = clean[max(0, m.start() - 40): m.end() + 40].replace("\n", " ")
            ungrounded.append({"value": tok, "context": ctx.strip()})
    return {"numbers_checked": checked, "ungrounded": ungrounded,
            "tic_ids_not_queried": unknown_tics,
            "passed": not ungrounded and not unknown_tics,
            "note": "A number is grounded when it matches a logged tool output or the user's request "
                    "to its printed precision (or within 0.5%), allowing ppm, hour and percent "
                    "conversions. Small integers and years are skipped. A number that matches a logged value by "
                    "coincidence passes, so this catches invented numbers, not every wrong one."}


def audit_run(run_dir: str | Path, text: str | None = None) -> dict:
    run_dir = Path(run_dir)
    events = read_events(run_dir)
    if text is None:
        p = run_dir / "agent_report.md"
        if not p.exists():
            raise FileNotFoundError(f"{p} not found (only agent runs have a written report to audit)")
        text = p.read_text()
    result = audit_text(text, events)
    (run_dir / "grounding_audit.json").write_text(json.dumps(result, indent=2))
    return result
