"""MCP server exposing the same tools to Claude Code (or any MCP client).

Claude Code then becomes the agent: it calls these tools, and every call is
written to the same kind of run log as the built-in agent. Start with
``planet-agent mcp`` (see .mcp.json in the repo root).
"""

from __future__ import annotations

import json
import os

from .config import SearchConfig
from .provenance import RunLog
from .tools import CLASSIFICATIONS, TOOL_SPECS, Workspace

INSTRUCTIONS = (
    "Tools for finding transiting exoplanets in TESS/Kepler light curves. Typical order per target: "
    "fetch_light_curve -> detrend -> search_transits -> vet_signal / crossmatch_signal / plot_signal "
    "for each signal -> report_candidate. A 'new_candidate' is never a confirmed planet, and "
    "report_candidate refuses it unless vetting passed and every core catalogue was checked. "
    "Every number you state should come from a tool result; the run log is audited "
    "('planet-agent audit <run_dir>'). Classifications: " + ", ".join(CLASSIFICATIONS) + ".")


def build_server(cfg: SearchConfig | None = None):
    from mcp.server.mcpserver import Image, MCPServer

    cfg = cfg or SearchConfig(offline=os.environ.get("PLANET_AGENT_OFFLINE") == "1")
    log = RunLog(cfg.runs_dir, "mcp-session", config=cfg.as_dict(), extra={"mode": "mcp"})
    ws = Workspace(cfg, log)
    mcp = MCPServer(name="planet-agent", instructions=INSTRUCTIONS + f" Run log: {log.dir}")

    def run(name: str, **kw):
        args = {k: v for k, v in kw.items() if v is not None}
        r = ws.call(name, args, caller="mcp")
        r.pop("_image_path", None)
        return json.dumps(r, default=str)

    def d(name):
        return TOOL_SPECS[name]["description"]

    @mcp.tool(description=d("fetch_light_curve"))
    def fetch_light_curve(target: str, sectors: list[int] | None = None, author: str | None = None,
                          exptime: int | None = None, mission: str | None = None) -> str:
        return run("fetch_light_curve", target=target, sectors=sectors, author=author,
                   exptime=exptime, mission=mission)

    @mcp.tool(description=d("load_local_light_curve"))
    def load_local_light_curve(path: str, target: str | None = None) -> str:
        return run("load_local_light_curve", path=path, target=target)

    @mcp.tool(description=d("detrend"))
    def detrend(target: str, window_days: float | None = None, method: str | None = None) -> str:
        return run("detrend", target=target, window_days=window_days, method=method)

    @mcp.tool(description=d("search_transits"))
    def search_transits(target: str, min_period: float | None = None, max_period: float | None = None,
                        method: str | None = None, max_signals: int | None = None,
                        durations_hours: list[float] | None = None) -> str:
        return run("search_transits", target=target, min_period=min_period, max_period=max_period,
                   method=method, max_signals=max_signals, durations_hours=durations_hours)

    @mcp.tool(description=d("fold_at_period"))
    def fold_at_period(target: str, period: float, t0: float | None = None,
                       duration_hours: float | None = None) -> str:
        return run("fold_at_period", target=target, period=period, t0=t0, duration_hours=duration_hours)

    @mcp.tool(description=d("vet_signal"))
    def vet_signal(target: str, signal_id: str) -> str:
        return run("vet_signal", target=target, signal_id=signal_id)

    @mcp.tool(description=d("crossmatch_signal"))
    def crossmatch_signal(target: str, signal_id: str) -> str:
        return run("crossmatch_signal", target=target, signal_id=signal_id)

    @mcp.tool(description=d("centroid_test"))
    def centroid_test(target: str, signal_id: str) -> str:
        return run("centroid_test", target=target, signal_id=signal_id)

    @mcp.tool(description=d("injection_test"))
    def injection_test(target: str, period: float, depth_ppm: float, duration_hours: float = 2.0,
                       n_trials: int = 5) -> str:
        return run("injection_test", target=target, period=period, depth_ppm=depth_ppm,
                   duration_hours=duration_hours, n_trials=n_trials)

    @mcp.tool(description=d("plot_signal"))
    def plot_signal(target: str, signal_id: str):
        r = ws.call("plot_signal", {"target": target, "signal_id": signal_id}, caller="mcp")
        path = r.pop("_image_path", None)
        if r.get("ok") and path:
            return [json.dumps(r, default=str), Image(path=path)]
        return json.dumps(r, default=str)

    @mcp.tool(description=d("preregister_transits"))
    def preregister_transits(target: str, signal_id: str, start_btjd: float, end_btjd: float) -> str:
        return run("preregister_transits", target=target, signal_id=signal_id,
                   start_btjd=start_btjd, end_btjd=end_btjd)

    @mcp.tool(description=d("report_candidate"))
    def report_candidate(target: str, signal_id: str, classification: str, summary: str) -> str:
        return run("report_candidate", target=target, signal_id=signal_id,
                   classification=classification, summary=summary)

    @mcp.tool(description=d("target_status"))
    def target_status(target: str) -> str:
        return run("target_status", target=target)

    @mcp.tool(description=d("list_candidates"))
    def list_candidates(classes: list[str] | None = None) -> str:
        return run("list_candidates", classes=classes)

    @mcp.tool(description=d("list_new_sectors"))
    def list_new_sectors(target: str, used_sectors: list[int] | None = None) -> str:
        return run("list_new_sectors", target=target, used_sectors=used_sectors)

    @mcp.tool(description=d("check_new_data"))
    def check_new_data(target: str, period: float, t0: float, duration_hours: float,
                       used_sectors: list[int], depth_ppm: float | None = None) -> str:
        return run("check_new_data", target=target, period=period, t0=t0, duration_hours=duration_hours,
                   used_sectors=used_sectors, depth_ppm=depth_ppm)

    @mcp.tool(description=d("propose_targets"))
    def propose_targets(kind: str, n: int) -> str:
        return run("propose_targets", kind=kind, n=n)

    return mcp, ws


def main() -> None:
    mcp, _ = build_server()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
