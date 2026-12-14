# Delegation

How to hand a task to another CLI agent. One file per target CLI, not per
caller: these are facts about the tool being called, true whoever calls it.

- `glm.md` — GLM via `opencode`
- `agy.md` — Gemini via Antigravity CLI
- `claude.md` — Claude via `claude` CLI

Which model to use comes from `<kit>/rules/models.md`, not from these files.
The commands here only list what exists. Picking the newest name by regex
is how the wrong model gets chosen: pro lags flash in Gemini version
numbers, and suffixed GLM variants sort after the base name.

## Rules for every delegation

The orchestrator is whichever agent is delegating. It always reviews the
result. Delegated output is a draft.

Isolation:
- Always work in a git worktree, never a shared or dirty checkout.
  One feature worktree for a run of tasks: `git worktree add ../<repo>-<slug> -b task/<slug> main`, tasks one at
  a time in phase order, one commit each; a separate worktree only for a truly parallel lane (unique branch names
  if running several).
- Commit on the feature branch inside the worktree. Never commit in the main
  checkout. Never push.

The prompt must stand alone — the delegate cannot ask questions:
- Point it at the spec and files to read first, with absolute paths.
- Scope tightly and name exclusions: which directories it may edit, and
  what it must not touch (lockfiles, package.json, other repos).
- Forbid side effects you do not want: installs, git push.
- Demand verification: run the build and tests, fix its own changes until
  green, report files changed and the build result.
- Name the output artifact for reviews: `REVIEW-<CLI>-<topic>.md`, with
  numbered findings, each with severity, `file:line`, and a concrete fix.
- State the codebase conventions. Include `<kit>/rules/conventions.md`.

Before a long or unattended job, run the smoke test in the target's file.

After it returns:
1. Read the report and `git diff main..HEAD` in the worktree — scope,
   correctness, no stray deletions.
2. Re-run the build and tests yourself. Do not trust the reported result.
3. Verify each review finding against the real code. A confident finding
   can still be wrong.
4. Merge, then `git worktree remove ../<repo>-<task>`. Expect conflicts in
   generated files (lockfiles, EF snapshots) when parallel branches merge.

Builds inside a delegate need the tool PATH exported first:
`export PATH="$HOME/.local/bin:$HOME/.dotnet/tools:/opt/homebrew/bin:/opt/homebrew/opt/node@26/bin:$PATH"`

Long jobs: run in the background, redirect to `~/tmp/<cli>-<task>.log`.
Keep scratch workspaces under `$HOME`, not `/tmp` — see `agy.md`.
