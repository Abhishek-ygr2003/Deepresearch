# P1 — Architecture

The phase machine, budget gate, and "code owns truth" design are good. These changes make
the system safe to parallelize and possible to run on any model stack.

---

## 1. Provider abstraction (highest leverage)

**Problem:** `src/dr/llm.py` hardcodes one OpenAI-compatible endpoint and `json_schema`.
`ModelsCfg` has one `base_url` for all roles (`config.py:57`). Ollama, vLLM, OpenRouter, and
custom APIs are unreachable, and non-chat models (e.g. decision models) cannot be added.

**Target**

```
src/dr/providers/
  base.py        ChatBackend protocol: chat(), embed(), capabilities()
  openai.py      OpenAI-compatible (LM Studio, vLLM, Ollama, OpenRouter)
  registry.py    name -> factory, per-role resolution
  types.py       Capabilities(json_schema, reasoning, vision, max_context)
```

**Config shape**

```yaml
models:
  base_url: http://127.0.0.1:1234/v1
  api_key_env: ""                 # read from env, never inline
  planner:  { model: groot-19b-a3b-261023, backend: openai }
  extractor:{ model: groot-19b-a3b-261023, backend: openai }
  writer:   { model: groot-19b-a3b-261023, backend: openai }
  verifier: { model: groot-19b-a3b-261023, backend: openai }
  embedder: { model: text-embedding-nomic-embed-text-v1.5, backend: openai }
```

**Steps**

- [ ] Define `ChatBackend` protocol; keep the current code as `OpenAIBackend`.
- [ ] Move JSON-schema fallback, retry-on-length, and 5xx retry into the backend.
- [ ] Add `capabilities()` so callers know whether to send `response_format` or append a
  schema instruction (the current fallback at `llm.py:224` is a good start).
- [ ] Support `api_key_env` and never serialize secrets into `config_json`.
- [ ] Accept both the old flat fields and the new mapping (migration in
  `migrate_persisted_config`).
- [ ] Add an `ollama` preset and a `vllm` preset.

**Acceptance:** the same `run.small.yaml` completes against LM Studio, Ollama, and a vLLM
endpoint; tests cover schema-support on/off.

---

## 2. SQLite thread safety (must precede parallelism)

**Problem:** `Store` holds one connection created with `check_same_thread=False` and no lock
(`store.py:169`). Today only P3 fetches in threads and it doesn't write, so it works. Parallel
P4/P5/P6 writes will interleave and raise `database is locked` or corrupt state.

**Do**

- [ ] Set `PRAGMA busy_timeout=5000` and keep WAL.
- [ ] Either (a) one connection per thread via `threading.local()`, or (b) a single writer
  thread with a queue. (a) is simpler; (b) is easier to reason about for the ledger.
- [ ] Wrap multi-statement writes in explicit transactions.
- [ ] Add a stress test: 8 threads × 200 claim inserts → zero errors, exact row count.
- [ ] Add `Store.close()` to every CLI path (some leak connections today).

**Acceptance:** stress test passes on Windows and Linux; `PRAGMA integrity_check` returns ok.

---

## 3. Budget reservations

**Problem:** `Gate.check_llm()` reads totals, projects, and returns. Two concurrent calls can
both pass and exceed `max_tokens`. The `retry_on_length` second attempt (`llm.py:196`) is not
reserved either.

**Do**

- [ ] Add a `reservations` table: `run_id, id, est_in, est_out, phase, created_at`.
- [ ] `check_llm` atomically inserts a reservation and compares
  `used + reserved + estimate` against the cap.
- [ ] On completion, delete the reservation and write the real ledger row.
- [ ] On failure/timeout, release the reservation in a `finally`.
- [ ] Add per-phase caps (`budget.phases.p5.max_tokens`) and a `max_cost_usd` estimate.
- [ ] Expose reserved vs spent in `dr status` and the UI.

**Acceptance:** a test with 20 parallel calls and a cap that fits 10 never exceeds it.

---

## 4. Async service layer (or one shared executor)

**Problem:** sync `httpx` plus ad-hoc threads in P3; no way to fan out search, embeddings, or
LLM calls cleanly.

**Option A (recommended): async**

- [ ] `httpx.AsyncClient` in the provider layer.
- [ ] `asyncio.TaskGroup` per stage with a `Semaphore` per role.
- [ ] CLI wraps `asyncio.run()`; the web worker runs the same coroutine.
- [ ] Keep sync wrappers for tests and scripts.

**Option B (smaller): shared executor**

- [ ] One `ThreadPoolExecutor` in `Ctx`, sized by config.
- [ ] Semaphores per role; all stages submit through it.

**Acceptance:** no thread is created outside the pool; cancellation stops in-flight work
within one second.

---

## 5. Phase/module cleanup

- [ ] Move `claims.py` → `phases/p4_digest.py` logic (or delete the 8-line shims) so there is
  one convention. Same for `verify.py` and `report/synth.py`.
- [ ] Introduce protocols for `SearchBackend`, `Fetcher`, `VectorStore` (the `_NullVStore`
  fallback in `pipeline.py:45` is the right idea — formalize it).
- [ ] Replace the 11-field `Ctx` dataclass with a `RunContext` that groups services and
  exposes `emit(event)`.
- [ ] Add `services/` for construction; `pipeline.py` should orchestrate, not build.

**Acceptance:** `pipeline.py` under 150 lines; no phase imports another phase.

---

## 6. Caching

**Problem:** every rerun re-spends tokens; demos and tests are slow and costly.

- [ ] LLM cache table keyed by `sha256(backend, model, messages, schema, temperature)`.
- [ ] Embedding cache keyed by `sha256(model, text)`.
- [ ] Fetch cache with ETag/Last-Modified and a TTL (`fetch.cache_ttl_h`).
- [ ] `--no-cache` flag and `cache.enabled` config.
- [ ] Report cache hit rate in `dr status`.

**Acceptance:** a second identical run uses ≥ 80% fewer model tokens and produces the same
report (modulo timestamps).

---

## 7. Schema and migrations

- [ ] Add `schema_version` to SQLite (`PRAGMA user_version`).
- [ ] Ship migrations for `claims`, `pages`, `runs` so upgrades don't break old projects.
- [ ] Version the config schema (`config_version: 2`) and keep `migrate_persisted_config`.
- [ ] Add a `dr migrate` command that reports what it changed.

**Acceptance:** a database created by 0.2.0 opens in 1.0 with no manual steps.
