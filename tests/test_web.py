"""The results browser reads run directories and exports one HTML file (no network)."""

import gzip
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from planet_agent import web


def _fake_run(root):
    run = root / "20261213T000000Z-test"
    (run / "candidates").mkdir(parents=True)
    (run / "artifacts").mkdir()
    png = run / "artifacts" / "TIC1_s1.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (run / "manifest.json").write_text(json.dumps({"run_id": run.name, "started_utc": "2026-12-13T00:00:00Z",
                                                   "config": {"search_method": "bls", "min_sde": 9.0}}))
    (run / "summary.json").write_text(json.dumps({"title": "test", "counts": {"known_planet_recovered": 1}, "results": [
        {"target": "TIC 1", "status": "searched", "signals_reported": [
            {"signal_id": "s1", "period": 6.27, "depth_ppm": 300.0, "snr": 40.0, "sde": 20.0,
             "classification": "known_planet_recovered", "known": "yes", "plot": str(png)}]},
        {"target": "TIC 2", "status": "error", "error": "no data", "signals_reported": []}]}))
    (run / "candidates" / "TIC1_s1.json").write_text(json.dumps({
        "target": "TIC 1", "signal_id": "s1", "summary": "ok",
        "vetting": {"verdict": "passes_automated_vetting",
                    "checks": [{"test": "snr", "value": 40, "threshold": 7.1, "passed": True}]},
        "crossmatch": {"is_known": True}, "next_steps": ["none"]}))
    return run


def test_load_and_export(tmp_path):
    run = _fake_run(tmp_path / "runs")
    data = web.load_all(tmp_path / "runs")
    assert len(data["runs"]) == 1
    sig = data["runs"][0]["signals"][0]
    assert sig["plot"] == "artifacts/TIC1_s1.png"
    assert sig["record"]["vetting"]["checks"][0]["passed"] is True
    assert data["runs"][0]["targets"][1]["status"] == "error"
    out = web.export(tmp_path / "runs", tmp_path / "site.html")
    html = out.read_text()
    assert "/*__EMBEDDED_DATA__*/null" not in html
    assert "data:image/png;base64," in html and run.name in html


def test_server_only_serves_inside_runs(tmp_path):
    _fake_run(tmp_path / "runs")
    (tmp_path / "secret.txt").write_text("x")
    handler = type("H", (web._Handler,), {"runs_dir": tmp_path / "runs"})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert b"Transit" in urllib.request.urlopen(base + "/").read()
        d = json.loads(urllib.request.urlopen(base + "/api/data").read())
        sig = d["runs"][0]["signals"][0]
        assert sig["period"] == 6.27
        assert "record" not in sig and sig["has_record"] is True     # detail is fetched on demand
        rec = json.loads(urllib.request.urlopen(
            base + "/api/record?run=20261213T000000Z-test&target=TIC%201&signal=s1").read())
        assert rec["vetting"]["checks"][0]["passed"] is True
        for bad in ("/api/record?run=..&target=TIC%201&signal=s1",
                    "/api/record?run=20261213T000000Z-test&target=TIC%201&signal=nope"):
            try:
                urllib.request.urlopen(base + bad)
                raise AssertionError("served a record that should not exist")
            except urllib.error.HTTPError as e:
                assert e.code == 404
        req = urllib.request.Request(base + "/api/data", headers={"Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req) as r:
            body = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
        assert json.loads(body)["runs"][0]["id"] == "20261213T000000Z-test"
        png = urllib.request.urlopen(base + "/file/20261213T000000Z-test/artifacts/TIC1_s1.png").read()
        assert png.startswith(b"\x89PNG")
        for bad in ("/file/../secret.txt", "/file/%2e%2e/secret.txt"):
            try:
                urllib.request.urlopen(base + bad)
                raise AssertionError("served a file outside the runs directory")
            except urllib.error.HTTPError as e:
                assert e.code == 404
    finally:
        srv.shutdown()


def test_cache_rereads_changed_runs(tmp_path):
    run = _fake_run(tmp_path / "runs")
    cache = web.RunCache(tmp_path / "runs")
    first = cache.data()["runs"][0]
    assert first["signals"][0]["has_record"] is True and "record" not in first["signals"][0]
    assert cache.data()["runs"][0] is first                       # unchanged: served from memory
    summ = json.loads((run / "summary.json").read_text())
    summ["title"] = "changed"
    (run / "summary.json").write_text(json.dumps(summ) + " ")      # size changes too
    assert cache.data()["runs"][0]["title"] == "changed"
    import shutil
    shutil.rmtree(run)
    assert cache.data()["runs"] == []
