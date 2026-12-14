"""A Claude tool-use agent that hunts for transiting planets with the tools in tools.py.

The loop is written out by hand (no framework) so every request, response, tool
call and token count lands in the run's event log. The API key is read from the
ANTHROPIC_API_KEY environment variable by the SDK and is never written anywhere.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Callable

from .config import DEFAULT_MODEL, SearchConfig
from .data import LightCurveData
from .grounding import audit_text
from .provenance import RunLog, read_events, to_jsonable, utcnow
from .report import write_run_report
from .tools import CLASSIFICATIONS, TOOL_SPECS, Workspace

SYSTEM_PROMPT = """You are a careful exoplanet scientist searching TESS/Kepler light curves for \
transiting planets. You work only through the tools you are given; you cannot see data any other way.

How to work
- For each target: fetch_light_curve, detrend, search_transits. For every signal above the \
detection threshold: vet_signal, crossmatch_signal and plot_signal (look at the plot), then \
report_candidate. Use fold_at_period, injection_test, centroid_test or a different detrending \
window when they would settle a doubt (for example fold at twice the period when odd/even \
depths differ, or test sensitivity before calling a star quiet).
- Classify each signal with one of: """ + ", ".join(CLASSIFICATIONS) + """.
- 'new_candidate' means only: passed automated vetting AND every core catalogue was checked \
with no match. It is never a 'discovered' or 'confirmed' planet. If any catalogue was \
unavailable, the most you can say is 'inconclusive'.

Finding new data (when the task asks for it)
- list_candidates shows signals from earlier runs. list_new_sectors shows TESS sectors released since. check_new_data folds only data never used before at the predicted times: a dip there is an independent consistency check, still not a confirmation (blends are not excluded). 'expected_dip_not_seen' is an important negative result; report it.
- propose_targets writes a list of stars never searched. It does not start a search; say how large it is and leave submitting the GPU job to a person.

Honesty rules (these matter more than finding something)
- Every number you write must come from a tool result. Do not estimate, round aggressively or \
invent numbers; the run is audited automatically and invented numbers are flagged.
- Report negative and ambiguous results plainly. A false positive correctly rejected is a success.
- Never claim a discovery, confirmation or validation. Say what follow-up would be needed.
- If a tool fails, say so and what it means for your conclusion; do not work around a missing \
check by assuming its result.

Final answer
When you are done, reply (with no tool call) with a short Markdown report: one line per signal \
(target, signal id, period, depth, classification, the key evidence), then any limitations. \
Keep it under 400 words."""


BLIND_NOTE = ("\n\nThis is a blind benchmark run: catalogue cross-matching is switched off. "
              "Judge each signal from the data alone. Use 'new_candidate' for a signal you would "
              "promote for follow-up, and a false_alarm/astrophysical_false_positive/inconclusive "
              "class otherwise.")


def _tool_defs(blind: bool = False) -> list[dict]:
    return [{"name": n, "description": s["description"], "input_schema": s["input_schema"]}
            for n, s in TOOL_SPECS.items() if not (blind and n in BLIND_HIDDEN)]


# Blind benchmarks judge signals from the data alone: no catalogues, no earlier runs' labels.
BLIND_HIDDEN = {"crossmatch_signal", "list_candidates", "list_new_sectors", "check_new_data",
                "propose_targets"}


def _tool_result_content(result: dict, max_chars: int = 20000) -> list[dict]:
    img = result.pop("_image_path", None)
    txt = json.dumps(result, default=str)
    if len(txt) > max_chars:
        txt = txt[:max_chars] + f'... [truncated {len(txt) - max_chars} chars]'
    content: list[dict] = [{"type": "text", "text": txt}]
    if img and Path(img).exists():
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.b64encode(Path(img).read_bytes()).decode()}})
    return content


def _dump(block) -> dict:
    if hasattr(block, "model_dump"):
        return block.model_dump(exclude_none=True)
    return dict(block) if isinstance(block, dict) else {"repr": repr(block)}


class _Caller:
    """Calls the Messages API with streaming, server-side refusal fallback and prompt caching.

    If the account or SDK rejects the beta fallback parameter, it retries once without it.
    """

    def __init__(self, client, model: str, effort: str, max_tokens: int):
        self.client, self.model, self.effort, self.max_tokens = client, model, effort, max_tokens
        self.use_fallbacks = True

    def __call__(self, system: str, tools: list[dict], messages: list):
        kw = dict(model=self.model, max_tokens=self.max_tokens, system=system, tools=tools,
                  messages=messages, thinking={"type": "adaptive"},
                  output_config={"effort": self.effort}, cache_control={"type": "ephemeral"})
        if self.use_fallbacks:
            kw.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        try:
            with self.client.beta.messages.stream(**kw) as stream:
                return stream.get_final_message()
        except Exception as e:
            status = getattr(e, "status_code", None)
            if self.use_fallbacks and status == 400 and "fallback" in str(e).lower():
                self.use_fallbacks = False
                return self(system, tools, messages)
            raise


def make_client():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is not set. Export it first:  export ANTHROPIC_API_KEY=...")
    import anthropic
    return anthropic.Anthropic()


def run_agent(task: str, cfg: SearchConfig, model: str = DEFAULT_MODEL, effort: str = "high",
              max_turns: int = 60, max_tokens: int = 32000, client=None,
              progress: Callable[[str], None] | None = None,
              synthetic: dict[str, LightCurveData] | None = None, name: str = "agent",
              blind: bool = False) -> dict:
    progress = progress or (lambda m: None)
    client = client or make_client()
    log = RunLog(cfg.runs_dir, name, config=cfg.as_dict(),
                 extra={"mode": "agent", "model": model, "effort": effort, "max_turns": max_turns,
                        "system_prompt": SYSTEM_PROMPT, "blind": blind})
    ws = Workspace(cfg, log, progress=progress, synthetic=synthetic, blind=blind)
    call = _Caller(client, model, effort, max_tokens)
    tools = _tool_defs(blind)
    system = SYSTEM_PROMPT + (BLIND_NOTE if blind else "")
    messages: list = [{"role": "user", "content": task}]
    log.event("user_prompt", prompt=task)
    usage_total: dict[str, int] = {}
    final_text, stop, n_tool_calls = "", "max_turns", 0

    for turn in range(1, max_turns + 1):
        progress(f"agent turn {turn}: thinking")
        resp = call(system, tools, messages)
        u = _dump(resp.usage) if getattr(resp, "usage", None) is not None else {}
        for k, v in u.items():
            if isinstance(v, int):
                usage_total[k] = usage_total.get(k, 0) + v
        blocks = [_dump(b) for b in resp.content]
        log.event("model_response", turn=turn, stop_reason=resp.stop_reason, usage=u,
                  model=getattr(resp, "model", model),
                  text=[b.get("text") for b in blocks if b.get("type") == "text"],
                  tool_uses=[{"name": b.get("name"), "input": b.get("input")}
                             for b in blocks if b.get("type") == "tool_use"])
        for b in blocks:
            if b.get("type") == "text" and b.get("text", "").strip():
                progress("agent: " + b["text"].strip().splitlines()[0][:160])

        if resp.stop_reason == "refusal":
            stop = "refusal"
            final_text = "The model declined to continue this request."
            break
        if resp.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": resp.content})
            continue
        if resp.stop_reason == "max_tokens":
            kept = [b for b in resp.content if getattr(b, "type", None) in ("text", "thinking")]
            if kept:
                messages.append({"role": "assistant", "content": kept})
                messages.append({"role": "user", "content": "Your last reply was cut off. Continue, "
                                 "keeping each reply shorter."})
            continue
        if resp.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in resp.content:
                if getattr(b, "type", None) != "tool_use":
                    continue
                n_tool_calls += 1
                progress(f"agent -> {b.name}({', '.join(f'{k}={v}' for k, v in b.input.items())})")
                r = ws.call(b.name, dict(b.input), caller="agent")
                results.append({"type": "tool_result", "tool_use_id": b.id,
                                "content": _tool_result_content(dict(r)),
                                "is_error": not r.get("ok", False)})
            messages.append({"role": "user", "content": results})
            continue
        # end_turn (or anything else): the text is the final report
        final_text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
        stop = resp.stop_reason or "end_turn"
        break

    (log.dir / "agent_report.md").write_text(final_text + "\n")
    audit = audit_text(final_text, read_events(log.dir))
    log.write_json("grounding_audit.json", audit)
    log.event("grounding_audit", **audit)

    from .pipeline import summarize_signal
    results = []
    for tname, st in ws.targets.items():
        rows = [summarize_signal(ws, tname, sid, rec["classification"]) for sid, rec in st.reports.items()]
        results.append({"target": tname, "signals_reported": rows,
                        "status": "searched" if rows else "no_report_from_agent"})
    html_path, _ = write_run_report(log.dir, results, f"Agent run: {task[:80]}",
                                    {"run_id": log.run_id, "started_utc": utcnow(), "backend": cfg.backend})
    summary = {"run_dir": str(log.dir), "stop_reason": stop, "turns": turn, "tool_calls": n_tool_calls,
               "usage": usage_total, "report_html": str(html_path),
               "agent_report": str(log.dir / "agent_report.md"), "grounding_audit": audit,
               "final_text": final_text}
    log.write_json("agent_summary.json", summary)
    log.close("finished" if stop == "end_turn" else stop, usage=usage_total, tool_calls=n_tool_calls)
    return to_jsonable(summary)
