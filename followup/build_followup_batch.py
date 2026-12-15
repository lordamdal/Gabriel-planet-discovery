"""Follow-up records for every new_candidate of a large search, for the dashboard's Follow-up tab.

usage: python build_followup_batch.py RUN_PATTERN REVIEW_DIR TRI_DIR CAMPAIGN_LABEL [PIXEL_DIR]

Reads, for each new_candidate signal in finished runs matching RUN_PATTERN:
  - the candidate record (pipeline vetting, star, cross-match) and its diagnostic plot,
  - review_new.sh outputs in REVIEW_DIR (seasons, SAP, random phases, detrending),
  - REVIEW_DIR/gaia_recheck.json, or the run's own Gaia check,
  - TRICERATOPS results in TRI_DIR,
  - optionally PIXEL_DIR/<TIC>/ with holdout.py output (holdout_spoc.txt, else holdout.txt),
    tesscut_centroid.py output (centroid.txt) and pixel_depth_map.py output (pixelmap.txt),
and writes $PLANET_AGENT_HOME/followup/<TIC>_<signal>.json (figures copied to followup/img/).
Hand-written records (e.g. TIC32154846.json) are never touched. Every number is copied from
those files. Verdict words are the same rules as summarize_review.py; no verdict says
"validated" -- without high-resolution imaging nothing is.
"""
import glob
import json
import re
import shutil
import sys
from pathlib import Path

from planet_agent.config import default_home

pat, rdir, tdir, label = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
pdir = Path(sys.argv[5]) if len(sys.argv) > 5 else None
home = default_home()
out = home / "followup"
img = out / "img"
img.mkdir(parents=True, exist_ok=True)

gaia_re = {}
if (rdir / "gaia_recheck.json").exists():
    for k, r in json.load(open(rdir / "gaia_recheck.json")).items():
        p = k.split()
        gaia_re[f"{p[0]}{p[1]}_{p[2]}"] = r
SCEN = {"TP": "planet on target", "PTP": "planet + companion", "STP": "planet on companion",
        "DTP": "planet, diluted", "EB": "EB on target", "EBx2P": "EB on target, 2xP",
        "PEB": "EB + companion", "PEBx2P": "EB + comp., 2xP", "SEB": "EB on companion",
        "SEBx2P": "EB on comp., 2xP", "NTP": "planet, neighbour", "NEB": "EB, neighbour",
        "NEBx2P": "EB, neighbour, 2xP", "BTP": "planet, background", "BEB": "EB, background",
        "BEBx2P": "EB, backgr., 2xP"}


def pixel_tests(d):
    """Tests from holdout.py, tesscut_centroid.py and pixel_depth_map.py text output in d."""
    tests, done = [], set()
    ho = d / "holdout_spoc.txt" if (d / "holdout_spoc.txt").exists() else d / "holdout.txt"
    if ho.exists():
        t = ho.read_text()
        tr = re.search(r"TRAIN fit: P ([\d.]+) d.*?depth (-?\d+) \+- (\d+) ppm, SNR ([\d.]+)", t)
        te = re.search(r"TEST \(sectors >= (\d+).*?: (\d+) transits\s+at predicted times: (-?\d+) \+- (\d+) ppm; "
                       r"random-phase std (\d+); z (-?[\d.]+); fraction of random phases as deep ([\d.]+); status (\w+)", t, re.S)
        sp = re.search(r"timing uncertainty from the SNR-1 range: \+-([\d.]+) h", t)
        sc = re.search(r"scan \(h: ppm\): (.*)", t)
        if tr and te:
            ok = te.group(8) == "dip_at_predicted_time"
            scan = [x.split(":") for x in sc.group(1).split(", ")] if sc else []
            tests.append({"name": "Hold-out prediction (new sectors)", "verdict": "pass" if ok else "fail",
                          "question": "Fit only on sectors up to 69; is the dip at the predicted times in later sectors the fit never saw?",
                          "result": f"fit: P {float(tr.group(1)):.6f} d, {tr.group(2)} ± {tr.group(3)} ppm (SNR {tr.group(4)}); "
                                    f"sectors ≥ {te.group(1)}: {te.group(2)} transits, {te.group(3)} ± {te.group(4)} ppm at the predicted "
                                    f"times, z {te.group(6)} against random phases (std {te.group(5)} ppm), "
                                    f"{float(te.group(7)) * 100:.1f}% of random phases as deep",
                          "explanation": (("The dip is where the early data said it would be."
                                           + (f" But the depths differ by {abs(int(te.group(3)) - int(tr.group(2))) / (int(te.group(4)) ** 2 + int(tr.group(3)) ** 2) ** 0.5:.1f}σ "
                                              "(TESSCut photometry can dilute differently, or the signal is not a clean transit)."
                                              if abs(int(te.group(3)) - int(tr.group(2))) > 3 * (int(te.group(4)) ** 2 + int(tr.group(3)) ** 2) ** 0.5 else ""))
                                          if ok else
                                          "The expected dip is not seen at the predicted times. The new sectors use TESSCut "
                                          "aperture photometry, whose dilution can differ, so this weakens the signal rather than rules it out."),
                          "source": f"holdout.py ({'fit on TESS-SPOC light curves only' if ho.name == 'holdout_spoc.txt' else 'fit on TESS-SPOC + TESSCut'})"
                                    + (f"; timing uncertainty ±{sp.group(1)} h at the last epoch" if sp else ""),
                          "scan": {"hours": [float(h) for h, _ in scan], "ppm": [int(v) for _, v in scan]} if scan else None,
                          "key": True})
            done.add("holdout")
    ce = d / "centroid.txt"
    if ce.exists():
        t = ce.read_text()
        m = re.search(r"observed (-?[\d.]+) -> (-?[\d.]+) sigma", t)
        b = re.search(r"best source position: .*?\(offset ([\d.]+)\"\).*?chi2_min/dof (\d+)/(\d+)", t)
        if m:
            z = float(m.group(2))
            tests.append({"name": "Difference image at the target", "verdict": "pass" if z >= 3 else "weak",
                          "question": "Is there in-transit light loss at the target's position in the TESSCut pixels?",
                          "result": f"amplitude at the target {z:.1f}σ above 30 random phases",
                          "explanation": ("The position fit itself is not usable" + (f" (best position {b.group(1)}″ away at the "
                                          f"grid edge, χ²/dof {int(b.group(2)) / int(b.group(3)):.0f})" if b else "")
                                          + ": this says light is lost near the target, not which star loses it."),
                          "source": "tesscut_centroid.py"})
            done.add("centroid")
    pm = d / "pixelmap.txt"
    if pm.exists():
        rows = re.findall(r"^  (target \(TIC\)|Gaia DR3 \d+)\s+G=\s*(\S+)\s+sep\s+([\d.]+)\".*?z\s+(-?[\d.]+)", pm.read_text(), re.M)
        if rows:
            zt = float(rows[0][3])
            nb = sorted(rows[1:], key=lambda r: -float(r[3]))
            znb = float(nb[0][3]) if nb else float("-inf")
            if zt >= 3 and znb < zt - 1:
                v, ex = "pass", "The target gives the most significant dimming."
            elif zt < 2 and znb >= 3:
                v, ex = "weak", "The target's own amplitude is not significant while neighbours' are: the dimming may not be on the target."
            elif zt >= 3:
                v, ex = "inconclusive", "The target and nearby faint stars score alike; 21″ TESS pixels cannot separate them."
            else:
                v, ex = "inconclusive", "No source stands out from the random phases; too noisy to tell which star dims."
            bars = [{"label": "target", "sigma": zt}] + [{"label": f"G={r[1]} at {float(r[2]):.0f}″", "sigma": float(r[3])} for r in nb[:5]]
            tests.append({"name": "Which star dims (pixel PSF fit)", "verdict": v,
                          "question": "Fit a PSF at the target and at each Gaia star within 60″: which one's dimming is significant?",
                          "result": f"target z {zt:.2f}; most significant neighbour z {znb:.2f}" if nb else f"target z {zt:.2f}",
                          "explanation": ex, "source": "pixel_depth_map.py (60 random phases)",
                          "bars": bars, "bars_unit": "z against random phases",
                          "image": copy_fig(next(iter(d.glob("pixeldepth_*.png")), None))})
            done.add("pixel")
    return tests, done


def copy_fig(src):
    src = Path(src) if src else None
    if not src or not src.is_file():
        return None
    shutil.copy2(src, img / src.name)
    return src.name


n = 0
for f in sorted(glob.glob(str(home / "runs" / f"*{pat}*" / "candidates" / "*.json"))):
    run = Path(f).parent.parent
    if not (run / "summary.json").exists():
        continue
    try:
        c = json.load(open(f))
    except ValueError:
        continue
    if c.get("classification") != "new_candidate":
        continue
    key = f"{c['target'].replace(' ', '')}_{c['signal_id']}"
    s, st, v = c["signal"], c.get("star") or {}, c.get("vetting") or {}
    tests = []

    failed = v.get("failed_false_alarm_tests", []) + v.get("failed_false_positive_tests", [])
    checks = v.get("checks") or []
    tests.append({"name": "Automated vetting (pipeline)", "verdict": "pass" if not failed else "fail",
                  "question": "Does the signal pass every pipeline test, LEO-Vetter included, and match no known object?",
                  "result": f"{sum(t.get('passed') is True for t in checks)} of {len(checks)} tests passed; "
                            f"SDE {s['sde']:.1f}, SNR {s['snr']:.1f}; no confirmed planet, TOI, CTOI or EB on the star or within 3′",
                  "source": f"{run.name}/candidates/{Path(f).name}", "image": copy_fig(c.get("plot"))})

    review_verdict = None
    dc = rdir / f"{key}.deepcheck.txt"
    if dc.exists():
        t = dc.read_text()
        try:
            j = json.loads(t[t.index("{"):t.rindex("}") + 1])
        except ValueError:
            j = None
        if j:
            pd, sap = j["pdcsap_flux"], j["sap_flux"]
            dall = pd["all"]["depth_ppm"]
            seas = pd["seasons"]
            ok_seas = all(abs(x["depth_ppm"] - dall) < 3 * x["err_ppm"] for x in seas) and \
                all(x["depth_ppm"] > 2 * x["err_ppm"] for x in seas if x["err_ppm"] < dall / 3)
            tests.append({"name": "Each observing season", "verdict": "pass" if ok_seas else "fail",
                          "question": "Is the dip in every year, with a consistent depth?",
                          "result": ", ".join(f"sectors {x['sectors']}: {x['depth_ppm']:.0f} ± {x['err_ppm']:.0f} ppm" for x in seas),
                          "explanation": None if ok_seas else "The depth changes between years by more than 3σ, or a well-measured year shows no dip; a depth that changes with the aperture is a sign of a blend.",
                          "source": f"deepcheck.py ({dc.name})",
                          "bars": [{"label": f"S{x['sectors']}", "ppm": round(x["depth_ppm"]), "err": round(x["err_ppm"])} for x in seas]})
            ok_sap = sap["all"]["depth_ppm"] > 0.5 * dall
            tests.append({"name": "Raw (SAP) flux", "verdict": "pass" if ok_sap else "fail",
                          "question": "Is the dip there without the PDC systematics correction?",
                          "result": f"SAP {sap['all']['depth_ppm']:.0f} ppm vs PDCSAP {dall:.0f} ppm", "source": f"deepcheck.py ({dc.name})"})
            nl = pd["null_depths_ppm"]
            ok_null = nl["fraction_at_or_above_observed"] == 0
            tests.append({"name": "Random phases", "verdict": "pass" if ok_null else "fail",
                          "question": "How often is a fold at a random phase as deep?",
                          "result": f"{nl['fraction_at_or_above_observed'] * 100:.1f}% of random phases as deep; deepest {nl['max']:.0f} ppm vs {dall:.0f} ppm",
                          "source": f"deepcheck.py ({dc.name})",
                          "image": copy_fig(rdir / f"deepcheck_{key}.png")})
            rd = [json.loads(x) for x in (rdir / f"{key}.redetrend.txt").read_text().splitlines() if x.strip()] \
                if (rdir / f"{key}.redetrend.txt").exists() else []
            top = len(rd) == 3 and all(abs(r["signals"][0][0] / s["period"] - 1) < 0.002 for r in rd)
            folds = [r["fold_at_P0"] for r in rd]
            fold_ok = len(rd) == 3 and all((x.get("snr") or 0) >= 7 and (x.get("depth_ppm") or 0) >= 0.5 * folds[0]["depth_ppm"] for x in folds)
            det = "pass" if top else ("weak" if fold_ok else "fail")
            tests.append({"name": "Different detrending", "verdict": det,
                          "question": "Does a fresh search with 0.75, 1.5 and 2.5 d windows find the same period, at the same depth?",
                          "result": "; ".join(f"{r['window_d']} d: top peak {r['signals'][0][0]:.4f} d, fold at P {r['fold_at_P0']['depth_ppm']:.0f} ppm (SNR {r['fold_at_P0']['snr']:.1f})" for r in rd) or "not run",
                          "explanation": {"weak": "Another period took the top spot with a wider window, but the dip at this period kept its depth.",
                                          "fail": "The dip depends on the detrending: likely stellar variability, not a transit."}.get(det),
                          "source": "redetrend.py",
                          "bars": [{"label": f"{r['window_d']} d", "ppm": round(r["fold_at_P0"]["depth_ppm"])} for r in rd]})
            review_verdict = all(t["verdict"] != "fail" for t in tests[1:])

    g = gaia_re.get(key) or ((c.get("crossmatch") or {}).get("catalogs", {}).get("gaia_neighbors"))
    if g and g.get("status") == "checked":
        nb = [x for x in g.get("neighbors", []) if x.get("could_cause_signal")]
        tests.append({"name": "Gaia neighbours", "verdict": "pass" if not nb else "weak",
                      "question": "Could a fainter Gaia star nearby cause the dip if it were an eclipsing binary?",
                      "result": (f"{g.get('n_possible_blend_sources')} of {g.get('n_sources')} Gaia sources within "
                                 f"{g.get('radius_arcsec', 42):.0f}″ could; nearest {nb[0]['sep_arcsec']}″, ΔG {nb[0]['delta_G']}, "
                                 f"needs a {nb[0]['required_eclipse_depth'] * 100:.0f}% eclipse") if nb else
                                f"none of {g.get('n_sources')} Gaia sources within {g.get('radius_arcsec', 42):.0f}″ is bright enough",
                      "explanation": "Not excluded by this check; TRICERATOPS weighs them." if nb else None,
                      "source": "Gaia DR3 cone search (crossmatch.check_gaia_neighbors)"})

    tri = None
    for tf in tdir.glob(f"tic{key[3:]}_triceratops.json"):
        tri = json.load(open(tf))
    if tri:
        meets = tri["FPP_mean"] < 0.015 and tri["NFPP_mean"] < 0.001
        likely_fp = tri["FPP_mean"] >= 0.5
        scen = {}
        for x in tri["top_scenarios"]:
            name = SCEN.get(x["scenario"], x["scenario"]) + ("" if x["ID"] == key[3:].split("_")[0] else f" {x['ID']}")
            scen[name] = scen.get(name, 0) + x["prob"]
        tests.append({"name": "Statistical validation (TRICERATOPS)",
                      "verdict": "fail" if likely_fp else ("meets" if meets else "weak"),
                      "question": "Given the light curve, the star field and the apertures, how likely is each false-positive scenario?",
                      "result": f"FPP {tri['FPP_mean']:.3f} ± {tri['FPP_std']:.3f}, NFPP {tri['NFPP_mean']:.4f} ± {tri['NFPP_std']:.4f} "
                                f"({tri['n_runs']} runs of {tri['n_draws']:,} draws)",
                      "explanation": ("Below the usual numbers (FPP < 0.015, NFPP < 0.001), but those need high-resolution imaging; without it this is not a validation."
                                      if meets else "A false-positive scenario is more likely than a planet." if likely_fp
                                      else "Planet scenarios are the most likely, but the numbers are above the validation bar."),
                      "source": f"triceratops_fpp.py; field model from sectors {tri.get('field_model_sectors')}, no contrast curve",
                      "bars": [{"label": k, "value": round(p * 100, 1)} for k, p in sorted(scen.items(), key=lambda kv: -kv[1])[:6]],
                      "bars_unit": "% probability, most likely scenarios",
                      "key": True})

    pdone = set()
    if pdir and (pdir / key.split("_")[0]).is_dir():
        ptests, pdone = pixel_tests(pdir / key.split("_")[0])
        tests += ptests
    ho_fail = any(t["name"].startswith("Hold-out") and t["verdict"] == "fail" for t in tests)

    if review_verdict is False:
        status, head = "dropped", "Dropped by the hand review."
    elif tri and tri["FPP_mean"] >= 0.5:
        status, head = "false_positive", f"TRICERATOPS: a false-positive scenario is likely (FPP {tri['FPP_mean']:.2f})."
    else:
        status = "candidate"
        head = ("Passes the hand review; TRICERATOPS numbers below the usual bar, but without imaging this is not a validation."
                if tri and tri["FPP_mean"] < 0.015 and tri["NFPP_mean"] < 0.001 else
                "Passes the hand review." + (f" TRICERATOPS FPP {tri['FPP_mean']:.3f}." if tri else " TRICERATOPS not run yet.")
                if review_verdict else "Not reviewed by hand yet.")
        if ho_fail:
            head = "The expected dip was not seen in the new sectors (hold-out test). " + head
        elif "holdout" in pdone:
            head = "The dip recurred at the predicted times in new sectors (hold-out test). " + head
    rec = {"target": c["target"], "signal_id": c["signal_id"], "status": status, "campaign": label,
           "headline": head, "run": run.name, "pipeline_classification": "new_candidate",
           "star": ", ".join(x for x in [f"Teff {st['Teff']:.0f} K" if st.get("Teff") else "",
                                         f"R* {st['rad']:.2f} R☉" if st.get("rad") else "",
                                         f"Tmag {st['Tmag']:.2f}" if st.get("Tmag") else ""] if x),
           "ephemeris": {"period_d": round(s["period"], 6), "t0_btjd": round(s["t0"], 4),
                         "duration_h": round(s["duration_hours"], 2), "depth_ppm": round(s["depth"] * 1e6),
                         "radius_earth_at_detection": round(v["implied_radius_earth"], 2) if v.get("implied_radius_earth") else None},
           "tri_fpp": tri["FPP_mean"] if tri else None, "tri_nfpp": tri["NFPP_mean"] if tri else None,
           "tests": tests,
           "open": ["TRICERATOPS" if not tri else None,
                    "Pixel-level test (which star dims)" if "pixel" not in pdone else "Which star dims: needs imaging finer than TESS pixels",
                    "Ground-based photometry or high-resolution imaging", "ExoFOP check by a person"]}
    rec["open"] = [x for x in rec["open"] if x]
    (out / f"{key}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    n += 1
print(f"wrote {n} records to {out}")
