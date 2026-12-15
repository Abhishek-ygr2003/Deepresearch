from types import SimpleNamespace

from dr.config import load_config
from dr.phases.p2_find import run
from dr.store import Store
from dr.tools.search import Result


class FakeSearch:
    def backend(self):
        return "test"

    def search(self, query, n=None):
        return [
            Result("Research", "https://www.nature.com/articles/example"),
            Result("General", "https://en.wikipedia.org/wiki/Example"),
        ]


class ReverseReranker:
    def rerank(self, query, results):
        return list(reversed(results))


def test_find_applies_maximum_source_tier(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        run_id = store.new_run("project", "question", cfg.model_dump())
        store.add_subquestions(run_id, [{"question": "topic", "queries": ["topic"]}])
        ctx = SimpleNamespace(
            cfg=cfg,
            store=store,
            run_id=run_id,
            search=FakeSearch(),
            log=lambda message: None,
        )

        cfg.quality.max_source_tier = 2
        run(ctx)

        rows = store.conn.execute(
            "SELECT domain, tier FROM pages WHERE project = 'project'"
        ).fetchall()
        assert [(row["domain"], row["tier"]) for row in rows] == [("nature.com", 2)]

        cfg.quality.max_source_tier = 3
        run(ctx)
        rows = store.conn.execute(
            "SELECT domain, tier FROM pages WHERE project = 'project' ORDER BY tier"
        ).fetchall()
        assert [(row["domain"], row["tier"]) for row in rows] == [
            ("nature.com", 2),
            ("en.wikipedia.org", 3),
        ]
    finally:
        store.close()


def test_find_persists_reranked_result_order(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        run_id = store.new_run("project", "question", cfg.model_dump())
        store.add_subquestions(run_id, [{"question": "topic", "queries": ["topic"]}])
        ctx = SimpleNamespace(
            cfg=cfg,
            store=store,
            run_id=run_id,
            search=FakeSearch(),
            reranker=ReverseReranker(),
            log=lambda message: None,
        )

        run(ctx)

        rows = store.conn.execute(
            "SELECT p.domain, rp.rank FROM run_pages rp JOIN pages p ON p.id = rp.page_id"
            " WHERE rp.run_id = ? ORDER BY rp.rank",
            (run_id,),
        ).fetchall()
        assert [(row["domain"], row["rank"]) for row in rows] == [
            ("en.wikipedia.org", 1),
            ("nature.com", 2),
        ]
    finally:
        store.close()
