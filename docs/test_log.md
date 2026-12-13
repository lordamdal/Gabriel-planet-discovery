# Test log: Orca cluster (Portland State), December 2026

Every number below comes from a run directory under `$PLANET_AGENT_HOME/runs/` (named in each
step) or from the job logs. Cluster: Slurm, GPU nodes with NVIDIA L40S (orcaga01-06) and A30
(orcaga07-25); compute nodes have internet. Python 3.12.12, torch 2.11.0+cu128.

## 1. Install, tests, demo — pass

- `pip install -e ".[all]"` plus the CUDA build of torch in a venv (system Python is 3.9; the
  package needs 3.10+).
- `pytest -q`: 14 original tests pass; 23 after the additions listed below.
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

## 7. Real search — in progress

Target lists (reproducible; sources and checksums in each `.meta.json`):

- `targets/search_s01-13.txt`: 200 stars with SPOC 2-min data in >= 6 of sectors 1-13,
  Tmag 8-11, not TOIs, CTOIs or confirmed-planet hosts (pool of 5,423).
- `targets/search_s01-13_b.txt`: the next 800 of the same pool.
- `targets/ffi_mdwarfs_s01-13.txt`: 361 M dwarfs (Teff 2700-4000 K, Tmag 10-13.5) with TESS-SPOC
  FFI light curves in >= 8 of sectors 1-13, not 2-min targets, TOIs, CTOIs or hosts.

Results are added below as the runs finish.
