import json
from types import SimpleNamespace as NS

from planet_agent.agent import run_agent
from planet_agent.grounding import audit_text
from planet_agent.provenance import RunLog, read_events, sha256_file
from planet_agent.tools import Workspace


def _ws(cfg, lcs, blind=False):
    log = RunLog(cfg.runs_dir, "test", config=cfg.as_dict())
    return Workspace(cfg, log, synthetic={lc.target: lc for lc in lcs}, blind=blind), log


def test_tool_chain_and_report_gate(cfg, planet_lc):
    ws, log = _ws(cfg, [planet_lc])
    assert ws.call("fetch_light_curve", {"target": "SYN-P"})["ok"]
    assert ws.call("detrend", {"target": "SYN-P"})["ok"]
    r = ws.call("search_transits", {"target": "SYN-P"})
    assert r["ok"] and r["signals"][0]["above_threshold"]
    # reporting before vetting and cross-match is refused
    r = ws.call("report_candidate", {"target": "SYN-P", "signal_id": "s1",
                                     "classification": "new_candidate", "summary": "x"})
    assert not r["ok"] and "vet_signal has not been run" in r["error"]
    assert ws.call("vet_signal", {"target": "SYN-P", "signal_id": "s1"})["ok"]
    x = ws.call("crossmatch_signal", {"target": "SYN-P", "signal_id": "s1"})
    assert x["ok"] and x["is_known"] is None           # synthetic: nothing real can be checked
    # so 'new_candidate' is refused even though vetting passed
    r = ws.call("report_candidate", {"target": "SYN-P", "signal_id": "s1",
                                     "classification": "new_candidate", "summary": "x"})
    assert not r["ok"] and "did not establish" in r["error"]
    r = ws.call("report_candidate", {"target": "SYN-P", "signal_id": "s1",
                                     "classification": "inconclusive", "summary": "x"})
    assert r["ok"]
    rec = json.loads(open(r["report_file"]).read())
    assert "not a confirmed" in rec["status_statement"]
    kinds = [e["kind"] for e in read_events(log.dir)]
    assert kinds.count("tool_call") == kinds.count("tool_result") >= 7


def test_blind_mode_disables_crossmatch(cfg, planet_lc):
    ws, _ = _ws(cfg, [planet_lc], blind=True)
    for t in ("fetch_light_curve", "detrend", "search_transits"):
        ws.call(t, {"target": "SYN-P"})
    assert not ws.call("crossmatch_signal", {"target": "SYN-P", "signal_id": "s1"})["ok"]
    ws.call("vet_signal", {"target": "SYN-P", "signal_id": "s1"})
    assert ws.call("report_candidate", {"target": "SYN-P", "signal_id": "s1",
                                        "classification": "new_candidate", "summary": "x"})["ok"]


def test_preregistration_is_hashed(cfg, planet_lc):
    ws, log = _ws(cfg, [planet_lc])
    for t in ("fetch_light_curve", "detrend", "search_transits"):
        ws.call(t, {"target": "SYN-P"})
    r = ws.call("preregister_transits", {"target": "SYN-P", "signal_id": "s1",
                                         "start_btjd": 2100, "end_btjd": 2120})
    assert r["ok"] and r["n_predicted"] >= 8
    csv_path = log.dir / "preregistration" / r["predictions_file"]
    assert sha256_file(csv_path) == r["predictions_sha256"]


def test_grounding_flags_invented_numbers():
    events = [{"kind": "tool_result", "result": {"period": 2.370412, "depth": 0.00201, "snr": 31.7}},
              {"kind": "tool_call", "args": {"target": "TIC 123456"}}]
    ok = audit_text("TIC 123456 shows P = 2.3704 d, depth 2010 ppm, SNR 31.7, 3 transits.", events)
    assert ok["passed"], ok
    bad = audit_text("TIC 999999 has P = 5.4321 d with SNR 88.", events)
    assert not bad["passed"]
    assert {u["value"] for u in bad["ungrounded"]} == {"5.4321", "88"}
    assert bad["tic_ids_not_queried"] == [999999]


# ---------------------------------------------------------------- agent loop with a scripted client

class _Block(NS):
    def model_dump(self, exclude_none=True):
        return {k: v for k, v in vars(self).items() if not (exclude_none and v is None)}


class FakeClient:
    """Replays a fixed script of model turns; records what the loop sent."""

    def __init__(self, script):
        self.script, self.requests = list(script), []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        self.requests.append(dict(kw, messages=list(kw["messages"])))  # snapshot
        content, stop = self.script.pop(0)
        msg = NS(content=content, stop_reason=stop, model=kw["model"],
                 usage=_Block(input_tokens=100, output_tokens=20))

        class _S:
            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def get_final_message(s):
                return msg
        return _S()


def _tool(i, name, **inp):
    return _Block(type="tool_use", id=f"tu{i}", name=name, input=inp)


def test_agent_loop_with_fake_client(cfg, planet_lc):
    T = "SYN-P"
    script = [
        ([_Block(type="text", text="Fetching."), _tool(1, "fetch_light_curve", target=T)], "tool_use"),
        ([_tool(2, "detrend", target=T)], "tool_use"),
        ([_tool(3, "search_transits", target=T)], "tool_use"),
        ([_tool(4, "vet_signal", target=T, signal_id="s1"),
          _tool(5, "crossmatch_signal", target=T, signal_id="s1")], "tool_use"),
        ([_tool(6, "report_candidate", target=T, signal_id="s1", classification="new_candidate",
                summary="looks good")], "tool_use"),                       # must be refused
        ([_tool(7, "report_candidate", target=T, signal_id="s1", classification="inconclusive",
                summary="catalogues unavailable")], "tool_use"),
        ([_Block(type="text", text="SYN-P s1: inconclusive; period 2.37 d. Invented SNR 98765.4.")], "end_turn"),
    ]
    fc = FakeClient(script)
    out = run_agent("Search SYN-P.", cfg, client=fc, synthetic={T: planet_lc}, max_turns=10)
    assert out["stop_reason"] == "end_turn" and out["tool_calls"] == 7
    # the refused report came back to the model as an error
    tr = [c for c in fc.requests[5]["messages"][-1]["content"] if c["type"] == "tool_result"]
    assert tr[0]["is_error"] and "report refused" in tr[0]["content"][0]["text"]
    # the request used the documented parameters
    req = fc.requests[0]
    assert req["thinking"] == {"type": "adaptive"} and req["model"] == cfg_model()
    # the invented number is caught by the audit
    assert "98765.4" in {u["value"] for u in out["grounding_audit"]["ungrounded"]}
    assert out["usage"]["input_tokens"] == 700


def cfg_model():
    from planet_agent.config import DEFAULT_MODEL
    return DEFAULT_MODEL


def test_agent_stops_on_refusal(cfg, planet_lc):
    fc = FakeClient([([], "refusal")])
    out = run_agent("x", cfg, client=fc, synthetic={"SYN-P": planet_lc})
    assert out["stop_reason"] == "refusal"


def test_cli_keeps_zero_valued_flags(tmp_path):
    """--exptime 0 (any cadence) used to be dropped because 0 == False."""
    from planet_agent.cli import _cfg
    c = _cfg(NS(home=str(tmp_path), exptime=0, author="TESS-SPOC", offline=False))
    assert c.exptime == 0 and c.author == "TESS-SPOC"
