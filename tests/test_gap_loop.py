"""v0.4 bounded iterative gap-filling loop: follow-up, dedup, budget stop, resume."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

from dr.budget import Gate
from dr.config import load_config
from dr.phases import p2_find, p3_fetch, p5b_gaps
from dr.pipeline import execute
from dr.projects import project_paths
from dr.report.synth import write_report
from dr.store import Store
from dr.tools.search import Result


class GapPlanner:
    def __init__(self, queries=None, fail=False):
        self.queries = queries or []
        self.fail = fail
        self.calls = 0

    def structured(self, *args, **kwargs):
        self.calls += 1
        if self.fail:
            from dr.llm import LLMError
            raise LLMError("planner down", retryable=False)
        return {"queries": self.queries}


def _setup(tmp_path, *, gap_max_passes=2):
    store = Store(tmp_path / "test.sqlite")
    cfg = load_config(None)
    cfg.run.project = "project"
    cfg.run.question = "Question?"
    cfg.gap.max_passes = gap_max_passes
    cfg.budget.max_tokens = 100_000
    paths = project_paths(tmp_path / "data", "project")
    run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
    sq_ids = store.add_subquestions(run_id, [
        {"question": "Subquestion one", "queries": ["q1"]},
        {"question": "Subquestion two", "queries": ["q2"]},
    ])
    gate = Gate(store, run_id, cfg.budget, started_at=datetime.now(UTC))
    logs: list[str] = []
    ctx = SimpleNamespace(
        cfg=cfg, store=store, run_id=run_id, paths=paths,
        run=store.run(run_id), gate=gate, log=logs.append,
        llm=GapPlanner(), vstore=None,
    )
    return store, cfg, run_id, sq_ids, ctx, logs


def _verify_claim(store, run_id, page_id, sq_id=None, evidence="EV-00001"):
    store.conn.execute(
        "INSERT INTO claims (project, run_id, subject, predicate, object, quote,"
        " source_page, evidence_id, status, contested, subquestion_id, pass_no)"
        " VALUES ('project', ?, 'S', 'P', 'O', 'Quote text here.', ?, ?, 'verified', 0, ?, 1)",
        (run_id, page_id, evidence, sq_id),
    )
    store.conn.commit()


def test_resolved_subquestions_do_not_trigger_follow_up(tmp_path):
    store, _cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        page_id, _ = store.upsert_page(
            "project", "https://example.org/a", "https://example.org/a", "example.org", 1
        )
        for index, sq_id in enumerate(sq_ids):
            store.link_run_page_subquestion(run_id, page_id, sq_id, 1)
            _verify_claim(store, run_id, page_id, sq_id, f"EV-0000{index + 1}")
        assert p5b_gaps.maybe_continue(ctx, 1) is False
        assert ctx.llm.calls == 0
        assert store.planned_queries(run_id, 2) == []
        reasons = [e["attributes"].get("reason") for e in store.events(run_id)
                   if e["kind"] == "gap_analysis"]
        assert reasons == ["covered"]
    finally:
        store.close()


def test_unresolved_subquestion_triggers_bounded_follow_up_and_persists_provenance(tmp_path):
    store, cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        page_id, _ = store.upsert_page(
            "project", "https://example.org/a", "https://example.org/a", "example.org", 1
        )
        store.link_run_page_subquestion(run_id, page_id, sq_ids[0], 1)
        _verify_claim(store, run_id, page_id, sq_ids[0])
        ctx.llm = GapPlanner([
            {"subquestion": sq_ids[1], "query": "subquestion two official statistics"},
            {"subquestion": 9999, "query": "unknown subquestion ignored"},
        ])
        assert p5b_gaps.maybe_continue(ctx, 1) is True
        planned = store.planned_queries(run_id, 2)
        assert [row["q"] for row in planned] == ["subquestion two official statistics"]
        assert planned[0]["subquestion_id"] == sq_ids[1]
        assert store.run(run_id)["pass_no"] == 2
        assert ctx.run["pass_no"] == 2
        events = [e for e in store.events(run_id) if e["kind"] == "gap_queries"]
        assert events and events[0]["attributes"]["pass_no"] == 2
        assert cfg.gap.max_passes == 2
    finally:
        store.close()


def test_verified_claim_from_prior_run_on_linked_page_counts_for_coverage(tmp_path):
    store, _cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        page_id, _ = store.upsert_page(
            "project", "https://example.org/reused", "https://example.org/reused",
            "example.org", 2,
        )
        store.link_run_page_subquestion(run_id, page_id, sq_ids[0], 2)
        _verify_claim(store, "r-previous-run", page_id)
        coverage = p5b_gaps.coverage_snapshot(store, run_id, "project")
        assert coverage[0]["verified_claims"] == 1
        assert coverage[0]["resolved"] is True
        assert coverage[1]["verified_claims"] == 0
    finally:
        store.close()


def test_duplicate_queries_are_filtered_and_produce_no_follow_up(tmp_path):
    store, _cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        store.add_query(run_id, sq_ids[0], "Already searched query", "test", 3)
        store.add_query(run_id, sq_ids[1], "Other searched query", "test", 3)
        ctx.llm = GapPlanner([
            {"subquestion": sq_ids[0], "query": "already searched query"},
            {"subquestion": sq_ids[1], "query": "  Other searched query  "},
        ])
        assert p5b_gaps.maybe_continue(ctx, 1) is False
        assert store.planned_queries(run_id, 2) == []
        assert store.run(run_id)["pass_no"] == 1
        reasons = [e["attributes"].get("reason") for e in store.events(run_id)
                   if e["kind"] == "gap_analysis"]
        assert reasons == ["no_new_queries"]
    finally:
        store.close()


def test_planner_failure_falls_back_to_unique_heuristic_queries(tmp_path):
    store, _cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        ctx.llm = GapPlanner(fail=True)
        assert p5b_gaps.maybe_continue(ctx, 1) is True
        planned = store.planned_queries(run_id, 2)
        assert len(planned) == 4
        assert len({row["q"].lower() for row in planned}) == 4
    finally:
        store.close()


def test_budget_gate_level_stops_follow_up_without_calling_planner(tmp_path):
    store, _cfg, run_id, _sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        store.log(run_id, "llm", model="m", phase="p5", in_tokens=60_000, out_tokens=0)
        assert ctx.gate.level() > 0
        ctx.llm = GapPlanner([{"subquestion": 1, "query": "should not be used"}])
        assert p5b_gaps.maybe_continue(ctx, 1) is False
        assert ctx.llm.calls == 0
        assert store.planned_queries(run_id, 2) == []
        reasons = [e["attributes"].get("reason") for e in store.events(run_id)
                   if e["kind"] == "gap_analysis"]
        assert reasons == ["budget"]
    finally:
        store.close()


def test_pass_limit_stops_follow_up(tmp_path):
    store, _cfg, run_id, _sq_ids, ctx, _logs = _setup(tmp_path, gap_max_passes=2)
    try:
        ctx.llm = GapPlanner([{"subquestion": 1, "query": "never planned"}])
        assert p5b_gaps.maybe_continue(ctx, 2) is False
        assert ctx.llm.calls == 0
        reasons = [e["attributes"].get("reason") for e in store.events(run_id)
                   if e["kind"] == "gap_analysis"]
        assert reasons == ["max_passes"]
    finally:
        store.close()


def test_page_budget_stops_follow_up_without_calling_planner(tmp_path):
    store, cfg, run_id, _sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        cfg.budget.max_pages = 1
        page_id, _ = store.upsert_page(
            "project", "https://example.org/a", "https://example.org/a", "example.org", 1
        )
        store.link_run_page(run_id, page_id, "fetched", pass_no=1)
        ctx.llm = GapPlanner([{"subquestion": 1, "query": "should not be used"}])
        assert p5b_gaps.maybe_continue(ctx, 1) is False
        assert ctx.llm.calls == 0
        assert store.planned_queries(run_id, 2) == []
        reasons = [e["attributes"].get("reason") for e in store.events(run_id)
                   if e["kind"] == "gap_analysis"]
        assert reasons == ["page_budget"]
    finally:
        store.close()


def test_follow_up_queries_are_capped_per_subquestion(tmp_path):
    store, cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        cfg.gap.max_queries_per_subquestion = 2
        ctx.llm = GapPlanner([
            {"subquestion": sq_ids[1], "query": f"query {index}"}
            for index in range(4)
        ])
        assert p5b_gaps.maybe_continue(ctx, 1) is True
        planned = store.planned_queries(run_id, 2)
        assert [row["q"] for row in planned] == ["query 0", "query 1"]
    finally:
        store.close()


def test_follow_up_find_does_not_demote_previously_fetched_pages(tmp_path):
    store, cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        store.set_run(run_id, pass_no=2)
        ctx.run = store.run(run_id)
        page_id, _ = store.upsert_page(
            "project", "https://example.org/a", "https://example.org/a", "example.org", 1
        )
        store.set_page(page_id, status="fetched", sha="abc", chars=2000)
        store.link_run_page(run_id, page_id, "fetched", rank=3, pass_no=1)
        store.add_query(run_id, sq_ids[1], "follow up", "", 0, pass_no=2, status="planned")

        class FollowUpSearch:
            def search(self, query, n=None):
                return [Result("Title", "https://example.org/a", "snippet", "test")]

            def backend(self):
                return "test"

        ctx.search = FollowUpSearch()
        ctx.reranker = None
        p2_find.run(ctx)
        pages = store.run_pages(run_id)
        assert [page["id"] for page in pages["fetched"]] == [page_id]
        assert "known" not in pages
        assert store.pages_ingested(run_id) == 1
        queries = store.run_queries(run_id)
        assert queries[-1]["status"] == "done"
        rows = store.conn.execute(
            "SELECT subquestion_id FROM run_page_subquestions WHERE run_id = ?"
            " AND page_id = ?", (run_id, page_id)
        ).fetchall()
        assert {int(row[0]) for row in rows} == {sq_ids[1]}
        assert cfg.run.project == "project"
    finally:
        store.close()


def test_fetch_failure_then_follow_up_search_failure_ends_cleanly_with_gap(
    tmp_path, monkeypatch
):
    from dr.clean.extract import Fetched

    store, cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        cfg.budget.max_pages = 4
        page_id, _ = store.upsert_page(
            "project", "https://a.example/x", "https://a.example/x", "a.example", 2
        )
        store.link_run_page(run_id, page_id, "candidate", rank=1, pass_no=1)

        def flaky_fetch(url, paths, **kwargs):
            return Fetched(url=url, reason="network:ConnectError"), None, 5

        monkeypatch.setattr("dr.phases.p3_fetch.fetch_and_store", flaky_fetch)
        p3_fetch.run(ctx)
        assert store.run_pages(run_id)["rejected"][0]["id"] == page_id
        assert store.pages_ingested(run_id) == 0

        ctx.llm = GapPlanner([{"subquestion": sq_ids[0], "query": "follow up query"}])
        assert p5b_gaps.maybe_continue(ctx, 1) is True
        ctx.run = store.run(run_id)

        class EmptySearch:
            def search(self, query, n=None):
                return []

            def backend(self):
                return "test"

        ctx.search = EmptySearch()
        ctx.reranker = None
        p2_find.run(ctx)
        queries = store.run_queries(run_id)
        assert queries[-1]["q"] == "follow up query"
        assert queries[-1]["status"] == "done"
        assert queries[-1]["n_results"] == 0
        assert store.pages_ingested(run_id) == 0
        assert p5b_gaps.maybe_continue(ctx, 2) is False
    finally:
        store.close()


def test_transient_fetch_failure_in_pass_one_recovers_in_follow_up_pass(
    tmp_path, monkeypatch
):
    from dr.clean.extract import Fetched

    store, cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        cfg.budget.max_pages = 4
        page_a, _ = store.upsert_page(
            "project", "https://a.example/x", "https://a.example/x", "a.example", 2
        )
        store.link_run_page(run_id, page_a, "candidate", rank=1, pass_no=1)

        def fetch_and_store(url, paths, **kwargs):
            if "a.example" in url:
                return Fetched(url=url, reason="http-503"), None, 5
            return Fetched(
                url=url, ok=True, text="evidence text " * 100, title="Follow up page"
            ), "sha-follow-up", 7

        monkeypatch.setattr("dr.phases.p3_fetch.fetch_and_store", fetch_and_store)
        p3_fetch.run(ctx)
        assert store.pages_ingested(run_id) == 0

        ctx.llm = GapPlanner([{"subquestion": sq_ids[0], "query": "follow up query"}])
        assert p5b_gaps.maybe_continue(ctx, 1) is True
        ctx.run = store.run(run_id)

        class OneResultSearch:
            def search(self, query, n=None):
                return [Result("Follow up page", "https://b.example/y", "snippet", "test")]

            def backend(self):
                return "test"

        ctx.search = OneResultSearch()
        ctx.reranker = None
        p2_find.run(ctx)
        p3_fetch.run(ctx)
        fetched = store.run_pages(run_id)["fetched"]
        assert [page["url"] for page in fetched] == ["https://b.example/y"]
        assert fetched[0]["pass_no"] == 2
        assert store.pages_ingested(run_id) == 1
    finally:
        store.close()


class FakeLLM:
    def close(self):
        pass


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


def _execute_with_fake_phases(tmp_path, monkeypatch, *, phase="p0", pass_no=1,
                              continue_once=True):
    store = Store(tmp_path / "test.sqlite")
    cfg = load_config(None)
    cfg.run.project = "project"
    cfg.run.question = "Question?"
    paths = project_paths(tmp_path / "data", "project")
    run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
    store.add_subquestions(run_id, [{"question": "Subquestion", "queries": ["q"]}])
    if phase != "p0" or pass_no != 1:
        store.set_run(run_id, phase=phase, pass_no=pass_no, status="stopped")
    calls: list[tuple[str, int]] = []

    def make(name):
        def fn(ctx):
            calls.append((name, int(ctx.store.run(ctx.run_id)["pass_no"])))
            if name == "p5":
                # Mark the subquestion covered so the real report has evidence.
                store.conn.execute(
                    "UPDATE claims SET status = 'verified' WHERE 1 = 0"
                )
                store.conn.commit()
        return fn

    monkeypatch.setattr("dr.pipeline.LLM", lambda *args, **kwargs: FakeLLM())
    monkeypatch.setattr("dr.pipeline.VStore", FakeVStore)
    monkeypatch.setattr("dr.pipeline.Search", FakeSearch)
    monkeypatch.setattr(
        "dr.pipeline.PHASE_FNS",
        {name: make(name) for name in ("p0", "p1", "p2", "p3", "p4", "p5", "p6")},
    )
    monkeypatch.setattr(
        "dr.pipeline.write_outputs",
        lambda ctx, status, error: {"run_id": ctx.run_id, "status": status},
    )
    decisions = iter([continue_once, False])

    def fake_gap(ctx, current_pass):
        calls.append(("p5b", current_pass))
        if next(decisions, False):
            ctx.store.set_run(ctx.run_id, pass_no=current_pass + 1)
            ctx.run["pass_no"] = current_pass + 1
            return True
        return False

    monkeypatch.setattr(p5b_gaps, "maybe_continue", fake_gap)
    return store, cfg, paths, run_id, calls


def test_pipeline_runs_bounded_follow_up_pass_then_synthesis(tmp_path, monkeypatch):
    store, cfg, paths, run_id, calls = _execute_with_fake_phases(
        tmp_path, monkeypatch, continue_once=True
    )
    try:
        summary = execute(cfg, paths, run_id, store, log=lambda _: None)
        assert summary["status"] == "done"
        phases = [name for name, _ in calls]
        assert phases == [
            "p0", "p1", "p2", "p3", "p4", "p5", "p5b",
            "p2", "p3", "p4", "p5", "p5b", "p6",
        ]
        assert [num for name, num in calls if name == "p2"] == [1, 2]
        assert [num for name, num in calls if name == "p6"] == [2]
    finally:
        store.close()


def test_resume_inside_follow_up_pass_does_not_repeat_completed_phases(tmp_path, monkeypatch):
    store, cfg, paths, run_id, calls = _execute_with_fake_phases(
        tmp_path, monkeypatch, phase="p3", pass_no=2, continue_once=False
    )
    try:
        summary = execute(cfg, paths, run_id, store, log=lambda _: None)
        assert summary["status"] == "done"
        phases = [name for name, _ in calls]
        assert phases == ["p3", "p4", "p5", "p5b", "p6"]
        assert all(num == 2 for _, num in calls)
    finally:
        store.close()


def test_resume_with_planned_follow_up_queries_enters_p2(tmp_path, monkeypatch):
    store, _cfg, _paths, run_id, calls = _execute_with_fake_phases(
        tmp_path, monkeypatch, phase="p5", pass_no=2, continue_once=False
    )
    try:
        sq_id = int(store.subquestions(run_id)[0]["id"])
        store.add_query(
            run_id, sq_id, "queued follow-up", "test", 0, pass_no=2, status="planned",
        )
        summary = execute(_cfg, _paths, run_id, store, log=lambda _: None)
        assert summary["status"] == "done"
        phases = [name for name, _ in calls]
        assert phases == ["p2", "p3", "p4", "p5", "p5b", "p6"]
        assert all(num == 2 for _, num in calls)
    finally:
        store.close()


def test_zero_evidence_report_explains_gap_without_manufacturing_claims(tmp_path):
    store, cfg, run_id, _sq_ids, ctx, _logs = _setup(tmp_path, gap_max_passes=2)
    try:
        store.set_run(run_id, pass_no=2)
        ctx.run = store.run(run_id)
        ctx.llm = SimpleNamespace(
            embed=lambda texts: [[1.0, 0.0] for _ in texts],
            structured=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no writer call")),
        )
        assert p5b_gaps.maybe_continue(ctx, 2) is False
        write_report(ctx)
        report = (ctx.paths.run_dir(run_id) / "report.md").read_text(encoding="utf-8")
        assert "No claims were extracted" in report
        assert "Research passes run: 2" in report
        assert "coverage gap" in report
        assert "does not manufacture claims" in report
        assert store.conn.execute(
            "SELECT COUNT(*) FROM claims WHERE run_id = ?", (run_id,)
        ).fetchone()[0] == 0
    finally:
        store.close()


def test_report_attributes_conflicting_values_across_distinct_domains(tmp_path):
    store, cfg, run_id, sq_ids, ctx, _logs = _setup(tmp_path)
    try:
        cfg.quality.min_claim_relevance = 0.0
        page_a, _ = store.upsert_page(
            "project", "https://a.example/report", "https://a.example/report", "a.example", 2
        )
        page_b, _ = store.upsert_page(
            "project", "https://b.example/report", "https://b.example/report", "b.example", 2
        )
        for index, (page, obj) in enumerate(
            ((page_a, "10 GWh"), (page_b, "20 GWh")), 1
        ):
            store.conn.execute(
                "INSERT INTO claims (project, run_id, subject, predicate, object, quote,"
                " source_page, evidence_id, status, contested, confidence)"
                " VALUES ('project', ?, 'Capacity', 'is', ?, 'quote', ?, ?, 'verified', 1, 0.8)",
                (run_id, obj, page, f"EV-{index:05d}"),
            )
            store.link_run_page_subquestion(run_id, page, sq_ids[0])
        store.conn.commit()
        ctx.llm = SimpleNamespace(
            embed=lambda texts: [[1.0, 0.0] for _ in texts],
            structured=lambda *a, **k: {
                "title": "Capacity", "body": "Value one [EV-00001]. Value two [EV-00002]."
            },
        )
        stats = write_report(ctx)
        report = (ctx.paths.run_dir(run_id) / "report.md").read_text(encoding="utf-8")
        assert stats["conflicts"] == 1
        assert "Conflicting values across sources" in report
        assert "Sources disagree on Capacity (is)" in report
        assert "a.example reports \"10 GWh\" [EV-00001]" in report
        assert "b.example reports \"20 GWh\" [EV-00002]" in report
        manifest_stats = json.loads(store.conn.execute(
            "SELECT body FROM notes WHERE run_id = ? AND kind = 'report' ORDER BY id DESC LIMIT 1",
            (run_id,),
        ).fetchone()[0])
        assert manifest_stats["conflicts"] == 1
        assert manifest_stats["passes"] >= 1
    finally:
        store.close()
