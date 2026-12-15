# Status: large search near the south ecliptic pole

Generated 2026-12-15 08:38 PST by `followup/status_report.py` from the run directories, the hand-review outputs and the TRICERATOPS results on the Orca cluster. Every number below is read from those files.

> **Candidates are not discoveries.** `new_candidate` means a transit-like signal passed the automated tests and matched no known object in the catalogues that could be checked. None of the signals below is a confirmed or statistically validated planet.

## The search

- Target list: `targets/sep_dwarfs_ranked.txt`, 27,233 dwarf stars within 25° of the south ecliptic pole with TESS-SPOC full-frame-image light curves in at least 12 of sectors 1-13, 27-39 and 61-69; TOIs, CTOIs, planet hosts, 2-minute targets and stars searched before removed; ranked by how easily a small planet would be seen (`scripts/build_ranked_dwarf_list.py`).
- Pipeline: `planet-agent batch --author TESS-SPOC --exptime 0` (all TESS-SPOC sectors per star), GPU box search, LEO-Vetter, catalogue cross-match; Slurm array of 1,000 tasks, 40 GPUs at a time.
- Slurm tasks: 1 cancelled+, 1000 completed, 37 failed (jobs 324597, 326783; the first array was stopped by the disk quota, see below).
- Stars searched so far: **27,233 of 27,233** (100%); stars with an error: 5.
- Signals reported: 51,988 — false_alarm 47,887, astrophysical_false_positive 4,020, new_candidate 81.

## Flagged signals and the hand review

Each `new_candidate` is checked by hand (`followup/review_new.sh`): depth in each observing season, the same in SAP (raw) flux, depth at random phases, and a fresh search with 0.75, 1.5 and 2.5 d detrending windows. Then the Gaia DR3 neighbour check (`followup/gaia_recheck.py`) and TRICERATOPS (`followup/triceratops_batch.sh`, 10 runs of 10^6 draws, no high-resolution imaging, so nothing can be *validated* yet: the usual bar is FPP < 0.015 and NFPP < 0.001 with imaging).

| Signal | P (d) | Depth (ppm) | SNR | R (R⊕)* | Hand review | Gaia sources that could mimic it | TRICERATOPS FPP | NFPP |
|---|---|---|---|---|---|---|---|---|
| TIC 149217322 s1 | 1.08485 | 305 | 13.9 | 3.4 | survives | 21 | 0.001 ± 0.000 | 0.0005 ± 0.0000 |
| TIC 150032444 s1 | 1.16026 | 183 | 10.4 | 2.6 | survives | checked in run | 0.005 ± 0.001 | 0.0000 ± 0.0000 |
| TIC 150029903 s1 | 21.15942 | 849 | 11.6 | 5.9 | survives | checked in run | 0.006 ± 0.004 | 0.0000 ± 0.0000 |
| TIC 29778632 s1 | 25.62964 | 652 | 19.0 | 3.8 | survives | 0 | 0.011 ± 0.015 | 0.0000 ± 0.0000 |
| TIC 278140156 s1 | 2.45534 | 266 | 14.4 | 2.6 | survives | 4 | 0.012 ± 0.000 | 0.0034 ± 0.0001 |
| TIC 364537554 s1 | 10.38606 | 586 | 8.3 | 2.8 | survives | 5 | 0.013 ± 0.001 | 0.0026 ± 0.0002 |
| TIC 30194759 s1 | 13.94710 | 1388 | 16.1 | 2.8 | survives | checked in run | 0.014 ± 0.001 | 0.0004 ± 0.0000 |
| TIC 141270754 s1 | 16.32417 | 1569 | 11.0 | 3.2 | survives | 35 | 0.015 ± 0.002 | 0.0008 ± 0.0001 |
| TIC 33715845 s1 | 11.95590 | 596 | 14.1 | 3.1 | survives | 1 | 0.016 ± 0.006 | 0.0005 ± 0.0001 |
| TIC 349522732 s1 | 8.82191 | 716 | 13.4 | 2.9 | survives | 3 | 0.019 ± 0.005 | 0.0041 ± 0.0005 |
| TIC 149600256 s1 | 11.50080 | 515 | 13.0 | 2.8 | survives | checked in run | 0.022 ± 0.002 | 0.0118 ± 0.0005 |
| TIC 374910870 s1 | 8.35747 | 522 | 13.7 | 2.7 | survives | checked in run | 0.024 ± 0.001 | 0.0001 ± 0.0000 |
| TIC 55401933 s1 | 4.05570 | 867 | 11.5 | 2.8 | survives | checked in run | 0.026 ± 0.001 | 0.0047 ± 0.0001 |
| TIC 382624598 s1 | 10.15768 | 520 | 9.5 | 2.8 | survives | 5 | 0.026 ± 0.001 | 0.0088 ± 0.0002 |
| TIC 220398364 s1 | 18.35631 | 881 | 9.1 | 3.1 | survives | 2 | 0.026 ± 0.001 | 0.0149 ± 0.0004 |
| TIC 140969780 s1 | 23.32121 | 890 | 9.4 | 2.7 | survives | checked in run | 0.029 ± 0.002 | 0.0016 ± 0.0000 |
| TIC 140972165 s1 | 4.00822 | 645 | 16.3 | 2.7 | survives (caveat) | 39 | 0.032 ± 0.002 | 0.0072 ± 0.0003 |
| TIC 314864286 s1 | 16.05356 | 1409 | 14.1 | 4.5 | survives | checked in run | 0.037 ± 0.006 | 0.0055 ± 0.0012 |
| TIC 374911226 s1 | 10.05827 | 610 | 11.1 | 2.5 | survives (caveat) | 4 | 0.046 ± 0.001 | 0.0021 ± 0.0000 |
| TIC 149600256 s2 | 31.53866 | 716 | 10.6 | 3.3 | survives (caveat) | checked in run | 0.046 ± 0.005 | 0.0155 ± 0.0012 |
| TIC 41530717 s1 | 11.58149 | 604 | 9.3 | 2.2 | survives (caveat) | checked in run | 0.047 ± 0.010 | 0.0064 ± 0.0004 |
| TIC 350580901 s1 | 0.64850 | 455 | 11.4 | 2.9 | survives | checked in run | 0.051 ± 0.001 | 0.0131 ± 0.0002 |
| TIC 140996654 s1 | 4.67247 | 602 | 13.0 | 2.6 | survives | 22 | 0.052 ± 0.002 | 0.0157 ± 0.0005 |
| TIC 308990179 s1 | 7.04737 | 418 | 8.0 | 2.3 | survives | checked in run | 0.053 ± 0.001 | 0.0112 ± 0.0003 |
| TIC 177386724 s1 | 13.65269 | 436 | 8.2 | 1.6 | survives (caveat) | checked in run | 0.059 ± 0.002 | 0.0114 ± 0.0003 |
| TIC 381977465 s1 | 23.24922 | 600 | 10.6 | 2.1 | survives | 0 | 0.059 ± 0.004 | 0.0000 ± 0.0000 |
| TIC 391891726 s1 | 4.49800 | 352 | 10.8 | 1.9 | survives | checked in run | 0.059 ± 0.002 | 0.0239 ± 0.0006 |
| TIC 142145170 s1 | 17.10125 | 533 | 12.7 | 2.3 | survives | checked in run | 0.062 ± 0.004 | 0.0312 ± 0.0015 |
| TIC 260505562 s1 | 21.41482 | 787 | 7.7 | 2.4 | survives | checked in run | 0.065 ± 0.004 | 0.0338 ± 0.0016 |
| TIC 38707662 s1 | 30.69846 | 1297 | 9.6 | 2.6 | survives | 0 | 0.067 ± 0.003 | 0.0100 ± 0.0003 |
| TIC 141627034 s1 | 4.50350 | 438 | 10.4 | 2.0 | survives | checked in run | 0.069 ± 0.001 | 0.0172 ± 0.0002 |
| TIC 255686143 s1 | 1.69729 | 481 | 10.1 | 2.7 | survives | 4 | 0.070 ± 0.001 | 0.0054 ± 0.0001 |
| TIC 309757376 s1 | 2.16928 | 343 | 11.6 | 3.0 | survives | 40 | 0.074 ± 0.006 | 0.0545 ± 0.0044 |
| TIC 231815767 s1 | 15.33184 | 854 | 7.3 | 3.1 | survives | checked in run | 0.076 ± 0.001 | 0.0312 ± 0.0009 |
| TIC 299901612 s1 | 4.81286 | 310 | 9.6 | 1.6 | survives | checked in run | 0.077 ± 0.002 | 0.0005 ± 0.0000 |
| TIC 55525184 s1 | 11.57254 | 701 | 9.6 | 2.6 | survives | checked in run | 0.081 ± 0.003 | 0.0336 ± 0.0009 |
| TIC 287534534 s1 | 4.26770 | 839 | 11.2 | 3.1 | survives | checked in run | 0.084 ± 0.002 | 0.0058 ± 0.0001 |
| TIC 167306038 s1 | 13.77579 | 318 | 8.7 | 2.6 | survives | checked in run | 0.088 ± 0.002 | 0.0194 ± 0.0004 |
| TIC 260188852 s1 | 11.14373 | 410 | 8.2 | 1.5 | survives | 4 | 0.091 ± 0.004 | 0.0121 ± 0.0003 |
| TIC 350858249 s1 | 9.68522 | 456 | 7.4 | 1.9 | survives | checked in run | 0.092 ± 0.002 | 0.0167 ± 0.0004 |
| TIC 31850836 s1 | 2.31980 | 357 | 18.3 | 3.5 | survives | checked in run | 0.094 ± 0.006 | 0.0102 ± 0.0004 |
| TIC 55479421 s1 | 16.42735 | 886 | 9.8 | 3.5 | survives | checked in run | 0.096 ± 0.004 | 0.0206 ± 0.0005 |
| TIC 294868141 s1 | 2.16344 | 290 | 10.4 | 2.8 | survives | 93 | 0.106 ± 0.001 | 0.0224 ± 0.0002 |
| TIC 279615036 s1 | 1.77474 | 421 | 15.0 | 4.0 | survives | 7 | 0.106 ± 0.003 | 0.0501 ± 0.0010 |
| TIC 141427674 s2 | 11.14902 | 321 | 11.0 | 2.1 | survives (caveat) | checked in run | 0.110 ± 0.004 | 0.0427 ± 0.0013 |
| TIC 294329587 s1 | 1.88783 | 380 | 18.3 | 1.7 | survives | 7 | 0.110 ± 0.002 | 0.0368 ± 0.0005 |
| TIC 375033375 s1 | 3.75139 | 302 | 9.1 | 1.4 | survives (caveat) | checked in run | 0.128 ± 0.002 | 0.0521 ± 0.0008 |
| TIC 177019905 s1 | 4.94408 | 237 | 8.7 | 1.9 | survives | 6 | 0.132 ± 0.002 | 0.0197 ± 0.0003 |
| TIC 382578820 s1 | 1.53579 | 518 | 9.7 | 2.2 | survives | 16 | 0.139 ± 0.002 | 0.0551 ± 0.0005 |
| TIC 260416180 s1 | 3.87956 | 468 | 10.6 | 2.3 | survives | checked in run | 0.154 ± 0.005 | 0.0037 ± 0.0001 |
| TIC 30536223 s1 | 1.05973 | 521 | 14.2 | 3.5 | survives | 62 | 0.157 ± 0.004 | 0.0679 ± 0.0015 |
| TIC 271890281 s1 | 12.27745 | 384 | 10.3 | 3.4 | survives | 6 | 0.162 ± 0.009 | 0.0614 ± 0.0033 |
| TIC 309780779 s1 | 8.72361 | 397 | 12.7 | 1.5 | survives (caveat) | 5 | 0.167 ± 0.015 | 0.0015 ± 0.0001 |
| TIC 350433689 s1 | 26.49728 | 740 | 8.9 | 2.8 | survives | checked in run | 0.176 ± 0.011 | 0.0240 ± 0.0014 |
| TIC 364591276 s1 | 24.88664 | 1765 | 9.8 | 3.3 | survives | checked in run | 0.179 ± 0.007 | 0.1185 ± 0.0067 |
| TIC 150189609 s1 | 1.40729 | 368 | 15.8 | 3.0 | survives | 2 | 0.266 ± 0.009 | 0.0983 ± 0.0026 |
| TIC 177252689 s1 | 0.97566 | 322 | 13.6 | 2.9 | survives | checked in run | 0.311 ± 0.013 | 0.1109 ± 0.0027 |
| TIC 272086857 s1 | 3.98269 | 895 | 17.8 | 4.9 | survives | 9 | 0.353 ± 0.169 | 0.0872 ± 0.0458 |
| TIC 287352041 s1 | 14.46151 | 906 | 9.7 | 5.2 | survives | 8 | 0.431 ± 0.014 | 0.1347 ± 0.0045 |
| TIC 32050582 s1 | 1.55658 | 1290 | 28.7 | 4.4 | survives | checked in run | 0.449 ± 0.010 | 0.3264 ± 0.0116 |
| TIC 300938206 s1 | 0.96979 | 475 | 16.9 | 4.2 | survives | checked in run | 0.567 ± 0.044 | 0.2599 ± 0.0334 |
| TIC 237933947 s1 | 11.24149 | 2239 | 20.3 | 5.8 | survives | checked in run | 0.681 ± 0.020 | 0.2240 ± 0.0086 |
| TIC 141486028 s1 | 1.38673 | 628 | 23.1 | 4.8 | survives | 18 | 0.709 ± 0.037 | 0.4258 ± 0.0424 |
| TIC 349677626 s1 | 16.64523 | 448 | 7.7 | 3.7 | survives | 10 | 0.752 ± 0.021 | 0.4553 ± 0.0440 |
| TIC 220438229 s1 | 10.03051 | 1756 | 17.3 | 5.6 | survives | checked in run | 0.757 ± 0.082 | 0.0592 ± 0.0271 |
| TIC 30323528 s1 | 1.82948 | 230 | 17.3 | 2.5 | survives | checked in run | 0.774 ± 0.012 | 0.6152 ± 0.0222 |
| TIC 375056681 s1 | 23.84364 | 2814 | 28.5 | 8.0 | survives | 1 | 0.797 ± 0.072 | 0.0351 ± 0.0159 |
| TIC 270427610 s1 | 1.32098 | 822 | 20.5 | 4.9 | survives | checked in run | 0.803 ± 0.029 | 0.4869 ± 0.0316 |
| TIC 272361365 s1 | 1.93401 | 1162 | 28.7 | 3.0 | survives | checked in run | 0.825 ± 0.011 | 0.7816 ± 0.0160 |
| TIC 179576305 s1 | 8.30031 | 433 | 9.3 | 4.1 | survives | checked in run | 0.896 ± 0.002 | 0.6320 ± 0.0087 |
| TIC 349406467 s1 | 30.79294 | 3087 | 15.6 | 7.6 | survives | 1 | 0.936 ± 0.030 | 0.2178 ± 0.0253 |
| TIC 142148431 s1 | 19.19469 | 918 | 22.3 | 4.4 | survives | 1 | 0.999 ± 0.002 | 0.8783 ± 0.1170 |
| TIC 140895850 s1 | 24.93188 | 2867 | 38.6 | 8.1 | survives | checked in run | 1.000 ± 0.000 | 0.0000 ± 0.0000 |
| TIC 140575951 s1 | 21.56500 | 983 | 7.7 | 2.4 | dropped (detrending) | 12 | – | – |
| TIC 149630381 s1 | 3.24369 | 722 | 18.7 | 3.2 | dropped (seasons) | checked in run | – | – |
| TIC 231721536 s1 | 0.97401 | 224 | 10.4 | 3.2 | dropped (seasons) | checked in run | – | – |
| TIC 278990489 s1 | 12.49087 | 1367 | 36.0 | 3.9 | dropped (seasons) | checked in run | – | – |
| TIC 349965849 s1 | 8.89313 | 361 | 13.5 | 2.4 | dropped (seasons) | checked in run | – | – |
| TIC 350430311 s1 | 15.94963 | 4409 | 47.5 | 6.5 | dropped (seasons) | checked in run | – | – |
| TIC 350518980 s1 | 23.91621 | 3144 | 27.4 | 7.3 | dropped (seasons) | checked in run | – | – |
| TIC 382032234 s1 | 5.43172 | 436 | 10.3 | 2.4 | dropped (detrending) | 2 | – | – |

\* Planet radius implied by the depth and the TIC stellar radius, assuming the dip is on the target and not diluted.

Hand review so far: 81 reviewed, 73 survive, 8 dropped. TRICERATOPS: 75 done; best FPP 0.001. 

TRICERATOPS so far, best first (FPP = probability of any false-positive scenario, NFPP = of one on a nearby star):

- TIC 149217322 s1: FPP 0.001, NFPP 0.0005; most likely scenario TP on TIC 149217322 (0.79): meets both numbers, but without high-resolution imaging this is not a validation.
- TIC 150032444 s1: FPP 0.005, NFPP 0.0000; most likely scenario TP on TIC 150032444 (0.77): meets both numbers, but without high-resolution imaging this is not a validation.
- TIC 150029903 s1: FPP 0.006, NFPP 0.0000; most likely scenario TP on TIC 150029903 (0.76): meets both numbers, but without high-resolution imaging this is not a validation.
- TIC 29778632 s1: FPP 0.011, NFPP 0.0000; most likely scenario TP on TIC 29778632 (0.80): meets both numbers, but without high-resolution imaging this is not a validation.
- TIC 278140156 s1: FPP 0.012, NFPP 0.0034; most likely scenario TP on TIC 278140156 (0.80): planet scenarios dominate, not validated.
- TIC 364537554 s1: FPP 0.013, NFPP 0.0026; most likely scenario TP on TIC 364537554 (0.79): planet scenarios dominate, not validated.
- TIC 30194759 s1: FPP 0.014, NFPP 0.0004; most likely scenario TP on TIC 30194759 (0.81): meets both numbers, but without high-resolution imaging this is not a validation.
- TIC 141270754 s1: FPP 0.015, NFPP 0.0008; most likely scenario TP on TIC 141270754 (0.77): planet scenarios dominate, not validated.
- TIC 33715845 s1: FPP 0.016, NFPP 0.0005; most likely scenario TP on TIC 33715845 (0.80): planet scenarios dominate, not validated.
- TIC 349522732 s1: FPP 0.019, NFPP 0.0041; most likely scenario TP on TIC 349522732 (0.79): planet scenarios dominate, not validated.
- TIC 149600256 s1: FPP 0.022, NFPP 0.0118; most likely scenario TP on TIC 149600256 (0.79): planet scenarios dominate, not validated.
- TIC 374910870 s1: FPP 0.024, NFPP 0.0001; most likely scenario TP on TIC 374910870 (0.78): planet scenarios dominate, not validated.
- TIC 55401933 s1: FPP 0.026, NFPP 0.0047; most likely scenario TP on TIC 55401933 (0.78): planet scenarios dominate, not validated.
- TIC 382624598 s1: FPP 0.026, NFPP 0.0088; most likely scenario TP on TIC 382624598 (0.78): planet scenarios dominate, not validated.
- TIC 220398364 s1: FPP 0.026, NFPP 0.0149; most likely scenario TP on TIC 220398364 (0.79): planet scenarios dominate, not validated.
- TIC 140969780 s1: FPP 0.029, NFPP 0.0016; most likely scenario TP on TIC 140969780 (0.77): planet scenarios dominate, not validated.
- TIC 140972165 s1: FPP 0.032, NFPP 0.0072; most likely scenario TP on TIC 140972165 (0.74): planet scenarios dominate, not validated.
- TIC 314864286 s1: FPP 0.037, NFPP 0.0055; most likely scenario TP on TIC 314864286 (0.78): planet scenarios dominate, not validated.
- TIC 374911226 s1: FPP 0.046, NFPP 0.0021; most likely scenario TP on TIC 374911226 (0.76): planet scenarios dominate, not validated.
- TIC 149600256 s2: FPP 0.046, NFPP 0.0155; most likely scenario TP on TIC 149600256 (0.77): planet scenarios dominate, not validated.
- TIC 41530717 s1: FPP 0.047, NFPP 0.0064; most likely scenario TP on TIC 41530717 (0.74): planet scenarios dominate, not validated.
- TIC 32154846 all30: FPP 0.051, NFPP 0.0108; most likely scenario TP on TIC 32154846 (0.79): planet scenarios dominate, not validated.
- TIC 350580901 s1: FPP 0.051, NFPP 0.0131; most likely scenario TP on TIC 350580901 (0.77): planet scenarios dominate, not validated.
- TIC 140996654 s1: FPP 0.052, NFPP 0.0157; most likely scenario TP on TIC 140996654 (0.74): planet scenarios dominate, not validated.
- TIC 308990179 s1: FPP 0.053, NFPP 0.0112; most likely scenario TP on TIC 308990179 (0.74): planet scenarios dominate, not validated.
- TIC 177386724 s1: FPP 0.059, NFPP 0.0114; most likely scenario TP on TIC 177386724 (0.77): planet scenarios dominate, not validated.
- TIC 381977465 s1: FPP 0.059, NFPP 0.0000; most likely scenario TP on TIC 381977465 (0.74): planet scenarios dominate, not validated.
- TIC 391891726 s1: FPP 0.059, NFPP 0.0239; most likely scenario TP on TIC 391891726 (0.74): planet scenarios dominate, not validated.
- TIC 142145170 s1: FPP 0.062, NFPP 0.0312; most likely scenario TP on TIC 142145170 (0.74): planet scenarios dominate, not validated.
- TIC 260505562 s1: FPP 0.065, NFPP 0.0338; most likely scenario TP on TIC 260505562 (0.75): planet scenarios dominate, not validated.
- TIC 38707662 s1: FPP 0.067, NFPP 0.0100; most likely scenario TP on TIC 38707662 (0.76): planet scenarios dominate, not validated.
- TIC 141627034 s1: FPP 0.069, NFPP 0.0172; most likely scenario TP on TIC 141627034 (0.73): planet scenarios dominate, not validated.
- TIC 255686143 s1: FPP 0.070, NFPP 0.0054; most likely scenario TP on TIC 255686143 (0.74): planet scenarios dominate, not validated.
- TIC 309757376 s1: FPP 0.074, NFPP 0.0545; most likely scenario TP on TIC 309757376 (0.73): planet scenarios dominate, not validated.
- TIC 231815767 s1: FPP 0.076, NFPP 0.0312; most likely scenario TP on TIC 231815767 (0.75): planet scenarios dominate, not validated.
- TIC 299901612 s1: FPP 0.077, NFPP 0.0005; most likely scenario TP on TIC 299901612 (0.73): planet scenarios dominate, not validated.
- TIC 55525184 s1: FPP 0.081, NFPP 0.0336; most likely scenario TP on TIC 55525184 (0.72): planet scenarios dominate, not validated.
- TIC 287534534 s1: FPP 0.084, NFPP 0.0058; most likely scenario TP on TIC 287534534 (0.74): planet scenarios dominate, not validated.
- TIC 167306038 s1: FPP 0.088, NFPP 0.0194; most likely scenario TP on TIC 167306038 (0.73): planet scenarios dominate, not validated.
- TIC 32154846 s27-69: FPP 0.089, NFPP 0.0390; most likely scenario TP on TIC 32154846 (0.76): planet scenarios dominate, not validated.
- TIC 260188852 s1: FPP 0.091, NFPP 0.0121; most likely scenario TP on TIC 260188852 (0.74): planet scenarios dominate, not validated.
- TIC 350858249 s1: FPP 0.092, NFPP 0.0167; most likely scenario TP on TIC 350858249 (0.72): planet scenarios dominate, not validated.
- TIC 31850836 s1: FPP 0.094, NFPP 0.0102; most likely scenario TP on TIC 31850836 (0.75): planet scenarios dominate, not validated.
- TIC 55479421 s1: FPP 0.096, NFPP 0.0206; most likely scenario TP on TIC 55479421 (0.73): planet scenarios dominate, not validated.
- TIC 294868141 s1: FPP 0.106, NFPP 0.0224; most likely scenario TP on TIC 294868141 (0.68): planet scenarios dominate, not validated.
- TIC 279615036 s1: FPP 0.106, NFPP 0.0501; most likely scenario TP on TIC 279615036 (0.73): planet scenarios dominate, not validated.
- TIC 141427674 s2: FPP 0.110, NFPP 0.0427; most likely scenario TP on TIC 141427674 (0.68): planet scenarios dominate, not validated.
- TIC 294329587 s1: FPP 0.110, NFPP 0.0368; most likely scenario TP on TIC 294329587 (0.70): planet scenarios dominate, not validated.
- TIC 375033375 s1: FPP 0.128, NFPP 0.0521; most likely scenario TP on TIC 375033375 (0.70): planet scenarios dominate, not validated.
- TIC 177019905 s1: FPP 0.132, NFPP 0.0197; most likely scenario TP on TIC 177019905 (0.68): planet scenarios dominate, not validated.
- TIC 382578820 s1: FPP 0.139, NFPP 0.0551; most likely scenario TP on TIC 382578820 (0.68): planet scenarios dominate, not validated.
- TIC 260416180 s1: FPP 0.154, NFPP 0.0037; most likely scenario TP on TIC 260416180 (0.68): planet scenarios dominate, not validated.
- TIC 30536223 s1: FPP 0.157, NFPP 0.0679; most likely scenario TP on TIC 30536223 (0.66): planet scenarios dominate, not validated.
- TIC 271890281 s1: FPP 0.162, NFPP 0.0614; most likely scenario TP on TIC 271890281 (0.69): planet scenarios dominate, not validated.
- TIC 309780779 s1: FPP 0.167, NFPP 0.0015; most likely scenario TP on TIC 309780779 (0.68): planet scenarios dominate, not validated.
- TIC 350433689 s1: FPP 0.176, NFPP 0.0240; most likely scenario TP on TIC 350433689 (0.67): planet scenarios dominate, not validated.
- TIC 364591276 s1: FPP 0.179, NFPP 0.1185; most likely scenario TP on TIC 364591276 (0.69): a false-positive scenario is likely.
- TIC 150189609 s1: FPP 0.266, NFPP 0.0983; most likely scenario TP on TIC 150189609 (0.60): planet scenarios dominate, not validated.
- TIC 177252689 s1: FPP 0.311, NFPP 0.1109; most likely scenario TP on TIC 177252689 (0.56): a false-positive scenario is likely.
- TIC 272086857 s1: FPP 0.353, NFPP 0.0872; most likely scenario TP on TIC 272086857 (0.54): planet scenarios dominate, not validated.
- TIC 287352041 s1: FPP 0.431, NFPP 0.1347; most likely scenario TP on TIC 287352041 (0.46): a false-positive scenario is likely.
- TIC 32050582 s1: FPP 0.449, NFPP 0.3264; most likely scenario TP on TIC 32050582 (0.44): a false-positive scenario is likely.
- TIC 300938206 s1: FPP 0.567, NFPP 0.2599; most likely scenario TP on TIC 300938206 (0.33): a false-positive scenario is likely.
- TIC 237933947 s1: FPP 0.681, NFPP 0.2240; most likely scenario TP on TIC 237933947 (0.25): a false-positive scenario is likely.
- TIC 141486028 s1: FPP 0.709, NFPP 0.4258; most likely scenario TP on TIC 141486028 (0.23): a false-positive scenario is likely.
- TIC 349677626 s1: FPP 0.752, NFPP 0.4553; most likely scenario TP on TIC 349677626 (0.20): a false-positive scenario is likely.
- TIC 220438229 s1: FPP 0.757, NFPP 0.0592; most likely scenario SEBx2P on TIC 220438229 (0.33): a false-positive scenario is likely.
- TIC 30323528 s1: FPP 0.774, NFPP 0.6152; most likely scenario NEBx2P on TIC 30323520 (0.19): a false-positive scenario is likely.
- TIC 375056681 s1: FPP 0.797, NFPP 0.0351; most likely scenario EBx2P on TIC 375056681 (0.56): a false-positive scenario is likely.
- TIC 270427610 s1: FPP 0.803, NFPP 0.4869; most likely scenario NEBx2P on TIC 270427608 (0.23): a false-positive scenario is likely.
- TIC 272361365 s1: FPP 0.825, NFPP 0.7816; most likely scenario NEBx2P on TIC 272361369 (0.40): a false-positive scenario is likely.
- TIC 179576305 s1: FPP 0.896, NFPP 0.6320; most likely scenario BEBx2P on TIC 179576305 (0.24): a false-positive scenario is likely.
- TIC 349406467 s1: FPP 0.936, NFPP 0.2178; most likely scenario SEB on TIC 349406467 (0.31): a false-positive scenario is likely.
- TIC 142148431 s1: FPP 0.999, NFPP 0.8783; most likely scenario NEB on TIC 142148429 (0.52): a false-positive scenario is likely.
- TIC 140895850 s1: FPP 1.000, NFPP 0.0000; most likely scenario SEBx2P on TIC 140895850 (0.59): a false-positive scenario is likely.

Reading: almost every flagged signal is a real, repeating dip in the light curve; the hand review cannot tell a planet from an eclipsing binary blended in from a neighbour. The field next to the Large Magellanic Cloud is crowded, and most stars have faint Gaia neighbours that could produce the dip if they were eclipsing binaries. TRICERATOPS and, later, ground-based photometry and high-resolution imaging decide that.

## The five that meet the TRICERATOPS numbers: hold-out and pixel tests (15 December)

Slurm jobs 329128 and 329135. Hold-out: fit on TESS-SPOC light curves of sectors <= 69 only
(`followup/holdout.py ... 69 87 spoc`), then measure sectors 87-98 (TESSCut photometry) at the predicted
times without refitting. Pixel tests: `tesscut_centroid.py` (light loss at the target against 30 random
phases; its position fit is not usable) and `pixel_depth_map.py` (PSF fit at the target and every Gaia
star within 60", against 60 random phases).

| Star | Period | Hold-out: fit depth -> new sectors | z | Light loss at target | Which star dims |
|---|---|---|---|---|---|
| TIC 150032444 | 1.160 d | 180 +- 17 -> 183 +- 31 ppm (168 transits) | 3.2 | 10.5 sigma | target z 3.5; faint stars 2-15" away alike |
| TIC 29778632 | 25.63 d | 667 +- 33 -> 913 +- 84 ppm (9 transits) | 4.3 | 6.4 sigma | too noisy |
| TIC 150029903 | 21.16 d | 872 +- 70 -> 1318 +- 74 ppm (16 transits), depths differ 4.4 sigma | 6.4 | 4.5 sigma | too noisy |
| TIC 30194759 | 13.95 d | 1437 +- 85 -> 844 +- 119 ppm (23 transits), depths differ 4.1 sigma | 4.2 | 2.2 sigma | too noisy |
| TIC 149217322 | 1.085 d | 307 +- 21 -> 10 +- 34 ppm (298 transits): expected dip not seen | 0.2 | 3.6 sigma | target z 1.0; neighbours up to z 5 |

Reading: four of the five dips recur at the predicted times in data the fit never saw; TIC 150032444 and
TIC 29778632 also keep their depth. TIC 149217322's dip is not seen in the new sectors and the pixels do
not put it on the target, so it drops from the top. TESS pixels (21") cannot say which star dims for any
of them; that needs high-resolution imaging or ground-based photometry. All remain candidates.

The first hold-out fit of TIC 30194759 (with our TESSCut photometry in the training data) locked onto a
deep event in that photometry (P 13.905 d, 4036 ppm) instead of the search signal; hence the `spoc` option.

## Transit fits, Gaia binarity and frozen 2027 predictions (15 December)

`followup/candidate_packet.py` (Slurm job 329197): batman + emcee fit of all TESS data for the six best
candidates, stellar density from the transit against the TIC value, Gaia DR3 binarity flags, the faintest
blend the transit shape allows, and transit predictions for 2027 frozen with SHA-256 (kept in the data
directory, not in this repository). No Gaia binarity flag (RUWE, non_single_star, RV scatter, multi-peak
images) on any of the six hosts.

| Star | Rp (Earth) | b | Density: transit vs TIC | Our TESSCut depth / TESS-SPOC depth |
|---|---|---|---|---|
| TIC 149217322 | 3.4 | 0.47 | 0.13 vs 0.24 g/cm3 (-1.0 sigma) | 0.31 +- 0.07 |
| TIC 150029903 | 7.3 | 0.33 | 0.35 vs 0.26 g/cm3 (+0.8 sigma) | 1.66 +- 0.10 |
| TIC 150032444 | 2.6 | 0.46 | 0.08 vs 0.33 g/cm3 (-2.6 sigma) | 0.91 +- 0.14 |
| TIC 29778632 | 5.2 | 0.90 | 0.06 vs 0.56 g/cm3 (-3.1 sigma) | 1.11 +- 0.08 |
| TIC 30194759 | 3.1 | 0.54 | 2.38 vs 2.69 g/cm3 (-0.2 sigma) | 0.78 +- 0.06 |
| TIC 32154846 | 1.7 | 0.77 | 1.78 vs 4.63 g/cm3 (-0.5 sigma) | 1.28 +- 0.22 |

Reading: TIC 29778632's transit prefers a near-grazing orbit and a lower stellar density than the
catalogue (a blend, grazing geometry or an eccentric orbit would do that). TIC 150029903 and TIC 30194759
have different depths in our TESSCut photometry than in TESS-SPOC. Ground-based photometry and
high-resolution imaging are the next steps; the team is preparing those requests outside this repository.

## Incidents and fixes

- GPU memory: the box search now sizes its chunks from free GPU memory and halves them on out-of-memory (commit 616bcbd); the 24 GB A30 cards no longer fail on long light curves.
- Gaia DR3 archive maintenance (14 December) overran by several hours; the Gaia neighbour check was rerun for every signal found meanwhile.
- Home quota (100 GB) filled at about 47% of the search; 37 tasks failed. Freed 12.6 GB of re-downloadable light curves and 16.8 GB of periodograms/plots of plain false alarms (`scripts/prune_artifacts.py`, a `pruned.json` in each run lists them); the rest of the search runs with `--keep-artifacts flagged` (commit 862c625). Failed and pending tasks were resubmitted with the same star slices.
- TRICERATOPS downloads 12-34 MB image cutouts per sector; the field model now uses 4 sectors spread over the data (the light curve still uses all sectors), and cutouts are deleted after each star.

## Next

- A person checks ExoFOP for TIC 150032444, 29778632, 150029903 and 30194759.
- High-resolution imaging or ground-based photometry to tell which star dims.
- Nothing is submitted anywhere (ExoFOP, CTOI) without the repository owner's decision.
