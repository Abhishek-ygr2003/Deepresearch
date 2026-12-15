# Security

`dr` fetches untrusted web content and sends it to local models. The current
hardening focuses on the main failure modes:

## Network and fetch safety

- Fetches reject non-public destinations: loopback, private ranges, link-local,
  IPv4-mapped IPv6, cloud metadata addresses, and obfuscated numeric IP forms.
- Every redirect hop is re-checked; redirects to private networks are rejected.
- Only HTTP(S) schemes are allowed, and URLs must not embed credentials.
- Response size caps apply to HTML and PDF; malformed ports and oversized inputs
  fail as recorded rejects, not crashes.
- `quality.domain_deny` filters domains and subdomains before page creation.

## Prompt injection

- Extractor, verifier, and writer prompts explicitly mark source chunks, claims,
  and claim text as untrusted data and instruct the model to ignore instructions
  inside them.
- Code owns truth: every claim quote must appear verbatim in its stored chunk,
  and report citations are generated/validated from the allowed claim ID set.
  Prompt injection in a page is tested with a fixture page that tries to inject
  citations; it does not change citation validation or tool behaviour.
- Model-proposed JSON is parsed with salvage/clamping logic; invalid or
  truncated output is handled deterministically.

Prompt instructions are one layer of defence. Do not treat model output as
trusted automation for destructive or privileged actions.

## Secrets

- API keys are read only from the environment variable named by
  `models.api_key_env` (or a role override), sent as a bearer header, and never
  serialized into `config_json`, reports, manifests, logs, or the UI.
- Reflected keys in error responses are scrubbed before raising or recording.
- Config validation rejects embedded credentials in model, search, and webhook
  URLs.

## Local files and database

- Project names are slugified; run IDs are validated; report exports only allow
  known filenames and formats. Path traversal in run IDs, project slugs, and
  filenames is covered by tests.
- SQLite queries are parameterised; malicious project names and questions are
  tested as data, not SQL.
- The dashboard and API are unauthenticated and intended for loopback use. The
  default bind address is `127.0.0.1`.

## Reporting a vulnerability

See [SECURITY.md](https://github.com/Abhishek-ygr2003/Deepresearch/blob/main/SECURITY.md)
in the repository for the reporting process and supported versions.
