import json

from dr.config import load_config
from dr.pipeline import execute
from dr.projects import project_paths
from dr.store import Store


class FakeLLM:
    def __init__(self, cfg, gate):
        self.closed = False

    def close(self):
        self.closed = True


class FakeVStore:
    def __init__(self, path):
        pass

    def count(self):
        return 0


class FakeSearch:
    def __init__(self, cfg):
        pass

    def backend(self):
        return "test"


def test_pipeline_persists_phase_lifecycle_and_closes_llm(tmp_path, monkeypatch):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        cfg.run.question = "test research question"
        paths = project_paths(tmp_path / "data", "project")
        run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
        fake_llm = FakeLLM(cfg, None)

        monkeypatch.setattr("dr.pipeline.LLM", lambda *args, **kwargs: fake_llm)
        monkeypatch.setattr("dr.pipeline.VStore", FakeVStore)
        monkeypatch.setattr("dr.pipeline.Search", FakeSearch)
        monkeypatch.setattr("dr.pipeline.PHASES", ("p0",))
        monkeypatch.setattr("dr.pipeline.PHASE_LABELS", {"p0": "intake"})

        def intake(ctx):
            manifest = json.loads(ctx.store.run(run_id)["manifest_json"])
            assert manifest["execution_started_at"]
            ctx.log("intake completed")

        monkeypatch.setattr(
            "dr.pipeline.PHASE_FNS",
            {"p0": intake},
        )
        monkeypatch.setattr(
            "dr.pipeline.write_outputs",
            lambda ctx, status, error: {"run_id": ctx.run_id, "status": status},
        )

        summary = execute(cfg, paths, run_id, store, log=lambda _: None)
        event_kinds = [event["kind"] for event in store.events(run_id)]

        assert summary["status"] == "done"
        assert "phase_started" in event_kinds
        assert "phase_finished" in event_kinds
        assert "run_finished" in event_kinds
        assert any(event["message"] == "intake completed" for event in store.events(run_id))
        assert fake_llm.closed
    finally:
        store.close()


def test_resume_from_synthesis_rechecks_unverified_claims(tmp_path, monkeypatch):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        cfg.run.question = "Resume verification after budget stop?"
        paths = project_paths(tmp_path / "data", "project")
        run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
        store.set_run(run_id, status="budget_stopped", phase="p6")
        store.conn.execute(
            "INSERT INTO claims (project, run_id, subject, predicate, object, evidence_id,"
            " status, contested) VALUES (?, ?, ?, ?, ?, ?, 'reported', 0)",
            ("project", run_id, "A claim", "states", "a value", "EV-00001"),
        )
        store.conn.commit()
        calls = []

        monkeypatch.setattr("dr.pipeline.LLM", lambda *args, **kwargs: FakeLLM(cfg, None))
        monkeypatch.setattr("dr.pipeline.VStore", FakeVStore)
        monkeypatch.setattr("dr.pipeline.Search", FakeSearch)
        monkeypatch.setattr("dr.pipeline.PHASES", ("p4", "p5", "p6"))
        monkeypatch.setattr(
            "dr.pipeline.PHASE_LABELS", {"p4": "digest", "p5": "verify", "p6": "synthesize"}
        )

        def verify(ctx):
            calls.append("p5")
            ctx.store.conn.execute(
                "UPDATE claims SET status = 'verified' WHERE evidence_id = 'EV-00001'"
            )
            ctx.store.conn.commit()

        monkeypatch.setattr(
            "dr.pipeline.PHASE_FNS",
            {"p4": lambda ctx: calls.append("p4"), "p5": verify, "p6": lambda ctx: calls.append("p6")},
        )
        monkeypatch.setattr(
            "dr.pipeline.write_outputs",
            lambda ctx, status, error: {"run_id": ctx.run_id, "status": status},
        )

        summary = execute(cfg, paths, run_id, store, log=lambda _: None)

        assert summary["status"] == "done"
        assert calls == ["p5", "p6"]
    finally:
        store.close()
