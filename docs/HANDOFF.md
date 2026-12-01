# Handoff: test planet-agent on the cluster with real TESS data

Paste everything below the line into a new Claude Code session started in the root of this
repository on the Slurm login node. It's written for an agent that has not seen this project
before.

---

You are taking over **planet-agent**, a Python package for a research paper about finding
transiting exoplanets with an AI agent. Your job is to **install it on this Slurm GPU cluster,
test it on real TESS data, fix what breaks, and report honestly what works**. Read `README.md`
(especially its **Limitations** section), `docs/design.md` and `CLAUDE.md` first.

## Ground rules

1. **A candidate is not a discovery.** The strongest label the software gives is
   `new_candidate`: a transit-like signal that passed automated vetting and matched nothing in
   the NASA Exoplanet Archive (planets and TOIs) or the ExoFOP CTOI list. Never describe one as
   a discovered, confirmed or validated planet, in code, reports, commits or messages.
2. **Never invent results.** Every number you report must come from a run directory
   (`$PLANET_AGENT_HOME/runs/...`). If a step fails, say so. A known false positive that is
   correctly rejected is a good result.
3. **Do not weaken the checks to get a result.** Don't lower thresholds, skip vetting, or
   change the `report_candidate` gate in `src/planet_agent/tools.py` so that something passes.
   If a threshold looks wrong, explain why and ask the user first.
4. **Secrets:** the agent reads `ANTHROPIC_API_KEY` from the environment. Never write the key
   into a file in this repo, a log or a commit. **This repository is public**, so also keep
   downloaded data, run directories and anything unpublished out of commits (`.gitignore`
   already excludes `planet-agent-data/` and `logs/`).
5. Ask the user before anything that costs money beyond small tests (long agent benchmark runs
   use API tokens), before pushing, and before submitting anything to ExoFOP or elsewhere.

## What is already done (and what is not)

Done and tested offline, on synthetic data only (the build environment could not reach the
astronomy archives, had no GPU and no API key):

- data model, cleaning, wotan detrending, astropy BLS search, iterative masking
- vetting (our tests + LEO-Vetter), plots, HTML/JSON reports, run logging, grounding audit,
  pre-registration, the tool layer, the fixed pipeline, the agent loop (with a scripted fake
  client), the MCP server, the CLI, injection-recovery, benchmark scoring
- `pytest -q` passes (14 tests) and `planet-agent demo` gives the expected answers

**Never run against the real services. Expect bugs here:**

| Code path | File | What might break |
|---|---|---|
| Light-curve download | `data.py: fetch_lightcurve` | lightkurve search/download, header keys, normalisation per sector |
| Stellar parameters | `data.py: fetch_star` | TIC column names from `Catalogs.query_criteria` |
| Confirmed planets, TOIs | `crossmatch.py: check_confirmed, check_toi` | TAP column names (`tic_id` format, `tid`, `tfopwg_disp`) |
| Community TOIs | `crossmatch.py: check_ctoi` | ExoFOP CSV URL and column names |
| TESS eclipsing binaries | `crossmatch.py: check_tess_eb` | VizieR catalogue id `J/ApJS/258/16` and its column names |
| Gaia neighbours | `crossmatch.py: check_gaia_neighbors` | Gaia DR3 cone search |
| Centroid test | `centroid.py` | target pixel file download, offset sign, pixel scale |
| GPU BLS | `bls.py` (torch path) | never run on CUDA; compare against the CPU result |
| TLS search | `search.py: _search_tls` | not exercised by the tests |
| Live Claude API | `agent.py: _Caller` | parameters `thinking`, `output_config`, `cache_control`, beta `fallbacks`; it retries once without `fallbacks` on a 400 that mentions it |
| Benchmark list | `benchmark.py: build_benchmark_list` | TOI table query and dispositions |

When you fix one, add a test if you can do it without network (for example, save a small
real response as a fixture under `tests/data/`).

## Test plan

Record each step's command, outcome and run directory in `docs/test_log.md` as you go.

### 1. Install (login node)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[all]"
pip install torch   # pick the CUDA build that matches the cluster (see pytorch.org) for GPU search
export PLANET_AGENT_HOME=/path/on/shared/or/scratch/planet-agent-data
planet-agent doctor
pytest -q
planet-agent demo
```
Pass: doctor shows the archives reachable from the login node; tests pass; demo prints
"Demo result matches the known answers."

### 2. Known-planet recovery (the first real-data check)
```bash
planet-agent prefetch --file targets/known_planets.csv
planet-agent hunt --file targets/known_planets.csv --name known-planets
```
Pass: each star returns a signal classified `known_planet_recovered` at the archive period
(pi Men c about 6.27 d, LHS 3844 b about 0.463 d, WASP-18 b about 0.94 d, WASP-126 b about
3.29 d). Check the periods in `targets/known_planets.csv` against the archive and correct the
file if any is wrong. Open `report.html` and look at every plot. If a planet is missed or
mislabelled, find out why (detrending window, period range, vetting test) before changing
anything.

### 3. GPU
```bash
srun --gres=gpu:1 --cpus-per-task=4 --mem=16G --time=00:30:00 --pty bash
source .venv/bin/activate && planet-agent doctor      # expect "search backend cuda:..."
planet-agent hunt "TIC 261136679" --offline --backend gpu --name gpu-check
planet-agent hunt "TIC 261136679" --offline --backend cpu --name cpu-check
```
Pass: both find the same period to within 0.1 %; note both runtimes.

### 4. Live agent (small, costs API tokens)
```bash
export ANTHROPIC_API_KEY=...        # from the user; do not save it in the repo
planet-agent demo --agent           # synthetic stars first
planet-agent agent "Search TIC 261136679 for transiting planets and classify every significant signal"
planet-agent audit <run_dir>
```
Pass: the run finishes with stop reason `end_turn`, pi Men c is reported as
`known_planet_recovered`, and the grounding audit passes, or every flagged number is explained.
Report turns, tool calls and token use from `agent_summary.json`. If the compute nodes can't
reach api.anthropic.com, run the agent on the login node or a node that can, and tell the user.

### 5. Claude Code over MCP
Open the repo in Claude Code (`.mcp.json` starts `planet-agent mcp`), run one target through
the tools, and confirm the calls appear in `runs/*-mcp-session/events.jsonl`.

### 6. Paper experiments (ask the user before the agent part; it costs tokens)
```bash
planet-agent benchmark injection --n 10
planet-agent benchmark build-list --n-planets 25 --n-fp 25
planet-agent prefetch --file targets/benchmark_toi.csv
planet-agent benchmark labelled --mode pipeline --list targets/benchmark_toi.csv --offline
planet-agent benchmark labelled --mode agent --list targets/benchmark_toi.csv --limit 5   # pilot
```
Report planet recall, false-positive rejection, tool calls, tokens and grounding-audit
failures for each mode. Run the full agent benchmark only after the user agrees to the cost.

### 7. A real search (only after steps 2 to 4 pass)
Build a list of stars with SPOC 2-minute light curves that are **not** TOIs, prefetch it, run
`sbatch --array=0-N slurm/hunt_array.sbatch LIST`, then
`planet-agent summarize $PLANET_AGENT_HOME/runs --out candidates.csv`. For each `new_candidate`:
look at the plots, run `centroid_test`, run the agent on that star for a second opinion, and
freeze predictions with `preregister_transits` before any new sector is examined. Report each
one to the user as a candidate with its evidence and the follow-up it needs (TRICERATOPS,
high-resolution imaging, CTOI submission). Don't submit anything yourself.

## Limitations to keep in view

The README's **Limitations** section lists what the code cannot do (long periods, blends within
a pixel, uncalibrated thresholds, catalogue gaps, LLM variability). When you test, check whether
each one shows up in real data, and update that section with what you find. Don't remove a
limitation unless a test shows it no longer applies.

## Commits

Commit as the user. Do not add any AI co-author credit: no `Co-Authored-By` trailer and no
"Generated with" line in commits or pull requests. The user's university asked for this.

## What to send back to the user

A short summary at the top: what works, what you fixed (with commit hashes), what still fails,
and any candidates (as candidates). Then the details from `docs/test_log.md`. Commit your
fixes on a branch and ask before pushing or opening a pull request.
