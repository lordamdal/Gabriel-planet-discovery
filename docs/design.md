# Design notes for the paper

## 1. What is new here

The survey in `related_work.md` shows that "an LLM agent helped find a planet candidate" is no
longer new on its own: individual hunters have used Claude Code and Codex to find candidates
(for example TIC 4206066), one public repo already uses hash-frozen pre-registration, and
ScienceClaw found that an LLM-agent pipeline only ties a strong fixed baseline on vetting
(AUROC 0.955 vs 0.951). The contribution therefore has to be methodological:

1. **An open, tool-restricted agent harness.** The agent sees data only through 17 typed tools
   (fetch, detrend, search, fold, vet, cross-match, centroid, injection test, plot,
   pre-register, report, status, and four for finding new data). The same tools are exposed to Claude Code over MCP and used
   by a fixed pipeline, so "agent vs pipeline" differs only in who decides.
2. **A blind, controlled comparison.** `benchmark labelled` runs both on the same labelled
   list of known planets and known false positives (TOI dispositions CP/KP vs FP) with
   cross-matching switched off, and reports planet recall and false-positive rejection.
   `benchmark injection` gives the sensitivity grid both share.
3. **Integrity by construction, not by instruction.**
   - `report_candidate` refuses `new_candidate` unless vetting passed and every core catalogue
     (confirmed planets, TOIs, CTOIs) was checked with no match. An unavailable catalogue can
     never be read as "no match".
   - Every tool call and model response is logged with timestamps and token use.
   - A grounding audit lists every number in the agent's final report that no tool produced.
   - Predicted transit times can be frozen with a SHA-256 before new sectors arrive, so later
     confirmation cannot be fitted after the fact.
4. **Reuse, not reinvention.** BLS (astropy), TLS, wotan and LEO-Vetter do the astronomy; the
   project adds orchestration, logging and evaluation.

## 2. Architecture

```
            ┌──────────── planet-agent CLI ─────────────┐
            │ hunt / batch        agent        mcp       │
            │   │                   │           │        │
            │ pipeline.py       agent.py   mcp_server.py │
            │   └───────┬───────────┴───────────┘        │
            │       tools.py  (Workspace: 17 tools,      │
            │                 argument checks, gates,    │
            │                 every call → events.jsonl) │
            └───────┬──────────┬──────────┬───────────────┘
        data.py  detrend.py  search.py/bls.py  vetting.py  crossmatch.py  centroid.py  plots.py
                         provenance.py (RunLog)   report.py   grounding.py   benchmark.py
```

- `agent.py` is a hand-written Claude tool-use loop (adaptive thinking, streaming, prompt
  caching, server-side refusal fallback when available). Plots are returned to the model as
  images, so it can look at the fold and odd/even panels the way a person would.
- `pipeline.py` applies a fixed rule (`classify`) to the same tool outputs.
- `Workspace.blind` turns off cross-matching for benchmarks.

## 3. Evaluation protocol (suggested for the paper)

1. **Sensitivity.** `planet-agent benchmark injection --n 10` on synthetic noise, and
   `injection_test` on real quiet stars. Report recovery vs period and depth.
2. **Known-planet recovery.** `planet-agent hunt --file targets/known_planets.csv`; every
   planet should come back as `known_planet_recovered`.
3. **Blind comparison.** `planet-agent benchmark build-list --n-planets 50 --n-fp 50`
   (the list, query and checksum are saved), then `benchmark labelled --mode pipeline` and
   `--mode agent`. Report recall, false-positive rejection, tool calls, tokens and grounding-audit
   failures. Run the agent several times to report variance.
4. **Search.** Run `batch` over stars with 2-minute data and no TOI. Report every
   `new_candidate` with its plots, vetting table, cross-match record and pre-registered
   predictions, and describe it as a candidate. Submit strong ones as CTOIs and request
   follow-up before calling any of them a planet.

## 4. User experience goals

- One install command, one `doctor`, one offline `demo` that proves the install works.
- Sensible defaults (SPOC 2-minute data, biweight 0.75-day window, SDE ≥ 9, SNR ≥ 7.1,
  3 transits), all overridable by flags and all recorded in the manifest.
- Clear progress lines with elapsed time; a results table at the end; one self-contained HTML
  report with every plot inline, readable on a phone and in dark mode.
- Offline-first cluster workflow (`prefetch` then `--offline`) because compute nodes often
  have no internet.
