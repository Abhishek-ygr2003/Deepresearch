import pytest

from dr.config import load_config
from dr.llm import LLM, LLMError, extract_json_array_prefix


def test_extract_json_array_prefix_keeps_only_complete_objects():
    text = (
        '{"claims":[{"chunk":0,"subject":"Capacity"},'
        '{"chunk":1,"subject":"truncated'
    )

    assert extract_json_array_prefix(text, "claims") == {
        "claims": [{"chunk": 0, "subject": "Capacity"}]
    }


def test_structured_salvages_truncated_array_without_replaying_prompt(monkeypatch):
    cfg = load_config(None)
    llm = LLM(cfg.models)
    payloads = []
    response = {
        "model": cfg.models.extractor,
        "choices": [{
            "message": {
                "content": '{"claims":[{"chunk":0,"subject":"Capacity"}'
            },
            "finish_reason": "length",
        }],
        "usage": {},
    }
    monkeypatch.setattr(
        llm, "_post_chat", lambda payload: (payloads.append(payload.copy()), response)[1]
    )
    try:
        result, meta = llm.structured(
            cfg.models.extractor,
            "extract claims",
            "source text",
            {"type": "object"},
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
    assert len(payloads) == 1


def test_chat_retries_truncated_content_with_more_tokens(monkeypatch):
    cfg = load_config(None)
    llm = LLM(cfg.models)
    payloads = []
    responses = iter([
        {
            "model": cfg.models.planner,
            "choices": [{
                "message": {"content": '{"ok":'},
                "finish_reason": "length",
            }],
            "usage": {},
        },
        {
            "model": cfg.models.planner,
            "choices": [{
                "message": {"content": '{"ok": true}'},
                "finish_reason": "stop",
            }],
            "usage": {},
        },
    ])
    monkeypatch.setattr(
        llm, "_post_chat", lambda payload: (payloads.append(payload.copy()), next(responses))[1]
    )
    try:
        result = llm.chat(
            cfg.models.planner,
            [{"role": "user", "content": "Return JSON."}],
            max_tokens=100,
        )
    finally:
        llm.close()

    assert result["text"] == '{"ok": true}'
    assert [payload["max_tokens"] for payload in payloads] == [100, 200]


def test_chat_retries_transient_server_error(monkeypatch):
    cfg = load_config(None)
    llm = LLM(cfg.models)
    responses = iter([
        LLMError("500 from LM Studio: <html>", retryable=True),
        {
            "model": cfg.models.writer,
            "choices": [{
                "message": {"content": '{"title": "T", "body": "B [EV-00001]."}'},
                "finish_reason": "stop",
            }],
            "usage": {},
        },
    ])
    sleeps = []

    def fake_post(payload):
        item = next(responses)
        if isinstance(item, LLMError):
            raise item
        return item

    monkeypatch.setattr(llm, "_post_chat", fake_post)
    monkeypatch.setattr("dr.llm.time.sleep", sleeps.append)
    try:
        result = llm.chat(
            cfg.models.writer,
            [{"role": "user", "content": "Write."}],
            max_tokens=100,
        )
    finally:
        llm.close()

    assert result["text"] == '{"title": "T", "body": "B [EV-00001]."}'
    assert sleeps


def test_chat_sends_reasoning_effort_when_given(monkeypatch):
    cfg = load_config(None)
    llm = LLM(cfg.models)
    payloads = []
    response = {
        "model": cfg.models.writer,
        "choices": [{
            "message": {"content": '{"title": "T", "body": "B [EV-00001]."}'},
            "finish_reason": "stop",
        }],
        "usage": {},
    }
    monkeypatch.setattr(
        llm, "_post_chat", lambda payload: (payloads.append(payload.copy()), response)[1]
    )
    try:
        llm.structured(
            cfg.models.writer,
            "system",
            "write",
            {"type": "object"},
            max_tokens=100,
            reasoning_effort="none",
        )
    finally:
        llm.close()

    assert payloads[0]["reasoning_effort"] == "none"


def test_chat_does_not_retry_client_error(monkeypatch):
    cfg = load_config(None)
    llm = LLM(cfg.models)
    calls = []

    def fake_post(payload):
        calls.append(payload)
        raise LLMError("400 from LM Studio: bad request", retryable=False)

    monkeypatch.setattr(llm, "_post_chat", fake_post)
    monkeypatch.setattr("dr.llm.time.sleep", lambda _: None)
    try:
        with pytest.raises(LLMError):
            llm.chat(cfg.models.writer, [{"role": "user", "content": "Write."}], max_tokens=100)
    finally:
        llm.close()

    assert len(calls) == 1
