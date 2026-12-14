# Status: large search near the south ecliptic pole

Generated 2026-12-14 14:35 PST by `followup/status_report.py` from the run directories, the hand-review outputs and the TRICERATOPS results on the Orca cluster. Every number below is read from those files.

> **Candidates are not discoveries.** `new_candidate` means a transit-like signal passed the automated tests and matched no known object in the catalogues that could be checked. None of the signals below is a confirmed or statistically validated planet.

## The search

- Target list: `targets/sep_dwarfs_ranked.txt`, 27,233 dwarf stars within 25° of the south ecliptic pole with TESS-SPOC full-frame-image light curves in at least 12 of sectors 1-13, 27-39 and 61-69; TOIs, CTOIs, planet hosts, 2-minute targets and stars searched before removed; ranked by how easily a small planet would be seen (`scripts/build_ranked_dwarf_list.py`).
- Pipeline: `planet-agent batch --author TESS-SPOC --exptime 0` (all TESS-SPOC sectors per star), GPU box search, LEO-Vetter, catalogue cross-match; Slurm array of 1,000 tasks, 40 GPUs at a time.
- Slurm tasks: 1 cancelled+, 521 completed, 37 failed, 1 pending, 40 running (jobs 324597, 326783; the first array was stopped by the disk quota, see below).
- Stars searched so far: **14,300 of 27,233** (53%); stars with an error: 2.
- Signals reported: 27,433 — false_alarm 25,327, astrophysical_false_positive 2,067, new_candidate 39.

## Flagged signals and the hand review

Each `new_candidate` is checked by hand (`followup/review_new.sh`): depth in each observing season, the same in SAP (raw) flux, depth at random phases, and a fresh search with 0.75, 1.5 and 2.5 d detrending windows. Then the Gaia DR3 neighbour check (`followup/gaia_recheck.py`) and TRICERATOPS (`followup/triceratops_batch.sh`, 10 runs of 10^6 draws, no high-resolution imaging, so nothing can be *validated* yet: the usual bar is FPP < 0.015 and NFPP < 0.001 with imaging).

| Signal | P (d) | Depth (ppm) | SNR | R (R⊕)* | Hand review | Gaia sources that could mimic it | TRICERATOPS FPP | NFPP |
|---|---|---|---|---|---|---|---|---|
| TIC 149217322 s1 | 1.08485 | 305 | 13.9 | 3.4 | survives | 21 | 0.001 ± 0.000 | 0.0005 ± 0.0000 |
| TIC 141270754 s1 | 16.32417 | 1569 | 11.0 | 3.2 | survives | 35 | 0.015 ± 0.002 | 0.0008 ± 0.0001 |
| TIC 140972165 s1 | 4.00822 | 645 | 16.3 | 2.7 | survives (caveat) | 39 | 0.032 ± 0.002 | 0.0072 ± 0.0003 |
| TIC 140996654 s1 | 4.67247 | 602 | 13.0 | 2.6 | survives | 22 | 0.052 ± 0.002 | 0.0157 ± 0.0005 |
| TIC 141486028 s1 | 1.38673 | 628 | 23.1 | 4.8 | survives | 18 | 0.709 ± 0.037 | 0.4258 ± 0.0424 |
| TIC 142148431 s1 | 19.19469 | 918 | 22.3 | 4.4 | survives | 1 | 0.999 ± 0.002 | 0.8783 ± 0.1170 |
| TIC 140575951 s1 | 21.56500 | 983 | 7.7 | 2.4 | not reviewed yet | 12 | – | – |
| TIC 140895850 s1 | 24.93188 | 2867 | 38.6 | 8.1 | not reviewed yet | checked in run | – | – |
| TIC 150189609 s1 | 1.40729 | 368 | 15.8 | 3.0 | survives | 2 | – | – |
| TIC 167306038 s1 | 13.77579 | 318 | 8.7 | 2.6 | not reviewed yet | checked in run | – | – |
| TIC 177019905 s1 | 4.94408 | 237 | 8.7 | 1.9 | survives | 6 | – | – |
| TIC 220398364 s1 | 18.35631 | 881 | 9.1 | 3.1 | survives | 2 | – | – |
| TIC 255686143 s1 | 1.69729 | 481 | 10.1 | 2.7 | survives | 4 | – | – |
| TIC 260188852 s1 | 11.14373 | 410 | 8.2 | 1.5 | survives | 4 | – | – |
| TIC 271890281 s1 | 12.27745 | 384 | 10.3 | 3.4 | survives | 6 | – | – |
| TIC 272086857 s1 | 3.98269 | 895 | 17.8 | 4.9 | survives | 9 | – | – |
| TIC 278140156 s1 | 2.45534 | 266 | 14.4 | 2.6 | survives | 4 | – | – |
| TIC 278990489 s1 | 12.49087 | 1367 | 36.0 | 3.9 | not reviewed yet | checked in run | – | – |
| TIC 279615036 s1 | 1.77474 | 421 | 15.0 | 4.0 | survives | 7 | – | – |
| TIC 287352041 s1 | 14.46151 | 906 | 9.7 | 5.2 | survives | 8 | – | – |
| TIC 294329587 s1 | 1.88783 | 380 | 18.3 | 1.7 | survives | 7 | – | – |
| TIC 294868141 s1 | 2.16344 | 290 | 10.4 | 2.8 | not reviewed yet | 93 | – | – |
| TIC 29778632 s1 | 25.62964 | 652 | 19.0 | 3.8 | survives | 0 | – | – |
| TIC 30536223 s1 | 1.05973 | 521 | 14.2 | 3.5 | survives | 62 | – | – |
| TIC 309757376 s1 | 2.16928 | 343 | 11.6 | 3.0 | survives | 40 | – | – |
| TIC 309780779 s1 | 8.72361 | 397 | 12.7 | 1.5 | survives (caveat) | 5 | – | – |
| TIC 33715845 s1 | 11.95590 | 596 | 14.1 | 3.1 | survives | 1 | – | – |
| TIC 349406467 s1 | 30.79294 | 3087 | 15.6 | 7.6 | survives | 1 | – | – |
| TIC 349522732 s1 | 8.82191 | 716 | 13.4 | 2.9 | survives | 3 | – | – |
| TIC 349677626 s1 | 16.64523 | 448 | 7.7 | 3.7 | survives | 10 | – | – |
| TIC 364537554 s1 | 10.38606 | 586 | 8.3 | 2.8 | survives | 5 | – | – |
| TIC 374911226 s1 | 10.05827 | 610 | 11.1 | 2.5 | survives (caveat) | 4 | – | – |
| TIC 375056681 s1 | 23.84364 | 2814 | 28.5 | 8.0 | not reviewed yet | 1 | – | – |
| TIC 381977465 s1 | 23.24922 | 600 | 10.6 | 2.1 | survives | 0 | – | – |
| TIC 382032234 s1 | 5.43172 | 436 | 10.3 | 2.4 | dropped (detrending) | 2 | – | – |
| TIC 382578820 s1 | 1.53579 | 518 | 9.7 | 2.2 | survives | 16 | – | – |
| TIC 382624598 s1 | 10.15768 | 520 | 9.5 | 2.8 | survives | 5 | – | – |
| TIC 38707662 s1 | 30.69846 | 1297 | 9.6 | 2.6 | survives | 0 | – | – |
| TIC 391891726 s1 | 4.49800 | 352 | 10.8 | 1.9 | not reviewed yet | checked in run | – | – |

\* Planet radius implied by the depth and the TIC stellar radius, assuming the dip is on the target and not diluted.

Hand review so far: 32 reviewed, 31 survive, 1 dropped. TRICERATOPS: 8 done; best FPP 0.001. 

TRICERATOPS so far, best first (FPP = probability of any false-positive scenario, NFPP = of one on a nearby star):

- TIC 149217322 s1: FPP 0.001, NFPP 0.0005; most likely scenario TP on TIC 149217322 (0.79): meets both numbers, but without high-resolution imaging this is not a validation.
- TIC 141270754 s1: FPP 0.015, NFPP 0.0008; most likely scenario TP on TIC 141270754 (0.77): planet scenarios dominate, not validated.
- TIC 140972165 s1: FPP 0.032, NFPP 0.0072; most likely scenario TP on TIC 140972165 (0.74): planet scenarios dominate, not validated.
- TIC 32154846 all30: FPP 0.051, NFPP 0.0108; most likely scenario TP on TIC 32154846 (0.79): planet scenarios dominate, not validated.
- TIC 140996654 s1: FPP 0.052, NFPP 0.0157; most likely scenario TP on TIC 140996654 (0.74): planet scenarios dominate, not validated.
- TIC 32154846 s27-69: FPP 0.089, NFPP 0.0390; most likely scenario TP on TIC 32154846 (0.76): planet scenarios dominate, not validated.
- TIC 141486028 s1: FPP 0.709, NFPP 0.4258; most likely scenario TP on TIC 141486028 (0.23): a false-positive scenario is likely.
- TIC 142148431 s1: FPP 0.999, NFPP 0.8783; most likely scenario NEB on TIC 142148429 (0.52): a false-positive scenario is likely.

Reading: almost every flagged signal is a real, repeating dip in the light curve; the hand review cannot tell a planet from an eclipsing binary blended in from a neighbour. The field next to the Large Magellanic Cloud is crowded, and most stars have faint Gaia neighbours that could produce the dip if they were eclipsing binaries. TRICERATOPS and, later, ground-based photometry and high-resolution imaging decide that.

## Incidents and fixes

- GPU memory: the box search now sizes its chunks from free GPU memory and halves them on out-of-memory (commit 616bcbd); the 24 GB A30 cards no longer fail on long light curves.
- Gaia DR3 archive maintenance (14 December) overran by several hours; the Gaia neighbour check was rerun for every signal found meanwhile.
- Home quota (100 GB) filled at about 47% of the search; 37 tasks failed. Freed 12.6 GB of re-downloadable light curves and 16.8 GB of periodograms/plots of plain false alarms (`scripts/prune_artifacts.py`, a `pruned.json` in each run lists them); the rest of the search runs with `--keep-artifacts flagged` (commit 862c625). Failed and pending tasks were resubmitted with the same star slices.
- TRICERATOPS downloads 12-34 MB image cutouts per sector; the field model now uses 4 sectors spread over the data (the light curve still uses all sectors), and cutouts are deleted after each star.

## Next

- Finish the search, review every new flag, Gaia and TRICERATOPS for each survivor.
- Rank survivors by TRICERATOPS FPP/NFPP; pixel-level tests on the best; a person checks ExoFOP.
- Nothing is submitted anywhere (ExoFOP, CTOI) without the repository owner's decision.
