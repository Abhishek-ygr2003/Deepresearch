import json
import time
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from dr.store import Store
from dr.projects import project_paths
from dr.web import create_app


def _config_file(tmp_path):
    path = tmp_path / "run.yaml"
    path.write_text(
        "run:\n  question: default question for tests\n  project: default\n"
        "paths:\n  data_dir: data\n",
        encoding="utf-8",
    )
    return path


def test_local_dashboard_and_empty_workspace(tmp_path):
    app = create_app(tmp_path / "data", _config_file(tmp_path))

    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "Research workspace" in page.text
        assert 'id="stop-all-button"' in page.text
        assert "data-delete-project" in client.get("/assets/app.js").text
        assert "data-delete-run" in client.get("/assets/app.js").text
        assert client.get("/api/projects").json() == []
        assert client.get("/api/runs").json() == []


def test_web_start_and_monitor_run_without_llm_calls(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"

    def fake_execute(cfg, paths, run_id, store, log):
        store.add_event(run_id, "phase_finished", "test run completed", phase="p6")
        store.set_run(run_id, status="done", phase="done")
        return {"status": "done"}

    monkeypatch.setattr("dr.web.execute", fake_execute)
    app = create_app(data_dir, _config_file(tmp_path))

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
        events = client.get(f"/api/runs/{run_id}/events").json()
        assert any(event["message"] == "test run completed" for event in events)


def test_resume_uses_current_model_assignments(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    config_path = tmp_path / "run.yaml"
    config_path.write_text(
        "run:\n  question: default question for tests\n  project: default\n"
        "models:\n  planner: groot-current\n  extractor: groot-current\n"
        "  writer: groot-current\n  verifier: groot-current\n"
        "  embedder: nomic-current\n"
        "paths:\n  data_dir: data\n",
        encoding="utf-8",
    )
    paths = project_paths(data_dir, "resume")
    store = Store(paths.db)
    saved_config = {
        "models": {
            "planner": "groot-old",
            "extractor": "mistral-old",
            "writer": "qwen-old",
            "verifier": "groot-old",
            "embedder": "nomic-old",
        }
    }
    run_id = store.new_run("resume", "Resume with current model config?", saved_config)
    store.set_run(run_id, status="stopped", phase="p4", stop_requested=1)
    store.close()
    observed = {}

    def fake_execute(cfg, paths, resumed_run_id, store, log):
        observed["models"] = cfg.models.model_dump()
        store.set_run(resumed_run_id, status="done", phase="done")
        return {"status": "done"}

    monkeypatch.setattr("dr.web.execute", fake_execute)
    app = create_app(data_dir, config_path)

    with TestClient(app) as client:
        response = client.post(f"/api/runs/{run_id}/resume")
        assert response.status_code == 202
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            status = client.get(f"/api/runs/{run_id}").json()
            if status["status"] == "done":
                break
            time.sleep(0.02)
        events = client.get(f"/api/runs/{run_id}/events").json()

    assert observed["models"]["planner"] == "groot-current"
    assert observed["models"]["extractor"] == "groot-current"
    assert observed["models"]["writer"] == "groot-current"
    assert observed["models"]["verifier"] == "groot-current"
    assert observed["models"]["embedder"] == "nomic-current"
    assert any(event["kind"] == "config_updated" for event in events)
    store = Store(paths.db)
    try:
        assert json.loads(store.run(run_id)["config_json"])["models"]["extractor"] == "groot-current"
    finally:
        store.close()


def test_running_run_budget_uses_latest_execution_clock(tmp_path):
    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "budget")
    store = Store(paths.db)
    run_id = store.new_run("budget", "A resumed run?", {})
    resumed_at = datetime.now(timezone.utc) - timedelta(minutes=3)
    store.set_run(
        run_id,
        status="running",
        manifest_json=json.dumps({
            "execution_started_at": resumed_at.isoformat(),
            "budget": {"elapsed_min": 45.7, "ratio": 1.015},
        }),
    )
    store.close()
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        status = client.get(f"/api/runs/{run_id}").json()

    assert 2.8 <= status["budget"]["elapsed_min"] <= 3.5
    assert status["budget"]["ratio"] < 0.1


def test_web_returns_claim_provenance(tmp_path):
    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "evidence")
    store = Store(paths.db)
    run_id = store.new_run("evidence", "A test question?", {})
    page_id, _ = store.upsert_page(
        "evidence", "https://example.com/report", "https://example.com/report",
        "example.com", 2, title="Example report",
    )
    store.set_page(page_id, sha="source-sha", fetched_at="2026-12-10T00:00:00+00:00")
    store.link_run_page(run_id, page_id, "fetched", rank=1)
    store.conn.execute(
        "INSERT INTO claims (project, run_id, subject, predicate, object, quote, source_page,"
        " evidence_id, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'verified', ?)",
        ("evidence", run_id, "A claim", "has", "evidence", "A direct quote", page_id,
         "EV-00001", store.now()),
    )
    store.conn.commit()
    store.close()
    run_dir = paths.run_dir(run_id)
    (run_dir / "graph.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
    (run_dir / "graph.graphml").write_text("<graphml></graphml>", encoding="utf-8")
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        sources = client.get(f"/api/runs/{run_id}/sources").json()
        claims = client.get(f"/api/runs/{run_id}/claims").json()
        graph = client.get(f"/api/runs/{run_id}/graph.svg")
        graphml = client.get(f"/api/runs/{run_id}/graph.graphml")

    assert sources[0]["sha"] == "source-sha"
    assert sources[0]["rank"] == 1
    assert claims[0]["evidence_id"] == "EV-00001"
    assert claims[0]["url"] == "https://example.com/report"
    assert graph.status_code == 200 and graph.headers["content-type"].startswith("image/svg+xml")
    assert graphml.status_code == 200


def test_web_exports_reports_as_pdf_docx_and_pptx(tmp_path):
    pytest.importorskip("docx")
    pytest.importorskip("pptx")
    pytest.importorskip("reportlab")
    from docx import Document
    from pptx import Presentation

    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "exports")
    store = Store(paths.db)
    run_id = store.new_run("exports", "A report with several output formats?", {})
    store.close()
    paths.run_dir(run_id).joinpath("report.md").write_text(
        "# Research report\n\n**Question:** Can storage scale?\n\n"
        "## Findings\n\nEvidence-backed finding [EV-00001].\n\n"
        "| Metric | Value |\n|---|---|\n| Capacity | 12 GWh |\n"
        "- Bullet finding.\n",
        encoding="utf-8",
    )
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        outputs = {
            file_format: client.get(f"/api/runs/{run_id}/export/{file_format}")
            for file_format in ("pdf", "docx", "pptx")
        }
        invalid = client.get(f"/api/runs/{run_id}/export/csv")

    assert outputs["pdf"].status_code == 200
    assert outputs["pdf"].content.startswith(b"%PDF")
    assert outputs["docx"].status_code == 200
    assert outputs["docx"].content.startswith(b"PK")
    docx = Document(BytesIO(outputs["docx"].content))
    assert any("Evidence-backed finding" in paragraph.text for paragraph in docx.paragraphs)
    assert outputs["pptx"].status_code == 200
    assert outputs["pptx"].content.startswith(b"PK")
    presentation = Presentation(BytesIO(outputs["pptx"].content))
    slide_text = "\n".join(
        shape.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame
    )
    assert "Can storage scale?" in slide_text
    assert "Evidence-backed finding" in slide_text
    assert "• Bullet finding." in slide_text
    assert "• Evidence-backed finding" not in slide_text
    assert invalid.status_code == 404


def test_pdf_export_keeps_rupee_amount_readable():
    pytest.importorskip("reportlab")
    pypdf = pytest.importorskip("pypdf")
    from dr.exports import export_report

    content, _ = export_report(
        "# Research report\n\n## Economics\n\n₹14,500 crore through 2026–2030.\n", "pdf"
    )
    extracted = "\n".join(page.extract_text() for page in pypdf.PdfReader(BytesIO(content)).pages)

    assert "INR 14,500 crore" in extracted
    assert "?14,500" not in extracted


def test_status_uses_final_budget_snapshot_for_completed_run(tmp_path):
    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "budget")
    store = Store(paths.db)
    run_id = store.new_run("budget", "A test question?", {})
    store.set_run(
        run_id, status="done", phase="done",
        manifest_json='{"budget":{"ratio":0.42,"elapsed_min":7.5,"tokens_in":20,"tokens_out":30}}',
    )
    store.close()
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        response = client.get(f"/api/runs/{run_id}")

    assert response.status_code == 200
    assert response.json()["budget"]["ratio"] == 0.42


def test_stop_all_marks_unowned_running_runs_stopped(tmp_path):
    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "stale")
    store = Store(paths.db)
    run_id = store.new_run("stale", "A stale research run?", {})
    store.close()
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        response = client.post("/api/runs/stop-all")

    assert response.status_code == 200
    assert response.json() == {"stop_requested": 0, "marked_stopped": 1}
    store = Store(paths.db)
    try:
        run = store.run(run_id)
        assert run["status"] == "stopped"
        assert run["stop_requested"] == 1
        assert any(event["kind"] == "run_stopped" for event in store.events(run_id))
    finally:
        store.close()


def test_stop_marks_unowned_run_stopped(tmp_path):
    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "stale")
    store = Store(paths.db)
    run_id = store.new_run("stale", "A stale research run?", {})
    store.close()
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        response = client.post(f"/api/runs/{run_id}/stop")

    assert response.status_code == 200
    assert response.json()["status"] == "stopped"
    store = Store(paths.db)
    try:
        assert store.run(run_id)["status"] == "stopped"
    finally:
        store.close()


def test_delete_run_removes_only_run_scoped_data_and_outputs(tmp_path):
    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "delete-run")
    store = Store(paths.db)
    run_id = store.new_run("delete-run", "A completed research run?", {})
    store.set_run(run_id, status="done", phase="done")
    page_id, _ = store.upsert_page(
        "delete-run", "https://example.com", "https://example.com", "example.com", 2
    )
    store.link_run_page(run_id, page_id, "fetched")
    store.conn.execute(
        "INSERT INTO claims (project, run_id, subject, predicate, object, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        ("delete-run", run_id, "claim", "has", "evidence", store.now()),
    )
    store.conn.execute(
        "INSERT INTO edges (project, evidence_claim_id) SELECT ?, id FROM claims WHERE run_id = ?",
        ("delete-run", run_id),
    )
    store.conn.commit()
    store.close()
    output_dir = paths.run_dir(run_id)
    (output_dir / "report.md").write_text("run report", encoding="utf-8")
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        response = client.delete(f"/api/runs/{run_id}")

    assert response.status_code == 200
    assert not output_dir.exists()
    store = Store(paths.db)
    try:
        assert store.run(run_id) is None
        assert store.conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0] == 1
        assert store.conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == 0
        assert store.conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0] == 0
    finally:
        store.close()


def test_delete_run_rejects_running_search(tmp_path):
    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "running")
    store = Store(paths.db)
    run_id = store.new_run("running", "A still running research run?", {})
    store.close()
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        response = client.delete(f"/api/runs/{run_id}")

    assert response.status_code == 409
    assert paths.db.exists()


def test_delete_project_removes_workspace_only(tmp_path):
    data_dir = tmp_path / "data"
    target = project_paths(data_dir, "delete-me")
    sibling = project_paths(data_dir, "keep-me")
    Store(target.db).close()
    Store(sibling.db).close()
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        response = client.delete("/api/projects/delete-me")

    assert response.status_code == 200
    assert not target.root.exists()
    assert sibling.db.exists()


def test_delete_project_rejects_running_searches(tmp_path):
    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, "busy")
    store = Store(paths.db)
    store.new_run("busy", "A still running search?", {})
    store.close()
    app = create_app(data_dir, _config_file(tmp_path))

    with TestClient(app) as client:
        response = client.delete("/api/projects/busy")

    assert response.status_code == 409
    assert paths.db.exists()
