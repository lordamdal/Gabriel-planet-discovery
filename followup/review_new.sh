#!/bin/bash
# Run the standard hand-review checks (deepcheck.py, redetrend.py) on every new_candidate signal
# in runs matching PATTERN that has not been reviewed yet. Meant for sbatch with one GPU.
#   bash followup/review_new.sh 'sep-dwarfs' TESS-SPOC
# Writes $FOLLOWUP_OUT/review/<TIC>_<signal>.{deepcheck,redetrend}.txt and appends to
# $FOLLOWUP_OUT/review/reviewed.txt so a signal is checked once.
set -uo pipefail
PATTERN=${1:?run-name pattern}; AUTHOR=${2:-TESS-SPOC}
OUT=${FOLLOWUP_OUT:-followup-out}/review
mkdir -p "$OUT"; touch "$OUT/reviewed.txt"
cd "$(dirname "$0")/.."
RUNS=${PLANET_AGENT_HOME:?}/runs
.venv/bin/python - "$RUNS" "$PATTERN" "$OUT/reviewed.txt" > "$OUT/todo.txt" <<'EOF'
import json, sys, glob
runs, pat, done = sys.argv[1:4]
seen = set(open(done).read().split())
for f in sorted(glob.glob(f"{runs}/*{pat}*/candidates/*.json")):
    c = json.load(open(f))
    key = f"{c['target'].replace(' ', '')}_{c['signal_id']}"
    if c.get("classification") == "new_candidate" and key not in seen:
        print(f, key, c["target"].replace("TIC", "").strip(), c["signal"]["period"])
EOF
echo "$(wc -l < "$OUT/todo.txt") signals to review"
while read -r f key tic period; do
  target="TIC $tic"
  echo "### $key"
  .venv/bin/python -W ignore followup/deepcheck.py "$f" "$OUT" > "$OUT/$key.deepcheck.txt" 2>&1
  .venv/bin/python -W ignore followup/redetrend.py "$target" "$period" "$AUTHOR" 2>/dev/null | grep '^{' > "$OUT/$key.redetrend.txt"
  echo "$key" >> "$OUT/reviewed.txt"
done < "$OUT/todo.txt"
echo "### DONE"
