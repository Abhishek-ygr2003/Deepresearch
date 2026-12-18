"""Fake model endpoint tests: retry, schema fallback, truncation, timeout, embeddings."""

import json

import pytest
from fixtures.model_server import Reply

from dr.config import load_config
from dr.llm import LLM, LLMError


def _cfg(server, **model_overrides):
    cfg = load_config(None)
    cfg.models.base_url = server.base_url
    cfg.models.backend = "openai"
    cfg.models.request_timeout_s = 2
    for role in ("planner", "extractor", "writer", "verifier"):
        setattr(cfg.models, role, f"fake-{role}")
    cfg.models.embedder = "fake-embedder"
    for key, value in model_overrides.items():
        setattr(cfg.models, key, value)
    return cfg


def test_schema_rejection_falls_back_to_plain_json_instruction(model_server):
    cfg = _cfg(model_server)
    model_server.script(
        "fake-planner",
        Reply(status=400, body="response_format json_schema is not supported"),
        '{"ok": true}',
    )
    llm = LLM(cfg.models)
    try:
        result = llm.chat(
            cfg.models.planner,
            [{"role": "user", "content": "Return JSON."}],
            schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
            schema_name="plan",
        )
    finally:
        llm.close()

    assert result["text"] == '{"ok": true}'
    assert len(model_server.requests) == 2
    first, second = (item["payload"] for item in model_server.requests)
    assert "response_format" in first
    assert "response_format" not in second
    assert second["messages"][0]["role"] == "system"
    assert "validates against this schema" in second["messages"][0]["content"]
    assert all(message["role"] != "system" for message in second["messages"][1:])


def test_transient_500_is_retried_then_succeeds(model_server, monkeypatch):
    cfg = _cfg(model_server)
    model_server.script(
        "fake-writer",
        Reply(status=500, body="model reloading"),
        '{"title": "T", "body": "B [EV-00001]."}',
    )
    sleeps = []
    monkeypatch.setattr("dr.llm.time.sleep", sleeps.append)
    llm = LLM(cfg.models)
    try:
        result = llm.chat(
            cfg.models.writer,
            [{"role": "user", "content": "Write."}],
            max_tokens=100,
        )
    finally:
        llm.close()

    assert result["text"] == '{"title": "T", "body": "B [EV-00001]."}'
    assert sleeps == [3.0]
    assert len(model_server.requests) == 2


def test_retryable_error_stops_after_five_attempts(model_server, monkeypatch):
    cfg = _cfg(model_server)
    model_server.script("fake-writer", *[Reply(status=503, body="busy")] * 5)
    sleeps = []
    monkeypatch.setattr("dr.llm.time.sleep", sleeps.append)
    llm = LLM(cfg.models)
    try:
        with pytest.raises(LLMError, match="503"):
            llm.chat(cfg.models.writer, [{"role": "user", "content": "Write."}], max_tokens=100)
    finally:
        llm.close()

    assert len(model_server.requests) == 5
    assert sleeps == [3.0, 6.0, 10.0, 15.0]


def test_non_retryable_400_is_not_retried(model_server, monkeypatch):
    cfg = _cfg(model_server)
    model_server.script("fake-writer", Reply(status=400, body="bad request"))
    sleeps = []
    monkeypatch.setattr("dr.llm.time.sleep", sleeps.append)
    llm = LLM(cfg.models)
    try:
        with pytest.raises(LLMError, match="400"):
            llm.chat(cfg.models.writer, [{"role": "user", "content": "Write."}], max_tokens=100)
    finally:
        llm.close()

    assert sleeps == []
    assert len(model_server.requests) == 1


def test_length_finish_retries_with_doubled_output_budget(model_server):
    cfg = _cfg(model_server)
    model_server.script(
        "fake-writer",
        Reply(content='{"ok":', finish_reason="length"),
        Reply(content='{"ok": true}', finish_reason="stop"),
    )
    llm = LLM(cfg.models)
    try:
        result = llm.chat(
            cfg.models.writer,
            [{"role": "user", "content": "Return JSON."}],
            max_tokens=100,
        )
    finally:
        llm.close()

    assert result["text"] == '{"ok": true}'
    assert [item["payload"]["max_tokens"] for item in model_server.requests] == [100, 200]


def test_empty_content_raises_with_finish_reason(model_server):
    cfg = _cfg(model_server)
    model_server.script(
        "fake-writer", Reply(content="   ", finish_reason="stop")
    )
    llm = LLM(cfg.models)
    try:
        with pytest.raises(LLMError, match="returned no content"):
            llm.chat(cfg.models.writer, [{"role": "user", "content": "Write."}], max_tokens=100)
    finally:
        llm.close()

    assert len(model_server.requests) == 1


def test_truncated_array_is_salvaged_without_replaying_the_prompt(model_server):
    cfg = _cfg(model_server)
    model_server.script(
        "claims",
        Reply(
            content='{"claims":[{"chunk":0,"subject":"Capacity"},{"chunk":1,"subject":"trunc',
            finish_reason="length",
        ),
    )
    llm = LLM(cfg.models)
    try:
        result, meta = llm.structured(
            cfg.models.extractor,
            "extract claims",
            "source text",
            {"type": "object"},
            schema_name="claims",
            max_tokens=4096,
            phase="p4",
            with_meta=True,
            retry_on_length=False,
            partial_array_key="claims",
        )
    finally:
        llm.close()

    assert result == {"claims": [{"chunk": 0, "subject": "Capacity"}]}
    assert meta["finish"] == "length"
    assert len(model_server.requests) == 1


def test_invalid_json_gets_one_repair_prompt(model_server):
    cfg = _cfg(model_server)
    model_server.script(
        "plan",
        Reply(content="this is not JSON", finish_reason="stop"),
        Reply(content=json.dumps({"ok": True}), finish_reason="stop"),
    )
    llm = LLM(cfg.models)
    try:
        result = llm.structured(
            cfg.models.planner,
            "plan",
            "question",
            {"type": "object"},
            schema_name="plan",
            max_tokens=100,
        )
    finally:
        llm.close()

    assert result == {"ok": True}
    assert len(model_server.requests) == 2
    repair_messages = model_server.requests[1]["payload"]["messages"]
    assert repair_messages[-2]["role"] == "assistant"
    assert "not valid JSON" in repair_messages[-1]["content"]


def test_slow_response_times_out_and_is_retried(model_server, monkeypatch):
    cfg = _cfg(model_server, request_timeout_s=0.05)
    model_server.script("fake-writer", *[Reply(content='{"ok": true}', delay=0.2)] * 5)
    # Do not patch time.sleep globally: the fake server uses the same time module.
    monkeypatch.setattr("dr.llm.TRANSIENT_DELAYS_S", (0.001, 0.001, 0.001, 0.001))
    llm = LLM(cfg.models)
    try:
        with pytest.raises(LLMError, match="request failed"):
            llm.chat(cfg.models.writer, [{"role": "user", "content": "Write."}], max_tokens=100)
    finally:
        llm.close()

    assert len(model_server.requests) == 5


def test_slow_response_within_timeout_reports_wall_time(model_server):
    cfg = _cfg(model_server, request_timeout_s=2)
    model_server.script("fake-writer", Reply(content='{"ok": true}', delay=0.15))
    llm = LLM(cfg.models)
    try:
        result = llm.chat(
            cfg.models.writer, [{"role": "user", "content": "Write."}], max_tokens=100
        )
    finally:
        llm.close()

    assert result["text"] == '{"ok": true}'
    assert result["wall_ms"] >= 100


def test_embeddings_are_deterministic_batched_and_auth_uses_env_only(model_server, monkeypatch):
    cfg = _cfg(model_server, api_key_env="DR_TEST_FAKE_KEY")
    monkeypatch.setenv("DR_TEST_FAKE_KEY", "sk-local-secret-value")
    llm = LLM(cfg.models)
    try:
        vectors = llm.embed(["grid storage costs", "grid storage costs", "solar inverters"])
        health = llm.health()
    finally:
        llm.close()

    assert len(vectors) == 3
    assert vectors[0] == vectors[1]
    assert vectors[0] != vectors[2]
    assert all(len(vector) == 32 for vector in vectors)
    assert len(model_server.embedding_requests) == 1
    assert model_server.embedding_requests[0]["input"] == [
        "grid storage costs", "grid storage costs", "solar inverters"
    ]
    assert health["ok"] is True
    assert cfg.models.model_dump()["api_key_env"] == "DR_TEST_FAKE_KEY"
    assert "sk-local-secret-value" not in json.dumps(cfg.models.model_dump())


def test_embedding_failure_raises_clean_error(model_server):
    cfg = _cfg(model_server)
    model_server.script_embeddings(Reply(status=500, body="embedder down"))
    llm = LLM(cfg.models)
    try:
        with pytest.raises(LLMError, match="embeddings 500"):
            llm.embed(["one text"])
    finally:
        llm.close()


def test_authorization_header_is_sent_from_env(model_server, monkeypatch):
    cfg = _cfg(model_server, api_key_env="DR_TEST_FAKE_KEY")
    monkeypatch.setenv("DR_TEST_FAKE_KEY", "sk-local-secret-value")
    model_server.script("fake-writer", '{"ok": true}')
    llm = LLM(cfg.models)
    try:
        llm.chat(cfg.models.writer, [{"role": "user", "content": "Write."}], max_tokens=50)
    finally:
        llm.close()

    assert model_server.requests[0]["headers"]["authorization"] == "Bearer sk-local-secret-value"
