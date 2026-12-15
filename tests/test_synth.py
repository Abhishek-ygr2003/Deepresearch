from types import SimpleNamespace

from dr.budget import BudgetExceeded
from dr.config import load_config
from dr.llm import LLMError
from dr.pipeline import _missing_report
from dr.projects import project_paths
from dr.report.synth import _assign, _call, _section, write_report
from dr.store import Store


class FakeWriter:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = 0

    def structured(self, *args, **kwargs):
        self.calls += 1
        return next(self.replies)


class ShortEmbedder:
    def embed(self, texts):
        return [[1.0, 0.0]]


class RelevanceEmbedder:
    def embed(self, texts):
        return [
            [1.0, 0.0] if "relevant" in text.lower() else [0.7, 0.714]
            for text in texts
        ]


class OutOfScopeModel:
    def embed(self, texts):
        return [
            [0.7, 0.714] if "unrelated" in text.lower() else [1.0, 0.0]
            for text in texts
        ]

    def structured(self, *args, **kwargs):
        raise AssertionError("out-of-scope claims must not be sent to the writer")


class BudgetLimitedLLM:
    def __init__(self):
        self.calls = 0

    def embed(self, texts):
        raise BudgetExceeded("token cap reached")

    def structured(self, *args, **kwargs):
        self.calls += 1
        raise BudgetExceeded("token cap reached")


def _writer_config():
    return SimpleNamespace(
        models=SimpleNamespace(writer="writer"),
        run=SimpleNamespace(
            deliverable=SimpleNamespace(
                kind="report", audience="technical", length="medium"
            )
        ),
    )


def test_call_retries_and_keeps_cited_prose_when_some_sentences_are_uncited():
    writer = FakeWriter([
        {"title": "Findings", "body": "A supported fact [EV-00001]. An uncited assertion."},
        {"title": "Findings", "body": "A supported fact [EV-00001]. Still uncited."},
    ])
    claim = {
        "evidence_id": "EV-00001",
        "subject": "Battery",
        "predicate": "has",
        "object": "12 cells",
        "quote": "The battery has 12 cells.",
    }
    ctx = SimpleNamespace(
        cfg=_writer_config(),
        llm=writer,
        log=lambda message: None,
    )

    _, body, used, _, fallback, budget_limited = _call(
        ctx, "question", "focus", [claim], continuation=False
    )

    assert writer.calls == 2
    assert body == "A supported fact [EV-00001]."
    assert "Still uncited." not in body
    assert used == ["EV-00001"]
    assert not fallback
    assert not budget_limited


class FailingWriter:
    def __init__(self):
        self.calls = 0

    def structured(self, *args, **kwargs):
        self.calls += 1
        raise LLMError("500 from LM Studio: <html>", retryable=False)


def test_section_does_not_split_batch_on_writer_server_error():
    claims = [
        {
            "id": index,
            "evidence_id": f"EV-{index:05d}",
            "subject": "Battery",
            "predicate": "has",
            "object": f"{index} cells",
            "quote": "The battery has cells.",
            "confidence": 0.9,
        }
        for index in range(1, 4)
    ]
    writer = FailingWriter()
    ctx = SimpleNamespace(
        cfg=_writer_config(),
        llm=writer,
        log=lambda message: None,
    )

    _, body, _, _, fallbacks = _section(ctx, "question", "focus", claims)

    assert writer.calls == 1
    assert fallbacks == 1
    assert all(f"[{item['evidence_id']}]" in body for item in claims)


def test_assign_falls_back_without_dropping_claims_when_embeddings_are_incomplete():
    claims = [
        {"subject": "Sulfide", "predicate": "is used in", "object": "batteries"},
        {"subject": "Oxide", "predicate": "is used in", "object": "cells"},
    ]
    questions = [
        {"question": "Sulfide battery chemistry?"},
        {"question": "Oxide cell chemistry?"},
    ]
    buckets = _assign(
        claims,
        questions,
        SimpleNamespace(
            llm=ShortEmbedder(),
            log=lambda message: None,
        ),
    )

    assert sorted(claim["subject"] for items in buckets.values() for claim in items) == [
        "Oxide",
        "Sulfide",
    ]


def test_assign_excludes_verified_claims_below_relevance_threshold():
    claims = [
        {"subject": "Relevant", "predicate": "supports", "object": "the topic"},
        {"subject": "Unrelated", "predicate": "describes", "object": "other details"},
    ]
    questions = [{"question": "Relevant research topic"}]
    ctx = SimpleNamespace(
        llm=RelevanceEmbedder(),
        cfg=SimpleNamespace(quality=SimpleNamespace(min_claim_relevance=0.72)),
        log=lambda message: None,
    )

    buckets = _assign(claims, questions, ctx)

    assert buckets[0] == [claims[0]]


def test_synthesis_uses_deterministic_fallback_after_budget_exhaustion():
    claim = {
        "id": 1,
        "evidence_id": "EV-00001",
        "subject": "Battery",
        "predicate": "has",
        "object": "12 cells",
        "quote": "The battery has 12 cells.",
        "confidence": 0.9,
    }
    llm = BudgetLimitedLLM()
    ctx = SimpleNamespace(
        cfg=_writer_config(),
        llm=llm,
        log=lambda message: None,
    )

    claims = [
        {**claim, "id": index, "evidence_id": f"EV-{index:05d}"}
        for index in range(1, 4)
    ]
    title, body, used, _, fallbacks = _section(ctx, "question", "focus", claims)

    assert title == "focus"
    assert all(f"[{item['evidence_id']}]" in body for item in claims)
    assert len(used) == 3
    assert fallbacks == 1
    assert llm.calls == 1


def test_report_is_written_when_no_claims_pass_verification(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        cfg.run.question = "Research question?"
        run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
        store.conn.execute(
            "INSERT INTO claims (project, run_id, subject, predicate, object, evidence_id,"
            " status, contested) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            ("project", run_id, "Claim", "states", "a value", "EV-00001", "unsupported"),
        )
        store.conn.commit()
        paths = project_paths(tmp_path / "data", "project")
        ctx = SimpleNamespace(
            store=store,
            cfg=cfg,
            run_id=run_id,
            paths=paths,
            run={"project": "project"},
            log=lambda message: None,
        )

        assert _missing_report(paths, store, run_id, "project")
        write_report(ctx)
        report = (paths.run_dir(run_id) / "report.md").read_text(encoding="utf-8")

        assert "The verifier returned no supported claims" in report
        assert "Claims not used" in report
        assert not _missing_report(paths, store, run_id, "project")
    finally:
        store.close()


def test_report_distinguishes_unrun_verification_and_lists_source_provenance(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        cfg.run.question = "Research question?"
        run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
        page_id, _ = store.upsert_page(
            "project", "https://example.com/source", "https://example.com/source",
            "example.com", 2, title="Source report",
        )
        store.set_page(page_id, sha="source-sha", fetched_at="2026-12-10T00:00:00+00:00")
        store.conn.execute(
            "INSERT INTO claims (project, run_id, subject, predicate, object, quote,"
            " source_page, evidence_id, status, contested) VALUES (?, ?, ?, ?, ?, ?, ?, ?,"
            " 'reported', 0)",
            ("project", run_id, "Claim", "states", "a value", "A supporting quote.",
             page_id, "EV-00001"),
        )
        store.conn.execute(
            "INSERT INTO notes (run_id, ts, kind, body) VALUES (?, ?, ?, ?)",
            (run_id, store.now(), "claims_profile",
             '{"batch_chunks":2,"max_claims_per_chunk":5,"max_quote_words":20,'
             '"prior_claims":7,"prior_complete_chunks":3}'),
        )
        store.conn.execute(
            "INSERT INTO notes (run_id, ts, kind, body) VALUES (?, ?, ?, ?)",
            (run_id, store.now(), "claims_profile",
             '{"batch_chunks":2,"max_claims_per_chunk":5,"max_quote_words":20,'
             '"prior_claims":9,"prior_complete_chunks":4}'),
        )
        store.conn.commit()
        store.add_event(run_id, "phase_failed", "BudgetExceeded: p4 wall clock cap", phase="p4")
        paths = project_paths(tmp_path / "data", "project")
        ctx = SimpleNamespace(
            store=store,
            cfg=cfg,
            run_id=run_id,
            paths=paths,
            run={"project": "project"},
            log=lambda message: None,
        )

        write_report(ctx)
        report = (paths.run_dir(run_id) / "report.md").read_text(encoding="utf-8")

        assert "Verification was not run" in report
        assert "received no verifier verdict" in report
        assert "verifier model judged each claim" not in report.lower()
        assert "Source report" in report
        assert "https://example.com/source" in report
        assert "EV-00001" in report
        assert "Latest extraction pass used batches of 2 chunks" in report
        assert "7 claims from earlier extraction predate this recorded policy" in report
    finally:
        store.close()


def test_report_detects_completed_verification_after_many_run_events(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        cfg.run.question = "Research question?"
        run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
        for _ in range(205):
            store.add_event(run_id, "progress", "working", phase="p4")
        store.add_event(run_id, "phase_started", "verify claims", phase="p5")
        store.add_event(run_id, "phase_finished", "verify claims", phase="p5")
        paths = project_paths(tmp_path / "data", "project")
        ctx = SimpleNamespace(
            store=store,
            cfg=cfg,
            run_id=run_id,
            paths=paths,
            run={"project": "project"},
            log=lambda message: None,
        )

        write_report(ctx)
        report = (paths.run_dir(run_id) / "report.md").read_text(encoding="utf-8")

        assert "Verification completed: 0 supported, 0 partial, 0 unsupported, and 0 contradicted." in report
        assert "Verification is incomplete" not in report
    finally:
        store.close()


def test_report_lists_verified_but_irrelevant_claims_outside_findings(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        cfg.run.question = "Toyota solid-state battery production?"
        run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
        page_id, _ = store.upsert_page(
            "project", "https://example.com/source", "https://example.com/source",
            "example.com", 2, title="Example source",
        )
        store.set_page(page_id, sha="source-sha-123", fetched_at="2026-12-10T00:00:00+00:00")
        store.conn.execute(
            "INSERT INTO claims (project, run_id, subject, predicate, object, evidence_id,"
            " source_page, status, contested, confidence)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'verified', 0, 0.9)",
            ("project", run_id, "Unrelated topic", "describes", "a different subject",
             "EV-00001", page_id),
        )
        store.conn.commit()
        paths = project_paths(tmp_path / "data", "project")
        ctx = SimpleNamespace(
            store=store,
            cfg=cfg,
            run_id=run_id,
            paths=paths,
            llm=OutOfScopeModel(),
            run={"project": "project"},
            log=lambda message: None,
        )

        write_report(ctx)
        report = (paths.run_dir(run_id) / "report.md").read_text(encoding="utf-8")

        assert "none met the configured relevance threshold" in report
        assert "Verified claims outside the report scope" in report
        assert "EV-00001" in report
        assert "source snapshot SHA-256: `source-sha-123`" in report
    finally:
        store.close()
