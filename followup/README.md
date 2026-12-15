# Follow-up checks

Scripts used to check signals by hand after the search (they are not part of the pipeline and
do not change any classification). They read light curves and cutouts through `planet_agent`,
use `$PLANET_AGENT_HOME` for the cache, and write logs and JSON to `$FOLLOWUP_OUT`
(default `./followup-out`). Run the long ones with `sbatch` (see `example.sbatch`): jobs started
with `srun` die when the login session ends.

`candidate.json` below is a run's `candidates/<TIC>_s<n>.json`.

| Script | Question it answers | Usage |
|---|---|---|
| `deepcheck.py` | Is the dip in every season, in SAP as well as PDCSAP flux, and how often is a random phase as deep? | `deepcheck.py candidate.json [outdir]` |
| `redetrend.py` | Does a fresh search with 0.75, 1.5 and 2.5 d detrending windows return the same period? | `redetrend.py "TIC n" PERIOD [AUTHOR]` |
| `scout_control.py` | Does our TESSCut aperture photometry recover the dip in sectors where the official light curve shows it? | `scout_control.py TARGET P T0 DUR_H DEPTH_PPM RA DEC SECTORS` |
| `scout_split.py` | In new sectors, is the dip at the predicted time or offset, per time range? (sector groups are set for TIC 32154846; edit `groups`) | `scout_split.py TARGET P T0 DUR_H DEPTH_PPM RA DEC` |
| `joint_search.py` | With all data, where does the period land and is the dip in every time range? (labels set for TIC 32154846) | `joint_search.py candidate.json` |
| `holdout.py` | Prediction test: fit on early sectors only, measure later sectors at the predicted times without refitting. Add `spoc` to fit on the TESS-SPOC light curves only (a glitch in our own TESSCut photometry can otherwise steer the fit). | `holdout.py candidate.json [TRAIN_MAX=69] [TEST_MIN=87] [spoc]` |
| `tesscut_centroid.py` | Difference-image centroid on TESSCut cutouts: where is the in-transit light loss? | `tesscut_centroid.py candidate.json [outdir]` |
| `pixel_depth_map.py` | PSF amplitude of the dimming at the target and at each Gaia neighbour, against random phases. | `pixel_depth_map.py candidate.json [outdir] [N_NULL]` |
| `check_preregistration.py` | Do frozen transit predictions hold in data taken after they were written? Verifies the SHA-256 first. | `check_preregistration.py PREREG.json RA DEC [MIN_SECTOR]` |
| `triceratops_prep.py` | Folded, binned TESS-SPOC light curve and the real apertures, as TRICERATOPS input. | `triceratops_prep.py TIC P T0 DUR_H OUT.npz [SECTORS] [BIN_MIN]` |
| `triceratops_fpp.py` | TRICERATOPS false-positive probabilities (FPP, NFPP) per scenario. Needs its own venv: TRICERATOPS pins old numpy/scipy/astropy. | `triceratops_fpp.py OUT.npz N_RUNS [N_DRAWS]` |
| `review_new.sh` | Runs `deepcheck.py` and `redetrend.py` once on every unreviewed `new_candidate` in matching runs. | `review_new.sh RUN_PATTERN [AUTHOR]` |
| `summarize_review.py` | One line per reviewed signal: seasons, SAP, random phases, detrending; survives or drop. | `summarize_review.py REVIEW_DIR` |
| `gaia_recheck.py` | Reruns the Gaia DR3 neighbour check where a run could not reach Gaia. | `gaia_recheck.py RUN_PATTERN OUT.json` |
| `build_followup_batch.py` | Follow-up records for every new_candidate of a large search; with PIXEL_DIR also the hold-out and pixel tests. | `build_followup_batch.py RUN_PATTERN REVIEW_DIR TRI_DIR LABEL [PIXEL_DIR]` |
| `candidate_packet.py` | Everything a proposal or follow-up request needs: transit fit (batman + emcee) of all TESS data, stellar density vs TIC, the faintest blend the transit shape allows, Gaia DR3 binarity flags and neighbours that could mimic the dip, frozen 2027 predictions (SHA-256), observable transits from southern sites, finder chart. | `candidate_packet.py candidate.json OUTDIR [N_STEPS] [P T0 DUR_H]` |
| `build_followup.py` | Writes the dashboard's Follow-up records from the outputs above (written for the December 2026 checks). | `build_followup.py` |

Rules: every number in a follow-up record must come from one of these outputs, and passing
them keeps a signal a candidate; it does not make it a planet.
