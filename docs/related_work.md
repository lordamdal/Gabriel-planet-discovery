# Related work and where this project fits

Survey date: 27 November 2026. Everything below was read from the cited
pages on that date. Check each entry again before it goes into the paper,
because several of these items are preprints or press pieces and are
changing quickly.

## 1. Classical transit search and vetting pipelines

| Work | What it does | Notes for us |
|---|---|---|
| BLS (Kovács et al. 2002), astropy `BoxLeastSquares` | Box-shaped periodic transit search | Standard baseline; we use it, we do not reinvent it. |
| Transit Least Squares, TLS (Hippke & Heller 2019) | Limb-darkened transit template search, better for small planets | Used as an optional second search method. |
| `wotan` (Hippke et al. 2019) | Detrending (biweight and others) | Used for detrending. |
| QLP GPU transit search (QLP Data Release Notes 003, arXiv:2302.01293) | GPU BLS over TESS full-frame-image light curves | GPU BLS at survey scale already exists, so GPU speed is **not** a contribution of this project, only a convenience. |
| SPOC TPS/DV, TESS Objects of Interest (TOI) process | Official NASA TESS search, data validation and TOI vetting | Our cross-match targets; anything we report has to be absent from these lists. |
| DAVE (Kostov et al. 2019, arXiv:1901.07459) | Flux and centroid vetting for K2/TESS | Inspiration for the vetting checklist. |
| LEO-Vetter (Kunimoto et al. 2025, arXiv:2509.10619, github.com/mkunimoto/LEO-vetter) | Automated flux- and pixel-level vetting; on simulations 91% of injected planets pass and 99.9% of false alarms are rejected | We call LEO-Vetter directly for flux-level tests instead of writing our own thresholds. |
| TRICERATOPS (Giacalone et al. 2021) | Statistical false-positive probability (FPP/NFPP) | Optional validation step for strong candidates. |

## 2. Machine-learning classifiers

| Work | What it does |
|---|---|
| AstroNet (Shallue & Vanderburg 2018) and successors | CNN classification of Kepler/TESS threshold-crossing events. |
| ExoMiner and ExoMiner++ (Valizadegan et al. 2022, arXiv:2111.10009; arXiv:2502.09790) | Explainable deep-learning classifier; validated 301 Kepler planets; transferred to TESS. |
| RAVEN (Hadjigeorghiou et al. 2025; Lafarga et al., arXiv:2603.22597) | BLS plus gradient-boosted trees and Gaussian-process classifiers over 2.26 million TESS-SPOC FFI stars: 118 newly validated planets and over 1000 new vetted candidates. |
| Transformer FFI search (MNRAS 538, 2031, 2025), WATSON-Net (arXiv:2511.08768), ExoNet (arXiv:2604.15560), ExoVeil (arXiv:2606.02778) | Newer neural searches and vetters. |
| Review: "Transit Searches for Habitable-Zone Exoplanets with AI" (Liu, arXiv:2608.21129) | Surveys these methods; stresses that an ML score only means a target deserves follow-up. |

**Takeaway:** survey-scale ML vetting is mature and better resourced than
anything a single paper can build. This project does not train a new
classifier. It treats existing vetters as tools an agent can call.

## 3. LLM agents in astronomy (general)

| Work | What it does |
|---|---|
| ASTER, Agentic Science Toolkit for Exoplanet Research (Panek et al., arXiv:2603.26953, Mar 2026) | LLM agent orchestrating NASA Exoplanet Archive access and TauREx forward models and retrievals; demonstrated on WASP-39b. Atmospheres only: **no transit search or vetting**. |
| Mephisto (arXiv:2510.08354) | Self-improving LLM agents interpreting multi-band galaxy observations. |
| AI agents for ground-based gamma-ray astronomy (arXiv:2503.00821) | LLM agents for observatory operations and analysis. |
| auto_research (Zhou, arXiv:2611.05251, Nov 2026) | Multi-agent pipeline for high-energy astrophysics with enforced provenance: a number in a report is accepted only if a recorded tool output contains it. |
| Stargazer (arXiv:2604.15664) | Benchmark environment for agents doing astrophysical model fitting. |
| ScienceClaw cross-domain benchmark (Wang & Buehler, arXiv:2605.22300) | Includes a small exoplanet-vetting task ("Cosmic Filter", 12 planets vs 12 false positives): coordinated agents reached AUROC 0.955 but tied a single-agent summary baseline (0.951). Lesson: **an agent must be compared against a strong non-agent baseline.** |

## 4. LLM-assisted planet hunting by individuals (closest to this project)

These are the most direct prior art and they are recent.

| Who / where | What happened | Status |
|---|---|---|
| Rabtsevich 2026 (Zenodo preprint; Gizmodo and Nature news coverage) | Directed Claude Code, Codex and other tools through a BLS search of TESS sector 98 (~126,000 stars); candidate TIC 4206066 (~3.18 d, ~1.4 R_earth, plus a weaker 11.13 d signal); published predicted transit times on Zenodo; TESS re-observation requested | Added to the TESS candidate list by the TESS team per news coverage; **not confirmed** |
| `fergmolina/tess-transit-candidates` (GitHub) | Claude-directed multi-year TESS search with lightkurve, wotan, TLS, TRICERATOPS and **hash-frozen pre-registered transit predictions** | Several candidates, author states none are validated |
| OpenAI "Searching for distant planets with Astra" (24 Nov 2026) | Two amateurs used Codex (~100,000 Kepler stars, >200 signals, 2 highlighted) and Astra (~19 million TESS/archival stars, 49 first-pass candidates) | **Not confirmed**; no code or preprint linked from the page |

Professional reaction worth citing: Kunimoto (UBC) warned that easy AI tools
have produced a flood of papers with low-quality candidates whose authors
cannot always verify them, and Hardegree-Ullman (NExScI) noted that the hard
part of confirmation is ruling out false-positive scenarios.

## 5. Gaps this project addresses

1. **"An LLM found a candidate" is no longer new.** At least three groups
   reported this in 2026. A paper whose evidence is one more candidate adds
   little and risks joining the low-quality flood.
2. **None of the LLM planet-hunting efforts above is a released, reusable
   agent with a measured detection and false-positive rate.** They are
   human-directed chat sessions; the agent's own contribution is not
   separated from the human's or from the underlying pipeline.
3. **No ablation against a fixed pipeline.** ScienceClaw shows agents can tie
   a simple baseline. Nobody has measured whether an LLM agent adds anything
   over BLS + LEO-Vetter run with fixed settings on the same targets.
4. **Provenance is manual.** fergmolina hand-builds pre-registration;
   auto_research enforces number grounding but in another field. No transit
   tool does both automatically.

## 6. How this project is different (proposed contribution)

1. **An open, tool-restricted agent harness** (Claude via the Messages API,
   or Claude Code via MCP) whose only way to touch data is a fixed set of
   audited tools: fetch, detrend, search, vet (LEO-Vetter), cross-match
   (NASA Exoplanet Archive, TOI/CTOI, Gaia), centroid, injection test,
   pre-register.
2. **A benchmark with an ablation:** the same targets are run through
   (a) the fixed pipeline and (b) the agent, scored on injection-recovery
   completeness, recovery of known planets, and rejection of known TOI
   false positives. The paper's headline is the comparison, whichever way
   it comes out.
3. **Built-in research integrity:** every tool call is logged with data
   checksums; a grounding audit flags any number in the agent's report that
   no tool produced; predicted transit times are hash-frozen before new data
   are examined; a candidate can only be reported after vetting and
   cross-match have both run, so "new" means "absent from every catalog we
   checked", stated with the catalog versions.
4. **Candidates are reported as candidates.** The report template has no
   field for "discovered planet". Confirmation needs statistical validation
   and follow-up observation, and the tool says so.

## Sources

- https://arxiv.org/abs/2603.26953
- https://arxiv.org/abs/2611.05251
- https://arxiv.org/html/2605.22300
- https://arxiv.org/html/2509.10619v1
- https://github.com/mkunimoto/LEO-vetter
- https://arxiv.org/pdf/2603.22597
- https://arxiv.org/pdf/2302.01293
- https://arxiv.org/pdf/2111.10009
- https://arxiv.org/html/2502.09790v1
- https://arxiv.org/html/2608.21129
- https://arxiv.org/html/1901.07459
- https://arxiv.org/abs/2510.08354
- https://arxiv.org/pdf/2503.00821
- https://arxiv.org/html/2604.15664
- https://academic.oup.com/mnras/article/538/3/2031/8043272
- https://arxiv.org/html/2511.08768
- https://arxiv.org/pdf/2604.15560
- https://arxiv.org/html/2606.02778v1
- https://gizmodo.com/did-claude-help-an-amateur-astronomer-discover-a-new-planet-2000824393
- https://github.com/fergmolina/tess-transit-candidates
- https://openai.com/index/searching-for-distant-planets-with-astra/
- https://ua.news/en/dovkolo-svitu/model-shi-claude-viiavila-dva-kandidati-v-ekzoplaneti-dlia-fakhivtsia-v-ispaniyi-nature (news summary of the Nature report; source of the Kunimoto remark)
