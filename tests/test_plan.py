from types import SimpleNamespace

from dr.phases.p1_plan import _area_queries, run


class FakeStore:
    def __init__(self):
        self.plan = []

    def subquestions(self, run_id):
        return []

    def add_subquestions(self, run_id, plan):
        self.plan = plan


class ShortPlanner:
    def __init__(self):
        self.prompt = ""

    def structured(self, model, system, prompt, schema, **kwargs):
        self.prompt = prompt
        return {
            "subquestions": [
                {"question": f"Planner topic {index}", "queries": [f"search topic {index}"]}
                for index in range(7)
            ]
        }


def test_planner_preserves_every_numbered_research_area():
    question = """Evaluate storage growth.

Investigate these areas:
1. Market reality: installed capacity versus announced capacity.
2. Government policies: VGF and regulations.
3. Economics: battery prices and project costs.
4. Technology: LFP, NMC, sodium-ion and flow batteries.
5. Manufacturing: domestic capability versus imports.
6. Infrastructure: grid readiness and transmission.
7. Competition: compare India, China, USA and Europe.
8. 2030 forecast: optimistic, realistic and pessimistic scenarios.
1. The most important question: Are targets achievable?
"""
    planner = ShortPlanner()
    store = FakeStore()
    ctx = SimpleNamespace(
        store=store,
        run_id="run-1",
        cfg=SimpleNamespace(
            run=SimpleNamespace(
                question=question,
                deliverable=SimpleNamespace(kind="report", sections=7, audience="technical"),
            ),
            budget=SimpleNamespace(max_subquestions=20),
            models=SimpleNamespace(planner="local"),
        ),
        llm=planner,
        log=lambda message: None,
    )

    run(ctx)

    assert len(store.plan) == 8
    assert store.plan[0]["question"].startswith("Market reality:")
    assert store.plan[-1]["question"].startswith("2030 forecast:")
    assert "Target exactly 8" in planner.prompt
    assert all(len(item["queries"]) >= 1 for item in store.plan)


def test_area_queries_stays_neutral_without_india_bias():
    queries = _area_queries("European grid storage")
    assert queries
    assert all("india" not in query.lower() for query in queries)
    assert any("European grid storage" in query for query in queries)
