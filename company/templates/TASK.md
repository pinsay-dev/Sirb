# Txx: <one-line goal>

Tier: low | mid | lead-only · Family: <default, or claude> · Seat: <provider · model> · Depends on: <Txx or –>
SPEC criterion: <n> · Branch: task/<slug> (the feature worktree)

## Goal
<one sentence>

## Read first
- `<path>:<line range>` — <why>
(nothing else is needed)

## Steps
1. In `<path>`, <exact location>: <exact change>
   ```<lang>
   <full code for anything non-trivial>
   ```
2. Run `<command>`.

## Done when
- `<command>` → <expected output>
Paste the real output of each into `tasks/Txx.status.md` (committed with your task).

## Do not touch
- <files, folders, lockfiles, other projects>

## Stop and report BLOCKED if
- a file or line above does not match what is described
- a check fails for a reason other than this task's change
- any step is ambiguous
Write `BLOCKED: <what you found> — <question>` in `tasks/Txx.status.md`; change nothing further.
