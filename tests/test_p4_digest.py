"""Cross-page embedding batches in P4 digest."""

import hashlib
from types import SimpleNamespace

from dr.clean.chunk import sha_of
from dr.config import load_config
from dr.phases import p4_digest
from dr.projects import project_paths
from dr.store import Store


def test_batch_entries_respects_token_budget(monkeypatch):
    monkeypatch.setattr(p4_digest, "EMBED_TOKEN_BUDGET", 100)
    entries = [(0, i, "x" * 100) for i in range(5)]  # 25 tokens each
    batches = list(p4_digest._batch_entries(entries))
    assert [len(batch) for batch in batches] == [4, 1]
    assert [entry[1] for batch in batches for entry in batch] == [0, 1, 2, 3, 4]


def test_batch_entries_keeps_single_oversized_text():
    entries = [(0, 0, "x" * 40000)]  # 10k tokens > budget
    batches = list(p4_digest._batch_entries(entries))
    assert batches == [entries]


def _hash_vector(text):
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [float(digest[i % len(digest)]) / 255.0 for i in range(8)]


class RecordingLLM:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def embed(self, texts):
        from dr.llm import LLMError

        self.calls.append(list(texts))
        if self.fail:
            raise LLMError("embed down")
        return [_hash_vector(text) for text in texts]


class RecordingVStore:
    def __init__(self):
        self.rows = []
        self.batches = []

    def max_similarity(self, vector, k=3):
        return 0.0, None

    def add(self, rows):
        self.batches.append(len(rows))
        self.rows.extend(rows)

    def count(self):
        return len(self.rows)


def _digest_ctx(tmp_path, texts, llm):
    data_dir = tmp_path / "data"
    paths = project_paths(str(data_dir), "proj")
    paths.ensure()
    store = Store(paths.db)
    run_id = store.new_run("proj", "question", {})
    for index, text in enumerate(texts):
        sha = sha_of(text)
        (paths.clean / f"{sha}.txt").write_text(text, encoding="utf-8")
        page_id, _ = store.upsert_page(
            "proj", f"https://example.test/{index}", f"https://example.test/{index}",
            "example.test", 2,
        )
        store.set_page(page_id, sha=sha, status="fetched")
        store.link_run_page(run_id, page_id, "fetched")
    cfg = load_config(None)
    cfg.run.project = "proj"
    logs = []
    ctx = SimpleNamespace(
        cfg=cfg,
        paths=paths,
        store=store,
        run_id=run_id,
        run=store.run(run_id),
        llm=llm,
        vstore=RecordingVStore(),
        log=logs.append,
        gate=None,
    )
    return ctx, logs


def test_small_pages_share_one_embed_request(tmp_path, monkeypatch):
    texts = [
        f"Page {index}. " + ("alpha beta gamma delta " * 15)
        for index in range(3)
    ]
    llm = RecordingLLM()
    ctx, logs = _digest_ctx(tmp_path, texts, llm)
    monkeypatch.setattr(p4_digest, "extract_for_project", lambda _ctx: None)
    try:
        p4_digest.run(ctx)
        assert len(llm.calls) == 1
        assert len(llm.calls[0]) == 3
        assert len(ctx.vstore.rows) == 3
        assert ctx.vstore.batches == [1, 1, 1]
        for page in ctx.store.run_pages(ctx.run_id)["fetched"]:
            assert len(ctx.store.chunks_for_page(page["id"])) == 1
        assert any("3 chunks stored" in line for line in logs)
    finally:
        ctx.store.close()


def test_embed_failure_is_logged_and_skips_batch(tmp_path, monkeypatch):
    texts = ["Only page. " + ("alpha beta gamma delta " * 15)]
    llm = RecordingLLM(fail=True)
    ctx, logs = _digest_ctx(tmp_path, texts, llm)
    monkeypatch.setattr(p4_digest, "extract_for_project", lambda _ctx: None)
    try:
        p4_digest.run(ctx)
        assert len(llm.calls) == 1
        assert ctx.vstore.rows == []
        assert any("embed failed" in line for line in logs)
    finally:
        ctx.store.close()
