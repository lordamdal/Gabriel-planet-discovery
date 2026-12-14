"""Free disk in finished runs: delete periodograms and plots of plain false alarms, and
periodograms of below-threshold or duplicate signals (what --keep-artifacts flagged does live).

    python scripts/prune_artifacts.py $PLANET_AGENT_HOME/runs [--dry-run]

Only runs with a summary.json (finished) are touched. Classifications, candidate records, logs
and every other signal's files stay, as do all files of stars with a
follow-up record ($PLANET_AGENT_HOME/followup/<TIC>.json). Each run gets pruned.json listing what was deleted.
"""
import json
import sys
from pathlib import Path

runs = Path(sys.argv[1])
dry = "--dry-run" in sys.argv
# stars with a hand follow-up record keep everything
followed = {f.stem for f in (runs.parent / "followup").glob("*.json")}
total, n_files = 0, 0
for summ in sorted(runs.glob("*/summary.json")):
    run = summ.parent
    art = run / "artifacts"
    try:
        s = json.loads(summ.read_text())
    except ValueError:
        continue
    gone = []
    for r in s.get("results", []):
        tgt = str(r.get("target", "")).replace(" ", "")
        if tgt in followed:
            continue
        files = []
        for sig in r.get("signals_reported", []):
            if sig.get("classification") == "false_alarm":
                files += [art / f"periodogram_{tgt}_{sig['signal_id']}.npz", art / f"{tgt}_{sig['signal_id']}.png"]
        for sig in r.get("signals_below_threshold", []) + r.get("signals_duplicate", []):
            if sig.get("id"):
                files.append(art / f"periodogram_{tgt}_{sig['id']}.npz")
        for f in files:
            if f.is_file():
                total += f.stat().st_size
                n_files += 1
                gone.append(f.name)
                if not dry:
                    f.unlink()
    if gone and not dry:
        prev = json.loads((run / "pruned.json").read_text()) if (run / "pruned.json").exists() else {"files": []}
        prev["files"] += gone
        prev["reason"] = "disk quota: plain false alarms and sub-threshold signals (scripts/prune_artifacts.py)"
        (run / "pruned.json").write_text(json.dumps(prev, indent=1))
print(f"{'would delete' if dry else 'deleted'} {n_files} files, {total / 1e9:.2f} GB")
