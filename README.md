# planet-agent

An open, auditable AI agent for finding transiting exoplanets in TESS and Kepler light curves,
plus a fixed pipeline that uses the same tools so the two can be compared fairly.

> **A signal this software reports is a candidate, not a discovery.** "New candidate" means a
> transit-like signal passed automated tests and matched nothing in the catalogues that could
> be checked. Calling it a planet needs follow-up (statistical validation, imaging, radial
> velocities). The software refuses to label anything a new candidate unless vetting passed and
> every core catalogue was actually checked.

## Status (December 2026)

Tested offline on synthetic data only: `pytest -q` passes and `planet-agent demo` gives the
expected answers. The real-data paths (MAST downloads, archive cross-matches, centroids, the
GPU search and live Claude API calls) have **not yet been run** and may need fixes. No planet
candidate has been found with this code yet. The step-by-step test plan, and a prompt for the
agent that takes it over, are in [`docs/HANDOFF.md`](docs/HANDOFF.md).

## Quick start

```bash
pip install -e ".[all]"        # Python 3.10+
planet-agent doctor            # checks packages, GPU, network to MAST/archives, API key
planet-agent demo              # 1–2 minutes, offline: finds a synthetic planet, rejects a binary
```

Then on real TESS data:

```bash
planet-agent hunt "TIC 261136679"            # pi Men: should recover pi Men c at ~6.27 d
open planet-agent-data/runs/*/report.html    # one page per signal, plots inline
```

With Claude as the scientist (needs `ANTHROPIC_API_KEY` in your environment, never in a file
in this repo):

```bash
export ANTHROPIC_API_KEY=...
planet-agent agent "Search TIC 261136679 for transiting planets and classify every signal"
```

Or let **Claude Code** drive the tools: this repo ships `.mcp.json`, so opening it in Claude
Code gives Claude the same 17 tools through `planet-agent mcp`. See `CLAUDE.md`.

## What it does

```
fetch (MAST, cached) → clean → detrend (wotan) → BLS/TLS search, iterative (GPU optional)
  → vet (odd/even, secondary, SNR/SDE, single-event, density, V-shape, LEO-Vetter)
  → cross-match (NASA Exoplanet Archive planets + TOIs, ExoFOP CTOIs, TESS EB catalogue, Gaia DR3)
  → centroid test (optional) → plot → classify → report (HTML + JSON)
```

| Command | What it is for |
|---|---|
| `doctor` | Check the install, GPU, network and API key |
| `demo [--agent]` | Offline end-to-end check on synthetic stars |
| `hunt TARGETS` | Fixed pipeline; HTML report with plots |
| `agent "task"` | Claude agent with the same tools; grounding audit at the end |
| `prefetch TARGETS` | Download data on a node with internet; later runs use `--offline` |
| `batch --file LIST --chunk i/n` | One slice of a Slurm array |
| `summarize RUNS...` | One CSV of all signals, new candidates first |
| `benchmark injection` | Injection-recovery grid (sensitivity) |
| `benchmark build-list` / `labelled` | Blind agent-vs-pipeline benchmark on known planets and false positives |
| `audit RUN_DIR` | Check every number in the agent's report against its tool log |
| `mcp` | MCP server for Claude Code |

Useful options: `--offline`, `--backend gpu|cpu`, `--method tls`, `--author QLP` (FFI light
curves), `--max-period 20`, `--home DIR` (or `PLANET_AGENT_HOME`).

## Reproducibility

Every run writes `runs/<UTC time>-<name>/`:

- `manifest.json`: Python and package versions, git commit, host, Slurm job, GPU, all settings, seed
- `events.jsonl`: every tool call and result in order (and every model response, with token use)
- `candidates/*.json`: one record per reported signal, with data-file checksums and next steps
- `preregistration/`: predicted transit times frozen with a SHA-256 before new data are examined
- `grounding_audit.json` (agent runs): numbers in the report that no tool produced
- `report.html`, `report.md`, `summary.json`, `artifacts/*.png`

Light-curve files are recorded with their MAST data release, pipeline version and SHA-256.

## Running on a cluster

See [`slurm/README.md`](slurm/README.md). In short: install once, `prefetch` on a login node,
then `sbatch --array=0-49 slurm/hunt_array.sbatch targets/my_targets.txt` and `summarize`.

## Finding new data

```bash
planet-agent scout sectors            # new TESS sectors for every new_candidate in your runs,
                                      # folded alone at the predicted transit times
planet-agent scout targets --kind 2min --n 300 --out targets/next.txt   # stars never searched
planet-agent web                      # results, follow-up checks, data sources, latest scout report
```

`scout sectors` lists released full-frame-image sectors (MAST TESSCut) that a run did not use,
makes light curves for them (official products where they exist, otherwise aperture photometry
on TESSCut cutouts) and checks whether the dip appears at the predicted times in that new data
alone. A dip there is a consistency check, not a confirmation. `scout targets` only writes a
list; submitting the search is left to you.

The dashboard's **Follow-up** tab shows signals checked by hand after the search: one JSON per
target in `$PLANET_AGENT_HOME/followup/` (figures in `followup/img/`), each test with its
question, verdict (passed, failed, weak support, inconclusive), result and the log or file it
came from. The scripts that run these checks are in `followup/` (see `followup/README.md`). These records are not written by the pipeline, and passing them keeps a signal a
candidate; it does not make it a planet. The agent has the same abilities as tools
(`list_candidates`, `list_new_sectors`, `check_new_data`, `propose_targets`), so
`planet-agent agent "Check our candidates for new TESS data and propose 300 new stars"` works
too (uses the API).

## Tests

```bash
pytest -q      # ~3 minutes on a laptop CPU, no network; synthetic data only
```

## Limitations

Please read this before using any result in a paper. Everything below describes what the code
does today.

**Validation so far**
- The code has only been run on simulated light curves (`pytest -q` and `planet-agent demo`).
  It has not yet been run on real TESS data, on the GPU, or with a live Claude API key. The
  real-data paths (MAST downloads, TIC look-ups, archive and ExoFOP cross-matches, Gaia,
  centroids, GPU BLS, TLS, the live agent) may need fixes; see `docs/HANDOFF.md`.
- The simulated stars use simple white noise, sinusoidal variability and trapezoid-shaped
  transits. Real light curves have systematics (scattered light, momentum dumps, gaps) that the
  tests do not represent, so detection rates on simulated data overstate real performance.

**What the search can find**
- By default it uses SPOC 2-minute light curves, so it only covers stars that had 2-minute
  targets. Full-frame-image light curves (`--author QLP` or `TESS-SPOC`) are possible but less
  tested.
- TESS sectors last about 27 days. The search needs at least 3 transits and by default stops
  at half the data span (at most 40 days), so long-period planets and single transits are
  missed. Small planets are missed when the transit depth is close to the noise; the injection
  test measures this per star, but only where it has been run.
- The detrending window (0.75 days by default) can weaken transits longer than about 6 hours,
  and the searched durations stop at 8 hours.
- The detection thresholds (SDE 9, SNR 7.1) are common choices, but their false-alarm rate has
  not been calibrated on real data with this code.

**What vetting can miss**
- The vetting tests (odd/even depths, secondary eclipse, transit shape, duration versus stellar
  density, single-event dominance, LEO-Vetter) catch many eclipsing binaries and systematics,
  but not all. Grazing binaries, binaries at twice the period with equal eclipses, stellar
  activity and instrumental signals can pass.
- Blends: a faint eclipsing binary within about one TESS pixel (21 arcsec) cannot be told apart
  from a planet with these tests. The centroid test uses flux-weighted difference images from
  at most 4 sectors, is biased by crowding, and a pass only means "not ruled out".
- The stellar density test relies on the TESS Input Catalog. When that look-up fails, solar
  values are assumed and the report says so.
- No false-positive probability is computed. TRICERATOPS is listed as an optional install but
  is not yet wired into the tools.

**What cross-matching can miss**
- "Not previously known" means no match in the NASA Exoplanet Archive (confirmed planets and
  TOIs) and the ExoFOP community TOI list on the day of the run (results are cached for 24
  hours). Signals published only in papers, or found by other surveys, can be missed.
- Matching is by period, allowing for simple multiples (1/3 to 3 times) within 0.5%. A
  known signal reported at an unusual alias or with a poor period can be missed.
- The TESS eclipsing-binary catalogue used covers sectors 1 to 26 only. The Gaia neighbour
  check treats Gaia G brightness as a stand-in for TESS brightness.

**The AI agent**
- The agent's choices depend on a large language model. Runs are not exactly repeatable, the
  model can misjudge a plot, and results can change with the model version. The model id,
  settings and every response are logged so runs can be compared.
- The grounding audit flags numbers in the agent's report that no tool produced. It cannot
  catch a wrong number that happens to match a logged value, or wrong reasoning from correct
  numbers.
- The software blocks the label "new candidate" unless vetting passed and the core catalogues
  were checked, but a human still has to review every candidate.
- Agent runs cost API tokens, and compute nodes may not be able to reach the API.

**Benchmarks**
- The labelled benchmark uses TOI dispositions as ground truth, and those can be wrong. Small
  samples give wide uncertainties, so report counts as well as rates.
- Predicted transit times frozen by `preregister_transits` use a rough uncertainty
  (duration / 2 SNR), not a full transit fit.

**What a result means**
- `new_candidate` is the strongest claim this software makes, and it is not a planet. Turning
  one into a validated planet needs a false-positive probability (for example TRICERATOPS),
  high-resolution imaging, ideally radial velocities or ground-based photometry, and a CTOI
  submission to ExoFOP for community follow-up.
- GPU BLS is a speed-up for large target lists, not a scientific contribution.

## Taking it over

[`docs/HANDOFF.md`](docs/HANDOFF.md) is a ready-to-paste prompt for a Claude Code session on the
cluster: what is done, what is untested, the test plan with pass criteria, and the rules
(candidates are not discoveries, no invented numbers, no keys in the repo).

## Related work

[`docs/related_work.md`](docs/related_work.md) surveys pipelines, ML classifiers and
LLM-agent work, and [`docs/design.md`](docs/design.md) says what this project adds.

## License

Not chosen yet. Add a `LICENSE` file before making the repository public.
