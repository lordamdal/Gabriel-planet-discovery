#!/bin/bash
# The paper's experiments.
#   sbatch slurm/benchmark.sbatch injection
#   sbatch slurm/benchmark.sbatch labelled pipeline targets/benchmark_toi.csv
#   sbatch slurm/benchmark.sbatch labelled agent    targets/benchmark_toi.csv
#SBATCH --job-name=planet-bench
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=12:00:00
#SBATCH --output=logs/%x-%j.out

set -euo pipefail
mkdir -p logs
source "${PLANET_AGENT_VENV:-$HOME/planet-agent/.venv}/bin/activate"
export PLANET_AGENT_HOME=${PLANET_AGENT_HOME:-$PWD/planet-agent-data}
KIND=${1:?injection|labelled}
if [ "$KIND" = injection ]; then
  planet-agent benchmark injection --n 10 --backend auto
else
  MODE=${2:?pipeline|agent}; LIST=${3:?labels csv}
  [ "$MODE" = agent ] && export ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-$(cat "$HOME/.anthropic_key")}
  planet-agent benchmark labelled --mode "$MODE" --list "$LIST" ${PLANET_AGENT_OFFLINE:+--offline}
fi
