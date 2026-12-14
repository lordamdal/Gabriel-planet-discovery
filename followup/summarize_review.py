"""One line per reviewed signal from review_new.sh outputs.

usage: python summarize_review.py REVIEW_DIR

Pass rules (the ones used by hand so far; they flag, they do not classify):
  seasons  every season agrees with the overall depth within 3 sigma, and every season measured
           well enough to see it at 3 sigma (error < a third of the overall depth) is > 2 sigma above zero
  sap      SAP depth > 50% of the PDCSAP depth
  null     no random-phase fold as deep as the signal
  detrend  the period is the top peak with all three windows ("ok"); if not, but the fold at
           the period keeps SNR >= 7 and at least half the 0.75 d depth with every window,
           "fold" (another signal took the top spot; the dip itself is unchanged: caveat, kept);
           otherwise "X" (the dip depends on the detrending: drop)
Run it only after the review job has finished: a half-written redetrend file reads as "X".
"""
import json
import sys
from pathlib import Path

d = Path(sys.argv[1])
print(f"{'signal':18s} {'P (d)':>10s} {'depth':>6s} {'SNR':>5s}  seasons(ppm)                     sap   null  detrend  verdict")
for p in sorted(d.glob("*.deepcheck.txt")):
    key = p.name.replace(".deepcheck.txt", "")
    t = p.read_text()
    try:
        j = json.loads(t[t.index("{"):t.rindex("}") + 1])
    except ValueError:
        print(f"{key:18s} deepcheck output unreadable: {t.strip()[-120:]}")
        continue
    pd, sap = j["pdcsap_flux"], j["sap_flux"]
    seas = pd["seasons"]
    dall = pd["all"]["depth_ppm"]
    ok_seas = all(abs(s["depth_ppm"] - dall) < 3 * s["err_ppm"] for s in seas) and \
        all(s["depth_ppm"] > 2 * s["err_ppm"] for s in seas if s["err_ppm"] < dall / 3)
    ok_sap = sap["all"]["depth_ppm"] > 0.5 * pd["all"]["depth_ppm"]
    ok_null = pd["null_depths_ppm"]["fraction_at_or_above_observed"] == 0
    rd = [json.loads(line) for line in (d / f"{key}.redetrend.txt").read_text().splitlines() if line.strip()] \
        if (d / f"{key}.redetrend.txt").exists() else []
    top = len(rd) == 3 and all(abs(r["signals"][0][0] / j["period"] - 1) < 0.002 for r in rd)
    folds = [r["fold_at_P0"] for r in rd]
    fold_ok = len(rd) == 3 and all((f.get("snr") or 0) >= 7 and (f.get("depth_ppm") or 0) >= 0.5 * folds[0]["depth_ppm"]
                                   for f in folds)
    det = "ok" if top else ("fold" if fold_ok else "X")
    flags = [ok_seas, ok_sap, ok_null, det != "X"]
    verdict = ("survives" if det == "ok" else "survives (caveat)") if all(flags) else "drop"
    s_txt = ", ".join(f"{s['sectors']}:{s['depth_ppm']:.0f}±{s['err_ppm']:.0f}" for s in seas)
    print(f"{key:18s} {j['period']:10.5f} {pd['all']['depth_ppm']:6.0f} {pd['all']['snr_beta']:5.1f}  {s_txt:32s} "
          f"{'ok' if ok_sap else 'X':4s}  {'ok' if ok_null else 'X':4s}  {det:7s}  {verdict}")
