# Working in this repo with Claude Code

## Using the tools as an agent
`.mcp.json` starts `planet-agent mcp`, which gives you 17 tools (fetch_light_curve, detrend,
search_transits, fold_at_period, vet_signal, crossmatch_signal, centroid_test, injection_test,
plot_signal, preregister_transits, report_candidate, target_status, load_local_light_curve,
and for finding new data: list_candidates, list_new_sectors, check_new_data, propose_targets).
Every call is logged under `$PLANET_AGENT_HOME/runs/<time>-mcp-session/`.

Rules when hunting:
- Order per target: fetch → detrend → search → for each signal above threshold: vet,
  cross-match, plot (look at it) → report_candidate.
- Never call a signal a discovery or a confirmed planet. `new_candidate` is the strongest label,
  and the tool refuses it unless vetting passed and the core catalogues were checked.
- Every number you state must come from a tool result. Check with
  `planet-agent audit <run_dir> --text your_report.md`.

## Taking over or testing on the cluster
Follow `docs/HANDOFF.md`.

## Developing
- Install: `pip install -e ".[all]"`; tests: `pytest -q` (synthetic data, no network).
- Source is in `src/planet_agent/`; `tools.py` is the single place tools are defined
  (`TOOL_SPECS` + `Workspace.tool_*`). The agent, the MCP server and the pipeline all call
  `Workspace.call`, so add new tools there and in `mcp_server.py`.
- Never hard-code API keys; the agent reads `ANTHROPIC_API_KEY` from the environment.
- Commits are authored by the user. Never add AI co-author credit (`Co-Authored-By` trailers or
  "Generated with" lines) to commits or pull requests in this repository.
