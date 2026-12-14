"""Build the dashboard's follow-up records ($PLANET_AGENT_HOME/followup/*.json).

Numbers are read from the follow-up outputs in $FOLLOWUP_OUT (on Orca: devtools/deep) (Slurm logs and JSON files) and
the frozen-prediction file. The few checks that only printed to the terminal (deepcheck.py,
redetrend.py) are quoted from docs/test_log.md, where they were recorded when they ran; their
'source' says so.
"""
import hashlib
import os
import json
import re
import shutil
from pathlib import Path

from planet_agent.config import default_home

HOME = default_home()
DEEP = Path(os.environ.get("FOLLOWUP_OUT", "followup-out"))  # logs and JSON from the checks
OUT = HOME / "followup"
IMG = OUT / "img"
LOG_SRC = "docs/test_log.md (recorded when the check ran)"


def read(name):
    return (DEEP / name).read_text()


def scan(line):
    """'scan (h: ppm): -6.8:-8, +0.0:1096, ...' -> {'hours': [...], 'ppm': [...]}"""
    pairs = re.findall(r"([+-]?\d+(?:\.\d+)?):([+-]?\d+)", line.split("):", 1)[1])
    return {"hours": [float(h) for h, _ in pairs], "ppm": [int(p) for _, p in pairs]}


def block(text, header):
    """Lines of a log from the one containing `header` to the next blank line or '=='."""
    lines = text.splitlines()
    i = next(k for k, l in enumerate(lines) if header in l)
    out = [lines[i]]
    for l in lines[i + 1:]:
        if not l.strip() or l.startswith("==") or l.startswith("###"):
            break
        out.append(l)
    return out


def num(pattern, text, cast=float):
    m = re.search(pattern, text)
    if not m:
        raise ValueError(f"not found: {pattern}")
    return [cast(g) for g in m.groups()] if len(m.groups()) > 1 else cast(m.group(1))


def img(name):
    IMG.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DEEP / name, IMG / name)
    return name


def tic32154846():
    hold = read("tic32154846_tic3215-holdout_322935.log")
    chk = read("tic32154846_tic3215-checks_322872.log")
    joint = read("tic32154846_tic3215-joint_322890.log")
    split = read("tic32154846_tic3215-split_322876.log")
    pix = json.loads(read("pixeldepth_TIC32154846.json"))
    cen = json.loads(read("centroid_TIC32154846.json"))
    pre_p = HOME / "preregistrations" / "TIC32154846_2026-12-14.json"
    pre = json.loads(pre_p.read_text())

    tr = num(r"TRAIN fit: P ([\d.]+) d \(SNR-1 range ([\d.]+)-([\d.]+)\), T0 ([\d.]+), dur ([\d.]+) h, "
             r"depth (\d+) \+- (\d+) ppm, SNR ([\d.]+)", hold)
    te = num(r"(\d+) transits\n\s+at predicted times: (\d+) \+- (\d+) ppm; random-phase std (\d+); z ([\d.]+); "
             r"fraction of random phases as deep ([\d.]+)", hold)
    pk = num(r"deepest within \+-([\d.]+) h: (\d+) ppm at ([+-][\d.]+) h", hold)
    test_secs = num(r"test:\s+sectors \[([\d, ]+)\]", hold, str)
    hold_scan = scan(next(l for l in hold.splitlines() if "scan (h: ppm)" in l))

    ctl = block(chk, "CONTROL TESSCut photometry")
    ctl_t = "\n".join(ctl)
    c = num(r"(\d+) transits\n\s+at predicted time: (\d+) \+- (\d+) ppm \(random-phase std (\d+)\); z ([\d.]+)", ctl_t)

    old = block(split, "== all new sectors")
    old_t = "\n".join(old)
    o = num(r"(\d+) transits.*\n\s+at predicted time: (-?\d+) \+- (\d+) ppm", old_t)
    o_pk = num(r"deepest in \+-[\d.]+ h: (\d+) ppm at ([+-][\d.]+) h", old_t)

    j_all = num(r"best in P0 \+-1%: P ([\d.]+) d, T0 ([\d.]+), dur ([\d.]+) h, depth (\d+) \+- (\d+) ppm, SNR ([\d.]+)",
                joint.split("== all data")[1])
    j_orig = num(r"best in P0 \+-1%: P ([\d.]+) d.*SNR ([\d.]+)", joint.split("== all data")[0])
    ranges = re.findall(r"^\s+(S[\d-]+)\s+(-?\d+) \+-\s+(\d+) \|\s+(-?\d+) \+-\s+(\d+)", joint, re.M)
    others = [float(x) for x in re.findall(r"peak [2-5]: P [\d.]+\s+SNR ([\d.]+)", joint.split("== all data")[1])]

    tgt = pix["sources"][0]
    neigh = pix["sources"][1:]

    preds = pre["predictions"]
    sha = hashlib.sha256(pre_p.read_bytes()).hexdigest()

    return {
        "target": "TIC 32154846",
        "status": "candidate",
        "headline": "Passed a prediction test on sectors the period fit never used. Still a candidate, not a planet.",
        "run": "20261213T195309Z-mdw-ffi-batch-0012-of-0036",
        "pipeline_classification": "new_candidate",
        "star": "M dwarf, Teff 3816 ± 157 K, R* 0.549 R☉, Tmag 12.45",
        "ephemeris": {
            "period_d": pre["ephemeris"]["period_d"], "t0_btjd": pre["ephemeris"]["t0_btjd"],
            "duration_h": pre["ephemeris"]["duration_h"], "depth_ppm": pre["ephemeris"]["depth_ppm_expected"],
            "radius_earth_at_detection": 1.75,
            "note": "Refit on all data (job 322890). The detection period, 16.106874 d, was about 80 s too short.",
        },
        "tests": [
            {"name": "Automated vetting (pipeline)", "verdict": "pass",
             "question": "Does the signal pass every pipeline test, LEO-Vetter included, and match no known object?",
             "result": "odd/even 0.72σ; secondary at phase 0.5 −0.7σ; depth χ² 1.02; no TOI, CTOI, planet or EB within 3′",
             "source": LOG_SRC},
            {"name": "Each season separately", "verdict": "pass",
             "question": "Is the dip there in every year, and in raw (SAP) flux as well as PDCSAP?",
             "result": "PDCSAP 984 ± 183, 927 ± 164, 718 ± 339 ppm; SAP 897 ± 177, 923 ± 161, 967 ± 348 ppm",
             "source": LOG_SRC + "; deepcheck.py", "image": img("deepcheck_TIC32154846_s1.png")},
            {"name": "Random phases", "verdict": "pass",
             "question": "How often is a fold at a random phase as deep?",
             "result": "0 of 400 random phases as deep (deepest 482 ppm vs 926 ppm)", "source": LOG_SRC + "; deepcheck.py"},
            {"name": "Different detrending", "verdict": "pass",
             "question": "Does a fresh search with 0.75, 1.5 and 2.5 d windows find the same period?",
             "result": "Top peak each time: 854, 892, 871 ppm (SNR 8.3, 8.7, 8.5)", "source": LOG_SRC + "; redetrend.py"},
            {"name": "Photometry control", "verdict": "pass",
             "question": "Does our own cutout photometry find the dip where the official light curves show it (sectors 27–39)?",
             "result": f"{c[1]:.0f} ± {c[2]:.0f} ppm at the predicted time, {c[4]}σ vs random phases, {int(c[0])} transits",
             "source": "devtools/deep/tic32154846_tic3215-checks_322872.log (job 322872)", "scan": scan(ctl[-1])},
            {"name": "New sectors at the detection period", "verdict": "fail",
             "question": "Is the dip in the 17 newer sectors at the original ephemeris?",
             "result": f"No: {int(o[1])} ± {int(o[2])} ppm over {int(o[0])} transits; but a {int(o_pk[0])} ppm dip at {o_pk[1]:+.2f} h",
             "explanation": "The period was slightly too short, so the predicted times drifted 2–3 h early. The tests below check that.",
             "source": "devtools/deep/tic32154846_tic3215-split_322876.log (job 322876)", "scan": scan(old[-1])},
            {"name": "Search of all data", "verdict": "pass",
             "question": "With all 44 sectors, where does the period land, and is the dip in every time range?",
             "result": f"P {j_all[0]} d, SNR {j_all[5]} (original data alone: P {j_orig[0]}, SNR {j_orig[1]}). "
                       "Depth per range: " + ", ".join(f"{r[0]} {r[3]} ± {r[4]}" for r in ranges) + " ppm",
             "explanation": f"Other periods reach SNR {min(others)}–{max(others)} in the noisier combined data, so this peak is not dominant.",
             "source": "devtools/deep/tic32154846_tic3215-joint_322890.log (job 322890)",
             "bars": [{"label": r[0], "ppm": int(r[3]), "err": int(r[4])} for r in ranges]},
            {"name": "Prediction test (hold-out)", "verdict": "pass", "key": True,
             "question": "Fit the period on sectors ≤ 69 only, then measure sectors 87–98 at the predicted times without refitting.",
             "result": f"{te[1]:.0f} ± {te[2]:.0f} ppm over {te[0]:.0f} transits; {te[4]}σ vs random phases; "
                       f"{te[5]:.0f} of 500 random phases as deep; dip peaks {pk[2]:+.2f} h from prediction (uncertainty ±2.2 h)",
             "explanation": f"Fit: P {tr[0]} d ({tr[1]}–{tr[2]}), depth {tr[5]:.0f} ± {tr[6]:.0f} ppm, SNR {tr[7]}. "
                            f"Test sectors with data: {test_secs}. Caveat: these sectors had been looked at before the test was designed.",
             "source": "devtools/deep/tic32154846_tic3215-holdout_322935.log (job 322935)", "scan": hold_scan},
            {"name": "Pixel test: which star dims?", "verdict": "weak",
             "question": "Fitting a PSF at the target and each Gaia neighbour, which one shows the dimming?",
             "result": f"Largest at the target: {tgt['z']:.2f}σ ({tgt['null_fraction_ge']*100:.0f}% of random phases higher); "
                       f"all {len(neigh)} neighbours within 50″ at or below {max(s['z'] for s in neigh):.2f}σ",
             "explanation": "Favours the target, but weakly. The faint neighbours 25–37″ away are not excluded.",
             "source": f"devtools/deep/pixeldepth_TIC32154846.json ({pix['n_sectors']} sectors, {pix['n_null']} random phases)",
             "image": img("pixeldepth_TIC32154846.png"),
             "bars": [{"label": "target" if s["sep"] == 0 else f"{s['sep']:.0f}″ G{s['G']}", "sigma": round(s["z"], 2)}
                      for s in pix["sources"]]},
            {"name": "Difference-image centroid", "verdict": "inconclusive",
             "question": "Does the in-transit light loss sit on the target?",
             "result": f"Dominated by pixel systematics (χ²/dof {cen['chi2_min']/cen['dof']:.1f}); "
                       f"the free fit lands {cen['best_offset_total_arcsec']:.0f}″ away, as fits at random phases do",
             "source": "devtools/deep/centroid_TIC32154846.json", "image": img("centroid_TIC32154846.png")},
            triceratops_test(),
        ],
        "preregistration": {
            "file": "preregistrations/TIC32154846_2026-12-14.json", "sha256": sha,
            "made_utc": pre["made_utc"], "n_transits": len(preds),
            "first_utc": preds[0]["utc"], "last_utc": preds[-1]["utc"],
            "sigma_hours": [preds[0]["sigma_hours"], preds[-1]["sigma_hours"]], "rule": pre["rule"],
            "committed_in": "a90062b (pushed to GitHub)",
        },
        "open": ["Exclude the faint Gaia neighbours 25–49″ away (ground-based photometry resolves them)",
                 "High-resolution imaging with a contrast curve (then rerun TRICERATOPS with it)", "ExoFOP check by a person",
                 "Check the frozen predictions when new TESS sectors are released"],
    }


def triceratops_test():
    """TRICERATOPS runs (followup/triceratops_fpp.py, job 323766): two light-curve variants."""
    v = {k: json.loads((DEEP / "tri" / f"tic32154846_{k}_triceratops.json").read_text()) for k in ("s27-69", "all30")}
    a, b = v["s27-69"], v["all30"]
    scen = {}
    for s in a["top_scenarios"]:
        key = {"TP": "planet on target", "PTP": "planet, target+companion",
               "STP": "planet on companion", "DTP": "planet, diluted"}.get(s["scenario"])
        key = key or ("neighbour EB" if s["scenario"].startswith("NEB") else s["scenario"])
        scen[key] = scen.get(key, 0) + s["prob"]
    return {
        "name": "Statistical validation (TRICERATOPS)", "verdict": "weak",
        "question": "Given the light curve, the star field and the apertures, how likely is each false-positive scenario?",
        "result": f"FPP {a['FPP_mean']:.3f} ± {a['FPP_std']:.3f}, NFPP {a['NFPP_mean']:.3f} ± {a['NFPP_std']:.3f} "
                  f"({len(a['sectors'])} sectors, {a['bin_min']:.0f}-min bins); "
                  f"all {len(b['sectors'])} sectors at {b['bin_min']:.0f} min: FPP {b['FPP_mean']:.3f} ± {b['FPP_std']:.3f}, "
                  f"NFPP {b['NFPP_mean']:.4f} ± {b['NFPP_std']:.4f}",
        "explanation": "Not validated: the usual bar is FPP < 0.015 and NFPP < 0.001, with high-resolution imaging. "
                       "Most of the probability is a planet on the target, but eclipsing binaries on the faint "
                       f"neighbours keep NFPP at 1–4%. {a['n_runs']} runs of {a['n_draws']:,} draws each; no contrast curve.",
        "source": "devtools/deep/tic32154846_tic3215-tri_323766.log (job 323766); devtools/deep/tri/*_triceratops.json",
        "bars": [{"label": k, "value": round(p * 100, 1)} for k, p in sorted(scen.items(), key=lambda x: -x[1])],
        "bars_unit": "% probability, 10 most likely scenarios (10-min variant)",
    }


def others():
    return [
        {"target": "TIC 260003329", "status": "signal_of_interest",
         "headline": "Sub-threshold signal of interest, not a candidate.",
         "pipeline_classification": "false_alarm", "star": "Teff 6051 K, R* 2.83 R☉",
         "ephemeris": {"period_d": 6.5318, "depth_ppm": 38},
         "tests": [
             {"name": "Automated vetting (pipeline)", "verdict": "fail",
              "question": "Does it pass every pipeline test?",
              "result": "Fails LEO-Vetter chi (per-transit depths inconsistent); MES 7.4", "source": LOG_SRC},
             {"name": "Different detrending", "verdict": "pass",
              "question": "Does a fresh search with 0.75, 1.5 and 2.5 d windows find the same period?",
              "result": "Top peak with every window; 38 ppm / SNR 8.3, 56 / 11.9, 66 / 14.0",
              "explanation": "Depth grows with the window, as expected if the short window was removing part of a long, 8 h transit.",
              "source": LOG_SRC + "; redetrend.py"},
             {"name": "Random phases", "verdict": "pass", "question": "How often is a random-phase fold as deep?",
              "result": "0 of 400", "source": LOG_SRC + "; deepcheck.py", "image": img("deepcheck_TIC260003329_s1.png")},
         ],
         "open": ["Centroid test (three faint Gaia stars 29–35″ away)"]},
        {"target": "TIC 55452503", "status": "false_positive",
         "headline": "Blend: the signal comes from TOI 336.01 on a star 1.46′ away.",
         "pipeline_classification": "new_candidate (before the nearby-known check existed)",
         "ephemeris": {"period_d": 17.7076, "depth_ppm": 351},
         "tests": [
             {"name": "Nearby known objects", "verdict": "fail",
              "question": "Is there a known signal at the same period nearby?",
              "result": "TOI 336.01 on TIC 55452495, 1.46′ away, same period (TFOPWG: false positive)", "source": LOG_SRC,
              "image": img("deepcheck_TIC55452503_s1.png")},
         ]},
        {"target": "TIC 382029368", "status": "dropped",
         "headline": "Dropped: the signal does not survive raw flux or other detrending.",
         "pipeline_classification": "false_alarm", "ephemeris": {"period_d": 24.13875, "depth_ppm": 214},
         "tests": [
             {"name": "Raw (SAP) flux", "verdict": "fail", "question": "Is the dip there without the PDC correction?",
              "result": "SAP gives 121 ppm; year 1 alone 40 ± 62 ppm", "source": LOG_SRC + "; deepcheck.py",
              "image": img("deepcheck_TIC382029368_s1.png")},
             {"name": "Different detrending", "verdict": "fail", "question": "Same period with 1.5 and 2.5 d windows?",
              "result": "No: top peaks 27.19 d and 39.29 d instead", "source": LOG_SRC + "; redetrend.py"},
         ]},
    ]


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    recs = [tic32154846()] + others()
    for r in recs:
        p = OUT / (r["target"].replace(" ", "") + ".json")
        p.write_text(json.dumps(r, indent=1, ensure_ascii=False))
        print("wrote", p)
