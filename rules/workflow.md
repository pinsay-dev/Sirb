# Feature workflow

Applies to any new feature. Skip for bug fixes and one-line changes.

Related files in `<kit>/`:
- `rules/models.md` — tiers and planning seats
- `rules/conventions.md` — rules for every agent
- `knowledge/delegation/` — how to hand work to each CLI
- `agents/` — shared agent bodies (db-architect, code-reviewer, test-runner)

## Model selection

Tier assignments live in `<kit>/rules/models.md`. Read it. Do not rank
models from memory — training data on model capability is stale by the
time it reaches you, and a model ranking its own family is not neutral.

Do not infer tier from version number. A newer small model often beats
an older large one, and a model named "flash" or "lite" may not be the
cheap tier at all.

Planning and review: one seat per model family, not per CLI. Several
CLIs route to the same underlying model. Two seats from one family
share blind spots and will agree with each other for the wrong reasons,
which destroys the only thing the meeting produces.

Implementation: cheapest capable model. The spec carries the thinking.

Availability is not in the manifest. Check rate limits and outages at
run time, not from this file.

## 1. Plan

Each planning seat writes its own plan independently — no reading the
others first. Then each reviews the others.

If one model is orchestrating rather than me:
- Write the brief first, containing my request verbatim plus only facts
  read from the repo. No framing, no proposed approach, no "the key
  challenge here is". The orchestrator's framing anchors everyone
  downstream and the loss is invisible — all three plans still look
  thoughtful.
- Dispatch that brief and nothing else. Do not send your own plan or
  reasoning to the others.
- Write your own plan only after the brief is sent.

For anything expensive to get wrong, I write the brief myself.

Do not treat agreement as correctness. The useful output is where they
disagree.

One model then synthesizes a single plan. It must list the points of
disagreement separately, with the tradeoff on each side. Those are my
decisions, not the model's. Do not silently pick one and move on.

Stop here and wait for me.

## 2. Spec

A planning seat writes the execution document. It is done only when a
cheap model can build from it without making a single decision.

Two rules above all others:
- Every fact about existing code cites `file:line`. An uncited claim is
  an unverified claim.
- No design decision is left to the implementer. If the implementer would
  have to choose, the spec has not chosen yet.

Sections, in this order:
1. Goal
2. Prerequisites — verified facts about the current code, each with
   `file:line`
3. Design
4. Safety and impact — what else this touches, what could break
5. Task 0: shared contracts — types, interfaces, request and response
   shapes, shared constants. Landed as real files before any parallel
   work starts. Every other task imports them and must not redefine or
   widen them locally.
6. File-level tasks — exact edits and exact commands. Each task states its
   tier, any hard constraint (context size, tool access), and the exact
   files it owns. Tasks touch disjoint file sets; if two tasks need the
   same file, they are one task. Never name a specific model version.
7. Tests — what each test must assert
8. Acceptance criteria — mechanically checkable: a command that passes, a
   grep that returns nothing, a route that returns 200. "Works correctly"
   is not a criterion.
9. Rollback — how to undo it
10. Out of scope

If the spec says "handle errors appropriately" or "add validation", it
is not finished. Name the errors. Name the rules.

Schema changes: if the feature touches entities, ORM mappings,
migrations, or stored data shapes, that part of the spec is written by
the db-architect agent (`<kit>/agents/db-architect.md`) in its own
`DB-NN` format, not this one. Before anyone implements it, a planning
seat from a different family runs db-architect in Check mode against
that doc. A destructive migration is the costliest mistake in this
workflow, so it never ships on one model's judgment.

Keep each execution doc under 350 lines. If it runs longer, the feature
is more than one feature — split it.

## 3. Implement

One cheap model per task, start to finish. Never two models on one task.
Mechanics for each CLI: `<kit>/knowledge/delegation/`.

Their contract:
- Follow the spec exactly. Do not add abstractions, rename things,
  restructure, or improve the approach.
- If the spec is ambiguous, contradictory, or missing something, stop
  and say so. Do not guess and keep going.
- No new dependencies without asking.
- No changes to files the spec does not list.
- Do not refactor surrounding code you happen to be reading.
- Commit on the feature branch inside its worktree (one commit per task). Never in the main
  checkout. Never push.

If I am re-explaining during this phase, the spec was too thin. Fix the
spec, not the prompt.

## 4. Review

One review pass, once everything is on one branch.
Output format: `<kit>/agents/code-reviewer.md`.

Per task, as it lands, there is no review run: the builder's proof and
the planner re-running the task's checks (diff inside its assigned
files) gate it. Mechanical. Fast.

The review, once everything is on one branch: does the whole thing fit
together? The same concept implemented twice under different names,
contracts widened locally, duplicated helpers, error handling that
differs across tasks. Per-task review cannot catch any of this — each
diff passes on its own and the pieces still do not fit.

Use a different family for the review than the one that synthesized the
plan. The synthesizer defends its own design.

A fix that lands after the review (a bug qa found) gets its own short
pass on the fix diff only, from the same different-family seat.

Before accepting any finding, check it against the real code. A
confident finding can still be wrong.

## General

- Say when you are unsure rather than filling the gap. A confident
  answer and a guess look identical to me; only you can tell them apart.
- Push back if my plan is wrong. Do not agree to be agreeable.
- If a model surprises you — noticeably worse, or better than its tier
  suggests — check `models.md` before blaming the prompt.
