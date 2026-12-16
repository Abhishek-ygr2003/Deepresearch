"""`dr serve` API-only mode and webhook notifications."""

import time

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dr import __version__, cli
from dr.config import Config
from dr.init_cmd import build_config, write_config
from dr.web import create_app, notify_webhooks


def _config_file(tmp_path, extra=""):
    path = tmp_path / "run.yaml"
    path.write_text(
        "run:\n  question: default question for tests\n  project: default\n"
        "paths:\n  data_dir: data\n" + extra,
        encoding="utf-8",
    )
    return path


def test_api_only_mode_serves_json_without_mounting_ui(tmp_path):
    app = create_app(tmp_path / "data", _config_file(tmp_path), api_only=True)
    with TestClient(app) as client:
        assert client.get("/").json() == {
            "service": "deepresearch",
            "api": "/docs",
            "webhooks": "/api/webhooks/test",
        }
        assert client.get("/assets/app.js").status_code == 404
        assert "Research workspace" not in client.get("/").text
        health = client.get("/api/health")
        assert health.status_code == 200
        assert "endpoint" in health.json()
        assert health.json()["lm_studio"] == health.json()["endpoint"]
        schema = client.get("/openapi.json").json()
        assert schema["info"]["version"] == __version__
        assert "/api/runs" in schema["paths"]
        assert "/api/runs/{run_id}" in schema["paths"]
        assert "/api/runs/{run_id}/report" in schema["paths"]
        assert "/api/webhooks/test" in schema["paths"]


def test_ui_mode_still_serves_dashboard(tmp_path):
    app = create_app(tmp_path / "data", _config_file(tmp_path))
    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "Research workspace" in home.text
        assert client.get("/assets/app.js").status_code == 200
        # The unhashed shell must revalidate, and asset URLs carry the package version.
        assert "__DR_VERSION__" not in home.text
        assert f"app.js?v={__version__}" in home.text
        assert f"app.css?v={__version__}" in home.text
        assert home.headers["cache-control"] == "no-cache"
        assert client.get("/assets/app.js").headers["cache-control"] == "no-cache"


def test_api_run_finishes_and_delivers_webhook_event(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    delivered = []

    def fake_execute(cfg, paths, run_id, store, log):
        store.add_event(run_id, "phase_finished", "test run completed", phase="p6")
        store.set_run(run_id, status="done", phase="done")
        return {"status": "done"}

    def fake_notify(urls, payload, *, allow_private=False):
        delivered.append((list(urls), payload, allow_private))
        return [(url, True, "http 200") for url in urls]

    monkeypatch.setattr("dr.web.execute", fake_execute)
    monkeypatch.setattr("dr.web.notify_webhooks", fake_notify)
    cfg_path = _config_file(tmp_path, "webhooks:\n  urls:\n    - https://hooks.example.invalid/run\n")
    app = create_app(data_dir, cfg_path, api_only=True)
    with TestClient(app) as client:
        response = client.post(
            "/api/runs",
            json={"question": "How does local research work?", "project": "demo"},
        )
        assert response.status_code == 202
        run_id = response.json()["run_id"]
        deadline = time.monotonic() + 2
        status = {}
        while time.monotonic() < deadline:
            status = client.get(f"/api/runs/{run_id}").json()
            if status["status"] == "done":
                break
            time.sleep(0.02)
        assert status["status"] == "done"
        assert delivered
        urls, payload, _ = delivered[0]
        assert urls == ["https://hooks.example.invalid/run"]
        assert payload["event"] == "run.finished"
        assert payload["run_id"] == run_id
        assert payload["project"] == "demo"
        assert payload["status"] == "done"
        events = client.get(f"/api/runs/{run_id}/events").json()
        assert any(event["kind"] == "webhook_delivered" for event in events)

        assert client.post("/api/webhooks/test").json() == {
            "delivered": 1,
            "results": [{"url": "https://hooks.example.invalid/run", "ok": True,
                         "detail": "http 200"}],
        }
        assert delivered[-1][1]["event"] == "webhook.test"


def test_webhook_test_endpoint_without_urls_is_noop(tmp_path):
    app = create_app(tmp_path / "data", _config_file(tmp_path), api_only=True)
    with TestClient(app) as client:
        assert client.post("/api/webhooks/test").json() == {"delivered": 0, "results": []}


def test_notify_webhooks_handles_success_and_failure(monkeypatch):
    class Response:
        status_code = 204

    calls = []

    def fake_post(url, json, timeout):
        calls.append((url, json, timeout))
        if "fail" in url:
            raise httpx.ConnectError("refused")
        return Response()

    monkeypatch.setattr(httpx, "post", fake_post)
    payload = {"event": "webhook.test"}
    results = notify_webhooks(
        ["http://ok.test/hook", "http://fail.test/hook"], payload, allow_private=True
    )
    assert results[0] == ("http://ok.test/hook", True, "http 204")
    assert results[1][0] == "http://fail.test/hook"
    assert results[1][1] is False
    assert "ConnectError" in results[1][2]
    assert calls[0][1] == payload
    assert calls[0][2] == 5.0


@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest/meta-data/",
    "http://127.0.0.1:8765/hook",
    "http://localhost/hook",
])
def test_notify_webhooks_blocks_private_targets_before_any_network_call(url, monkeypatch):
    calls = []

    def fail_post(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("httpx.post must not be called for a blocked webhook")

    monkeypatch.setattr(httpx, "post", fail_post)
    results = notify_webhooks([url], {"event": "webhook.test"})
    assert results[0][0] == url
    assert results[0][1] is False
    assert results[0][2].startswith("blocked:")
    assert calls == []


@pytest.mark.parametrize("url", [
    "not-a-url",
    "ftp://example.com/hook",
    "http://user:pass@example.com/hook",
])
def test_webhook_urls_are_validated(url):
    with pytest.raises(ValidationError):
        Config.model_validate({"webhooks": {"urls": [url]}})


def test_cli_serve_invokes_uvicorn_with_api_only_app(tmp_path, monkeypatch, capsys):
    import uvicorn

    cfg_path = tmp_path / "run.yaml"
    write_config(cfg_path, build_config())
    captured = {}

    def fake_run(app, **kwargs):
        captured["app"] = app
        captured["kwargs"] = kwargs

    monkeypatch.setattr(uvicorn, "run", fake_run)
    code = cli.main(["serve", "-c", str(cfg_path), "--host", "127.0.0.1",
                     "--port", "9876", "--api-only"])
    assert code == 0
    assert captured["kwargs"]["host"] == "127.0.0.1"
    assert captured["kwargs"]["port"] == 9876
    assert any(getattr(route, "path", "") == "/api/runs" for route in captured["app"].routes)
    assert not any(getattr(route, "path", "") == "/assets" for route in captured["app"].routes)
    assert "DeepResearch API" in capsys.readouterr().out
