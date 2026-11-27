#!/bin/bash
# Run the Claude agent on a few targets. It needs outbound HTTPS to api.anthropic.com.
#   sbatch slurm/agent.sbatch "TIC 261136679" "TIC 410153553"
# Put your key in a file only you can read (chmod 600 ~/.anthropic_key); never commit it.
#SBATCH --job-name=planet-agent
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=08:00:00
#SBATCH --output=logs/%x-%j.out

set -euo pipefail
mkdir -p logs
source "${PLANET_AGENT_VENV:-$HOME/planet-agent/.venv}/bin/activate"
export PLANET_AGENT_HOME=${PLANET_AGENT_HOME:-$PWD/planet-agent-data}
export ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-$(cat "$HOME/.anthropic_key")}

planet-agent agent "Search these stars for transiting planets. Vet and cross-match every significant signal and classify it." \
  --targets "$@" ${PLANET_AGENT_OFFLINE:+--offline}
