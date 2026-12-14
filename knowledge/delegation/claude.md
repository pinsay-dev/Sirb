# Claude via claude CLI

Read `README.md` in this folder first. Verified on Claude Code 2.1+,
2026-09-02.

## Models

`--model opus`, `--model sonnet`, `--model haiku` select the current model
in each family. Choose the family from `<kit>/rules/models.md`.

## Invoke

Autonomous — reads, edits, runs commands:

```bash
claude -p --model <family> --permission-mode bypassPermissions "<prompt>" < /dev/null
```

Read-only — reviews and advice, no file changes:

```bash
claude -p --tools "" "<prompt>" < /dev/null
```

Built-in worktree isolation:

```bash
claude -p -w "feat-<task>" --permission-mode bypassPermissions "<prompt>" < /dev/null
```

Multi-turn across steps:

```bash
SESSION_ID=$(uuidgen)
claude -p --session-id "$SESSION_ID" --permission-mode bypassPermissions "<first prompt>" < /dev/null
claude -p --resume "$SESSION_ID" --permission-mode bypassPermissions "<follow-up>" < /dev/null
```

- `< /dev/null` is required in scripts, or it can block on stdin.
- `--permission-mode bypassPermissions` is required for unattended edits.

## Smoke test

```bash
claude -p "Reply with exactly: SMOKE-OK" < /dev/null
```

## Known failures

| Symptom | Cause | Fix |
|---|---|---|
| Hangs | Waiting on stdin or a permission prompt | `< /dev/null` and `--permission-mode bypassPermissions` |
| Tool use blocked | Permissions not bypassed | Add `--permission-mode bypassPermissions` |
| Worktree collision | Branch or directory already exists | Unique name, e.g. `feat/<task>-$(date +%s)` |
| Build tool not found | PATH not inherited | Export PATH first |
