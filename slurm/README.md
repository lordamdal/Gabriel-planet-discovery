# Running on a Slurm cluster

1. **Install once** (login node):
   ```bash
   git clone <this repo> ~/planet-agent && cd ~/planet-agent
   python -m venv .venv && source .venv/bin/activate
   pip install -e ".[all]"          # add the CUDA build of torch for GPU search if pip picks the CPU one
   planet-agent doctor
   ```
2. **Download data where there is internet** (compute nodes are often offline):
   ```bash
   planet-agent prefetch --file targets/known_planets.csv
   ```
3. **Quick interactive test on a GPU node:**
   ```bash
   srun --gres=gpu:1 --cpus-per-task=4 --mem=16G --time=00:30:00 --pty bash
   source .venv/bin/activate
   planet-agent doctor                       # should say: search backend cuda:0 (...)
   planet-agent hunt "TIC 261136679" --offline
   ```
4. **Many stars:** `sbatch --array=0-49 slurm/hunt_array.sbatch targets/my_targets.txt`,
   then `planet-agent summarize planet-agent-data/runs --out candidates.csv`.
5. **The agent:** `sbatch slurm/agent.sbatch "TIC 261136679"` (needs outbound HTTPS to
   api.anthropic.com and `ANTHROPIC_API_KEY`; the key is read from the environment or
   `~/.anthropic_key`, never from the repo).
6. **Paper experiments:** see `slurm/benchmark.sbatch`.

Set `PLANET_AGENT_HOME` to a shared or scratch filesystem so the cache is reused by every
job. Each run writes `runs/<time>-<name>/` with `manifest.json` (versions, settings, Slurm
job id, GPU), `events.jsonl` (every tool call), `candidates/`, plots and `report.html`.
