"""Golden end-to-end run on a fixture site with a fake OpenAI-compatible model server.

No external network is used: search and fetch are replaced with deterministic fixture
readers, while the real pipeline, SQLite store, wiki graph, report synthesis, and HTTP
LLM client all run against the loopback model server.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from dr.clean.chunk import sha_bytes, sha_of
from dr.clean.extract import Fetched, extract, extract_pdf
from dr.config import load_config
from dr.pipeline import execute
from dr.projects import project_paths
from dr.store import Store
from dr.tools.search import Result

SITE = Path(__file__).resolve().parent / "fixtures" / "site"
FIXTURE_URLS = [
    *[f"https://fixture.test/page{index}.html" for index in range(1, 9)],
    "https://fixture.test/paper.pdf",
    "https://fixture.test/missing.html",
]


class FixtureSearch:
    def __init__(self, cfg):
        self.cfg = cfg

    def backend(self) -> str:
        return "fixture"

    def search(self, query: str, n: int | None = None) -> list[Result]:
        limit = n or self.cfg.results_per_query
        results = [
            Result(
                title=f"Fixture source {Path(urlsplit(url).path).name}",
                url=url,
                snippet=f"Fixture search result for {query}",
                engine="fixture",
            )
            for url in FIXTURE_URLS
        ]
        return results[:limit]


def _fake_fetch_and_store(url: str, paths, *, timeout: float = 20.0,
                          save: bool = True, fetch_cfg=None, limiter=None):
    started = time.perf_counter()
    name = Path(urlsplit(url).path).name
    target = SITE / name
    if name == "missing.html" or not target.is_file():
        result = Fetched(url=url, reason="network:fixture-missing")
        return result, None, int((time.perf_counter() - started) * 1000)

    if name.endswith(".pdf"):
        data = target.read_bytes()
        text, meta = extract_pdf(data)
        result = Fetched(
            url=url,
            final_url=url,
            status=200,
            content_type="application/pdf",
            data=data,
            text=text,
            title=meta.get("title", ""),
            published_date=meta.get("published_date"),
            lang=meta.get("lang"),
            ok=True,
        )
        sha = sha_bytes(data)
        if save:
            (paths.raw / f"{sha}.pdf").write_bytes(data)
            if text:
                (paths.clean / f"{sha}.txt").write_text(text, encoding="utf-8")
    else:
        html = target.read_text(encoding="utf-8")
        text, meta = extract(html, url)
        result = Fetched(
            url=url,
            final_url=url,
            status=200,
            content_type="text/html",
            html=html,
            text=text,
            title=meta.get("title", ""),
            published_date=meta.get("published_date"),
            lang=meta.get("lang"),
            ok=True,
        )
        sha = sha_of(html)
        if save:
            (paths.raw / f"{sha}.html").write_text(html, encoding="utf-8")
            if text:
                (paths.clean / f"{sha}.txt").write_text(text, encoding="utf-8")
    return result, sha, int((time.perf_counter() - started) * 1000)


def _messages(payload: dict) -> str:
    return "\n".join(str(item.get("content", "")) for item in payload.get("messages", []))


def _plan_handler(payload, count):
    return json.dumps({
        "subquestions": [
            {
                "question": "Installed grid battery storage capacity in 2026",
                "queries": ["grid battery storage capacity 2026"],
            },
            {
                "question": "Battery storage costs and technology trends",
                "queries": ["battery storage costs technology 2026"],
            },
        ]
    })


def _claims_handler(payload, count):
    user = _messages(payload)
    matches = list(re.finditer(r"(?m)^\[(\d+)\]\s+", user))
    claims = []
    for position, match in enumerate(matches):
        index = int(match.group(1))
        end = matches[position + 1].start() if position + 1 < len(matches) else len(user)
        chunk = user[match.end():end].strip()
        lines = [line.strip() for line in chunk.splitlines() if line.strip()]
        if not lines:
            continue
        subject = lines[0][:80]
        sentences = [
            sentence.strip()
            for line in lines[1:]
            for sentence in re.split(r"(?<=[.!?])\s+", line)
            if sentence.strip()
        ]
        quote = next((
            sentence for sentence in sentences
            if 15 <= len(sentence) <= 190 and len(sentence.split()) <= 20
        ), "")
        if not quote:
            continue
        obj = quote.rstrip(".!?").strip()
        claims.append({
            "chunk": index,
            "subject": subject,
            "predicate": "reported",
            "object": obj,
            "quote": quote,
        })
    return json.dumps({"claims": claims})


def _verify_handler(payload, count):
    user = _messages(payload)
    results = []
    for line in user.splitlines():
        match = re.match(r"^\[(\d+)\] source chunk \[(\d+)\]: (.*)$", line)
        if not match:
            continue
        index = int(match.group(1))
        body = match.group(3)
        if "zero by 2030" in body:
            results.append({
                "claim": index,
                "verdict": "contradicted",
                "quote_ok": True,
                "reason": "The chunk states this only as a disputed forecast.",
            })
        else:
            results.append({
                "claim": index,
                "verdict": "supported",
                "quote_ok": True,
                "reason": "The chunk states the claim directly.",
            })
    return json.dumps({"results": results})


def _writer_handler(payload, count):
    user = _messages(payload)
    cards = re.findall(r"(?m)^\[(EV-\d{5})\]\s+(.+)$", user)
    sentences = []
    for evidence, card in cards:
        parts = [part.strip() for part in card.split("|")]
        value = parts[-1] if parts else card
        sentences.append(f"Evidence confirms {value} [{evidence}].")
    if not sentences:
        sentences = ["No supported claim was available for this section."]
    return json.dumps({
        "title": "Grid storage evidence",
        "body": " ".join(sentences),
    })


def _configure(server, monkeypatch):
    monkeypatch.setenv("DR_GOLDEN_SECRET", "sk-golden-secret-do-not-leak")
    cfg = load_config(None)
    cfg.run.project = "golden"
    cfg.run.question = "How is grid battery storage scaling in 2026?"
    cfg.run.deliverable.sections = 2
    cfg.models.base_url = server.base_url
    cfg.models.backend = "openai"
    cfg.models.api_key_env = "DR_GOLDEN_SECRET"
    cfg.models.planner = "fake-planner"
    cfg.models.extractor = "fake-extractor"
    cfg.models.verifier = "fake-verifier"
    cfg.models.writer = "fake-writer"
    cfg.models.embedder = "fake-embedder"
    cfg.models.request_timeout_s = 10
    cfg.budget.wall_clock_min = 5
    cfg.budget.max_pages = 20
    cfg.budget.max_tokens = 500_000
    cfg.budget.max_subquestions = 4
    cfg.quality.min_extract_chars = 200
    cfg.quality.min_claim_relevance = 0.0
    cfg.gap.max_passes = 1
    cfg.search.results_per_query = len(FIXTURE_URLS)
    cfg.concurrency.fetches = 2
    cfg.concurrency.searches = 2
    return cfg


def _norm(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


def test_golden_pipeline_produces_cited_verified_report_and_resumes(tmp_path, model_server,
                                                                     monkeypatch):
    cfg = _configure(model_server, monkeypatch)
    model_server.handle("research_plan", _plan_handler)
    model_server.handle("claims", _claims_handler)
    model_server.handle("verification", _verify_handler)
    model_server.handle("report_section", _writer_handler)

    monkeypatch.setattr("dr.pipeline.Search", FixtureSearch)
    monkeypatch.setattr("dr.phases.p3_fetch.fetch_and_store", _fake_fetch_and_store)

    data_dir = tmp_path / "data"
    paths = project_paths(data_dir, cfg.run.project)
    store = Store(paths.db)
    started = time.perf_counter()
    try:
        run_id = store.new_run(cfg.run.project, cfg.run.question, cfg.model_dump())
        logs: list[str] = []
        summary = execute(cfg, paths, run_id, store, log=logs.append)
        elapsed = time.perf_counter() - started
        assert elapsed < 30, f"golden E2E took {elapsed:.1f}s"

        run = store.run(run_id)
        assert summary["status"] == "done"
        assert run["phase"] == "done"
        assert summary["counts"]["fetched"] == 9
        assert summary["counts"]["rejected"] == 1
        assert summary["counts"]["chunks"] == 9

        run_dir = paths.run_dir(run_id)
        for filename in (
            "report.md", "coverage.md", "graph.graphml", "graph.svg", "run_manifest.json"
        ):
            assert (run_dir / filename).is_file(), filename

        claims = store.inspect_rows(run_id, "claims")
        assert len(claims) == 9
        statuses = [claim["status"] for claim in claims]
        assert statuses.count("verified") == 8
        assert statuses.count("contradicted") == 1
        by_evidence = {claim["evidence_id"]: claim for claim in claims}
        for claim in claims:
            chunk = store.chunk(claim["source_chunk"])
            assert chunk is not None
            assert _norm(claim["quote"]) in _norm(chunk["text"])
        assert all(re.fullmatch(r"EV-\d{5}", claim["evidence_id"]) for claim in claims)

        report = (run_dir / "report.md").read_text(encoding="utf-8")
        prose, _, appendix = report.partition("## Claims not used")
        assert prose and appendix
        cited = set(re.findall(r"\[(EV-\d{5})\]", prose))
        verified_ids = {
            claim["evidence_id"] for claim in claims if claim["status"] == "verified"
        }
        assert cited == verified_ids
        assert all(by_evidence[evidence]["status"] == "verified" for evidence in cited)

        rejected = [claim for claim in claims if claim["status"] == "contradicted"]
        assert len(rejected) == 1
        rejected_claim = rejected[0]
        assert rejected_claim["evidence_id"] in appendix
        assert rejected_claim["object"] in appendix
        assert rejected_claim["object"] not in prose
        assert "EV-99999" not in report
        assert "evil.com" not in report

        manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
        ledger = store.inspect_rows(run_id, "ledger")
        assert len(ledger) > 0
        assert manifest["budget"]["tokens_in"] == sum(row["in_tokens"] for row in ledger)
        assert manifest["budget"]["tokens_out"] == sum(row["out_tokens"] for row in ledger)
        assert manifest["budget"]["calls"] == len(ledger)
        assert any(row["kind"] == "llm" for row in ledger)
        assert any(row["kind"] == "fetch" for row in ledger)
        assert manifest["counts"]["vectors"] == 9
        coverage = (run_dir / "coverage.md").read_text(encoding="utf-8")
        assert "missing.html" in coverage
        assert "fixture.test" in coverage
        assert "<graphml" in (run_dir / "graph.graphml").read_text(encoding="utf-8")

        # Secrets only travel as an Authorization header; they never reach disk or logs.
        assert "sk-golden-secret-do-not-leak" not in "\n".join(logs)
        for filename in ("report.md", "coverage.md", "run_manifest.json", "graph.graphml"):
            assert "sk-golden-secret-do-not-leak" not in (run_dir / filename).read_text(
                encoding="utf-8"
            )
        assert "sk-golden-secret-do-not-leak" not in run["config_json"]
        assert set(manifest["prompts"]) == {
            "planner.plan", "planner.gaps", "extractor.claims", "verifier.verify",
            "writer.section", "writer.continue",
        }
        assert manifest["prompts"]["extractor.claims"]["source"] == "package"
        assert manifest["cache"]["llm_misses"] >= 1
        assert "sk-golden-secret-do-not-leak" not in json.dumps(store.events(run_id))
        assert model_server.requests, "expected real HTTP model calls"
        assert all(
            request["headers"].get("authorization") == "Bearer sk-golden-secret-do-not-leak"
            for request in model_server.requests
        )

        # A second execute on the finished run is a no-op resume with the same report.
        report_before = (run_dir / "report.md").read_text(encoding="utf-8")
        request_count = len(model_server.requests)
        summary_again = execute(cfg, paths, run_id, store, log=lambda _: None)
        assert summary_again["status"] == "done"
        assert (run_dir / "report.md").read_text(encoding="utf-8") == report_before
        assert len(model_server.requests) == request_count
        assert any(
            event["message"] == "run already finished; nothing to resume"
            for event in store.events(run_id)
        )
    finally:
        store.close()
