import threading
import time
from types import SimpleNamespace

from dr.config import load_config
from dr.phases.p2_find import run
from dr.store import Store
from dr.tools.search import Result


class IndexedSearch:
    def __init__(self, delay=0.0):
        self.delay = delay
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def backend(self):
        return "test"

    def search(self, query, n=None):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        if self.delay:
            time.sleep(self.delay)
        with self.lock:
            self.active -= 1
        return [Result(query, f"https://www.nature.com/articles/{query}")]


def _ctx(tmp_path, search, queries):
    store = Store(tmp_path / "test.sqlite")
    cfg = load_config(None)
    cfg.run.project = "project"
    run_id = store.new_run("project", "question", cfg.model_dump())
    store.add_subquestions(run_id, [{"question": "topic", "queries": queries}])
    ctx = SimpleNamespace(
        cfg=cfg, store=store, run_id=run_id, search=search,
        log=lambda message: None,
    )
    return ctx, store, cfg, run_id


def test_parallel_search_preserves_query_and_rank_order(tmp_path):
    queries = [f"q{i}" for i in range(8)]
    search = IndexedSearch(delay=0.02)
    ctx, store, cfg, run_id = _ctx(tmp_path, search, queries)
    cfg.concurrency.searches = 4
    try:
        run(ctx)
        assert search.max_active > 1, "queries did not run concurrently"
        assert search.max_active <= 4
        logged = [
            row["q"] for row in store.conn.execute(
                "SELECT q FROM queries WHERE run_id = ? ORDER BY id", (run_id,)
            )
        ]
        assert logged == queries
        pages = [
            row["url"] for row in store.conn.execute(
                "SELECT p.url FROM run_pages rp JOIN pages p ON p.id = rp.page_id"
                " WHERE rp.run_id = ? ORDER BY rp.rank, p.id",
                (run_id,),
            )
        ]
        assert pages == [f"https://www.nature.com/articles/{q}" for q in queries]
    finally:
        store.close()


def test_serial_search_setting_does_not_use_threads(tmp_path):
    search = IndexedSearch()
    ctx, store, cfg, run_id = _ctx(tmp_path, search, ["a", "b", "c"])
    cfg.concurrency.searches = 1
    try:
        run(ctx)
        assert search.max_active == 1
    finally:
        store.close()


def test_domain_deny_skips_matching_domains(tmp_path):
    ctx, store, cfg, run_id = _ctx(tmp_path, IndexedSearch(), ["q0", "q1"])
    cfg.quality.domain_deny = ["nature.com"]
    try:
        run(ctx)
        count = store.conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
        assert count == 0
    finally:
        store.close()
