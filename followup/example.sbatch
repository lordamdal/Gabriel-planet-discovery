#!/bin/bash
# Example: run a follow-up check as a batch job (survives logging out).
#SBATCH --job-name=followup
#SBATCH --partition=short
#SBATCH --cpus-per-task=4
#SBATCH --mem=32G
#SBATCH --time=02:00:00
#SBATCH --output=followup-out/%x_%j.log
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
source .venv/bin/activate
export PLANET_AGENT_HOME=${PLANET_AGENT_HOME:-$PWD/planet-agent-data}
export FOLLOWUP_OUT=${FOLLOWUP_OUT:-$PWD/followup-out}
python followup/holdout.py "$1"
