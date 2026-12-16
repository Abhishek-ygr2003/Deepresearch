from types import SimpleNamespace

from dr.config import load_config
from dr.store import Store
from dr.verify import verify_for_project


class FakeLLM:
    def __init__(self):
        self.calls = 0

    def loaded_context(self, model):
        return None

    def structured(self, *args, **kwargs):
        self.calls += 1
        return (
            {
                "results": [
                    {"claim": 0, "verdict": "supported", "quote_ok": True, "reason": "Text matches."},
                    {"claim": 1, "verdict": "contradicted", "quote_ok": True, "reason": "Text states the opposite."},
                ]
            },
            {"finish": "stop"},
        )


class SequenceLLM(FakeLLM):
    def __init__(self, replies):
        super().__init__()
        self.replies = list(replies)

    def structured(self, *args, **kwargs):
        self.calls += 1
        return self.replies.pop(0)


def test_verification_enforces_stored_quote_and_records_verdict(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        page_id, _ = store.upsert_page(
            "project", "https://example.com", "https://example.com", "example.com", 2
        )
        chunk_id = store.add_chunk(
            "project", page_id, 0,
            "The battery weighs 12 kilograms according to the test report.",
            "chunk-hash", 12,
        )
        store.conn.executemany(
            "INSERT INTO claims (project, run_id, subject, predicate, object, quote,"
            " source_page, source_chunk, evidence_id, status) VALUES"
            " ('project', ?, ?, ?, ?, ?, ?, ?, ?, 'reported')",
            [
                (run_id, "Battery", "weighs", "12 kg", "This quotation is missing from the source.", page_id, chunk_id, "EV-00001"),
                (run_id, "Battery", "weighs", "13 kg", "The battery weighs 12 kilograms according to the test report.", page_id, chunk_id, "EV-00002"),
            ],
        )
        store.conn.commit()
        cfg = load_config(None)
        cfg.run.project = "project"
        ctx = SimpleNamespace(
            store=store,
            cfg=cfg,
            llm=FakeLLM(),
            run_id=run_id,
            log=lambda message: None,
        )

        verify_for_project(ctx)

        statuses = [
            row["status"]
            for row in store.conn.execute(
                "SELECT status FROM claims WHERE project = 'project' ORDER BY id"
            )
        ]
        assert statuses == ["unsupported", "contradicted"]
    finally:
        store.close()


def test_truncated_verification_keeps_verdicts_and_retries_only_missing_claims(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        page_id, _ = store.upsert_page(
            "project", "https://example.com", "https://example.com", "example.com", 2
        )
        first_text = "Battery capacity reached 3 GWh by 2025."
        second_text = "India's BESS target is 208 GWh by 2030."
        first_chunk = store.add_chunk("project", page_id, 0, first_text, "sha-1", 10)
        second_chunk = store.add_chunk("project", page_id, 1, second_text, "sha-2", 10)
        store.conn.executemany(
            "INSERT INTO claims (project, run_id, subject, predicate, object, quote,"
            " source_page, source_chunk, evidence_id, status) VALUES"
            " ('project', ?, ?, ?, ?, ?, ?, ?, ?, 'reported')",
            [
                (run_id, "Capacity", "reached", "3 GWh", first_text, page_id,
                 first_chunk, "EV-00001"),
                (run_id, "Target", "is", "208 GWh", second_text, page_id,
                 second_chunk, "EV-00002"),
            ],
        )
        store.conn.commit()
        cfg = load_config(None)
        cfg.run.project = "project"
        llm = SequenceLLM([
            ({
                "results": [{
                    "claim": 0, "verdict": "supported", "quote_ok": True,
                    "reason": "The source states this capacity.",
                }]
            }, {"finish": "length"}),
            ({
                "results": [{
                    "claim": 0, "verdict": "contradicted", "quote_ok": True,
                    "reason": "The source states a different target.",
                }]
            }, {"finish": "stop"}),
        ])
        ctx = SimpleNamespace(
            store=store,
            cfg=cfg,
            llm=llm,
            run_id=run_id,
            log=lambda message: None,
        )

        verify_for_project(ctx)

        assert llm.calls == 2
        statuses = [
            row["status"]
            for row in store.conn.execute(
                "SELECT status FROM claims WHERE project = 'project' ORDER BY id"
            )
        ]
        assert statuses == ["verified", "contradicted"]
        confidences = [
            row["confidence"]
            for row in store.conn.execute(
                "SELECT confidence FROM claims WHERE project = 'project' ORDER BY id"
            )
        ]
        assert confidences[0] > 0.6
        assert confidences[1] < 0.6
    finally:
        store.close()


def test_verification_batches_claims_from_distinct_chunks_without_mixing_quotes(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        page_id, _ = store.upsert_page(
            "project", "https://example.com", "https://example.com", "example.com", 2
        )
        first_text = "Battery capacity reached 3 GWh by 2025."
        second_text = "India's BESS target is 208 GWh by 2030."
        first_chunk = store.add_chunk("project", page_id, 0, first_text, "sha-1", 10)
        second_chunk = store.add_chunk("project", page_id, 1, second_text, "sha-2", 10)
        store.conn.executemany(
            "INSERT INTO claims (project, run_id, subject, predicate, object, quote,"
            " source_page, source_chunk, evidence_id, status) VALUES"
            " ('project', ?, ?, ?, ?, ?, ?, ?, ?, 'reported')",
            [
                (run_id, "Capacity", "reached", "3 GWh", first_text, page_id,
                 first_chunk, "EV-00001"),
                (run_id, "Target", "is", "208 GWh", second_text, page_id,
                 second_chunk, "EV-00002"),
            ],
        )
        store.conn.commit()
        cfg = load_config(None)
        cfg.run.project = "project"
        llm = FakeLLM()
        ctx = SimpleNamespace(
            store=store,
            cfg=cfg,
            llm=llm,
            run_id=run_id,
            log=lambda message: None,
        )

        verify_for_project(ctx)

        assert llm.calls == 1
        statuses = [
            row["status"]
            for row in store.conn.execute(
                "SELECT status FROM claims WHERE project = 'project' ORDER BY id"
            )
        ]
        assert statuses == ["verified", "contradicted"]
    finally:
        store.close()
