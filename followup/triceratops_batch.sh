#!/bin/bash
# TRICERATOPS for a list of candidate files: download TESS-SPOC light curves, fold and bin
# (triceratops_prep.py), run triceratops_fpp.py. Meant for sbatch (CPU; MAST access needed).
#   bash followup/triceratops_batch.sh LIST.txt [N_RUNS] [BIN_MIN]
# LIST.txt: one candidate JSON path per line. Outputs in $FOLLOWUP_OUT/tri/.
# Needs TRICERATOPS in its own venv: TRI_VENV (default ../tri-venv).
set -uo pipefail
LIST=${1:?list of candidate files}; NRUNS=${2:-10}; BIN=${3:-30}
cd "$(dirname "$0")/.."
OUT=${FOLLOWUP_OUT:-followup-out}/tri; mkdir -p "$OUT"
TRI=${TRI_VENV:-../tri-venv}
while read -r f; do
  [ -z "$f" ] && continue
  read -r tic P T0 DUR < <(.venv/bin/python -c "
import json,sys; c=json.load(open('$f')); s=c['signal']
print(c['target'].replace('TIC','').strip(), s['period'], s['t0'], s['duration_hours'])")
  key="tic${tic}_$(basename "$f" .json | sed 's/.*_//')"
  [ -f "$OUT/${key}_triceratops.json" ] && { echo "### $key done already"; continue; }
  echo "### $key P=$P"
  mark=$(mktemp); touch "$mark"
  .venv/bin/python -W ignore -c "
from planet_agent.config import SearchConfig
from planet_agent.data import fetch_lightcurve
cfg = SearchConfig()
lc = fetch_lightcurve('TIC $tic', cfg.cache_dir, author='TESS-SPOC', exptime=None)
print('light curve:', len(lc.time), 'points')" 2>&1 | grep -v -i warn | tail -1
  .venv/bin/python -W ignore followup/triceratops_prep.py "$tic" "$P" "$T0" "$DUR" "$OUT/$key.npz" "" "$BIN" 2>&1 | tail -1
  (cd "$OUT" && "$TRI/bin/python" -W ignore "$OLDPWD/followup/triceratops_fpp.py" "$key.npz" "$NRUNS" 1000000 2>&1 \
     | grep -E '^FPP|^  [A-Z]|stop|Error|Traceback|apertures line up|field model' )
  # cutouts downloaded for this star are not needed again; free the disk (only files newer than the mark)
  find ~/.lightkurve/cache/tesscut -name '*_astrocut.fits' -newer "$mark" -delete 2>/dev/null; rm -f "$mark"
done < "$LIST"
echo "### DONE"
