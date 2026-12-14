# QA plan: <feature name> (<yyyy-mm-dd>)

Role: qa · <seat> · SPEC: `SPEC.md` (AC 1–<n>, approved <date>) · PLAN: `PLAN.md` · Branch: `task/<slug>-qa` off main
`<sha>` · Tests: `<test file(s)>`
Prepared: <yyyy-mm-dd> (prepare run) · Updated: <yyyy-mm-dd: spec changed: AC<n> …; "–" when never>

Written before any test, while the feature is built (`roles/qa.md` § Your job). Never a `Verdict:` line here: the
verdict goes in `QA.md` at the hand-off.

## How each criterion is proved
| AC | Criterion (a few words) | Proved by | Surface | Data it needs | Screenshot |
|---|---|---|---|---|---|
| 1 | | `<file>` › `<slug> AC1 — …` (or "by hand: <why no script>") | browser / API / CLI | <fixtures, accounts, seeds; where the test writes> | no (or: yes, <why the overlay asks for it>) |

## Left for the hand-off
<each `QA-TODO(hand-off)` marker: file:line and what only the build decides (a selector, a route, a message); "none">

## Runs before the hand-off
<one-file checks with no shared stack (file, command, result, under a minute); never the full e2e suite; "none">

## By hand at the hand-off
<criteria a script cannot reach, and why; "none">
