"""M (and, with --teff up to 5300, K) dwarfs near an ecliptic pole, ranked by how easily a small planet would be seen.

    python scripts/build_ranked_dwarf_list.py --sectors 1-13,27-39,61-69 --min-sectors 12 \
        --radius 25 --n 10000 --exclude-runs $PLANET_AGENT_HOME/runs --out targets/mdw_sep_10k.txt

Unlike build_ffi_mdwarf_list.py (one TIC cone query, random draw), this
1. counts sectors per star straight from the TESS-SPOC FFI target lists (TIC, RA, Dec),
   keeping stars within RADIUS of the pole with at least MIN_SECTORS sectors;
2. looks up Teff, Tmag, radius and luminosity class in TIC v8.2 by ID, in small batches
   (a 20-degree cone query times out at MAST);
3. drops stars with a TIC radius above 0.75 R_sun (M), 0.95 (K) or 2.0 (hotter) (unresolved binaries, misclassified stars),
   TOIs, CTOIs, confirmed-planet hosts, 2-minute targets in these sectors and every star
   already searched in RUNS;
4. ranks by a detectability score for a fixed planet size: (1 / R*)^2 * sqrt(n_sectors) /
   10^(0.2 (Tmag - 10)) -- transit depth, number of transits, and photon noise. It is a ranking,
   not a prediction of what will be found.
Sources and the score of every chosen star are recorded in OUT.meta.json.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path

import requests

FFI = "https://archive.stsci.edu/hlsps/tess-spoc/target_lists/s{:04d}.csv"
TWO_MIN = "https://tess.mit.edu/public/target_lists/2m/all_targets_S{:03d}_v1.csv"
TAP = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
MAX_RADIUS = 0.75  # R_sun, for Teff < 4000 K (M dwarfs)
MAX_RADIUS_K = 0.95  # R_sun, for 4000-5300 K (K dwarfs)
MAX_RADIUS_FG = 2.0  # R_sun, hotter dwarfs (larger ones are evolved)
CTOI = "https://exofop.ipac.caltech.edu/tess/download_ctoi.php?sort=ctoi&output=csv"


def get(url, tries=4, **kw):
    for k in range(tries):
        try:
            r = requests.get(url, timeout=300, **kw)
            r.raise_for_status()
            return r.text
        except requests.RequestException:
            if k == tries - 1:
                raise
            time.sleep(10 * (k + 1))


def sectors(spec):
    out = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def sep_deg(ra1, dec1, ra2, dec2):
    r = math.radians
    c = (math.sin(r(dec1)) * math.sin(r(dec2))
         + math.cos(r(dec1)) * math.cos(r(dec2)) * math.cos(r(ra1 - ra2)))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def searched(runs: Path | None) -> set[int]:
    out = set()
    if not runs or not runs.exists():
        return out
    for s in runs.glob("*/summary.json"):
        try:
            for r in json.loads(s.read_text()).get("results", []):
                t = str(r.get("target", "")).replace("TIC", "").strip()
                if t.isdigit():
                    out.add(int(t))
        except (OSError, ValueError):
            continue
    return out


def tic_lookup(ids, teff, tmag, batch=500):
    from astroquery.mast import Catalogs
    got = {}
    ids = sorted(ids)
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        for k in range(5):
            try:
                tab = Catalogs.query_criteria(catalog="TIC", ID=chunk, Teff=list(teff), Tmag=list(tmag))
                break
            except Exception as e:  # noqa: BLE001
                if k == 4:
                    raise
                print(f"  TIC batch {i}: {str(e)[:80]}; retrying", file=sys.stderr, flush=True)
                time.sleep(20 * (k + 1))
        for r in tab:
            lc = str(r["lumclass"])
            if lc != "DWARF":
                continue
            rad = float(r["rad"]) if r["rad"] == r["rad"] else None
            teff_r = float(r["Teff"])
            if rad is not None and rad > (MAX_RADIUS if teff_r < 4000 else MAX_RADIUS_K if teff_r < 5300 else MAX_RADIUS_FG):
                continue  # too big for an M dwarf: likely an unresolved binary or a misclassified star
            got[int(r["ID"])] = {"Tmag": float(r["Tmag"]), "Teff": float(r["Teff"]), "rad": rad}
        print(f"  TIC {min(i + batch, len(ids))}/{len(ids)}: {len(got)} M dwarfs so far", file=sys.stderr, flush=True)
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sectors", default="1-13,27-39,61-69")
    ap.add_argument("--min-sectors", type=int, default=12)
    ap.add_argument("--teff", type=float, nargs=2, default=(2700, 4000))
    ap.add_argument("--tmag", type=float, nargs=2, default=(10.0, 13.5))
    ap.add_argument("--centre", type=float, nargs=2, default=(90.0, -66.56), help="RA Dec (deg); default south ecliptic pole")
    ap.add_argument("--radius", type=float, default=25.0)
    ap.add_argument("--n", type=int, default=10000)
    ap.add_argument("--two-min", choices=("exclude", "only"), default="exclude",
                    help="exclude stars with 2-minute data (search them from FFIs), or keep only those "
                         "(search them with --author SPOC --exptime 120)")
    ap.add_argument("--exclude-runs", type=Path, default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    meta = {"retrieved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(a).items()}, "sources": {}}

    count, pos, two_min = defaultdict(int), {}, set()
    for s in sectors(a.sectors):
        txt = get(FFI.format(s))
        meta["sources"][f"ffi_S{s:03d}"] = hashlib.sha256(txt.encode()).hexdigest()
        for line in txt.splitlines():
            if not line or line.startswith("#"):
                continue
            t, ra, dec = line.split(",")[:3]
            t = int(t)
            if t not in pos:
                ra, dec = float(ra), float(dec)
                pos[t] = sep_deg(ra, dec, *a.centre) <= a.radius
            if pos[t]:
                count[t] += 1
        txt = get(TWO_MIN.format(s))
        for line in txt.splitlines():
            if line and not line.startswith("#") and line[0].isdigit():
                two_min.add(int(line.split(",", 1)[0]))
        print(f"sector {s}: {sum(1 for v in count.values() if v >= 1)} stars in the cone so far", file=sys.stderr, flush=True)

    many = {t for t, n in count.items() if n >= a.min_sectors}
    tois = {int(r["tid"]) for r in json.loads(get(TAP, params={"query": "select tid from toi", "format": "json"}))}
    hosts = {int(str(r["tic_id"]).replace("TIC", "").strip()) for r in json.loads(
        get(TAP, params={"query": "select tic_id from pscomppars where tic_id is not null", "format": "json"}))
        if str(r["tic_id"]).replace("TIC", "").strip().isdigit()}
    ctois = {int(r["TIC ID"]) for r in csv.DictReader(io.StringIO(get(CTOI))) if (r.get("TIC ID") or "").strip().isdigit()}
    if not (tois and hosts and ctois):
        raise SystemExit("a catalogue came back empty")
    done = searched(a.exclude_runs)
    cand = many - tois - hosts - ctois - done
    cand = cand - two_min if a.two_min == "exclude" else cand & two_min
    meta["counts"] = {"stars_in_cone_any_sector": len(count), f"with_>={a.min_sectors}_sectors": len(many),
                      "excluded_toi": len(many & tois), "excluded_hosts": len(many & hosts),
                      "excluded_ctoi": len(many & ctois), "two_minute": len(many & two_min), "two_min_mode": a.two_min,
                      "excluded_already_searched": len(many & done), "sent_to_tic": len(cand)}
    print(json.dumps(meta["counts"]), file=sys.stderr, flush=True)

    stars = tic_lookup(cand, a.teff, a.tmag)
    for t, s in stars.items():
        r = s["rad"] if s["rad"] else max(0.1, min(2.0, (s["Teff"] - 2300) / 3100))  # rough dwarf radius if missing
        s["n_sectors"] = count[t]
        s["score"] = (1 / r) ** 2 * math.sqrt(count[t]) / 10 ** (0.2 * (s["Tmag"] - 10))
        s["rad_assumed"] = s["rad"] is None
    ranked = sorted(stars, key=lambda t: -stars[t]["score"])
    pick = ranked[:a.n]
    meta["pool_size"] = len(stars)
    meta["n"] = len(pick)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(f"TIC {t}\n" for t in pick))
    meta["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    meta["stars"] = {str(t): stars[t] for t in pick}
    out.with_suffix(".meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps({k: meta[k] for k in ("counts", "pool_size", "n")}))


if __name__ == "__main__":
    main()
