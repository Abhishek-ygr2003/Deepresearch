# Sample run — Ollama, Qwen3 8B

A real, unedited run of `run.sample.yaml` on a local machine, kept here so reviewers can
read the actual output instead of a mock-up.

| | |
|---|---|
| Question | How are solid-state batteries scaling in 2026? |
| Config | `run.sample.yaml` (6 pages, 2 sub-questions, 3 sections, 30-minute cap) |
| Models | `qwen3:8b` for planner/extractor/writer/verifier, `nomic-embed-text:latest` for embeddings |
| Endpoint | Ollama at `http://127.0.0.1:11434/v1` |
| Search | DuckDuckGo HTML fallback (no SearXNG instance was running) |
| Hardware | Ryzen 5 7500F, Radeon RX 9060 XT 16 GB, 16 GB RAM, Windows 11 |
| Result | done in 10.1 min · 5 pages · 40 claims accepted · 38 verified · 2 sections · 39 citations |
| Tokens | 41,898 in / 28,308 out in 35 model calls (83% of the wall-clock cap) |

## Files

| File | What it is |
|---|---|
| `report.md` | the cited report, including the contested-claims table and the rejected/out-of-scope appendix |
| `coverage.md` | why each source was kept or dropped, and the per-subquestion search counts |
| `graph.svg` | claim/source graph rendered from the run |
| `run_manifest.json` | model config, budget counters, claim/verification counts, prompt hashes, cache counters |

## Reproduce it

```powershell
ollama pull qwen3:8b
ollama pull nomic-embed-text
dr doctor -c run.sample.yaml
dr research -c run.sample.yaml
```

Timings are machine-specific. Quality notes:

- Two of the five sources were market-research pages that repeat each other; the contested
  table shows where two claims disagree rather than silently picking one.
- The verifier marked one claim unsupported and left one without a verdict, so the report cites
  38 of the 40 accepted claims.
- The question is a 2026 outlook, so most retrieved material is secondary reporting rather than
  primary filings. Expect better recall on questions with official publications.
