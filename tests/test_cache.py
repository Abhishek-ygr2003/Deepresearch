"""SQLite response/embedding caches in LLM and Store."""

from fixtures.model_server import deterministic_embedding

from dr.config import load_config
from dr.llm import LLM
from dr.store import Store


def _cfg_for(server):
    cfg = load_config(None)
    cfg.models.base_url = server.base_url
    cfg.models.backend = "openai"
    cfg.models.request_timeout_s = 2
    for role in ("planner", "extractor", "writer", "verifier"):
        setattr(cfg.models, role, f"fake-{role}")
    cfg.models.embedder = "fake-embedder"
    return cfg


def test_chat_cache_hit_skips_server_call(model_server, tmp_path):
    cfg = _cfg_for(model_server)
    store = Store(tmp_path / "db.sqlite")
    try:
        model_server.script("fake-writer", '{"ok": true}')
        llm = LLM(cfg.models, cache=store)
        try:
            messages = [{"role": "user", "content": "same prompt"}]
            first = llm.chat(cfg.models.writer, messages, max_tokens=100)
            second = llm.chat(cfg.models.writer, messages, max_tokens=100)
            report = llm.cache_report()
        finally:
            llm.close()

        assert first["text"] == second["text"] == '{"ok": true}'
        assert "cached" not in first
        assert second["cached"] is True
        assert second["wall_ms"] == 0
        assert len(model_server.requests) == 1
        assert report["llm_hits"] == 1
        assert report["llm_misses"] == 1
        stats = store.cache_stats()
        assert stats["llm_entries"] == 1
        assert stats["llm_hits"] == 1
    finally:
        store.close()


def test_chat_cache_key_changes_with_prompt_and_temperature(model_server, tmp_path):
    cfg = _cfg_for(model_server)
    store = Store(tmp_path / "db.sqlite")
    try:
        model_server.script("fake-writer", "one", "two", "three")
        llm = LLM(cfg.models, cache=store)
        try:
            llm.chat(cfg.models.writer, [{"role": "user", "content": "a"}], max_tokens=100)
            llm.chat(cfg.models.writer, [{"role": "user", "content": "b"}], max_tokens=100)
            llm.chat(cfg.models.writer, [{"role": "user", "content": "a"}], max_tokens=100,
                     temperature=0.9)
        finally:
            llm.close()
        assert len(model_server.requests) == 3
        assert store.cache_stats()["llm_entries"] == 3
    finally:
        store.close()


def test_chat_cache_disabled_always_hits_server(model_server, tmp_path):
    cfg = _cfg_for(model_server)
    store = Store(tmp_path / "db.sqlite")
    try:
        model_server.script("fake-writer", '{"ok": true}', '{"ok": true}')
        llm = LLM(cfg.models, cache=store, cache_enabled=False)
        try:
            messages = [{"role": "user", "content": "same prompt"}]
            llm.chat(cfg.models.writer, messages, max_tokens=100)
            second = llm.chat(cfg.models.writer, messages, max_tokens=100)
            report = llm.cache_report()
        finally:
            llm.close()
        assert second["text"] == '{"ok": true}'
        assert "cached" not in second
        assert len(model_server.requests) == 2
        assert report["llm_hits"] == 0
        assert store.cache_stats()["llm_entries"] == 0
    finally:
        store.close()


def test_embedding_cache_reuses_vectors_and_only_sends_missing_texts(model_server, tmp_path):
    cfg = _cfg_for(model_server)
    store = Store(tmp_path / "db.sqlite")
    try:
        llm = LLM(cfg.models, cache=store)
        try:
            first = llm.embed(["alpha beta", "gamma delta"])
            second = llm.embed(["alpha beta", "gamma delta"])
            third = llm.embed(["gamma delta", "epsilon zeta"])
            report = llm.cache_report()
        finally:
            llm.close()

        assert first == second
        assert len(model_server.embedding_requests) == 2
        assert model_server.embedding_requests[0]["input"] == ["alpha beta", "gamma delta"]
        assert model_server.embedding_requests[1]["input"] == ["epsilon zeta"]
        assert third[0] == deterministic_embedding("gamma delta")
        assert third[1] == deterministic_embedding("epsilon zeta")
        assert report["embedding_texts_requested"] == 6
        assert report["embedding_texts_cached"] == 3
        assert store.cache_stats()["embedding_entries"] == 3
    finally:
        store.close()


def test_embedding_cache_all_hits_makes_zero_requests(model_server, tmp_path):
    cfg = _cfg_for(model_server)
    store = Store(tmp_path / "db.sqlite")
    try:
        llm = LLM(cfg.models, cache=store)
        try:
            vectors = llm.embed(["cached text"])
            again = llm.embed(["cached text"])
        finally:
            llm.close()
        assert vectors == again
        assert len(model_server.embedding_requests) == 1
        assert llm.cache_report()["embedding_hits"] == 1
    finally:
        store.close()


def test_embedding_cache_skipped_when_disabled(model_server, tmp_path):
    cfg = _cfg_for(model_server)
    store = Store(tmp_path / "db.sqlite")
    try:
        llm = LLM(cfg.models, cache=store, cache_enabled=False)
        try:
            llm.embed(["same text"])
            llm.embed(["same text"])
        finally:
            llm.close()
        assert len(model_server.embedding_requests) == 2
        assert store.cache_stats()["embedding_entries"] == 0
    finally:
        store.close()


def test_cache_stats_are_zero_on_fresh_store(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    try:
        assert store.cache_stats() == {
            "llm_entries": 0,
            "llm_hits": 0,
            "embedding_entries": 0,
        }
        assert store.cache_get_llm("missing") is None
        assert store.cache_get_embeddings("m", []) == {}
    finally:
        store.close()


def test_failed_chat_is_not_cached(model_server, tmp_path, monkeypatch):
    from dr.llm import LLMError

    cfg = _cfg_for(model_server)
    store = Store(tmp_path / "db.sqlite")
    try:
        from fixtures.model_server import Reply

        model_server.script("fake-writer", Reply(status=400, body="bad"))
        llm = LLM(cfg.models, cache=store)
        try:
            try:
                llm.chat(cfg.models.writer, [{"role": "user", "content": "x"}], max_tokens=10)
            except LLMError:
                pass
            else:
                raise AssertionError("expected LLMError")
        finally:
            llm.close()
        assert store.cache_stats()["llm_entries"] == 0
    finally:
        store.close()


def test_cache_config_can_be_disabled_via_no_cache_flag(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from dr import cli

    captured = {}

    def fake_load_config(path, overrides):
        captured["cfg"] = load_config(None)
        return captured["cfg"]

    class FakeStore:
        def __init__(self, path):
            self.path = path

        def latest_run(self, project):
            return None

        def new_run(self, project, question, config):
            return "r-test"

        def close(self):
            pass

    monkeypatch.setattr(cli, "load_config", fake_load_config)
    monkeypatch.setattr(cli, "execute", lambda cfg, paths, run_id, store: {"status": "done"})
    monkeypatch.setattr(cli, "_finish", lambda summary: None)
    monkeypatch.setattr(cli, "project_paths",
                        lambda data_dir, project: SimpleNamespace(db=tmp_path / "db.sqlite"))
    monkeypatch.setattr(cli, "Store", FakeStore)
    code = cli.main(["research", "-c", str(tmp_path / "run.yaml"), "--no-cache",
                     "-q", "why is the sky blue"])
    assert code == 0
    assert captured["cfg"].cache.enabled is False
