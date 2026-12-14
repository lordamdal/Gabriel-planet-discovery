"""Rerun the Gaia DR3 neighbour check for new_candidate signals whose run could not reach Gaia.

usage: python gaia_recheck.py PATTERN OUT.json

For every new_candidate in runs matching PATTERN with gaia_neighbors 'unavailable', calls
crossmatch.check_gaia_neighbors (same function the pipeline uses) and writes the results to
OUT.json. Does not change the run directories.
"""
import glob
import json
import sys
import time

from planet_agent.config import default_home
from planet_agent.crossmatch import check_gaia_neighbors

pat, out = sys.argv[1], sys.argv[2]
res = {}
for f in sorted(glob.glob(str(default_home() / "runs" / f"*{pat}*" / "candidates" / "*.json"))):
    c = json.load(open(f))
    if c.get("classification") != "new_candidate":
        continue
    g = (c.get("crossmatch") or {}).get("catalogs", {}).get("gaia_neighbors", {})
    if g.get("status") == "checked":
        continue
    s, sig = c["star"], c["signal"]
    depth = (sig.get("depth") or (sig.get("depth_ppm") or 0) * 1e-6)
    key = f"{c['target']} {c['signal_id']}"
    for k in range(3):
        try:
            r = check_gaia_neighbors(s["ra"], s["dec"], depth)
            break
        except Exception as e:  # noqa: BLE001
            r = {"status": "unavailable", "error": str(e)[:200]}
            time.sleep(30)
    r["candidate_file"] = f
    res[key] = r
    print(f"{key}: {r.get('status')}, possible blend sources {r.get('n_possible_blend_sources')}, "
          f"flux from neighbours {r.get('flux_fraction_from_neighbors')}", flush=True)
json.dump(res, open(out, "w"), indent=1, default=str)
print("wrote", out)
