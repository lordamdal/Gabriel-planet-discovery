"""Human-readable run reports: one self-contained HTML file plus a Markdown twin.

The report never says a planet was "discovered". A signal that passes every
automated test and matches nothing in the catalogues is labelled
"new candidate (needs follow-up)".
"""

from __future__ import annotations

import base64
import html
import json
from pathlib import Path

LABELS = {
    "new_candidate": ("New candidate (needs follow-up)", "#0a7d32"),
    "known_planet_recovered": ("Known planet recovered", "#1f5fbf"),
    "known_toi_or_ctoi_recovered": ("Known TOI/CTOI recovered", "#1f5fbf"),
    "astrophysical_false_positive": ("Likely astrophysical false positive", "#b34700"),
    "false_alarm": ("Likely false alarm", "#777"),
    "inconclusive": ("Inconclusive", "#8a6d00"),
    "no_significant_signal": ("No significant signal", "#777"),
    "error": ("Error", "#b00020"),
}

DISCLAIMER = ("Automated output. A 'new candidate' is a transit-like signal that passed automated "
              "tests and matched no catalogue entry that could be checked. It is not a confirmed or "
              "statistically validated planet; that requires follow-up observations or validation "
              "(for example TRICERATOPS plus high-resolution imaging).")


def _fmt(x, nd=4):
    if x is None:
        return "–"
    if isinstance(x, float):
        if x != x:
            return "–"
        if abs(x) >= 1000 or (abs(x) < 1e-3 and x != 0):
            return f"{x:.3g}"
        return f"{x:.{nd}g}"
    return str(x)


def _img(path: str | None) -> str:
    if not path or not Path(path).exists():
        return ""
    b = base64.b64encode(Path(path).read_bytes()).decode()
    return f'<img alt="diagnostic plot" src="data:image/png;base64,{b}">'


def write_run_report(run_dir: Path, results: list[dict], title: str, meta: dict) -> tuple[Path, Path]:
    run_dir = Path(run_dir)
    counts: dict[str, int] = {}
    for r in results:
        for s in r.get("signals_reported", []) or [{"classification": r.get("status")}]:
            counts[s["classification"]] = counts.get(s["classification"], 0) + 1

    # ---------------- Markdown
    md = [f"# {title}", "", f"> {DISCLAIMER}", "",
          f"Run `{meta.get('run_id')}` · started {meta.get('started_utc')} · "
          f"search backend {meta.get('backend', '–')}", "", "## Summary", ""]
    for k, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        md.append(f"- **{LABELS.get(k, (k,))[0]}:** {n}")
    md += ["", "## Signals", "",
           "| Target | Signal | Period (d) | Depth (ppm) | SNR | SDE | Vetting | Catalogues | Result |",
           "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        if not r.get("signals_reported"):
            md.append(f"| {r['target']} | – | – | – | – | – | – | – | "
                      f"{LABELS.get(r.get('status'), (r.get('status'),))[0]}"
                      f"{': ' + r['error'] if r.get('error') else ''} |")
        for s in r.get("signals_reported", []):
            md.append(f"| {r['target']} | {s['signal_id']} | {_fmt(s['period'], 7)} | "
                      f"{_fmt(s.get('depth_ppm'))} | {_fmt(s.get('snr'), 3)} | {_fmt(s.get('sde'), 3)} | "
                      f"{(s.get('verdict') or '–').replace('_', ' ')} | {s.get('known', '–')} | "
                      f"{LABELS.get(s['classification'], (s['classification'],))[0]} |")
    md += ["", "Files: `candidates/*.json` (full records), `artifacts/*.png` (plots), "
           "`events.jsonl` (every tool call), `manifest.json` (versions and settings).", ""]
    md_path = run_dir / "report.md"
    md_path.write_text("\n".join(md))

    # ---------------- HTML
    e = html.escape
    rows, cards = [], []
    for r in results:
        if not r.get("signals_reported"):
            lab, col = LABELS.get(r.get("status"), (r.get("status"), "#777"))
            rows.append(f"<tr><td>{e(r['target'])}</td><td colspan=7>{e(r.get('error') or r.get('note') or '')}"
                        f"</td><td><span class=tag style='background:{col}'>{e(lab)}</span></td></tr>")
        for s in r.get("signals_reported", []):
            lab, col = LABELS.get(s["classification"], (s["classification"], "#777"))
            anchor = f"{r['target']}-{s['signal_id']}".replace(" ", "")
            rows.append(
                f"<tr><td>{e(r['target'])}</td><td><a href='#{anchor}'>{e(s['signal_id'])}</a></td>"
                f"<td>{_fmt(s['period'], 7)}</td><td>{_fmt(s.get('depth_ppm'))}</td>"
                f"<td>{_fmt(s.get('snr'), 3)}</td><td>{_fmt(s.get('sde'), 3)}</td>"
                f"<td>{e((s.get('verdict') or '–').replace('_', ' '))}</td><td>{e(str(s.get('known', '–')))}</td>"
                f"<td><span class=tag style='background:{col}'>{e(lab)}</span></td></tr>")
            fails = ", ".join(s.get("failed_tests", [])) or "none"
            notes = "".join(f"<li>{e(x)}</li>" for x in s.get("crossmatch_summary", []))
            unavailable = ", ".join(s.get("unavailable", [])) or "none"
            cards.append(
                f"<section id='{anchor}'><h3>{e(r['target'])} · {e(s['signal_id'])} · "
                f"<span class=tag style='background:{col}'>{e(lab)}</span></h3>"
                f"<p><b>Period</b> {_fmt(s['period'], 7)} d · <b>depth</b> {_fmt(s.get('depth_ppm'))} ppm · "
                f"<b>SNR</b> {_fmt(s.get('snr'), 3)} · <b>SDE</b> {_fmt(s.get('sde'), 3)} · "
                f"<b>implied radius</b> {_fmt(s.get('radius_earth'), 3)} R⊕ "
                f"{'(solar values assumed)' if s.get('star_assumed') else ''}</p>"
                f"<p><b>Failed tests:</b> {e(fails)}<br><b>Catalogues not checked:</b> {e(unavailable)}</p>"
                f"{'<ul>' + notes + '</ul>' if notes else ''}"
                f"{_img(s.get('plot'))}</section>")
    summary = " · ".join(f"<b>{n}</b> {e(LABELS.get(k, (k,))[0].lower())}" for k, n in
                         sorted(counts.items(), key=lambda kv: -kv[1]))
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)}</title>
<style>
:root{{--fg:#1b1b1b;--bg:#fff;--mut:#666;--line:#e3e3e3}}
@media (prefers-color-scheme:dark){{:root{{--fg:#e8e8e8;--bg:#161616;--mut:#aaa;--line:#333}}}}
body{{font:15px/1.5 system-ui,sans-serif;color:var(--fg);background:var(--bg);max-width:1100px;margin:auto;padding:16px}}
table{{border-collapse:collapse;width:100%;font-size:14px}} td,th{{border-bottom:1px solid var(--line);padding:6px;text-align:left}}
.tag{{color:#fff;border-radius:4px;padding:1px 6px;font-size:13px;white-space:nowrap}}
.note{{border-left:4px solid #8a6d00;padding:6px 12px;color:var(--mut)}}
img{{max-width:100%;border:1px solid var(--line);background:#fff}} section{{margin:28px 0}}
.wrap{{overflow-x:auto}} small{{color:var(--mut)}}
</style></head><body>
<h1>{e(title)}</h1>
<p class=note>{e(DISCLAIMER)}</p>
<p>{summary}</p>
<p><small>Run {e(str(meta.get('run_id')))} · started {e(str(meta.get('started_utc')))} ·
search backend {e(str(meta.get('backend', '–')))} · full records in <code>candidates/</code>,
every tool call in <code>events.jsonl</code></small></p>
<div class=wrap><table><tr><th>Target</th><th>Signal</th><th>Period (d)</th><th>Depth (ppm)</th>
<th>SNR</th><th>SDE</th><th>Vetting</th><th>In catalogues</th><th>Result</th></tr>
{''.join(rows)}</table></div>
{''.join(cards)}
</body></html>"""
    html_path = run_dir / "report.html"
    html_path.write_text(page)
    (run_dir / "summary.json").write_text(json.dumps({"title": title, "counts": counts,
                                                      "results": results}, indent=2, default=str))
    return html_path, md_path
