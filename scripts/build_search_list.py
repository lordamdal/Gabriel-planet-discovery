"""Build a reproducible list of TESS 2-minute targets that are not TOIs, CTOIs or known planet hosts.

    python scripts/build_search_list.py --sectors 1-13 --min-sectors 6 --tmag 8 11 --n 200 \
        --out targets/search_s01-13.txt

Sources (all recorded in OUT.meta.json with retrieval time and checksums):
  - TESS 2-minute target lists, https://tess.mit.edu/public/target_lists/2m/
  - NASA Exoplanet Archive TOI table (all dispositions) and confirmed-planet hosts (pscomppars)
  - ExoFOP-TESS community TOIs
Stars are counted by how many of the chosen sectors had them as 2-minute targets; more
sectors means more transits and longer periods within reach.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import time
from collections import defaultdict
from pathlib import Path

import requests

TL = "https://tess.mit.edu/public/target_lists/2m/all_targets_S{:03d}_v1.csv"
TAP = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
CTOI = "https://exofop.ipac.caltech.edu/tess/download_ctoi.php?sort=ctoi&output=csv"


def get(url, **kw):
    r = requests.get(url, timeout=180, **kw)
    r.raise_for_status()
    return r.text


def sectors(spec: str) -> list[int]:
    out = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sectors", default="1-13")
    ap.add_argument("--min-sectors", type=int, default=6)
    ap.add_argument("--tmag", type=float, nargs=2, default=(8.0, 11.0))
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--skip", type=int, default=0, help="skip the first N stars of the shuffled pool "
                                                        "(draw a later, non-overlapping slice)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    meta = {"retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "args": vars(a), "sources": {}}
    seen = defaultdict(set)
    tmag = {}
    for s in sectors(a.sectors):
        txt = get(TL.format(s))
        meta["sources"][f"S{s:03d}"] = {"url": TL.format(s), "sha256": hashlib.sha256(txt.encode()).hexdigest()}
        rows = [l for l in txt.splitlines() if l and not l.startswith("#")]
        for r in csv.DictReader(io.StringIO("\n".join(rows))):
            tic = int(r["TICID"])
            seen[tic].add(s)
            tmag[tic] = float(r["Tmag"])

    tois = {int(r["tid"]) for r in json.loads(get(TAP, params={"query": "select tid from toi", "format": "json"}))}
    hosts = set()
    for r in json.loads(get(TAP, params={"query": "select tic_id from pscomppars where tic_id is not null",
                                         "format": "json"})):
        t = str(r["tic_id"]).replace("TIC", "").strip()
        if t.isdigit():
            hosts.add(int(t))
    ctxt = get(CTOI)
    ctois = set()
    for r in csv.DictReader(io.StringIO(ctxt)):
        t = (r.get("TIC ID") or r.get("TIC") or "").strip()
        if t.isdigit():
            ctois.add(int(t))
    meta["excluded"] = {"toi_stars": len(tois), "confirmed_hosts": len(hosts), "ctoi_stars": len(ctois)}
    if not (tois and hosts and ctois):
        raise SystemExit(f"a catalogue came back empty: {meta['excluded']}")

    lo, hi = a.tmag
    pool = sorted(t for t, ss in seen.items()
                  if len(ss) >= a.min_sectors and lo <= tmag[t] <= hi
                  and t not in tois and t not in hosts and t not in ctois)
    meta["pool_size"] = len(pool)
    random.Random(a.seed).shuffle(pool)
    pick = sorted(pool[a.skip:a.skip + a.n], key=lambda t: -len(seen[t]))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(f"TIC {t}\n" for t in pick))
    meta["n"] = len(pick)
    meta["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    out.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps({k: meta[k] for k in ("excluded", "pool_size", "n")}))


if __name__ == "__main__":
    main()
