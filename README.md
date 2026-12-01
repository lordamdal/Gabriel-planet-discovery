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
Code gives Claude the same 13 tools through `planet-agent mcp`. See `CLAUDE.md`.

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

## Tests

```bash
pytest -q      # ~3 minutes on a laptop CPU, no network; synthetic data only
```

## Limitations (please read before writing a paper)

- Vetting is automated and conservative but not complete: blends closer than a TESS pixel,
  and many stellar-activity signals, need follow-up to rule out.
- The stellar density test uses the TESS Input Catalog; when that look-up fails, solar values
  are used and the report says so.
- `new_candidate` is the strongest claim the software makes. Getting from there to a validated
  planet means TRICERATOPS (or similar) false-positive probabilities, high-resolution imaging,
  and ideally a CTOI submission to ExoFOP and community follow-up.
- GPU BLS is a convenience for large target lists, not a scientific contribution.

## Taking it over

[`docs/HANDOFF.md`](docs/HANDOFF.md) is a ready-to-paste prompt for a Claude Code session on the
cluster: what is done, what is untested, the test plan with pass criteria, and the rules
(candidates are not discoveries, no invented numbers, no keys in the repo).

## Related work

[`docs/related_work.md`](docs/related_work.md) surveys pipelines, ML classifiers and
LLM-agent work, and [`docs/design.md`](docs/design.md) says what this project adds.

## License

Not chosen yet. Add a `LICENSE` file before making the repository public.
