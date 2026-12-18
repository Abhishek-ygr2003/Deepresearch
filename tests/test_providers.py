"""Provider abstraction: config shapes, resolution, per-role routing, capability flags."""

import json

import pytest
from fixtures.model_server import FakeModelServer, Reply
from pydantic import ValidationError

from dr.config import Config, ModelsCfg, RoleEndpoint, load_config
from dr.init_cmd import build_config
from dr.llm import LLM
from dr.providers import PRESET_BACKENDS, ROLE_NAMES, BackendSpec
from dr.providers.openai import OpenAIBackend
from dr.providers.registry import (
    available_backends,
    create_backend,
    register_backend,
    resolve_spec,
)
from dr.providers.types import Capabilities, LLMError


def _schema():
    return {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }


def _cfg_for(server, **model_overrides):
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


# ---------------- config shapes ----------------

def test_flat_role_strings_still_parse_and_dump_flat():
    cfg = ModelsCfg(planner="p", writer="w")
    assert cfg.planner == "p"
    assert cfg.writer == "w"
    dumped = cfg.model_dump()
    assert dumped["planner"] == "p"
    assert dumped["writer"] == "w"
    assert dumped["role_overrides"] == {}
    assert dumped["json_schema"] is True
    assert dumped["api_key_env"] == ""
    assert "bearer" not in json.dumps(dumped).lower()


def test_mapping_shaped_roles_parse_into_overrides():
    cfg = Config.model_validate({
        "models": {
            "base_url": "http://127.0.0.1:1234/v1",
            "planner": {
                "model": "planner-a",
                "backend": "ollama",
                "base_url": "http://127.0.0.1:11434/v1",
                "api_key_env": "PLANNER_KEY",
                "json_schema": False,
            },
            "writer": {"model": "writer-a"},
            "extractor": {"model": "extractor-a", "backend": "openai"},
        }
    })
    assert cfg.models.planner == "planner-a"
    assert cfg.models.writer == "writer-a"
    assert cfg.models.extractor == "extractor-a"
    planner = cfg.models.role_overrides["planner"]
    assert isinstance(planner, RoleEndpoint)
    assert planner.backend == "ollama"
    assert planner.base_url == "http://127.0.0.1:11434/v1"
    assert planner.api_key_env == "PLANNER_KEY"
    assert planner.json_schema is False
    # A bare `model:` mapping has no endpoint options, so it needs no override entry.
    assert "writer" not in cfg.models.role_overrides
    assert cfg.models.role_overrides["extractor"].backend == "openai"


def test_mapping_shaped_roles_load_from_yaml_file(tmp_path):
    path = tmp_path / "run.yaml"
    path.write_text(
        "models:\n"
        "  base_url: http://127.0.0.1:1234/v1\n"
        "  planner:\n"
        "    model: plan-model\n"
        "    backend: vllm\n"
        "    base_url: http://127.0.0.1:8000/v1\n"
        "  embedder: embed-model\n",
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.models.planner == "plan-model"
    assert cfg.models.embedder == "embed-model"
    assert cfg.models.role_overrides["planner"].backend == "vllm"


def test_role_mapping_rejects_unknown_options():
    with pytest.raises(ValidationError, match="unknown option"):
        ModelsCfg(planner={"model": "p", "temprature": 0.2})


def test_role_mapping_rejects_embedded_credentials():
    with pytest.raises(ValidationError, match="credentials"):
        ModelsCfg(planner={
            "model": "p",
            "base_url": "http://user:secret@127.0.0.1:11434/v1",
        })


def test_role_overrides_reject_unknown_role_names():
    with pytest.raises(ValidationError, match="unknown model role"):
        ModelsCfg(role_overrides={"chief": {"backend": "openai"}})


def test_global_json_schema_flag_and_role_override():
    cfg = ModelsCfg(json_schema=False)
    assert cfg.json_schema is False
    spec = resolve_spec(cfg, role="writer")
    assert spec.json_schema is False
    cfg2 = ModelsCfg(planner={"model": "p", "json_schema": True}, json_schema=False)
    assert resolve_spec(cfg2, role="planner").json_schema is True
    assert resolve_spec(cfg2, role="writer").json_schema is False


# ---------------- specs and registry ----------------

def test_resolve_spec_per_role_and_model_lookup():
    cfg = ModelsCfg(
        planner={"model": "p", "backend": "ollama", "base_url": "http://localhost:11434/v1",
                 "api_key_env": "P_KEY"},
        writer="w",
    )
    by_role = resolve_spec(cfg, role="planner")
    assert by_role == BackendSpec(
        name="ollama",
        base_url="http://localhost:11434/v1",
        api_key_env="P_KEY",
        json_schema=True,
        model="p",
    )
    by_model = resolve_spec(cfg, model="p")
    assert by_model.base_url == "http://localhost:11434/v1"
    default = resolve_spec(cfg, model="w")
    assert default.base_url == "http://127.0.0.1:1234/v1"
    assert default.name == "openai"
    assert default.model == "w"


def test_registry_lists_presets_and_supports_custom_factory():
    backends = available_backends()
    assert set(PRESET_BACKENDS) <= set(backends)
    assert set(ROLE_NAMES) == {"planner", "extractor", "writer", "verifier",
                                "embedder", "reranker"}

    class DummyBackend:
        name = "dummy-test-backend"
        base_url = "http://127.0.0.1:1/v1"

        def __init__(self, **kwargs):
            self.kwargs = kwargs

    register_backend("dummy-test-backend", DummyBackend)
    assert "dummy-test-backend" in available_backends()
    created = create_backend("dummy-test-backend", base_url="http://x/v1")
    assert isinstance(created, DummyBackend)


def test_unknown_backend_name_falls_back_to_openai_transport():
    backend = create_backend("my-custom", base_url="http://127.0.0.1:1/v1")
    try:
        assert isinstance(backend, OpenAIBackend)
        assert backend.backend == "my-custom"
        assert backend.capabilities().json_schema is True
    finally:
        backend.close()


def test_capabilities_shape():
    caps = Capabilities()
    assert caps.json_schema is True
    assert caps.reasoning is True
    assert caps.vision is False
    assert caps.max_context is None
    err = LLMError("boom", retryable=True)
    assert err.retryable is True


# ---------------- init presets ----------------

def test_init_presets_cover_ollama_vllm_openrouter():
    ollama = build_config(backend="ollama")
    assert ollama.models.base_url == "http://127.0.0.1:11434/v1"
    assert ollama.models.planner == "qwen3:14b"
    assert ollama.models.embedder == "nomic-embed-text"
    assert ollama.models.backend == "ollama"

    vllm = build_config(backend="vllm", model="local-model")
    assert vllm.models.base_url == "http://127.0.0.1:8000/v1"
    assert vllm.models.planner == "local-model"

    router = build_config(backend="openrouter")
    assert router.models.base_url == "https://openrouter.ai/api/v1"
    assert router.models.backend == "openrouter"


# ---------------- per-role routing against fake servers ----------------

def test_two_servers_route_roles_by_override_and_keep_keys_env_only(monkeypatch):
    server_a = FakeModelServer()
    server_b = FakeModelServer()
    server_a.start()
    server_b.start()
    try:
        monkeypatch.setenv("PLANNER_SECRET", "planner-key-xyz")
        cfg = load_config(None)
        cfg.models.base_url = server_a.base_url
        cfg.models.backend = "openai"
        cfg.models.request_timeout_s = 2
        cfg.models.planner = "planner-b"
        cfg.models.writer = "writer-a"
        cfg.models.role_overrides = {
            "planner": RoleEndpoint(
                backend="ollama",
                base_url=server_b.base_url,
                api_key_env="PLANNER_SECRET",
            )
        }
        server_a.script("writer-a", '{"ok": true}')
        server_b.script("planner-b", '{"ok": true}')

        llm = LLM(cfg.models)
        try:
            planner = llm.structured("planner-b", "sys", "user", _schema(),
                                     schema_name="plan")
            writer = llm.structured("writer-a", "sys", "user", _schema(),
                                    schema_name="section")
            caps = llm.capabilities("writer-a")
        finally:
            llm.close()

        assert planner == {"ok": True}
        assert writer == {"ok": True}
        assert caps.json_schema is True
        assert [r["payload"]["model"] for r in server_a.requests] == ["writer-a"]
        assert [r["payload"]["model"] for r in server_b.requests] == ["planner-b"]
        sent = server_b.requests[0]["headers"]
        assert sent["authorization"] == "Bearer planner-key-xyz"
        assert "authorization" not in server_a.requests[0]["headers"]
        serialized = json.dumps(cfg.model_dump())
        assert "planner-key-xyz" not in serialized
        assert "authorization" not in serialized.lower()
    finally:
        server_a.close()
        server_b.close()


def test_schema_fallback_is_owned_by_override_backend():
    default_server = FakeModelServer()
    override_server = FakeModelServer()
    default_server.start()
    override_server.start()
    try:
        cfg = _cfg_for(default_server)
        cfg.models.role_overrides = {
            "planner": RoleEndpoint(backend="vllm", base_url=override_server.base_url),
        }
        cfg.models.planner = "planner-b"
        override_server.script(
            "planner-b",
            Reply(status=400, body="response_format unsupported"),
            '{"ok": true}',
        )
        llm = LLM(cfg.models)
        try:
            result = llm.structured(cfg.models.planner, "sys", "user", _schema(),
                                    schema_name="plan")
        finally:
            llm.close()
        assert result == {"ok": True}
        assert default_server.requests == []
        assert len(override_server.requests) == 2
        first, second = (item["payload"] for item in override_server.requests)
        assert "response_format" in first
        assert "response_format" not in second
        assert second["messages"][0]["role"] == "system"
        assert "validates against this schema" in second["messages"][0]["content"]
        assert "sys" in second["messages"][0]["content"]
        assert second["messages"][1]["role"] == "user"
    finally:
        default_server.close()
        override_server.close()


def test_json_schema_disabled_sends_schema_instruction_not_response_format(model_server):
    cfg = _cfg_for(model_server)
    cfg.models.json_schema = False
    model_server.script("fake-writer", '{"ok": true}')
    llm = LLM(cfg.models)
    try:
        result = llm.structured(cfg.models.writer, "sys", "user", _schema(),
                                schema_name="section")
    finally:
        llm.close()
    assert result == {"ok": True}
    assert len(model_server.requests) == 1
    payload = model_server.requests[0]["payload"]
    assert "response_format" not in payload
    assert payload["messages"][0]["role"] == "system"
    assert "validates against this schema" in payload["messages"][0]["content"]
    assert "sys" in payload["messages"][0]["content"]
    assert payload["messages"][1]["role"] == "user"
    assert all(message["role"] != "system" for message in payload["messages"][1:])


def test_role_override_api_key_env_never_leaks_via_error_scrubbing(monkeypatch, model_server):
    monkeypatch.setenv("ROLE_KEY", "super-secret-role-token")
    cfg = _cfg_for(model_server)
    cfg.models.role_overrides = {
        "writer": RoleEndpoint(backend="openai", base_url=model_server.base_url,
                               api_key_env="ROLE_KEY"),
    }
    model_server.script("fake-writer", Reply(status=400, body="bad key super-secret-role-token"))
    llm = LLM(cfg.models)
    try:
        with pytest.raises(LLMError) as excinfo:
            llm.chat(cfg.models.writer, [{"role": "user", "content": "Write."}], max_tokens=10)
    finally:
        llm.close()
    assert "super-secret-role-token" not in str(excinfo.value)
    assert "[redacted]" in str(excinfo.value)
