"""Concurrency tests: thread-local connections and atomic budget reservations."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier

from dr.budget import BudgetExceeded, Gate
from dr.config import BudgetCfg
from dr.store import Store


def test_parallel_writers_use_separate_connections_without_locking_errors(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        worker_count, per_worker = 8, 40

        def write(worker: int) -> None:
            for index in range(per_worker):
                store.add_event(run_id, "log", f"w{worker}-{index}")

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            list(pool.map(write, range(worker_count)))

        count = store.conn.execute(
            "SELECT COUNT(*) FROM run_events WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        assert count == worker_count * per_worker
        assert store.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        store.close()


def test_connections_are_thread_local(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        main_conn = store.conn
        with ThreadPoolExecutor(max_workers=1) as pool:
            other_conn = pool.submit(lambda: store.conn).result()
        assert other_conn is not main_conn
    finally:
        store.close()


def test_reservations_never_overshoot_the_cap(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        cfg = BudgetCfg(max_tokens=1000)
        gate = Gate(store, run_id, cfg, datetime.now(timezone.utc))
        workers = 20
        barrier = Barrier(workers)

        def reserve(_: int) -> int | None:
            barrier.wait()
            try:
                return gate.check_llm(40, 60, "p4")
            except BudgetExceeded:
                return None

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(reserve, range(workers)))

        granted = [rid for rid in results if rid is not None]
        assert len(granted) == 10  # 10 x 100 tokens fits exactly; the other 10 are refused
        assert store.reserved_tokens(run_id) == 1000

        for rid in granted:
            gate.release(rid)
        assert store.reserved_tokens(run_id) == 0
    finally:
        store.close()


def test_release_after_record_clears_reservation_and_keeps_ledger(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        gate = Gate(store, run_id, BudgetCfg(max_tokens=1000), datetime.now(timezone.utc))

        reservation = gate.check_llm(400, 100, "p1")
        assert reservation is not None
        assert store.reserved_tokens(run_id) == 500

        gate.record_llm("model", 390, 80, 120, "p1")
        gate.release(reservation)

        assert store.reserved_tokens(run_id) == 0
        totals = store.totals(run_id)
        assert totals["in"] == 390 and totals["out"] == 80 and totals["calls"] == 1
    finally:
        store.close()


def test_llm_releases_reservation_when_the_call_fails(tmp_path, monkeypatch):
    from dr.config import load_config
    from dr.llm import LLM, LLMError

    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        cfg = load_config(None)
        gate = Gate(store, run_id, cfg.budget, datetime.now(timezone.utc))
        llm = LLM(cfg.models, gate)

        def fail(payload):
            raise LLMError("endpoint exploded", retryable=False)

        monkeypatch.setattr(llm, "_post_chat", fail)
        try:
            try:
                llm.chat("model", [{"role": "user", "content": "hi"}], max_tokens=50)
            except LLMError:
                pass
            assert store.reserved_tokens(run_id) == 0
        finally:
            llm.close()
    finally:
        store.close()


def test_check_llm_refusal_leaves_no_reservation(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        gate = Gate(store, run_id, BudgetCfg(max_tokens=100), datetime.now(timezone.utc))
        try:
            gate.check_llm(200, 0, "p4")
        except BudgetExceeded:
            pass
        assert store.reserved_tokens(run_id) == 0
    finally:
        store.close()
