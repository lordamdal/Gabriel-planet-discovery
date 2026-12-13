#!/bin/bash
# Search a target list in parallel: one array task per chunk, one GPU each.
#   sbatch --array=0-49 slurm/hunt_array.sbatch targets/my_targets.txt
# Run 'planet-agent prefetch --file targets/my_targets.txt' on a login node first
# if your compute nodes have no internet; this script then runs offline.
#SBATCH --job-name=planet-hunt
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=04:00:00
#SBATCH --output=logs/%x-%A_%a.out
# Edit for your cluster:
##SBATCH --partition=gpu
##SBATCH --account=YOUR_ACCOUNT

set -euo pipefail
LIST=${1:?usage: sbatch --array=0-N slurm/hunt_array.sbatch TARGET_LIST}
mkdir -p logs
source "${PLANET_AGENT_VENV:-$HOME/planet-agent/.venv}/bin/activate"
export PLANET_AGENT_HOME=${PLANET_AGENT_HOME:-$PWD/planet-agent-data}
# PLANET_AGENT_LOCAL_CACHE=1: download light curves to node-local disk and delete them at the
# end (for clusters whose shared home has a small quota; needs internet on compute nodes).
if [ -n "${PLANET_AGENT_LOCAL_CACHE:-}" ]; then
  export PLANET_AGENT_CACHE="${TMPDIR:-/tmp}/planet-agent-${SLURM_JOB_ID:-$$}-${SLURM_ARRAY_TASK_ID:-0}"
  mkdir -p "$PLANET_AGENT_CACHE"
  trap 'rm -rf "$PLANET_AGENT_CACHE"' EXIT
  # reuse the small shared caches: catalogue tables and stellar parameters (prefetch --stars-only)
  for d in catalogs stars; do
    [ -d "$PLANET_AGENT_HOME/cache/$d" ] && cp -r "$PLANET_AGENT_HOME/cache/$d" "$PLANET_AGENT_CACHE/" || true
  done
  export PLANET_AGENT_ONLINE=1
fi
# Offline by default (uses the prefetched cache). Set PLANET_AGENT_ONLINE=1 if nodes have internet.
OFFLINE_FLAG="--offline"
[ -n "${PLANET_AGENT_ONLINE:-}" ] && OFFLINE_FLAG=""

shift
planet-agent batch --file "$LIST" --backend auto $OFFLINE_FLAG ${PLANET_AGENT_NAME:+--name "$PLANET_AGENT_NAME"} "$@"
# afterwards:  planet-agent summarize $PLANET_AGENT_HOME/runs --out candidates.csv
