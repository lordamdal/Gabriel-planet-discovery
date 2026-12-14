"""One line per reviewed signal from review_new.sh outputs.

usage: python summarize_review.py REVIEW_DIR

Pass rules (the ones used by hand so far; they flag, they do not classify):
  seasons  every season's depth > 2 sigma above zero
  sap      SAP depth > 50% of the PDCSAP depth
  null     no random-phase fold as deep as the signal
  detrend  the period is recovered as the top peak with all three windows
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
    ok_seas = all(s["depth_ppm"] > 2 * s["err_ppm"] for s in seas)
    ok_sap = sap["all"]["depth_ppm"] > 0.5 * pd["all"]["depth_ppm"]
    ok_null = pd["null_depths_ppm"]["fraction_at_or_above_observed"] == 0
    rd = [json.loads(line) for line in (d / f"{key}.redetrend.txt").read_text().splitlines() if line.strip()] \
        if (d / f"{key}.redetrend.txt").exists() else []
    ok_det = len(rd) == 3 and all(r["recovered_P0"] and abs(r["signals"][0][0] / j["period"] - 1) < 0.002 for r in rd)
    flags = [ok_seas, ok_sap, ok_null, ok_det]
    verdict = "survives" if all(flags) else "drop"
    s_txt = ", ".join(f"{s['sectors']}:{s['depth_ppm']:.0f}±{s['err_ppm']:.0f}" for s in seas)
    print(f"{key:18s} {j['period']:10.5f} {pd['all']['depth_ppm']:6.0f} {pd['all']['snr_beta']:5.1f}  {s_txt:32s} "
          f"{'ok' if ok_sap else 'X':4s}  {'ok' if ok_null else 'X':4s}  {'ok' if ok_det else 'X':7s}  {verdict}")
