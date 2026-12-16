import json

import pytest

from dr.evaluate import evaluate_run, load_benchmark
from dr.store import Store


def test_load_benchmark_requires_unique_cases(tmp_path):
    path = tmp_path / "benchmark.jsonl"
    path.write_text(
        json.dumps({"id": "same", "question": "q", "expected_claims": ["claim"]})
        + "\n"
        + json.dumps({"id": "same", "question": "q2", "expected_sources": ["example.com"]}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate benchmark id"):
        load_benchmark(path)


def test_load_benchmark_allows_run_id_without_question(tmp_path):
    path = tmp_path / "benchmark.jsonl"
    path.write_text(
        json.dumps({"id": "run-case", "run_id": "r-1", "expected_claims": ["claim"]}),
        encoding="utf-8",
    )

    assert load_benchmark(path)[0]["run_id"] == "r-1"


def test_evaluate_rejects_zero_rank_cutoff(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "Question?", {})
        with pytest.raises(ValueError, match="k must be at least 1"):
            evaluate_run(
                store, store.run(run_id),
                {"id": "case", "expected_sources": ["example.com"], "expected_claims": []},
                k=0,
            )
    finally:
        store.close()


def test_evaluate_run_reports_retrieval_claim_and_quote_metrics(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "Question?", {})
        page_id, _ = store.upsert_page(
            "project", "https://www.example.com/article", "https://www.example.com/article",
            "www.example.com", 2,
        )
        store.link_run_page(run_id, page_id, "candidate", rank=1)
        chunk_id = store.add_chunk(
            "project", page_id, 0, "A reviewed claim is supported by this exact quote.",
            "chunk-sha", 9,
        )
        store.conn.execute(
            "INSERT INTO claims (project, run_id, subject, predicate, object, quote, source_page,"
            " source_chunk, evidence_id, status, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'verified', ?)",
            ("project", run_id, "Reviewed claim", "is supported by", "this exact quote",
             "A reviewed claim is supported by this exact quote.", page_id, chunk_id, "EV-00001",
             store.now()),
        )
        store.conn.commit()
        run = store.run(run_id)
        result = evaluate_run(
            store, run,
            {
                "id": "case-1", "question": "Question?",
                "expected_sources": ["example.com"],
                "expected_claims": ["A reviewed claim is supported by this exact quote"],
            },
        )

        assert result["retrieval"]["source_recall"] == 1.0
        assert result["retrieval"]["mrr"] == 1.0
        assert result["claims"]["f1"] == 1.0
        assert result["claims"]["citation_quote_integrity"] == 1.0
    finally:
        store.close()


def test_ndcg_stays_bounded_when_many_subdomains_match_one_expected_domain(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "Question?", {})
        for rank, host in enumerate(
            ("a.example.com", "b.example.com", "c.example.com",
             "d.example.com", "e.example.com"),
             start=1,
        ):
            page_id, _ = store.upsert_page(
                "project", f"https://{host}/article", f"https://{host}/article", host, 2
            )
            store.link_run_page(run_id, page_id, "candidate", rank=rank)
        store.conn.commit()
        result = evaluate_run(
            store, store.run(run_id),
            {"id": "subdomains", "expected_sources": ["example.com"],
             "expected_claims": []},
        )
        ndcg = result["retrieval"]["ndcg"]
        assert 0.0 <= ndcg <= 1.0
        assert ndcg == 1.0
    finally:
        store.close()
