"""run.yaml loading, validation and CLI overrides."""

from __future__ import annotations

import copy
import warnings
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Deliverable(StrictModel):
    kind: str = Field(
        "report",
        description="Deliverable shape: report, dossier, litreview, or brief.",
    )
    sections: int = Field(7, ge=1, le=30, description="Number of report sections.")
    length: str = Field("medium", description="Target length: short, medium, or long.")
    audience: str = Field("technical", description="Reader profile the writer targets.")


class RunCfg(StrictModel):
    question: str = Field("", description="Research question. CLI --question overrides it.")
    project: str = Field(
        "default",
        description="Project slug; each project owns one SQLite DB and corpus.",
    )
    update: bool = Field(
        False,
        description="Build on the project's existing corpus instead of starting clean.",
    )
    deliverable: Deliverable = Field(default_factory=Deliverable)


class BudgetCfg(StrictModel):
    wall_clock_min: float = Field(
        45, gt=0, description="Hard wall-clock cap in minutes for the whole run."
    )
    max_pages: int = Field(80, ge=1, description="Maximum pages ingested per run.")
    max_tokens: int = Field(
        1_500_000, ge=1, description="Maximum model tokens (input + output) per run."
    )
    max_subquestions: int = Field(
        20, ge=1, description="Maximum planned sub-questions."
    )
    soft_stop_ratio: float = Field(
        0.8,
        ge=0.1,
        le=1.0,
        description="Budget ratio at which breadth stops and synthesis begins.",
    )


class ConcurrencyCfg(StrictModel):
    fetches: int = Field(3, ge=1, le=32, description="Concurrent page fetches.")
    searches: int = Field(
        4,
        ge=1,
        le=32,
        description="Concurrent search queries. Lower it for rate-limited backends.",
    )


class QualityCfg(StrictModel):
    max_source_tier: int = Field(
        3,
        ge=1,
        le=4,
        description="Highest accepted source tier: 1 primary, 2 reputable, 3 general, 4 UGC.",
    )
    min_extract_chars: int = Field(
        800, ge=0, description="Minimum extracted characters for a page to be usable."
    )
    min_claim_relevance: float = Field(
        0.72,
        ge=0.0,
        le=1.0,
        description="Claims below this relevance score are listed as out of scope.",
    )
    domain_deny: list[str] = Field(
        default_factory=list,
        description="Domains to skip entirely, for example ['pinterest.com'].",
    )
    domain_allow: list[str] = Field(
        default_factory=list,
        description=(
            "Domains exempt from the SEO/content-farm penalty, for example "
            "['precedenceresearch.com']."
        ),
    )
    domain_tiers: dict[str, int] = Field(
        default_factory=dict,
        description=(
            "Per-domain source tier overrides (1 primary .. 4 UGC), matched on the domain "
            "or a subdomain, for example {'example.org': 2}."
        ),
    )
    deprioritize_patterns: list[str] = Field(
        default_factory=list,
        description=(
            "Hostname fragments treated as SEO/content farms (tier 4) unless allowed. "
            "Empty uses the packaged default list."
        ),
    )

    @field_validator("domain_tiers")
    @classmethod
    def _valid_domain_tiers(cls, value: dict[str, int]) -> dict[str, int]:
        for domain, tier in value.items():
            if not str(domain).strip() or int(tier) not in (1, 2, 3, 4):
                raise ValueError("quality.domain_tiers values must be 1, 2, 3, or 4")
        return value


MODEL_ROLES = ("planner", "extractor", "writer", "verifier", "embedder", "reranker")


def _validate_http_url(value: str, *, label: str) -> str:
    try:
        parts = urlsplit(value)
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid URL") from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError(f"{label} must be an absolute HTTP(S) URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError(
            f"{label} must not embed credentials; set api_key_env instead"
        )
    return value


class RoleEndpoint(StrictModel):
    """Optional per-role provider override (`planner: {model, backend, base_url}`)."""

    backend: str | None = Field(
        None, description="Backend for this role: openai, lmstudio, ollama, vllm, openrouter."
    )
    base_url: str | None = Field(
        None, description="OpenAI-compatible base URL override for this role."
    )
    api_key_env: str | None = Field(
        None, description="Environment variable with the API key for this role."
    )
    json_schema: bool | None = Field(
        None,
        description="Override whether this role's backend accepts response_format json_schema.",
    )

    @field_validator("base_url")
    @classmethod
    def _no_embedded_credentials(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _validate_http_url(value, label="models.base_url")


class ModelsCfg(StrictModel):
    planner: str = Field(
        "local-model",
        description=(
            "Model that decomposes the question. Placeholder default; set via `dr init`, "
            "`dr models`, or models.* in run.yaml."
        ),
    )
    extractor: str = Field(
        "local-model",
        description=(
            "Model that extracts claims from chunks. Placeholder default; configure it "
            "for your endpoint."
        ),
    )
    writer: str = Field(
        "local-model",
        description=(
            "Model that writes report prose. Placeholder default; configure it for your "
            "endpoint."
        ),
    )
    verifier: str = Field(
        "local-model",
        description=(
            "Model that judges claims against their chunk. Placeholder default; configure "
            "it for your endpoint."
        ),
    )
    embedder: str = Field(
        "text-embedding-nomic-embed-text-v1.5",
        description="Embedding model used for retrieval and dedup.",
    )
    reranker: str = Field(
        "",
        description="Optional CrossEncoder model for search reranking; empty disables it.",
    )
    base_url: str = Field(
        "http://127.0.0.1:1234/v1",
        description="OpenAI-compatible endpoint. LM Studio, Ollama, vLLM and OpenRouter work.",
    )
    backend: str = Field(
        "openai",
        description="Backend hint for diagnostics and presets: openai, lmstudio, ollama, vllm.",
    )
    api_key_env: str = Field(
        "",
        description="Environment variable holding an API key. Never put keys in YAML.",
    )
    json_schema: bool = Field(
        True,
        description="Send response_format json_schema; set false to pass the schema as an instruction.",
    )
    context_window: int = Field(
        16384, ge=1024, description="Context window the models are loaded with."
    )
    temperature: float = Field(
        0.2, ge=0.0, le=2.0, description="Default sampling temperature for chat calls."
    )
    request_timeout_s: float = Field(
        300, gt=0, description="Per-request timeout for model calls, in seconds."
    )
    role_overrides: dict[str, RoleEndpoint] = Field(
        default_factory=dict,
        description="Per-role endpoint overrides, usually written inline as a role mapping.",
    )

    @model_validator(mode="before")
    @classmethod
    def _expand_role_mappings(cls, data: Any) -> Any:
        """Accept both flat roles (`planner: model-id`) and `{model, backend, ...}` maps."""
        if not isinstance(data, dict):
            return data
        expanded = dict(data)
        overrides = dict(expanded.get("role_overrides") or {})
        allowed = {"model", "backend", "base_url", "api_key_env", "json_schema"}
        for role in MODEL_ROLES:
            value = expanded.get(role)
            if not isinstance(value, dict):
                continue
            mapping = dict(value)
            unknown = sorted(set(mapping) - allowed)
            if unknown:
                raise ValueError(
                    f"models.{role} has unknown option(s): {', '.join(unknown)}"
                )
            model = mapping.pop("model", None)
            if model is not None:
                expanded[role] = model
            else:
                expanded.pop(role, None)
            if mapping:
                merged = dict(overrides.get(role) or {})
                merged.update(mapping)
                overrides[role] = merged
        if overrides:
            expanded["role_overrides"] = overrides
        return expanded

    @field_validator("role_overrides")
    @classmethod
    def _validate_role_names(cls, value: dict[str, RoleEndpoint]) -> dict[str, RoleEndpoint]:
        unknown = sorted(set(value) - set(MODEL_ROLES))
        if unknown:
            raise ValueError(f"unknown model role(s): {', '.join(unknown)}")
        return value

    @field_validator("base_url")
    @classmethod
    def _no_embedded_credentials(cls, value: str) -> str:
        return _validate_http_url(value, label="models.base_url")


class SearchCfg(StrictModel):
    backend: str = Field(
        "auto",
        description=(
            "Search backend: auto, searxng, ddg, brave, tavily, exa, or composite."
        ),
    )
    backends: list[str] = Field(
        default_factory=list,
        description=(
            "Backends queried in order when search.backend is 'composite'; results are "
            "merged and deduplicated by canonical URL. Empty means ['searxng', 'ddg']."
        ),
    )
    searxng_url: str = Field(
        "http://127.0.0.1:8080", description="Base URL of a SearXNG instance."
    )
    results_per_query: int = Field(
        8, ge=1, le=50, description="Results requested per query."
    )
    timeout_s: float = Field(20, gt=0, description="Search request timeout in seconds.")
    language: str = Field("en", description="Search language code passed to backends.")
    region: str = Field(
        "us-en", description="DuckDuckGo region code (for example us-en or de-de)."
    )
    min_interval_s: float = Field(
        0.0,
        ge=0.0,
        description="Minimum seconds between requests to the same search backend.",
    )
    max_retries: int = Field(
        2, ge=0, le=5, description="Retries for HTTP 429/503 search responses."
    )
    retry_after_cap_s: float = Field(
        30.0, gt=0, description="Maximum seconds to sleep for a Retry-After header."
    )
    brave_api_key_env: str = Field(
        "BRAVE_API_KEY", description="Environment variable holding the Brave Search API key."
    )
    tavily_api_key_env: str = Field(
        "TAVILY_API_KEY", description="Environment variable holding the Tavily API key."
    )
    exa_api_key_env: str = Field(
        "EXA_API_KEY", description="Environment variable holding the Exa API key."
    )

    @field_validator("searxng_url")
    @classmethod
    def _no_embedded_search_credentials(cls, value: str) -> str:
        try:
            parts = urlsplit(value)
        except ValueError as exc:
            raise ValueError("search.searxng_url is not a valid URL") from exc
        if parts.username is not None or parts.password is not None:
            raise ValueError("search.searxng_url must not embed credentials")
        return value


class PromptsCfg(StrictModel):
    dir: str = Field(
        "",
        description=(
            "Directory of prompt overrides laid out as <role>/<task>.md; empty uses the "
            "packaged prompts. Create a starter with `dr prompts --export prompts`."
        ),
    )


class CacheCfg(StrictModel):
    enabled: bool = Field(
        True,
        description=(
            "Reuse identical chat responses and embeddings from the project SQLite cache. "
            "Disable for a clean benchmark run."
        ),
    )


class FetchCfg(StrictModel):
    per_domain: int = Field(
        2, ge=1, le=16, description="Maximum concurrent fetches to one domain."
    )
    min_interval_s: float = Field(
        0.0, ge=0.0, description="Minimum seconds between fetches to one domain."
    )
    max_retries: int = Field(
        2, ge=0, le=5, description="Retries for transient HTTP statuses (429/5xx)."
    )
    retry_after_cap_s: float = Field(
        30.0, gt=0, description="Maximum seconds to obey a Retry-After header."
    )
    robots: bool = Field(
        False, description="Check robots.txt before fetching a page (off by default)."
    )
    js_fallback: bool = Field(
        False,
        description=(
            "Opt-in Playwright fallback for soft-blocked or JS-required pages. Requires "
            "the optional dr-research[browser] extra; never bypasses CAPTCHAs or paywalls."
        ),
    )


class GapCfg(StrictModel):
    enabled: bool = Field(
        True, description="Run bounded follow-up passes when subquestions lack verified claims."
    )
    max_passes: int = Field(
        2, ge=1, le=5, description="Maximum find/fetch/digest/verify passes per run."
    )
    min_verified_per_subquestion: int = Field(
        1, ge=1, description="Verified claims needed before a subquestion counts as covered."
    )
    max_queries_per_subquestion: int = Field(
        2, ge=1, le=5, description="Maximum follow-up queries generated per subquestion."
    )
    max_pages_per_pass: int = Field(
        10, ge=1, description="Maximum pages ingested in each follow-up pass."
    )


class DigestCfg(StrictModel):
    chunk_tokens: int = Field(700, ge=50, description="Target chunk size in tokens.")
    chunk_overlap: int = Field(80, ge=0, description="Chunk overlap in tokens.")
    semantic_dup: float = Field(
        0.95, ge=0.5, le=1.0, description="Cosine similarity at or above which a chunk is dropped as a duplicate."
    )
    embed_token_budget: int = Field(
        6000, ge=100, description="Maximum tokens per embedding request batch."
    )
    batch_chunks: int = Field(
        2, ge=1, le=20, description="Chunks sent per claim-extraction request."
    )
    max_chunks_per_page: int = Field(
        8, ge=1, le=100, description="Relevance-ranked chunks extracted per page."
    )
    max_claims_per_chunk: int = Field(
        5, ge=1, le=50, description="Maximum accepted claims per chunk."
    )
    max_quote_words: int = Field(
        20, ge=5, le=100, description="Maximum words allowed in a claim quote."
    )


class VerifyCfg(StrictModel):
    max_claims_per_call: int = Field(
        16, ge=1, le=100, description="Claims sent per verifier request."
    )
    max_chunks_per_call: int = Field(
        4, ge=1, le=20, description="Distinct source chunks sent per verifier request."
    )


class ReportCfg(StrictModel):
    reasoning_effort: str = Field(
        "none",
        description="reasoning_effort passed to the writer model (empty omits the field).",
    )


class PathsCfg(StrictModel):
    data_dir: str = Field(
        "data", description="Root directory for project databases, corpora, and reports."
    )


class WebhooksCfg(StrictModel):
    urls: list[str] = Field(
        default_factory=list,
        description=(
            "Best-effort POST targets for run.finished JSON events when runs are started "
            "through the web API/UI. Empty disables webhooks."
        ),
    )
    allow_private: bool = Field(
        False,
        description=(
            "Allow webhook URLs that resolve to private or loopback addresses. Off by "
            "default to block SSRF; enable only for trusted local receivers."
        ),
    )

    @field_validator("urls")
    @classmethod
    def _valid_webhook_urls(cls, values: list[str]) -> list[str]:
        for value in values:
            try:
                parts = urlsplit(value)
            except ValueError as exc:
                raise ValueError(f"webhooks.urls contains an invalid URL: {value!r}") from exc
            if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
                raise ValueError("webhooks.urls entries must be absolute HTTP(S) URLs")
            if parts.username is not None or parts.password is not None:
                raise ValueError("webhooks.urls must not embed credentials")
        return values


class Config(StrictModel):
    run: RunCfg = Field(default_factory=RunCfg)
    budget: BudgetCfg = Field(default_factory=BudgetCfg)
    concurrency: ConcurrencyCfg = Field(default_factory=ConcurrencyCfg)
    quality: QualityCfg = Field(default_factory=QualityCfg)
    fetch: FetchCfg = Field(default_factory=FetchCfg)
    gap: GapCfg = Field(default_factory=GapCfg)
    digest: DigestCfg = Field(default_factory=DigestCfg)
    verify: VerifyCfg = Field(default_factory=VerifyCfg)
    report: ReportCfg = Field(default_factory=ReportCfg)
    models: ModelsCfg = Field(default_factory=ModelsCfg)
    search: SearchCfg = Field(default_factory=SearchCfg)
    prompts: PromptsCfg = Field(default_factory=PromptsCfg)
    cache: CacheCfg = Field(default_factory=CacheCfg)
    webhooks: WebhooksCfg = Field(default_factory=WebhooksCfg)
    paths: PathsCfg = Field(default_factory=PathsCfg)

    def dump(self) -> dict[str, Any]:
        return self.model_dump()


DEFAULT_CONFIG = Path("run.yaml")


def load_config(path: str | Path | None = None, overrides: list[str] | None = None) -> Config:
    if path and Path(path).exists():
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    else:
        raw = {}
    cfg = Config.model_validate(raw)
    for item in overrides or []:
        apply_override(cfg, item)
    return cfg


def migrate_persisted_config(raw: Any) -> Any:
    """Translate known legacy fields in saved run configs before strict validation."""
    data = copy.deepcopy(raw)
    if not isinstance(data, dict):
        return data
    removed: list[str] = []
    legacy = {
        "budget": ("max_depth", "max_new_sources_per_pass", "stop_mode"),
        "concurrency": ("llm_calls",),
        "quality": (
            "prefer_recent_months",
            "require_citation",
            "min_new_claims_per_pass",
            "max_duplicate_ratio",
        ),
    }
    for section, keys in legacy.items():
        values = data.get(section)
        if not isinstance(values, dict):
            continue
        for key in keys:
            if key in values:
                values.pop(key)
                removed.append(f"{section}.{key}")

    quality = data.get("quality")
    if isinstance(quality, dict) and "min_source_tier" in quality:
        old_value = quality.pop("min_source_tier")
        quality.setdefault("max_source_tier", old_value)
        removed.append("quality.min_source_tier (renamed to max_source_tier)")

    if removed:
        warnings.warn(
            "Migrated saved run configuration; removed unsupported options: "
            + ", ".join(removed),
            UserWarning,
            stacklevel=2,
        )
    return data


def apply_override(cfg: Config, expr: str) -> None:
    """`a.b=value` — type comes from the current value, so 30 stays a number."""
    if "=" not in expr:
        raise ValueError(f"override must look like key=value, got {expr!r}")
    key, value = expr.split("=", 1)
    parts = key.strip().split(".")
    node: Any = cfg
    for part in parts[:-1]:
        if not hasattr(node, part):
            raise ValueError(f"unknown config key: {key}")
        node = getattr(node, part)
    leaf = parts[-1]
    if not hasattr(node, leaf):
        raise ValueError(f"unknown config key: {key}")
    parsed = yaml.safe_load(value)
    current = getattr(node, leaf)
    if isinstance(current, bool) and isinstance(parsed, str):
        parsed = parsed.lower() in ("1", "true", "yes", "on")
    setattr(node, leaf, parsed)


def copy_config(cfg: Config) -> Config:
    return Config.model_validate(copy.deepcopy(cfg.model_dump()))
