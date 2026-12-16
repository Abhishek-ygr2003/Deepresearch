# HTTP API and webhooks

`dr serve` starts the FastAPI app. By default it serves the dashboard UI and the
JSON API; `--api-only` mounts only the API and JSON endpoints (no dashboard
assets or HTML index).

```powershell
dr serve -c run.yaml --host 127.0.0.1 --port 8765 --api-only
```

Interactive docs are served at `/docs` and the OpenAPI schema at
`/openapi.json`. In `--api-only` mode `GET /` returns a small JSON descriptor
instead of the dashboard HTML.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health payload and config/endpoint summary. |
| GET | `/api/projects` | List projects with run counts. |
| GET | `/api/runs` | List recent runs. |
| POST | `/api/runs` | Start a run (`{"question": "...", "project": "default"}`); returns 202. |
| POST | `/api/runs/{run_id}/resume` | Resume a stopped/failed run. |
| POST | `/api/runs/{run_id}/stop` | Request a cooperative stop. |
| POST | `/api/runs/stop-all` | Request stop on all active runs. |
| DELETE | `/api/runs/{run_id}` | Delete a finished run's outputs. |
| DELETE | `/api/projects/{name}` | Delete a project's local data. |
| GET | `/api/runs/{run_id}` | Run status, phase, budget snapshot. |
| GET | `/api/runs/{run_id}/events` | Event timeline (supports paging). |
| GET | `/api/runs/{run_id}/telemetry` | Telemetry/ledger summary. |
| GET | `/api/runs/{run_id}/sources` | Sources/pages for the run. |
| GET | `/api/runs/{run_id}/claims` | Stored claims with verdicts. |
| GET | `/api/runs/{run_id}/report` | Report markdown when available. |
| GET | `/api/runs/{run_id}/export/{format}` | Download report as pdf/docx/pptx/md. |
| GET | `/api/runs/{run_id}/graph.svg` | Knowledge graph SVG. |
| GET | `/api/runs/{run_id}/graph.graphml` | Knowledge graph GraphML. |
| POST | `/api/webhooks/test` | Deliver a `webhook.test` payload to configured URLs. |

The web worker runs one active run at a time; a second start request returns
409 rather than queuing.

## Example: start and poll

```powershell
$body = @{ question = "How are solid-state batteries scaling in 2026?"; project = "batteries" } | ConvertTo-Json
$run = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/runs `
  -ContentType "application/json" -Body $body
$run.run_id
Invoke-RestMethod http://127.0.0.1:8765/api/runs/$($run.run_id)
```

## Webhooks

Configure best-effort POST targets in `run.yaml`:

```yaml
webhooks:
  urls:
    - https://hooks.example.com/deepresearch
```

When a run started through the web API/UI finishes, `dr` POSTs a JSON payload:

```json
{
  "event": "run.finished",
  "run_id": "r-20261215-120000-abcd",
  "project": "batteries",
  "status": "done",
  "phase": "done",
  "question": "How are solid-state batteries scaling in 2026?",
  "report_available": true
}
```

Delivery is best-effort with a 5-second timeout per URL and never fails the
run. Each attempt is recorded in the run event timeline as `webhook_delivered`
or `webhook_failed` with the URL and status. Non-2xx/3xx HTTP responses count as
failures.

Test delivery without starting a run:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8765/api/webhooks/test
```

Webhook URLs must be absolute HTTP(S) URLs and must not embed credentials. Webhook
delivery reuses the fetch SSRF validator: URLs that resolve to private, loopback,
link-local, or local-only hosts are rejected before any connection is made. Set
`webhooks.allow_private: true` only when a trusted local receiver needs it.

> Keep `--host` on loopback. The API has no authentication; if you bind to a
> non-loopback interface, put it behind your own authenticated proxy.
