# GLM via opencode

Read `README.md` in this folder first. Verified on OpenCode CLI, 2026-09-02.

## List models

```bash
opencode models 2>&1 | grep '^zai-coding-plan/glm-'
```

Choose from `<kit>/rules/models.md`. Prefer the `zai-coding-plan/` provider
over bare `opencode/` — it is the coding-plan tier configured here.

Trap, verified live: `grep '^zai-coding-plan/glm-' | sort -V | tail -1`
returns `glm-5.3-highspeed`, not `glm-5.3`, because the suffix sorts after
the base name. Never pick by sort order.

Resolve once per session and reuse the string.

## Invoke

```bash
opencode run -m <model> --dir <ABSOLUTE_WORKTREE_PATH> "<prompt>" < /dev/null
```

- Single-shot agentic run: reads, edits, runs commands, commits.
- `--dir` must be absolute and must be a worktree.
- Add `--dangerously-skip-permissions` if it stops for tool approval.
- `< /dev/null` is required, or it can hang waiting on stdin.

## Smoke test

```bash
opencode run -m zai-coding-plan/glm-5.3 "Reply with exactly: SMOKE-OK" < /dev/null
```

## Good at

- Mechanical implementation from a spec: endpoints, DTOs, migrations, CRUD.
- Independent review. GLM reviews have caught real blockers a single
  model missed: cross-tenant leaks, DTO leaks, widget regressions.

## Known failures

| Symptom | Cause | Fix |
|---|---|---|
| Runs in the wrong directory | `--dir` missing or relative | Absolute path |
| Hangs | stdin open | `< /dev/null` |
| Picked a `-highspeed` or `-flash` variant | sort-order resolution | Choose from `models.md` |
| Build tool not found | PATH not inherited | Export PATH first |
| Transient MSB4014 on .NET builds | build server state | `dotnet build-server shutdown`, retry once |
| Run ends early while a long command (ssh deploy, big build) is still going; the command keeps running remotely (verified 2026-10-04) | opencode's shell tool gives up on long commands and the single-shot run finishes | Start long commands with `nohup … > log 2>&1 &` and poll with short commands; tell the delegate so in the prompt |

Config lives in `~/.config/opencode`.
