# Models and backends

`dr` talks to OpenAI-compatible HTTP endpoints through the provider layer in
`src/dr/providers/`:

- `openai.py` - `OpenAIBackend` for LM Studio, Ollama, vLLM, OpenRouter, and any
  custom OpenAI-compatible server. It owns the httpx client, the `api_key_env`
  bearer header, the `json_schema` 400 fallback, embeddings, `/models`
  discovery, and the LM Studio loaded-context probe.
- `registry.py` - backend presets, factory registration, and per-role endpoint
  resolution.
- `base.py` / `types.py` - the `ChatBackend` protocol and `Capabilities`
  (`json_schema`, `reasoning`, `vision`, `max_context`).

## Endpoint presets

| Backend | Default base URL | Notes |
|---|---|---|
| `lmstudio` | `http://127.0.0.1:1234/v1` | Loaded-context probe uses `/api/v0/models`. |
| `ollama` | `http://127.0.0.1:11434/v1` | `dr init` defaults to `qwen3:14b` + `nomic-embed-text`. |
| `vllm` | `http://127.0.0.1:8000/v1` | Good fit for concurrent inference later. |
| `openai` | `https://api.openai.com/v1` | Set `api_key_env` for hosted keys. |
| `openrouter` | `https://openrouter.ai/api/v1` | Set `api_key_env`; model IDs include the provider prefix. |

Any other name also works via `base_url`; unknown backend names fall back to the
OpenAI-compatible transport, with the name shown in diagnostics.

## Flat and per-role configuration

The simplest config keeps flat role strings and one shared endpoint:

```yaml
models:
  base_url: http://127.0.0.1:1234/v1
  backend: lmstudio
  api_key_env: ""
  planner: planner-model
  extractor: extractor-model
  writer: writer-model
  verifier: verifier-model
  embedder: embed-model
```

Each role can also be a mapping with its own endpoint, backend, key variable, and
schema capability:

```yaml
models:
  base_url: http://127.0.0.1:1234/v1
  backend: lmstudio
  planner:
    model: qwen3:14b
    backend: ollama
    base_url: http://127.0.0.1:11434/v1
  extractor: { model: ministral-3-14b-reasoning, backend: openai }
  writer: swift-1.5-qwen3.8-27b-gsq-rco
  verifier: groot-19b-a3b-261023
  embedder: text-embedding-nomic-embed-text-v1.5
```

Both shapes validate into the same flat role fields plus optional
`models.role_overrides`. Flat strings remain the canonical dump format for saved
configs and init templates.

Role mapping options are `model`, `backend`, `base_url`, `api_key_env`, and
`json_schema`. Unknown options or embedded credentials in URLs fail validation.
`models.base_url` must be an absolute HTTP(S) URL without a username/password.

> **One endpoint per model ID.** Role overrides resolve by the model ID used by the
> role. If two roles share the same model ID you cannot point them at different
> endpoints; give them distinct model IDs (an alias on the server is enough).

## JSON-schema capability

By default `dr` sends `response_format: {"type": "json_schema", ...}`. Set
`models.json_schema: false` (or per-role `json_schema: false`) to send the schema
as a system instruction instead. Even when enabled, the OpenAI-compatible backend
retries once without `response_format` if a server answers 400 with a schema
rejection. Truncated JSON arrays are salvaged by code; `finish_reason=length`
retries once with a doubled output budget.

## API keys

Keys are read only from the environment variable named by `api_key_env`:

```powershell
$env:OPENROUTER_API_KEY = "sk-or-..."
```

Never put keys inline in `run.yaml`. Keys are sent as
`Authorization: Bearer <key>` and are scrubbed from error messages; they are not
serialized into saved run configs or manifests.

## Embeddings

The embedder uses the `/embeddings` endpoint. P4 batches chunks across page
boundaries up to a 6,000-token request budget and caches vectors per
`(model, text)`. Set `models.embedder` to your embedding model ID.

## Reranker

`models.reranker` is an optional sentence-transformers CrossEncoder model used to
rerank search results. Leave it empty to disable; `dr doctor` warns if it is set
without the `[rerank]` extra.
