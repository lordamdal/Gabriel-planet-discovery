"""The results browser reads run directories and exports one HTML file (no network)."""

import gzip
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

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


def test_data_sources_and_scout_section(tmp_path):
    run = _fake_run(tmp_path / "runs")
    ev = [
        {"seq": 1, "kind": "data_provenance", "target": "TIC 1", "files": [
            {"sector": 1, "author": "SPOC", "origin": "NASA/Ames", "data_release": 42,
             "procver": "spoc-5.0.15-20201021", "sha256": "ab" * 32, "cadence_s": 120.0},
            {"sector": 2, "author": "SPOC", "origin": "NASA/Ames", "data_release": 43},
            {"sector": 5, "error": "404"}]},
        {"seq": 2, "kind": "tool_result", "tool": "crossmatch_signal", "result": {"catalogs": {
            "toi": {"status": "checked", "source": "NASA Exoplanet Archive TOI table",
                    "retrieved_utc": "2026-12-13T00:00:00Z"},
            "ctoi": {"status": "unavailable", "source": "ExoFOP-TESS CTOI list"}}}},
    ]
    (run / "events.jsonl").write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    scout_dir = tmp_path / "scout"
    scout_dir.mkdir()
    (scout_dir / "latest_scout_sectors.json").write_text(json.dumps({
        "kind": "scout_sectors", "checked_utc": "2026-12-14T00:00:00Z",
        "results": [{"target": "TIC 1", "period": 6.27, "new_sectors": [90],
                     "check": {"status": "inconclusive", "timing_scan_depth": [1, 2]}}]}))
    data = web.RunCache(tmp_path / "runs").data()
    src = data["runs"][0]["sources"]
    p = src["products"][0]
    assert p["author"] == "SPOC" and p["n_files"] == 2 and p["sectors"] == [1, 2] and p["sha256"] == 1
    assert p["procver"] == ["spoc-5.0.15"] and p["cadence_s"] == [120]
    cats = {c["name"]: c for c in src["catalogs"]}
    assert cats["toi"]["checked"] == 1 and cats["ctoi"]["unavailable"] == 1
    assert data["scout"]["results"][0]["new_sectors"] == [90]
    assert "timing_scan_depth" not in data["scout"]["results"][0]["check"]
    assert web._sector_ranges([1, 2, 3, 5, 27, 28]) == "1-3, 5, 27-28"


def test_followup_records_images_and_export(tmp_path):
    _fake_run(tmp_path / "runs")
    fu = tmp_path / "followup"
    (fu / "img").mkdir(parents=True)
    (fu / "img" / "a.png").write_bytes(b"\x89PNG fake")
    (fu / "TIC2.json").write_text(json.dumps({"target": "TIC 2", "status": "dropped", "tests": []}))
    (fu / "TIC1.json").write_text(json.dumps({"target": "TIC 1", "status": "candidate", "tests": [
        {"name": "hold-out", "verdict": "pass", "image": "a.png", "scan": {"hours": [0], "ppm": [5]}}]}))
    (fu / "broken.json").write_text("{")
    (tmp_path / "secret.txt").write_text("no")
    data = web.RunCache(tmp_path / "runs").data()
    assert [r["target"] for r in data["followup"]] == ["TIC 1", "TIC 2"]  # candidates first

    handler = type("H", (web._Handler,), {"runs_dir": tmp_path / "runs"})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert urllib.request.urlopen(base + "/followup/a.png").read() == b"\x89PNG fake"
        for bad in ("/followup/../TIC1.json", "/followup/%2e%2e/%2e%2e/secret.txt", "/followup/nope.png"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(base + bad)
    finally:
        srv.shutdown()

    html = web.export(tmp_path / "runs", tmp_path / "out.html").read_text()
    assert "data:image/png;base64," in html and '"followup"' in html


def test_payload_is_cached_and_rebuilt_on_change(tmp_path):
    run = _fake_run(tmp_path / "runs")
    rc = web.RunCache(tmp_path / "runs", recheck_s=3600)
    a, ga = rc.payload()
    assert rc.payload()[0] is a                     # within recheck_s: no re-check at all
    assert gzip.decompress(ga) == a
    rc.recheck_s = 0
    assert rc.payload()[0] == a                     # re-checked, nothing changed
    (run / "summary.json").write_text((run / "summary.json").read_text().replace("TIC 1", "TIC 9"))
    import os
    os.utime(run / "summary.json", (1, 1))          # a different stamp, whatever the clock resolution
    assert b"TIC 9" in rc.payload()[0]
