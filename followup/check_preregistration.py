"""Check frozen transit predictions against TESS data taken after they were written.

usage: python check_preregistration.py PREREG.json RA DEC [MIN_SECTOR]

1. Verifies the file still matches its recorded SHA-256 (PREREG.json.sha256); stops if not.
2. Lists released full-frame-image sectors for the star (MAST TESSCut) from MIN_SECTOR on
   (default: every sector) and makes light curves for them (scout.new_sector_lightcurve).
3. Keeps only points taken after the predictions were made ('made_utc'), so nothing seen
   before the freeze can count.
4. Folds at the frozen period and T0, without refitting, and compares the depth at the predicted
   times with random phases (scout.check_ephemeris). Lists which predicted transits had data.

A dip at the predicted times is a consistency check passed, not a confirmation.
Writes $FOLLOWUP_OUT/prereg_check_<target>_<utc>.json.
"""
import hashlib
import json
import os
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")

from planet_agent import scout  # noqa: E402
from planet_agent.config import default_home  # noqa: E402
from planet_agent.data import LightCurveData  # noqa: E402

BTJD0 = 2457000.0


def utc_to_btjd(s: str) -> float:
    dt = datetime.strptime(s.rstrip("Z"), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    return dt.timestamp() / 86400.0 + 2440587.5 - BTJD0


def main(argv):
    pre_p = Path(argv[1])
    ra, dec = float(argv[2]), float(argv[3])
    min_sector = int(argv[4]) if len(argv) > 4 else 0

    sha_file = pre_p.with_name(pre_p.name + ".sha256")
    sha = hashlib.sha256(pre_p.read_bytes()).hexdigest()
    recorded = sha_file.read_text().split()[0] if sha_file.exists() else None
    if recorded != sha:
        sys.exit(f"SHA-256 mismatch: file {sha}, recorded {recorded}. The predictions were changed; stop.")
    pre = json.loads(pre_p.read_text())
    target, eph = pre["target"], pre["ephemeris"]
    P, T0 = float(eph["period_d"]), float(eph["t0_btjd"])
    dur, depth = float(eph["duration_h"]) / 24, float(eph["depth_ppm_expected"]) * 1e-6
    made = utc_to_btjd(pre["made_utc"])
    print(f"{target}: frozen P {P} d, T0 {T0} BTJD, made {pre['made_utc']} (BTJD {made:.3f}); SHA-256 ok")

    secs = [s for s in scout.ffi_sectors(ra, dec) if s >= min_sector]
    print(f"released FFI sectors >= {min_sector}: {secs}", flush=True)
    out = {"target": target, "prereg": str(pre_p), "sha256": sha, "checked_utc": scout._utc(),
           "sectors_tried": secs}
    lc = None
    if secs:
        try:
            lc = scout.new_sector_lightcurve(target, secs, ra, dec, default_home() / "cache",
                                             progress=lambda m: print(" ", m, flush=True))
            out["data"] = lc.provenance
        except Exception as e:  # noqa: BLE001
            out["data_error"] = str(e)[:300]
    if lc is not None:
        m = lc.time > made
        lc = LightCurveData(target, lc.time[m], lc.flux[m], lc.flux_err[m], lc.sector[m]) if m.sum() else None
    if lc is None or len(lc.time) < 100:
        out["status"] = "no_data_after_freeze"
        print("No usable data taken after the predictions were made. Nothing to check yet.")
    else:
        res = scout.check_ephemeris(lc, P, T0, dur, expected_depth=depth, n_null=500)
        pred = {p["epoch"]: p for p in pre["predictions"]}
        hit = [pred[e] for e in res.get("epochs", []) if e in pred]
        out.update({"status": res["status"], "check": res, "predicted_transits_with_data": hit})
        print(f"{res.get('n_transits', 0)} predicted transits with data: "
              + ", ".join(f"epoch {p['epoch']} ({p['utc']})" for p in hit))
        if "depth" in res:
            print(f"depth at the frozen times: {res['depth'] * 1e6:.0f} +- {res['depth_err'] * 1e6:.0f} ppm "
                  f"(expected {depth * 1e6:.0f}); z vs random phases {res.get('z_vs_random_phases', float('nan')):.2f}; "
                  f"fraction of random phases as deep {res.get('fraction_random_ge', float('nan')):.3f}")
        print(f"status: {res['status']}" + (f" ({res['note']})" if res.get("note") else ""))
    od = Path(os.environ.get("FOLLOWUP_OUT", "followup-out"))
    od.mkdir(parents=True, exist_ok=True)
    p = od / f"prereg_check_{target.replace(' ', '')}_{out['checked_utc'].replace(':', '')}.json"
    p.write_text(json.dumps(out, indent=1, default=str))
    print("wrote", p)


if __name__ == "__main__":
    main(sys.argv)
