from types import SimpleNamespace

from dr.claims import extract_for_project
from dr.config import load_config
from dr.pipeline import _missing_claims
from dr.store import Store


class FakeLLM:
    def __init__(self, quote):
        self.quote = quote
        self.calls = 0

    def loaded_context(self, model):
        return 16_384

    def structured(self, *args, **kwargs):
        self.calls += 1
        return {
            "claims": [{
                "chunk": 0,
                "subject": "Installed BESS",
                "predicate": "reached",
                "object": "3 GWh by 2025",
                "quote": self.quote,
                "kind": "number",
                "confidence": 0.9,
            }]
        }, {"finish": "stop"}


class RankingLLM:
    def __init__(self):
        self.calls = 0

    def loaded_context(self, model):
        return 16_384

    def embed(self, texts):
        return [[0.1, 0.2] for _ in texts]

    def structured(self, *args, **kwargs):
        self.calls += 1
        return {"claims": []}, {"finish": "stop"}


class RankingVStore:
    def __init__(self, chunk_ids):
        self.chunk_ids = chunk_ids

    def search(self, vector, k=8, where=None):
        return [
            {"id": chunk_id, "_distance": distance / 10}
            for distance, chunk_id in enumerate(self.chunk_ids[:k])
        ]


class SequenceLLM(FakeLLM):
    def __init__(self, replies):
        super().__init__("")
        self.replies = list(replies)

    def structured(self, *args, **kwargs):
        self.calls += 1
        return self.replies.pop(0)


def test_extraction_resumes_pending_chunks_on_a_page_with_existing_claims(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        run_id = store.new_run("project", "research", cfg.model_dump())
        page_id, _ = store.upsert_page(
            "project",
            "https://example.com/research",
            "https://example.com/research",
            "example.com",
            1,
            "Research source",
        )
        store.set_page(page_id, status="fetched", sha="source-sha")

        completed_chunk = store.add_chunk(
            "project", page_id, 0, "A completed source chunk with a prior fact.", "sha-0", 10
        )
        pending_quote = "Installed BESS reached 3 GWh by 2025."
        pending_chunk = store.add_chunk(
            "project", page_id, 1, pending_quote, "sha-1", 10
        )
        store.conn.execute(
            "INSERT INTO claims (project, run_id, subject, predicate, object, source_page,"
            " source_chunk, evidence_id, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'reported')",
            ("project", run_id, "Prior fact", "is", "already stored", page_id,
             completed_chunk, "EV-00001"),
        )
        store.conn.execute(
            "UPDATE chunks SET claim_status = 'complete' WHERE id = ?", (completed_chunk,)
        )
        store.conn.commit()

        assert _missing_claims(store, "project")
        llm = FakeLLM(pending_quote)
        ctx = SimpleNamespace(
            cfg=cfg,
            store=store,
            llm=llm,
            run_id=run_id,
            log=lambda _: None,
        )

        stats = extract_for_project(ctx)

        assert llm.calls == 1
        assert stats["accepted"] == 1
        assert store.chunk(pending_chunk)["claim_status"] == "complete"
        assert not _missing_claims(store, "project")
        assert store.conn.execute(
            "SELECT COUNT(*) FROM claims WHERE project = ?", ("project",)
        ).fetchone()[0] == 2
    finally:
        store.close()


def test_truncated_batch_keeps_claims_and_retries_only_empty_chunks(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        run_id = store.new_run("project", "research", cfg.model_dump())
        page_id, _ = store.upsert_page(
            "project", "https://example.com/research", "https://example.com/research",
            "example.com", 1, "Research source",
        )
        store.set_page(page_id, status="fetched", sha="source-sha")
        first_quote = "Battery capacity reached 3 GWh by 2025."
        second_quote = "India's BESS target is 208 GWh by 2030."
        first_chunk = store.add_chunk("project", page_id, 0, first_quote, "sha-0", 10)
        second_chunk = store.add_chunk("project", page_id, 1, second_quote, "sha-1", 10)
        first_claim = {
            "chunk": 0, "subject": "Battery capacity", "predicate": "reached",
            "object": "3 GWh by 2025", "quote": first_quote,
        }
        second_claim = {
            "chunk": 0, "subject": "India's BESS target", "predicate": "is",
            "object": "208 GWh by 2030", "quote": second_quote,
        }
        llm = SequenceLLM([
            ({"claims": [first_claim]}, {"finish": "length"}),
            ({"claims": [second_claim]}, {"finish": "stop"}),
        ])
        ctx = SimpleNamespace(
            cfg=cfg,
            store=store,
            llm=llm,
            run_id=run_id,
            log=lambda _: None,
        )

        stats = extract_for_project(ctx)

        assert llm.calls == 2
        assert stats["accepted"] == 2
        assert store.chunk(first_chunk)["claim_status"] == "complete"
        assert store.chunk(second_chunk)["claim_status"] == "complete"
        assert store.chunk(first_chunk)["claim_error"] == (
            "partial claims salvaged from an output-limited response"
        )
        assert store.conn.execute(
            "SELECT COUNT(*) FROM claims WHERE run_id = ?", (run_id,)
        ).fetchone()[0] == 2
    finally:
        store.close()


def test_extraction_caps_claims_and_quote_length_per_chunk(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        run_id = store.new_run("project", "research", cfg.model_dump())
        page_id, _ = store.upsert_page(
            "project", "https://example.com/research", "https://example.com/research",
            "example.com", 1, "Research source",
        )
        store.set_page(page_id, status="fetched", sha="source-sha")
        long_quote = (
            "The ministry announced a comprehensive policy framework designed to incentivize "
            "deployment of storage systems across all states over the coming decade"
        )
        short_quotes = [
            f"Battery capacity reached {i} GWh by 2025." for i in range(1, 7)
        ]
        source_text = " ".join([long_quote + ".", *short_quotes])
        chunk_id = store.add_chunk("project", page_id, 0, source_text, "sha-0", 10)
        claims = [{
            "chunk": 0,
            "subject": "Policy",
            "predicate": "states",
            "object": "long-term storage incentives",
            "quote": long_quote,
        }]
        claims.extend({
            "chunk": 0,
            "subject": f"Battery capacity {i}",
            "predicate": "reached",
            "object": f"{i} GWh by 2025",
            "quote": quote,
        } for i, quote in enumerate(short_quotes, start=1))
        llm = SequenceLLM([({"claims": claims}, {"finish": "stop"})])
        ctx = SimpleNamespace(
            cfg=cfg,
            store=store,
            llm=llm,
            run_id=run_id,
            log=lambda _: None,
        )

        stats = extract_for_project(ctx)

        assert stats["accepted"] == 5
        assert stats["empty_rejected"] == 2
        assert store.chunk(chunk_id)["claim_status"] == "complete"
        assert store.conn.execute(
            "SELECT COUNT(*) FROM claims WHERE run_id = ?", (run_id,)
        ).fetchone()[0] == 5
    finally:
        store.close()


def test_oversized_sources_extract_relevant_chunks_and_report_skips(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        cfg.run.question = "Research question"
        run_id = store.new_run("project", "research", cfg.model_dump())
        page_id, _ = store.upsert_page(
            "project",
            "https://example.com/long-report",
            "https://example.com/long-report",
            "example.com",
            1,
            "Long report",
        )
        store.set_page(page_id, status="fetched", sha="source-sha")
        chunk_ids = [
            store.add_chunk("project", page_id, idx, f"Source chunk {idx}.", f"sha-{idx}", 10)
            for idx in range(9)
        ]
        llm = RankingLLM()
        ctx = SimpleNamespace(
            cfg=cfg,
            store=store,
            llm=llm,
            vstore=RankingVStore(chunk_ids),
            run_id=run_id,
            log=lambda _: None,
        )

        stats = extract_for_project(ctx)

        assert stats["skipped_chunks"] == 1
        assert stats["accepted"] == 0
        assert llm.calls == 4
        states = {
            row["id"]: row["claim_status"]
            for row in store.conn.execute(
                "SELECT id, claim_status FROM chunks WHERE page_id = ?", (page_id,)
            )
        }
        assert states[chunk_ids[-1]] == "skipped"
        assert all(states[chunk_id] == "complete" for chunk_id in chunk_ids[:-1])
    finally:
        store.close()
