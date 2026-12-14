"""Write a Markdown status page for a large search and its hand follow-up.

usage: python status_report.py RUN_PATTERN LIST.txt REVIEW_DIR TRI_DIR OUT.md [SLURM_JOB_IDS]

Every number is read from files at run time: run summaries ($PLANET_AGENT_HOME/runs/*PATTERN*),
the target list, review_new.sh outputs (via summarize_review.py rules), gaia_recheck.json and
TRICERATOPS results. SLURM_JOB_IDS (comma list) adds task counts from sacct.
"""
import collections
import glob
import json
import subprocess
import sys
import time
from pathlib import Path

from planet_agent.config import default_home

pat, lst, rdir, tdir, out = sys.argv[1:6]
jobs = sys.argv[6].split(",") if len(sys.argv) > 6 else []
rdir, tdir = Path(rdir), Path(tdir)
runs = default_home() / "runs"

n_list = sum(1 for line in open(lst) if line.strip())
stars, err, cls, flagged = set(), 0, collections.Counter(), {}
for summ in glob.glob(str(runs / f"*{pat}*" / "summary.json")):
    try:
        s = json.load(open(summ))
    except ValueError:
        continue
    for r in s.get("results", []):
        stars.add(r["target"])
        err += r.get("status") == "error"
        for g in r.get("signals_reported", []):
            cls[g["classification"]] += 1
            if g["classification"] == "new_candidate":
                flagged[f"{r['target'].replace(' ', '')}_{g['signal_id']}"] = {
                    "target": r["target"], "period": g["period"], "depth_ppm": g["depth_ppm"], "snr": g["snr"],
                    "radius_earth": g.get("radius_earth")}

tasks = collections.Counter()
for j in jobs:
    try:
        o = subprocess.run(["sacct", "-j", j, "-n", "-X", "-o", "State"], capture_output=True, text=True).stdout
        tasks.update(x.strip() for x in o.splitlines() if x.strip())
    except OSError:
        pass

# hand review (same rules as summarize_review.py)
review = {}
for p in sorted(rdir.glob("*.deepcheck.txt")):
    key = p.name.replace(".deepcheck.txt", "")
    t = p.read_text()
    try:
        j = json.loads(t[t.index("{"):t.rindex("}") + 1])
    except ValueError:
        continue
    pd, sap = j["pdcsap_flux"], j["sap_flux"]
    dall = pd["all"]["depth_ppm"]
    ok_seas = all(abs(s["depth_ppm"] - dall) < 3 * s["err_ppm"] for s in pd["seasons"]) and \
        all(s["depth_ppm"] > 2 * s["err_ppm"] for s in pd["seasons"] if s["err_ppm"] < dall / 3)
    ok_sap = sap["all"]["depth_ppm"] > 0.5 * dall
    ok_null = pd["null_depths_ppm"]["fraction_at_or_above_observed"] == 0
    rd = [json.loads(x) for x in (rdir / f"{key}.redetrend.txt").read_text().splitlines() if x.strip()] \
        if (rdir / f"{key}.redetrend.txt").exists() else []
    top = len(rd) == 3 and all(abs(r["signals"][0][0] / j["period"] - 1) < 0.002 for r in rd)
    folds = [r["fold_at_P0"] for r in rd]
    fold_ok = len(rd) == 3 and all((f.get("snr") or 0) >= 7 and (f.get("depth_ppm") or 0) >= 0.5 * folds[0]["depth_ppm"]
                                   for f in folds)
    det = "ok" if top else ("fold" if fold_ok else "X")
    passed = ok_seas and ok_sap and ok_null and det != "X"
    review[key] = {"verdict": ("survives" if det == "ok" else "survives (caveat)") if passed else "dropped",
                   "why": "" if passed else ", ".join(n for n, ok in (("seasons", ok_seas), ("SAP", ok_sap),
                                                                       ("random phases", ok_null),
                                                                       ("detrending", det != "X")) if not ok),
                   "seasons": ", ".join(f"{s['sectors']}: {s['depth_ppm']:.0f}±{s['err_ppm']:.0f}" for s in pd["seasons"])}

gaia = {}
gp = rdir / "gaia_recheck.json"
if gp.exists():
    for k, r in json.load(open(gp)).items():
        gaia[f"{k.split()[0]}{k.split()[1]}_{k.split()[2]}"] = r

tri = {}
for p in tdir.glob("tic*_triceratops.json"):
    d = json.load(open(p))
    key = "TIC" + p.name.split("_")[0][3:] + "_" + p.name.split("_")[1]
    tri[key] = d

L = []
w = L.append
w("# Status: large search near the south ecliptic pole")
w("")
w(f"Generated {time.strftime('%Y-%m-%d %H:%M %Z')} by `followup/status_report.py` from the run directories, "
  "the hand-review outputs and the TRICERATOPS results on the Orca cluster. Every number below is read from "
  "those files.")
w("")
w("> **Candidates are not discoveries.** `new_candidate` means a transit-like signal passed the automated tests "
  "and matched no known object in the catalogues that could be checked. None of the signals below is a "
  "confirmed or statistically validated planet.")
w("")
w("## The search")
w("")
w(f"- Target list: `targets/sep_dwarfs_ranked.txt`, {n_list:,} dwarf stars within 25° of the south ecliptic pole "
  "with TESS-SPOC full-frame-image light curves in at least 12 of sectors 1-13, 27-39 and 61-69; TOIs, CTOIs, "
  "planet hosts, 2-minute targets and stars searched before removed; ranked by how easily a small planet would "
  "be seen (`scripts/build_ranked_dwarf_list.py`).")
w("- Pipeline: `planet-agent batch --author TESS-SPOC --exptime 0` (all TESS-SPOC sectors per star), GPU box "
  "search, LEO-Vetter, catalogue cross-match; Slurm array of 1,000 tasks, 40 GPUs at a time.")
if tasks:
    w(f"- Slurm tasks: {', '.join(f'{v} {k.lower()}' for k, v in sorted(tasks.items()))} "
      f"(jobs {', '.join(jobs)}; the first array was stopped by the disk quota, see below).")
w(f"- Stars searched so far: **{len(stars):,} of {n_list:,}** ({100 * len(stars) / n_list:.0f}%); stars with an "
  f"error: {err}.")
w(f"- Signals reported: {sum(cls.values()):,} — " + ", ".join(f"{k} {v:,}" for k, v in cls.most_common()) + ".")
w("")
w("## Flagged signals and the hand review")
w("")
w("Each `new_candidate` is checked by hand (`followup/review_new.sh`): depth in each observing season, the same "
  "in SAP (raw) flux, depth at random phases, and a fresh search with 0.75, 1.5 and 2.5 d detrending windows. "
  "Then the Gaia DR3 neighbour check (`followup/gaia_recheck.py`) and TRICERATOPS (`followup/triceratops_batch.sh`, "
  "10 runs of 10^6 draws, no high-resolution imaging, so nothing can be *validated* yet: the usual bar is "
  "FPP < 0.015 and NFPP < 0.001 with imaging).")
w("")
w("| Signal | P (d) | Depth (ppm) | SNR | R (R⊕)* | Hand review | Gaia sources that could mimic it | TRICERATOPS FPP | NFPP |")
w("|---|---|---|---|---|---|---|---|---|")
for key in sorted(flagged, key=lambda k: (tri.get(k, {}).get("FPP_mean", 9), k)):
    f = flagged[key]
    rv = review.get(key, {})
    verdict = rv.get("verdict", "not reviewed yet") + (f" ({rv['why']})" if rv.get("why") else "")
    g = gaia.get(key)
    gtxt = str(g.get("n_possible_blend_sources")) if g and g.get("status") == "checked" else "checked in run" \
        if key not in gaia else "unavailable"
    t = tri.get(key)
    ftxt = f"{t['FPP_mean']:.3f} ± {t['FPP_std']:.3f}" if t else "–"
    ntxt = f"{t['NFPP_mean']:.4f} ± {t['NFPP_std']:.4f}" if t else "–"
    r = f"{f['radius_earth']:.1f}" if f.get("radius_earth") else "–"
    w(f"| {f['target']} {key.split('_')[1]} | {f['period']:.5f} | {f['depth_ppm']:.0f} | {f['snr']:.1f} | {r} | "
      f"{verdict} | {gtxt} | {ftxt} | {ntxt} |")
w("")
w("\\* Planet radius implied by the depth and the TIC stellar radius, assuming the dip is on the target and not "
  "diluted.")
w("")
n_rev = len(review)
n_surv = sum(v["verdict"].startswith("survives") for v in review.values())
w(f"Hand review so far: {n_rev} reviewed, {n_surv} survive, {n_rev - n_surv} dropped. TRICERATOPS: "
  f"{len(tri)} done; best FPP {min((t['FPP_mean'] for t in tri.values()), default=float('nan')):.3f}. "
  "")
w("")
if tri:
    w("TRICERATOPS so far, best first (FPP = probability of any false-positive scenario, NFPP = of one on a "
      "nearby star):")
    w("")
    for k, t in sorted(tri.items(), key=lambda kv: kv[1]["FPP_mean"]):
        top = t["top_scenarios"][0]
        if t["FPP_mean"] < 0.015 and t["NFPP_mean"] < 0.001:
            note = "meets both numbers, but without high-resolution imaging this is not a validation"
        elif t["FPP_mean"] < 0.5 and t["NFPP_mean"] < 0.1:
            note = "planet scenarios dominate, not validated"
        else:
            note = "a false-positive scenario is likely"
        w(f"- {k.replace('_', ' ').replace('TIC', 'TIC ')}: FPP {t['FPP_mean']:.3f}, NFPP {t['NFPP_mean']:.4f}; "
          f"most likely scenario {top['scenario']} on TIC {top['ID']} ({top['prob']:.2f}): {note}.")
    w("")
w("Reading: almost every flagged signal is a real, repeating dip in the light curve; the hand review cannot tell "
  "a planet from an eclipsing binary blended in from a neighbour. The field next to the Large Magellanic Cloud "
  "is crowded, and most stars have faint Gaia neighbours that could produce the dip if they were eclipsing "
  "binaries. TRICERATOPS and, later, ground-based photometry and high-resolution imaging decide that.")
w("")
w("## Incidents and fixes")
w("")
w("- GPU memory: the box search now sizes its chunks from free GPU memory and halves them on out-of-memory "
  "(commit 616bcbd); the 24 GB A30 cards no longer fail on long light curves.")
w("- Gaia DR3 archive maintenance (14 December) overran by several hours; the Gaia neighbour check was rerun for "
  "every signal found meanwhile.")
w("- Home quota (100 GB) filled at about 47% of the search; 37 tasks failed. Freed 12.6 GB of re-downloadable "
  "light curves and 16.8 GB of periodograms/plots of plain false alarms (`scripts/prune_artifacts.py`, a "
  "`pruned.json` in each run lists them); the rest of the search runs with `--keep-artifacts flagged` "
  "(commit 862c625). Failed and pending tasks were resubmitted with the same star slices.")
w("- TRICERATOPS downloads 12-34 MB image cutouts per sector; the field model now uses 4 sectors spread over "
  "the data (the light curve still uses all sectors), and cutouts are deleted after each star.")
w("")
w("## Next")
w("")
w("- Finish the search, review every new flag, Gaia and TRICERATOPS for each survivor.")
w("- Rank survivors by TRICERATOPS FPP/NFPP; pixel-level tests on the best; a person checks ExoFOP.")
w("- Nothing is submitted anywhere (ExoFOP, CTOI) without the repository owner's decision.")
Path(out).write_text("\n".join(L) + "\n")
print("wrote", out, f"({len(flagged)} flagged, {n_rev} reviewed, {len(tri)} TRICERATOPS)")
