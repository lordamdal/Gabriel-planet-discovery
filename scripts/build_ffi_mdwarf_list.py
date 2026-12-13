"""M dwarfs with TESS-SPOC full-frame-image light curves in many sectors, not TOIs/CTOIs/hosts.

    python scripts/build_ffi_mdwarf_list.py --sectors 1-13 --min-sectors 8 --n 400 \
        --out targets/ffi_mdwarfs_s01-13.txt

Why: small stars give deep transits for small planets, and faint stars (Tmag 10-13.5) mostly
lack 2-minute data, so they have been searched less than 2-minute targets. Stars that were
2-minute targets in these sectors are left out (they are covered by build_search_list.py).

Sources, all recorded in OUT.meta.json: TESS-SPOC FFI target lists
(https://archive.stsci.edu/hlsps/tess-spoc/target_lists/), TESS 2-minute target lists,
TIC v8.2 (MAST Catalogs) for Teff/Tmag/luminosity class, the NASA Exoplanet Archive TOI and
pscomppars tables, and the ExoFOP CTOI list.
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

FFI = "https://archive.stsci.edu/hlsps/tess-spoc/target_lists/s{:04d}.csv"
TWO_MIN = "https://tess.mit.edu/public/target_lists/2m/all_targets_S{:03d}_v1.csv"
TAP = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
CTOI = "https://exofop.ipac.caltech.edu/tess/download_ctoi.php?sort=ctoi&output=csv"


def get(url, **kw):
    r = requests.get(url, timeout=300, **kw)
    r.raise_for_status()
    return r.text


def sectors(spec):
    out = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sectors", default="1-13")
    ap.add_argument("--min-sectors", type=int, default=8)
    ap.add_argument("--teff", type=float, nargs=2, default=(2700, 4000))
    ap.add_argument("--tmag", type=float, nargs=2, default=(10.0, 13.5))
    ap.add_argument("--centre", default="90.0 -66.56", help="cone centre (deg); default south ecliptic pole")
    ap.add_argument("--radius", type=float, default=14.0, help="cone radius (deg)")
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--skip", type=int, default=0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    meta = {"retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "args": vars(a), "sources": {}}

    from astroquery.mast import Catalogs
    tic = Catalogs.query_criteria(coordinates=a.centre, radius=f"{a.radius} deg", catalog="TIC",
                                  Teff=list(a.teff), Tmag=list(a.tmag), lumclass="DWARF",
                                  objType="STAR")
    stars = {int(r["ID"]): {"Tmag": float(r["Tmag"]), "Teff": float(r["Teff"]),
                            "rad": float(r["rad"]) if r["rad"] == r["rad"] else None} for r in tic}
    meta["tic_query"] = {"n": len(stars), "criteria": {"Teff": a.teff, "Tmag": a.tmag, "lumclass": "DWARF",
                                                       "cone": [a.centre, a.radius]}}

    ffi_count = defaultdict(int)
    two_min = set()
    for s in sectors(a.sectors):
        txt = get(FFI.format(s))
        meta["sources"][f"ffi_S{s:03d}"] = hashlib.sha256(txt.encode()).hexdigest()
        for line in txt.splitlines():
            if not line or line.startswith("#"):
                continue
            t = int(line.split(",", 1)[0])
            if t in stars:
                ffi_count[t] += 1
        txt = get(TWO_MIN.format(s))
        for line in txt.splitlines():
            if line and not line.startswith("#") and line[0].isdigit():
                two_min.add(int(line.split(",", 1)[0]))

    tois = {int(r["tid"]) for r in json.loads(get(TAP, params={"query": "select tid from toi", "format": "json"}))}
    hosts = {int(str(r["tic_id"]).replace("TIC", "").strip()) for r in json.loads(
        get(TAP, params={"query": "select tic_id from pscomppars where tic_id is not null", "format": "json"}))
        if str(r["tic_id"]).replace("TIC", "").strip().isdigit()}
    ctois = {int(r["TIC ID"]) for r in csv.DictReader(io.StringIO(get(CTOI))) if (r.get("TIC ID") or "").strip().isdigit()}
    if not (tois and hosts and ctois):
        raise SystemExit("a catalogue came back empty")
    meta["excluded"] = {"toi_stars": len(tois), "confirmed_hosts": len(hosts), "ctoi_stars": len(ctois),
                        "two_minute_targets": len(two_min)}

    pool = sorted(t for t, n in ffi_count.items() if n >= a.min_sectors and t not in tois
                  and t not in hosts and t not in ctois and t not in two_min)
    meta["pool_size"] = len(pool)
    random.Random(a.seed).shuffle(pool)
    pick = sorted(pool[a.skip:a.skip + a.n], key=lambda t: stars[t]["Tmag"])
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(f"TIC {t}\n" for t in pick))
    meta["n"] = len(pick)
    meta["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    meta["stars"] = {str(t): dict(stars[t], ffi_sectors=ffi_count[t]) for t in pick}
    out.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps({k: meta[k] for k in ("tic_query", "excluded", "pool_size", "n")}))


if __name__ == "__main__":
    main()
