"""Unit tests for the budget Gate, using a stub store (plus one real-store check)."""

from datetime import datetime, timezone

import pytest

from dr.budget import BudgetExceeded, Gate, Stopped
from dr.config import BudgetCfg
from dr.store import Store


class StubStore:
    """Minimal stand-in exposing exactly what Gate calls."""

    def __init__(self, tokens_in=0, tokens_out=0, pages=0, stop=False):
        self._tokens = {"in": tokens_in, "out": tokens_out, "calls": 0}
        self._pages = pages
        self._stop = stop
        self.logs = []

    def totals(self, run_id):
        return dict(self._tokens)

    def pages_ingested(self, run_id):
        return self._pages

    def stop_requested(self, run_id):
        return self._stop

    def log(self, run_id, kind, **kw):
        self.logs.append((kind, kw))
        if kind == "llm":
            self._tokens["in"] += kw.get("in_tokens", 0)
            self._tokens["out"] += kw.get("out_tokens", 0)
            self._tokens["calls"] += 1


def make_gate(store, **cfg_kw):
    cfg = BudgetCfg(wall_clock_min=60, max_pages=10, max_tokens=1000, soft_stop_ratio=0.8, **cfg_kw)
    return Gate(store, "run-1", cfg, started_at=datetime.now(timezone.utc))


@pytest.mark.parametrize(
    "used,expected_level",
    [(0, 0), (400, 0), (499, 0), (600, 1), (799, 1), (850, 2), (940, 2), (970, 3), (1000, 3)],
)
def test_gate_level_thresholds(used, expected_level):
    gate = make_gate(StubStore(tokens_in=used))
    assert gate.level() == expected_level


def test_check_llm_allows_under_cap_and_refuses_projection_over_cap():
    gate = make_gate(StubStore(tokens_in=600, tokens_out=100))
    gate.check_llm(100, 100, "p4")  # projected 900 <= 1000
    with pytest.raises(BudgetExceeded):
        gate.check_llm(301, 0, "p4")  # projected 1001 > 1000


def test_check_llm_honors_stop_requested_before_dispatch():
    gate = make_gate(StubStore(stop=True))

    with pytest.raises(Stopped):
        gate.check_llm(1, 1, "p4")


def test_check_page_refuses_at_max_pages():
    make_gate(StubStore(pages=9)).check_page()
    with pytest.raises(BudgetExceeded):
        make_gate(StubStore(pages=10)).check_page()


def test_check_phase_stopped_takes_priority_then_budget():
    with pytest.raises(Stopped):
        make_gate(StubStore(stop=True)).check_phase("p2")
    with pytest.raises(BudgetExceeded):
        make_gate(StubStore(tokens_in=1000)).check_phase("p2")
    make_gate(StubStore(tokens_in=100)).check_phase("p2")  # no raise


def test_page_cap_does_not_block_phase_progression():
    gate = make_gate(StubStore(pages=10))

    gate.check_phase("p3")
    gate.check_phase("p4")
    gate.check_phase("p5")
    gate.check_phase("p6")
    with pytest.raises(BudgetExceeded):
        gate.check_page()


def test_record_llm_delegates_to_store_log():
    store = StubStore()
    gate = make_gate(store)
    gate.record_llm("some-model", 120, 30, 450, "p1")
    assert store.logs == [("llm", {"model": "some-model", "phase": "p1",
                                    "in_tokens": 120, "out_tokens": 30, "wall_ms": 450})]
    assert store.totals("run-1")["in"] == 120


def test_snapshot_shape():
    gate = make_gate(StubStore(tokens_in=250, tokens_out=50, pages=3))
    snap = gate.snapshot()
    assert snap["tokens_in"] == 250 and snap["tokens_out"] == 50
    assert snap["pages"] == 3
    assert snap["caps"]["max_tokens"] == 1000
    assert 0.29 <= snap["ratio"] <= 0.31


def test_real_store_roundtrip(tmp_path):
    store = Store(str(tmp_path / "test.sqlite"))
    run_id = store.new_run("test-project", "a question?", {})
    gate = make_gate(store)
    gate.run_id = run_id
    gate.record_llm("m", 500, 250, 100, "p0")
    totals = store.totals(run_id)
    assert totals["in"] == 500 and totals["out"] == 250 and totals["calls"] == 1
    assert not store.stop_requested(run_id)
    assert store.request_stop(run_id)
    assert store.stop_requested(run_id)
    store.close()
