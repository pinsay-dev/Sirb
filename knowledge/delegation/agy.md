# Gemini via Antigravity CLI (agy)

Read `README.md` in this folder first. Verified on agy 1.1.24, 2026-09-02.

The `gemini` binary on this machine is Google's separate Gemini CLI, not
an alias for `agy`. This file covers `agy` only.

## List models

```bash
agy models 2>/dev/null | awk '{print $1}' | grep '^gemini-'
```

Choose from `<kit>/rules/models.md`. Do not pick by regex and sort order.
Two traps, both verified live:
- A naive newest-overall pick returns a medium-effort flash.
- A pro-anchored pick returns the newest pro, but pro lags flash in
  version numbering (3.1 pro while flash is 3.8), and the newer flash
  now outscores the older pro. The name does not tell you which is better.

`agy models` also lists `claude-*` entries. Do not use them when the point
is a second opinion from a different family. `gpt-oss-120b-*` is a
legitimate non-Gemini option for implementation.

Resolve once per session and reuse the string.

## Invoke

```bash
agy -p "<prompt>" --model <model> --print-timeout 20m
```

- `-p` / `--print` is non-interactive. There is no `agy run` subcommand.
- `--print-timeout` defaults to 5m. Always raise it for real work, or the
  job dies partway through an edit.
- `--mode accept-edits` applies edits unattended. Prefer it (with
  `tools.autoAccept: true` in `~/.gemini/settings.json`) over
  `--dangerously-skip-permissions`. `--mode plan` gives a plan, no edits.
- `--effort low|medium|high` is separate from the effort in a model name.
- Workspace is the cwd. Add read-only roots with `--add-dir <path>`.
- Resume with `-c` (most recent) or `--conversation <id>`.
- Structured output: `--output-format json` or `stream-json`, with
  `--json-schema`.

## Shared agents

Global agents live in `~/.gemini/config/agents/<name>/agent.md`. Use the
folder form. A flat `<name>.md` did not load on this machine, even though
some docs say it works. Workspace agents go in
`<repo>/.agents/agents/<name>/agent.md`.

Frontmatter, as agy wrote it for itself (2026-09-24):
- `name`, `description` required
- `tools` as a YAML list, real agy tool names only. File tools are
  `view_file`, `write_to_file`, `replace_file_content`; shell is
  `run_command`. There is no `multi_replace_file_content`.
- `model` takes a family alias only, like `flash` or `pro` (Gemini 4 Argon). A full id such as
  `gemini-3.8-flash-high` fails validation with
  `unsupported model: "gemini-3.8-flash-high"`, and the loader then
  drops the whole agent silently. The CLI flag `--model` does accept full
  ids, so set the exact model and effort at launch.
- `subagent: true` — agy added it. Harmless; not proven necessary.

The first version failed on the model id (confirmed by the loader error
agy quoted) and the invalid tool name. agy also credited `subagent: true`
and an H1 heading in the body, but that is its own explanation, not a
logged error.

An invalid field does not produce a visible error. The agent is just
missing from the list. If a new agent does not appear, check the model
value and the tool names first.

Each wrapper there points at the shared body in `<kit>/agents/`.
Wrappers are kept in `<kit>/adapters/agy/` and installed by `<kit>/install.sh` — edit them there, not here.
Currently registered: `db-architect`.

When calling one from another CLI, the prompt route still works and does
not depend on agy picking the agent up:

```bash
agy -p "Read <kit>/agents/<agent>.md in full and follow it exactly. Also read <kit>/rules/conventions.md. Task: <task>" \
  --model <Gemini planning seat from models.md> --print-timeout 30m
```

Example, second-family check of a DB plan:

```bash
agy -p "Read <kit>/agents/db-architect.md in full and follow it exactly. Also read <kit>/rules/conventions.md. Task: Check docs/db/execution/DB-07-attendance-export.md" \
  --model gemini-3.8-flash-high --print-timeout 30m
```

## Smoke test

```bash
agy -p "Reply with exactly: SMOKE-OK" --model <cheapest-flash> --print-timeout 2m
```

Takes about 12 seconds when healthy.

## Working directory

- cwd must be inside a trusted folder (`~/.gemini/trustedFolders.json`),
  or print mode hangs on an invisible trust prompt until timeout.
  `$HOME` is trusted. `/tmp` and `/private/tmp` usually are not.

## Known failures

| Symptom | Cause | Fix |
|---|---|---|
| `jetski: no output produced — a tool required the "command" permission that headless mode cannot prompt for, so it was auto-denied` (verified 2026-09-26, newer CLI) | Print mode auto-denies `run_command` even with `tools.autoAccept: true` and `--mode accept-edits`; there is no prompt to answer | Re-run with `--dangerously-skip-permissions` (compensate: tight prompt scoping, isolated worktree, mandatory diff review), or add `permissions.allow` rules to settings.json |
| `timeout waiting for response`, no tool activity | An MCP server in `~/.gemini/settings.json` stuck connecting blocks print mode entirely. Check `~/.gemini/antigravity-cli/cli.log` for `still connecting`. Several are configured here, so the hazard is live | Back up settings, remove the stuck `mcpServers` entry, restore after. `mcp-server-enablement.json` does not disable it for the CLI |
| Same timeout, cwd outside trusted roots | Hidden trust prompt | Move the workspace under `$HOME` |
| `unknown subcommand "run"` | No such subcommand | Use `agy -p` |
| Job dies partway through | 5m default timeout | Raise `--print-timeout` |
| Review came back shallow | Resolved to a cheap or medium-effort model | Choose from `models.md` |

Config in `~/.gemini/` (`settings.json`, `trustedFolders.json`). Logs in
`~/.gemini/antigravity-cli/cli.log`, or per run with `--log-file`.
