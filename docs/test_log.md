# Test log: Orca cluster (Portland State), December 2026

Every number below comes from a run directory under `$PLANET_AGENT_HOME/runs/` (named in each
step) or from the job logs. Cluster: Slurm, GPU nodes with NVIDIA L40S (orcaga01-06) and A30
(orcaga07-25); compute nodes have internet. Python 3.12.12, torch 2.11.0+cu128.

## 1. Install, tests, demo — pass

- `pip install -e ".[all]"` plus the CUDA build of torch in a venv (system Python is 3.9; the
  package needs 3.10+).
- `pytest -q`: 14 original tests pass; 27 after the additions listed below. (On Orca run the
  suite on a compute node: the login node's memory limit kills it.)
- `planet-agent demo` on an L40S node: "Demo result matches the known answers."
  (`20261213T142454Z-demo`).
- `doctor`: the MAST probe used the bare API endpoint, which always answers HTTP 500; it now
  probes the MAST home page. Archive, ExoFOP and Gaia: HTTP 200.

## 2. Known-planet recovery — pass after fixes

Final run `20261213T152711Z-known-planets-v3` (GPU, online catalogues):

| Star | Found period (d) | Result |
|---|---|---|
| pi Men (TIC 261136679) | 6.26783 | known_planet_recovered (pi Men c, TOI 144.01) |
| LHS 3844 (TIC 410153553) | 0.92586 (2P) | known_planet_recovered at a period ratio of 2 |
| WASP-18 (TIC 100100827) | 0.94145 | known_planet_recovered |
| WASP-126 (TIC 25155310) | 3.28879 | known_planet_recovered |

With the ultra-short-period settings (`--min-period 0.2 --max-period 1.0 --durations
0.5,0.75,1,1.5,2`), LHS 3844 b is found at its true period, 0.46293 d, SNR 104.8
(`20261213T155411Z-usp-check`).

Problems found on the way, and fixes (thresholds unchanged):

1. **Secondary-eclipse tests rejected pi Men c** as an eclipsing binary (6.46 sigma at phase 0.5,
   16.93 sigma at any phase; `20261213T142805Z-known-planets-gpu`). Formal errors ignore red noise
   and shrink with N (390,000 points). The tests now compare a dip with the robust scatter of dips
   at all phases: 1.05 and 3.19 sigma (`...-vet-profile`). Commit 15a5cc1.
2. **SPOC errors were too small**: on pi Men the detrended scatter is 168 ppm against a median
   error of 89 ppm, inflating every SNR by ~1.9x. Each sector's errors are now scaled up to the
   measured scatter (never down). Commit 15a5cc1.
3. **LEO-Vetter took 427 s per signal** on pi Men (a Python loop over 390,000 cadences). It now
   gets 10-minute binned data, the cadence its thresholds were calibrated on: 18 s, same result
   (no failed tests in either case). Commit 15a5cc1.
4. **TESS EB catalogue always "unavailable"**: the CDS VizieR server returned 404 / "Page
   unavailable". The whole Prsa+ 2022 table (4,578 stars) is now fetched from the first working
   VizieR mirror, cached and matched locally. Commit 4f8c3b9.
5. **LHS 3844 b only at 2P**: durations were dropped for the whole search when they exceeded half
   the minimum period (so 6 h and 8 h boxes were never tried with the default 0.5 d minimum).
   Each duration is now allowed where it is at most 15% of the period. Commit 06cf333.
6. **Same signal reported 2-3 times** (WASP-18 b as s1, s2, s3): the mask is now 3x the
   duration, and a re-detection at a harmonic of an earlier period is marked `duplicate_of` and
   skipped. Commit 06cf333.
7. **WASP-126 b failed odd/even** at 3.88 sigma for a 1% depth difference (odd 6406 ppm, even
   6336 ppm). Errors now also scale by red-noise beta and by the excess scatter of per-transit
   depths around separate odd and even means; 2.37 sigma. LEO-Vetter's own odd/even test still
   flags it (left unchanged: published thresholds). Commit 06cf333.

Vetting verdicts of the known planets with the current code (our tests, without LEO-Vetter):
pi Men c, WASP-18 b, WASP-126 b and LHS 3844 b (at 0.46293 d) pass; LHS 3844 b folded at 2P is
rejected (its real transit appears as a "secondary").

## 3. GPU vs CPU — GPU works; CPU much slower

- GPU (L40S), pi Men, 391,703 points, 1,810,137 trial periods: 111.2 s per BLS pass.
- CPU (astropy BLS, 8 cores), same star, one pass: did not finish in ~2 h 15 min before the job's
  3-hour limit (`20261213T155656Z-cpu-check`, job 320510). Speed-up at least ~70x; not measured
  exactly. Same-period agreement could not be checked for this reason.

## 4-6. Live agent, MCP, paper benchmarks — not run

No `ANTHROPIC_API_KEY` was provided. Not attempted.

## Operational problems on this cluster

- **Home quota (100 GB) filled** during the first batch: full periodograms were ~31 MB each
  (21 GB for 200 stars). They are now stored peak-preserving at 20,000 points (~0.3 MB), and
  `PLANET_AGENT_LOCAL_CACHE=1` keeps light curves on node-local disk. Commit fc454f0. A write
  that failed on quota truncated `search.py` to 0 bytes; restored from git.
- **MAST search API failed** under ~40 parallel tasks ("Request failed", 600 s timeouts), and
  later even for single queries from the login node. Light curves are now downloaded directly
  from the MAST file tree (SPOC 2-min and TESS-SPOC FFI), with retries; stellar parameters are
  fetched once in bulk (`prefetch --stars-only`). Commit d061e13.

## 7. Real search: first campaign finished

### Target lists

Reproducible; the query, source files, pool size and SHA-256 are in each `.meta.json`.

| List | Stars | Selection |
|---|---|---|
| `targets/search_s01-13.txt` | 200 | SPOC 2-min data in >= 6 of sectors 1-13, Tmag 8-11, not a TOI, CTOI or confirmed-planet host (pool 5,423) |
| `targets/search_s01-13_b.txt` | 800 | the next 800 of the same pool (`--skip 200`, no overlap) |
| `targets/ffi_mdwarfs_s01-13.txt` | 361 | Teff 2700-4000 K, Tmag 10-13.5, TIC dwarfs near the south ecliptic pole, TESS-SPOC FFI light curves in >= 8 of sectors 1-13, not 2-min targets, TOIs, CTOIs or hosts |

### Runs

All on GPU (Slurm arrays, `short` partition, `slurm/hunt_array.sbatch`), BLS, default thresholds
(SDE >= 9, SNR >= 7.1, >= 3 transits), all sectors available at run time, not only 1-13.
Counts are signals reported by `summary.json`; one star can give several signals.

| Name (run dirs `*-<name>-batch-*`) | Job | Stars | Signals | False alarm | Astrophys. FP | new_candidate | Target errors |
|---|---|---|---|---|---|---|---|
| `s01-13` (code before 15a5cc1-d061e13; superseded) | 320470 | 190 of 200 | 402 | 260 | 142 | 0 | 2 (+2 tasks lost to the quota) |
| `s01-13v2` (same 200 stars, fixed code) | 320687 | 200 | 344 | 261 | 83 | 0 | 2 |
| `usp-a` (same 200, 0.2-1 d, short durations) | 320689 | 200 | 323 | 251 | 72 | 0 | 0 |
| `s01-13b` (800 stars) | 320805 | 800 | 1,422 | 1,076 | 345 | 1 | 1 |
| `mdw-ffi` (361 M dwarfs, `--author TESS-SPOC`) | 320806 | 361 | 673 | 579 | 93 | 1 | 14 |

The fixed vetting code cut astrophysical-false-positive labels on the same 200 stars from 142
to 83 (`s01-13` vs `s01-13v2`), mostly real red noise that the old formal errors called
secondary eclipses. Target errors are almost all CUDA out-of-memory on the BLS grid (2.5-3 GB
allocations; 12 of the 14 in `mdw-ffi`) and one MAST failure; those stars were not searched
and must be rerun before the survey can be called complete.

`s01-13b` and `mdw-ffi` started before the nearby-known check (807c276) existed; their
survivors were re-checked with it afterwards (devtools `review.py`, same function).

### What survived, and what was done with it

Survivors = `new_candidate`, or at most one failed test. Every one was looked at by hand.

- **TIC 55452503** (`s01-13b`, P 17.7076 d, 351 ppm, SNR 17.2): labelled `new_candidate` by the
  run. The nearby-known check finds TOI 336.01 on TIC 55452495, 1.46' away, at the same period;
  TFOPWG dispositions it as a false positive. Our star is contaminated by the neighbour's
  signal: a blend, not a new signal. This case is why the check was added; with it the pipeline
  classifies the signal as `astrophysical_false_positive`.
- **TIC 287402009** (P 6.8392 d, 345 ppm, SNR 41.7): fails only LEO-Vetter odd/even. Twice the
  period is close to the TESS orbit (13.7 d) and the odd/even difference is a timing offset:
  systematic.
- **TIC 364589064, 382636263** (`leo:unphysical_duration`), **373846934, 237969900**
  (`leo:non_unique`, 0.5 d): durations too long for the star, or sinusoidal variability.
- **Low-SNR signals failing only `leo:chi`** (TIC 349647797, 349273158, 150390543, 382029368,
  260003329): the per-transit depths are not consistent enough. Two were followed up with
  independent checks (devtools `deepcheck.py`: per-season depths, SAP vs PDCSAP flux, depth at
  400 random phases; `redetrend.py`: detrending windows 0.75/1.5/2.5 d and a fresh search).
  Their classification stays `false_alarm`; the checks below are not part of the pipeline.
  - TIC 382029368 (P 24.13875 d, 214 ppm, SNR 7.7): PDCSAP seasons agree, but SAP flux gives
    121 ppm and year 1 alone 40 +- 62 ppm; with 1.5 d and 2.5 d windows the period is no longer
    the top peak (27.19 d and 39.29 d instead). Dropped.
  - TIC 260003329 (P 6.5318 d, 38 ppm at 0.75 d, Teff 6051 K, R* 2.83): the period comes back
    as the top peak with every window, and depth and SNR grow with the window (38 ppm / 8.3,
    56 / 11.9, 66 / 14.0 when folded at the original period), as expected if the 0.75 d window
    was partly removing a long, 8 h transit. Depth at random phases: 0 of 400 as deep. Still
    marginal: LEO-Vetter MES 7.4 and chi fail at the default window, and three faint Gaia stars
    lie 29-35" away. A sub-threshold signal of interest, not a candidate; needs a centroid test.
- Signals inspected by eye in `s01-13v2` / `usp-a` and dismissed: TIC 306736789 (0.508 d,
  delta Scuti pulsation), TIC 309702975 (variability), TIC 231088021 (0.569 d, 36 ppm,
  sinusoidal).

### TIC 32154846: the one survivor still open

Run `20261213T195309Z-mdw-ffi-batch-0012-of-0036`, classification `new_candidate` (passed every
pipeline test, LEO-Vetter included; no TOI, CTOI, confirmed planet or TESS EB on the star or,
re-checked afterwards, within 3'). It is a **candidate**, not a planet.

| | |
|---|---|
| Star | M dwarf, Teff 3816 +- 157 K, R* 0.549 R_sun, M* 0.545 M_sun, Tmag 12.45, Gaia DR3 4669174056901226624 (RUWE 1.06) |
| Data | TESS-SPOC FFI light curves, 27 sectors (1, 3-11, 13, 27-39, 65, 68, 69) |
| Signal | P 16.106874 d, T0 1332.3204 BTJD, duration 1.5 h, depth 854 ppm, SNR 8.3, SDE 21.4, 40 transits with data |
| Implied radius | 1.75 R_earth (no dilution correction) |
| Pipeline tests | odd/even 0.72 sigma, secondary at phase 0.5 -0.7 sigma, any phase 3.52 (limit 4.19), depth chi2 1.02, duration/density 0.47 |

Independent checks (devtools; not part of the pipeline):

- **Per season** (`deepcheck.py`), PDCSAP: 984 +- 183 ppm (sectors 1-13), 927 +- 164 (27-39),
  718 +- 339 (65-69). SAP flux, which skips the PDC correction: 897 +- 177, 923 +- 161,
  967 +- 348; all sectors 918 ppm vs 926 ppm PDCSAP. The dip is in each year and in both fluxes.
- **Random phases**: 0 of 400 folds at random phases are as deep (PDCSAP null std 116 ppm,
  deepest 482 ppm; SAP 128 and 553 ppm).
- **Detrending** (`redetrend.py`): with 0.75, 1.5 and 2.5 d windows a fresh search returns
  16.10687 d as the top peak each time (854, 892, 871 ppm; SNR 8.3, 8.7, 8.5).
- **Pixel position** (`tesscut_centroid.py`, new): TESSCut 11x11 FFI cutouts, 38 sectors with
  usable transits, difference images placed on a common sky grid and fitted with a PSF.
  Out-of-transit light is centred 2" from the TIC position (method sanity check). Result
  **inconclusive**: the free position fit lands 63" away, but the same fit at 30 random phases
  lands anywhere in the cutout with similar or larger chi2 differences, so it is dominated by
  pixel systematics (chi2/dof 4.7). The dimming amplitude at the target position is 3.3 sigma
  above the random-phase spread (11.2 vs 0.2 +- 3.3), consistent with an on-target signal but
  not enough to exclude the five Gaia neighbours 25-37" away (G 18.0-20.6; each would need an
  eclipse of 6-64%).

Still needed before anything is submitted (ask the user first): a working centroid or
pixel-level test (e.g. per-pixel depth maps, or TESS-SPOC/QLP data validation if available),
a statistical validation (TRICERATOPS), high-resolution imaging, frozen transit predictions
(`preregister_transits`), and an ExoFOP check by a person. With a 16 d period and 1.5 h
transits, a ground-based transit observation of an M dwarf at Tmag 12.4 needs about a
millimagnitude precision.


### TIC 32154846: new data (14 December 2026)

The full-frame images cover the star in 44 sectors; the detection used TESS-SPOC light curves
from 27. `planet-agent scout sectors` (new) made light curves for the other 17 from TESSCut
cutouts (simple aperture photometry; sector 2 dropped, its aperture flux was near zero; 96 and
98 unusable). Logs and scripts: devtools `deep/tic32154846_*.log`, Slurm jobs 322872-322935.

| Test | Result |
|---|---|
| New sectors at the original ephemeris (P 16.106874 d) | no dip: -209 +- 160 ppm (26 transits); expected 854 |
| Same photometry on sectors 27-39 (control; dip known there from TESS-SPOC) | 1304 +- 179 ppm exactly at the predicted time, 5.6 sigma vs random phases: the photometry and timing work |
| New sectors split by time | 61-67: -512 +- 260 at prediction, 1067 ppm at +2.25 h; 87-98: -37 +- 189 at prediction, 1151 ppm at +2.5 h |
| Search of all data, P within 1% (free P, T0) | best P 16.107802 d, SNR 11.1 (original data alone: 16.107073 d, SNR 9.0); at that ephemeris every time range shows the dip: 705 +- 121, 604 +- 115, 776 +- 152, 965 +- 155 ppm. Other periods reach SNR 8-9.5 in the noisier combined data, so the peak is not dominant. |
| **Prediction test**: fit on sectors <= 69 only (P 16.107819 d), measure 87-98 at the predicted times, no refit | **1096 +- 158 ppm, 14 transits, 5.1 sigma vs random phases, 0 of 500 random phases as deep, peak 0.4 h from prediction (uncertainty +-2.2 h)** |
| Per-pixel PSF amplitude at each possible source (42 sectors, 100 random phases) | largest at the target (1.85 sigma; 4% of random phases higher); all six Gaia neighbours within 50" at or below zero. Favours the target, weakly. |

Reading: the signal survives. The detection period was about 0.0009 d (80 s) too short; the
error grows with every orbit and reaches 2-3 h a few years later, which is why the dip was
"missing" at the old ephemeris. Caveat on the prediction test: sectors 87-98 had already been
looked at (the offset dip) before the test was designed, although the fit never used them.

**Frozen predictions** for the next three years (68 transits from 2026-12-18, P 16.107802 d,
T0 1332.2921 BTJD, timing sigma 2.6-3.5 h) were written before any of those data exist:
`$PLANET_AGENT_HOME/preregistrations/TIC32154846_2026-12-14.json`, SHA-256
`8009a091bdad12b0f89bafea7e7966c5f76dddf6cc963fec53623fc01feccb74`. Checking the first new TESS
sectors at these times, without refitting, is the next real test.

### TIC 32154846: TRICERATOPS (14 December 2026)

TRICERATOPS 1.1.0 (Giacalone et al. 2021), `followup/triceratops_prep.py` and
`followup/triceratops_fpp.py`, Slurm job 323766. Input: TESS-SPOC PDCSAP light curves,
biweight-detrended (0.75 d, transits masked), folded at P 16.107802 d, T0 1332.2921 BTJD and
binned; the real TESS-SPOC aperture of each sector; field stars within 10 px from the TIC with
Gaia. 20 runs of 1,000,000 draws per variant; no contrast curve (no high-resolution imaging).
TRICERATOPS pins numpy 1.26 / scipy 1.13 / astropy 7.2, so it runs in its own environment.

| Variant | FPP | NFPP |
|---|---|---|
| Sectors 27-39, 65, 68, 69 (600 and 200 s), 10-min bins | 0.089 +- 0.003 | 0.039 +- 0.001 |
| All 27 sectors (incl. 1800 s), 30-min bins | 0.051 +- 0.003 | 0.0108 +- 0.0003 |

Most likely scenarios (10-min variant, mean of 20 runs): planet on the target 0.756, planet on
the target with an unresolved bound companion 0.153, planet on a bound companion 0.047,
eclipsing binaries on the neighbours TIC 650364568 (25", T 18.3), 32154852, 32154845,
32154850 together about 0.04. Five field stars could produce the dip at all (eclipse depths
11-27% needed).

Reading: **not validated**. The usual bar is FPP < 0.015 and NFPP < 0.001 with
high-resolution imaging; both variants miss it, NFPP by 10-40 times. The planet-on-target
scenario dominates, so nothing points to a false positive, but the faint neighbours are not
excluded by TESS data alone. Seeing-limited ground photometry of one transit would separate
them (25-49" is several seeing disks), and a contrast curve from high-resolution imaging would
constrain the bound-companion scenarios; then rerun TRICERATOPS with it.

Still open: the faint neighbours (ground photometry); high-resolution imaging; a person's check
of ExoFOP; the frozen predictions (`followup/check_preregistration.py`).

## 8. What the process taught us (for the methods section)

1. **Vetting against formal errors fails on real TESS data.** With hundreds of thousands of
   points, formal errors shrink until red noise looks like a secondary eclipse or an odd/even
   difference; a strong known planet (pi Men c) was rejected as a binary. Noise must be measured
   from the data (robust scatter of trial depths across phases, red-noise beta, per-sector error
   calibration, Birge ratio for per-transit depths). Thresholds were left unchanged.
2. **Known-planet recovery is a required gate, not a demo.** Four known planets exposed five
   separate bugs (rejection by noise, inflated SNR, missing long durations, duplicate reports,
   an odd/even false alarm) before any new star was searched.
3. **Catalogue checks must include neighbours.** The only `new_candidate` in the 2-min search
   was a known false positive on a star 1.46' away. Checking the target's own TIC is not enough.
4. **A catalogue that cannot be reached must count as "not checked".** The TESS EB catalogue
   was silently unreachable (CDS 404) until a mirror fallback was added; the report gate treated
   it as unavailable, never as "no match", which is the intended behaviour.
5. **Infrastructure dominates the effort.** The real failures were disk quota (full
   periodograms, 31 MB each), the MAST search API under 40 parallel jobs, GPU memory on large
   grids, and a CLI flag silently dropped (`--exptime 0`, because `0 == False`). Every run
   stores what it was asked to do in `manifest.json`, and data records now also store the
   cadence measured from the data, so such mistakes can be seen afterwards.
6. **The GPU makes the search cheap; vetting and follow-up are the cost.** One BLS pass over
   1.8 million periods took 111 s for pi Men (391,703 points) on an L40S; the CPU run of the
   same star did not finish in ~2 h 15 min. The final campaign's four arrays (1,361 different
   stars, plus the USP pass over 200 of them) ran between 16:40 and 20:55 UTC on 13 December
   2026; the human time went into reviewing the survivors listed in section 7.
7. **Check new data against a refit, not only the old ephemeris.** The first check of
   TIC 32154846 in new sectors said "expected dip not seen". The dip was there, 2-3 h late,
   because the detection period was 80 s too short. A period fitted on older data and tested
   on newer data it never saw (a prediction test) settled it. `scout` now reports
   `dip_offset_from_prediction` in this situation instead of rejecting the signal.
8. **Survivor yield.** Of 2,762 signals in the final campaign (`s01-13v2`, `usp-a`, `s01-13b`,
   `mdw-ffi`), 2 got `new_candidate`: one was a blend (TIC 55452503), the other (TIC 32154846)
   is still open after the checks above.

## Commits on branch `cluster-gpu-search` (not pushed)

15a5cc1 vetting noise from data, error calibration, LEO binning · bee5a1b web UI, doctor,
batch names · 76c9727 / 3ffb67a target-list builders and lists · 4f8c3b9 EB catalogue mirrors ·
06cf333 per-period durations, duplicates, odd/even Birge · fc454f0 small periodograms, node-local
cache · d061e13 direct MAST downloads, retries, bulk star fetch · 807c276 nearby-known blends ·
3c38708 cache key includes flux column · f4da799 web UI loads detail on demand · 7a1740d
`--exptime 0` and measured cadence.
