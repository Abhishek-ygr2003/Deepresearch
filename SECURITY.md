# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 0.3.x | yes |
| < 0.3 | no |

## Reporting a vulnerability

Email **abhishek10ygr@gmail.com** with:

- a description of the issue and its impact
- reproduction steps or a proof of concept
- the affected version and platform

Please do not open a public issue. You should receive a response within 72 hours. If the
issue is confirmed, a fix and a coordinated disclosure date will be agreed before any public
details are published.

## Threat model

`dr` is a local-first tool that fetches public web pages and calls a model endpoint you
control. The relevant risks are:

- **SSRF / private-network access** through fetched URLs or redirects.
- **Prompt injection** in fetched pages attempting to change citations or tool behaviour.
- **Resource exhaustion** through oversized downloads or unbounded model calls.
- **Secret leakage** through logs, manifests, or the web UI.
- **Malicious exports** via crafted project names or report paths.

Out of scope: a compromised local model endpoint, a compromised host, and anyone with
filesystem access to `data/`.

## Built-in controls

- Fetching accepts public HTTP(S) destinations only and rechecks every redirect.
- HTML and PDF downloads have byte caps; oversized pages are rejected.
- Every model and fetch call is recorded in the SQLite ledger.
- Budget caps refuse over-limit calls before dispatch.
- The web UI binds to loopback by default.
- Reports are assembled by code; the model may only cite claim IDs it was given.

## Hardening checklist for deployments

- Keep the UI on `127.0.0.1` unless it is behind an authenticated proxy.
- Set `paths.data_dir` to a directory with least-privilege access.
- Do not put API keys in `run.yaml`; use environment variables.
- Review `data/projects/*/raw/` before sharing a project directory.
- Run `pip-audit` after upgrading dependencies.
