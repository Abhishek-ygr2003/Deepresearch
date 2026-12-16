# P1/P2 — UX, Configuration, and Operations

Goal: a new user can configure a local run and understand its evidence, while an operator
can safely deploy a shared service. Preserve strict config validation and keep local mode
usable without extra infrastructure. Release order is in `08-roadmap.md`.

## Current state

- [x] `dr init`, `dr doctor`, `dr models`, `dr export`, `dr migrate`, `dr prompts`, and
  `dr serve` exist; `dr research --no-cache` is supported.
- [x] `dr init` offers backend presets and writes a config; the wizard experience and
  generated profile/preset model need further polish.
- [x] Config schema is strict, generated reference is checked for drift, and prompt
  overrides plus prompt hashes are supported.
- [x] Web UI shows run status, report, claims, graph, exports, and events; API-only mode
  and completion webhooks are available.
- [ ] Live progress, richer comparison/claim browsing, configurable research controls,
  multi-run queue, authentication, and tenant-aware administration remain.

## 1. First-run and troubleshooting workflow (M)

- [ ] Make `dr init` guide users through backend/model discovery, search setup, budgets,
  output path, and an optional sample run; do not silently select machine-specific models.
- [ ] Make `dr doctor` distinguish required failures from optional capabilities and print
  actionable remediation for missing models, endpoints, exports, and search providers.
- [ ] Add a stable error-code catalogue only for errors users can act on; keep the concise
  cause + next step in CLI and UI.
- [ ] Add a `quickstart` flow that ends with a cited report and links to the evidence,
  coverage reasons, and limitations.

**Acceptance:** clean config examples validate; tests assert actionable messages for the
common setup failures and ensure no credentials appear in output.

## 2. User-facing research controls (M)

- [ ] Expose the research-loop controls (`max_passes`, pass strategy, per-pass limits,
  stop thresholds) with conservative defaults and clear cost/budget implications.
- [ ] Expose source-quality policy (allow/deny domains, source tiers, recency/language)
  without encouraging users to treat domain tier as proof of truth.
- [ ] Add named quick/balanced/deep profiles only when each maps to documented, tested
  settings; allow profile overrides with normal validation.
- [ ] Keep prompt selection/version visible and record the effective prompt hashes in the
  run manifest (already supported for existing prompts).

**Acceptance:** generated config docs match the schema; profile tests cover precedence,
invalid settings, and backward-compatible config loading.

## 3. CLI and report usability (M)

- [ ] Add structured progress events (`--json` NDJSON) without mixing human text into the
  machine-readable stream; retain quiet and log-file options.
- [ ] Add `dr status --watch`, run comparison, and safe backup/restore workflows.
- [ ] Improve coverage and rejected-claim output so users can distinguish search misses,
  fetch failures, extraction failures, and verifier rejection.
- [ ] Offer report templates/citation styles only after each format preserves the same
  quote and claim-ID invariants.

**Acceptance:** CLI tests validate output schemas and exit codes; exported reports preserve
all citation targets and verification status.

## 4. Dashboard workflow (M/L)

- [ ] Add live event streaming, phase/budget progress, and explicit queued/running/stopped/
  failed states.
- [ ] Add filters to the claim explorer (verification status, source, tier, contested) and
  direct navigation from claims to source quotes.
- [ ] Add run comparison and settings editing with schema validation and a preview before
  writing config.
- [ ] Keep API pagination and project/run lookup bounded as run counts grow.

**Acceptance:** browser tests cover empty/loading/error states, filtering, report export,
and concurrent run submission; server tests enforce authorization on every endpoint.

## 5. Shared-service safety and administration (L)

- [ ] Refuse non-loopback binding without an explicit authenticated configuration; make
  insecure opt-in loud and auditable.
- [ ] Add API-key/OIDC authentication, role checks, tenant/project scoping, quotas, and
  key rotation/revocation only alongside cross-tenant negative tests.
- [ ] Document local-only, shared-host, and enterprise deployment profiles with threat
  boundaries, backup/restore, upgrades, and data-retention behavior.

**Acceptance:** unauthenticated remote access is denied by default; role and tenant
authorization tests cover every resource operation; deployment docs are reproducible.

## 6. Configuration and customization discipline

- [ ] Keep settings typed, bounded, and documented; reject unknown keys and unsafe
  combinations rather than silently ignoring them.
- [ ] Generate config documentation from the schema and retain the existing drift test.
- [ ] Keep secrets in environment/secret stores, never in manifests, UI state, or logs.
- [ ] Keep plugins/connectors behind explicit interfaces and trust boundaries; defer a
  general plugin system until core interfaces stabilize.
