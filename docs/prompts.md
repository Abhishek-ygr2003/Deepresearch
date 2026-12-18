# Prompts

Prompts live as Markdown files in the package under `src/dr/prompts/`:

```
prompts/
  planner/plan.md        P1 research plan (sub-questions + queries)
  planner/gaps.md        P5b gap-loop follow-up query reformulation
  extractor/claims.md    P4 claim extraction schema instructions
  verifier/verify.md     P5 claim verification rules
  writer/section.md      P6 report section synthesis
  writer/continue.md     P6 continuation instruction
```

Module-level constants (`claims.SYSTEM`, `verify.SYSTEM`, `synth.SYSTEM`,
`synth.CONTINUE`, `p1_plan.SYSTEM`, `p5b_gaps.SYSTEM`) load these packaged files, so
the defaults are the single source of truth. The extractor, verifier, writer, and
gap-planner prompts include explicit instructions treating source chunks, claims, and
prompt-like text as untrusted data.

## Inspect and export

```powershell
dr prompts                         # table of role, task, chars, source, path
dr prompts --json                  # machine-readable list
dr prompts --show extractor       # print one prompt
dr prompts --show writer --task continue
dr prompts --show planner --task gaps
dr prompts --export prompts        # copy packaged prompts into ./prompts
```

`--export` never overwrites existing files; edit them, then point
`prompts.dir` at the directory.

## Override prompts per project

```yaml
prompts:
  dir: prompts
```

`dr` looks for `<prompts.dir>/<role>/<task>.md` and falls back to the packaged
default for any missing file. Only override what you need; the rest stay on the
tested defaults.

```powershell
dr prompts --dir prompts --show verifier
dr research -c run.yaml --question "..."
```

The run manifest (`run_manifest.json`) records a `prompts` section with each
task's `source` (`package` or `override`), a short content `sha256`, and its
character count. Compare those hashes when reproducing results or deciding
whether a prompt change could explain a report difference.

## Notes

- Keep the JSON schema instructions intact: `dr` validates parsed output in code
  and salvages truncated arrays, but prompts should still ask for JSON only.
- Keep the untrusted-data sentences when customising extractor/verifier/writer/gap
  prompts. They are a prompt-level mitigation, not a substitute for the code-level
  quote checks and citation validation.
