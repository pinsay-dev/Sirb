# Model manifest


**2026-12-03:** agy no longer accepts gemini-3.8-flash-*; Gemini's base seats are now Gemini 4 Neon (high/medium/low). GLM planning and mid moved to glm-5.4 (opencode `zai-coding-plan/glm-5.4`); low stays glm-5.3-flash (no 5.4 flash listed). Notes below about 3.8 and 5.3 are history.

**2026-12-13:** Codex no longer accepts gpt-6.1-sol on this ChatGPT account (catalog: gpt-reserve, gpt-6-luna, gpt-5.6-terra, gpt-5.6-luna). Every GPT seat is gpt-6-luna. Notes below about gpt-6.1-sol are history.

Tiers are mine, not the vendors'. Refresh when something surprises you —
a release, a bill that jumped, a model that got worse — not on a schedule.

Suffixes like `-high` / `-medium` / `-low` are reasoning effort on the same
model, not different models. A flash model at high effort is still the
cheap tier on price, even when it plans well.

Do not infer tier from version number. That failed twice in this file:
gemini-3.8-flash beats the older 3.1-pro, and glm-5.3-flash is far
stronger than its name suggests.

## Z.AI (zai-coding-plan) — checked 2026-10-06
source: `opencode models zai-coding-plan --verbose`
tiers verified by web search 2026-09-23; 2026-10-06 CLI re-check: catalog unchanged

| model id | context | tier | note |
|---|---|---|---|
| glm-5.3 | 1,000,000 | high | flagship; GLM planning and mid seat (2026-10-12) |
| glm-5.3-highspeed | 1,000,000 | high | same model, latency-optimized |
| glm-5.3-flash | 1,000,000 | mid | GLM low seat since 2026-10-12; see below — stronger than the name |
| glm-5.2 | 1,000,000 | mid | superseded, large gap |
| glm-5.2-highspeed | 1,000,000 | mid | superseded |
| glm-5-turbo | 200,000 | low | retired from seats 2026-10-12: AA hallucination rate 62.6%, no coding scores |
| glm-4.7 | 204,800 | low | old |

Same seven models as the 2026-09-23 check, none added or retired.
CLI release dates: 5.3 and 5.3-highspeed 2026-08-14, flash 2026-08-26,
5.2 2026-06-13, 5-turbo 2026-03-16. Output limit 131,072 family-wide.

5.3 over 5.2 is a real jump, not a version bump: same base model, all
gains from post-training. Terminal-Bench 3.0 went 4.6 to 28.3,
DeepSWE 46.2 to 66.9, 50% on Z.ai's in-house Code Bench.

glm-5.3-flash is not a lite model in the usual sense. 320B total /
18B active, natively multimodal, matches or beats the 5.2 flagship at
roughly one tenth the cost. 84.3 on Terminal-Bench 2.1. This is the
strongest implementation-tier option in the manifest. CLI capabilities
confirm image, video, and PDF input (output is text-only).

Rates: glm-5.3 $1.40 in / $4.40 out per 1M. Flash $0.15 / $0.50.
List API prices — the coding-plan provider reports $0 cost, usage rides
the subscription. Effort levels low / high / max on 5.3, 5.3-highspeed,
and flash alike; the 5.2 generation only takes high / max. Reasoning is
always on.

## Antigravity CLI (Google DeepMind) — checked 2026-11-15
source: `agy models`
note: a router, not a model family. Separate quota from direct Anthropic.
tiers verified by live CLI output 2026-11-15

| model id | context | tier | note |
|---|---|---|---|
| gemini-4-neon-xhigh | 1,048,576 | high | Gemini 4 Neon with extreme reasoning effort; `neon_xhigh` variant of planning seat |
| gemini-4-neon-high | 1,048,576 | high | Gemini 4 Neon high effort; `neon` variant of planning seat |
| gemini-4-neon-medium | 1,048,576 | mid | Gemini 4 Neon medium effort; `neon` variant of mid seat |
| gemini-4-neon-low | 1,048,576 | low | Gemini 4 Neon low effort; `neon` variant of low seat |
| gemini-pro-orchestrator-neon | 1,048,576 | high | Orchestrator (Neon); `orchestrator_neon` variant of planning seat |
| gemini-4-hydrogen-xhigh | 1,048,576 | high | Gemini 4 Hydrogen with extreme reasoning effort |
| gemini-4-hydrogen-high | 1,048,576 | high | Gemini 4 Hydrogen high effort; `hydrogen` variant of planning seat |
| gemini-4-hydrogen-medium | 1,048,576 | mid | Gemini 4 Hydrogen medium effort; `hydrogen` variant of mid seat |
| gemini-4-hydrogen-low | 1,048,576 | low | Gemini 4 Hydrogen low effort; `hydrogen` variant of low seat |
| gemini-pro-orchestrator-g1-pro | 1,048,576 | high | Orchestrator (Argon): hybrid routing (Argon planning + Hydrogen execution) |
| gemini-4-argon-high | 1,048,576 | high | `pro` variant of the Gemini high seat: frontier reasoning model |
| gemini-4-argon-medium | 1,048,576 | mid | `pro` variant of the Gemini mid seat |
| gemini-4-argon-low | 1,048,576 | mid | |
| gemini-3.8-flash-high | 1,048,576 | high | Gemini planning seat (Flash generation) |
| gemini-3.8-flash-medium | 1,048,576 | mid | |
| gemini-3.8-flash-low | 1,048,576 | low | |
| gemini-3.1-pro-high | 1,048,576 | high | superseded by Argon |
| gemini-3.1-pro-low | 1,048,576 | mid | superseded by Argon |
| gemini-3.7-flash-high/medium/low | 1,048,576 | low | superseded |
| gemini-3.6-flash-high/medium/low | 1,048,576 | low | superseded |
| claude-opus-5-5-high/medium/low | 1,000,000 | high | Claude family — see seats |
| claude-sonnet-5-5-high/medium/low | 1,000,000 | mid | Claude family — see seats |
| gpt-oss-120b-medium | 128,000 | mid | open weights, not flagship class |

Claude routing in `agy` serves Claude Opus 5.5 and Sonnet 5.5 with
effort levels (low/medium/high), but the company does not use it since 2026-10-08 (its quota is too small).

Gemini 4 Neon (launched 2026-11-18; in agy for Google AI Pro and Ultra, where it is the default for new
conversations) is Google's cheaper frontier model aimed at coding and agentic work: 1M context, effort `low`,
`medium`, `high`, `xhigh`, $3 input / $15 output per 1M tokens (cached input $0.15). Reported cost per task in
Antigravity well below Claude Opus 5.5 (Artificial Analysis). Added 2026-11-19 as `neon` (and `neon_xhigh`,
`orchestrator_neon`) seat variants, not as the default Gemini seat: a role takes it with `variant: neon` in its
company.yml. Its agy quota share is not measured yet (`quotas.gemini.models` lists only Argon); watch `company usage`
before moving busy roles to it. The native-agent alias is `pro` (assumed: agy's frontmatter knows only `flash` and
`pro`); headless runs use the full `agy_cli` id.

Gemini 4 Hydrogen (added November 2026, agy 1.5.8) is Google's workhorse agentic model for developers,
high-throughput workflows, and everyday coding tasks. It features a unified 1M context window and supports
reasoning effort levels: `low`, `medium`, `high`, and `xhigh`. Priced flat across the 1M window at
$1.50 input / $7.50 output per 1M tokens. Available as `hydrogen` (and `hydrogen_xhigh`) seat variants in
models.yml across planning, mid, and low tiers.

Gemini Orchestrator (`gemini-pro-orchestrator-g1-pro`, "Orchestrator (Argon)") is Google's hybrid multi-model
agentic workflow mode. It pairs frontier reasoning model Gemini 4 Argon for high-level planning and architecture
with Gemini 4 Hydrogen for fast routine execution, test loops, and code generation, saving expensive frontier quota
while retaining full reasoning power. Available as `orchestrator` variant on the Gemini high seat.

Gemini 4 Argon (added 2026-10-20) is Google's frontier reasoning model (1M context, effort low / medium /
high), $2 / $10 per 1M through 30 Nov 2026 ($4 / $20 standard). Its agy quota is much smaller than 3.8
Flash's, so it does not take the Gemini planning seat: it is the `pro` variant of the Gemini seats in
models.yml, run only by roles that set `variant: pro` in their company.yml (the roles that spend few tokens;
e.g. pm and security). Their first backup is gemini-3.8-flash-high, then their backup family. Every other
Gemini high seat (reviewer, db-architect, the Gemini backups) stays on gemini-3.8-flash-high (CEO, 2026-10-20).

3.8 Flash shipped 2 Sept 2026; 3.1 Pro shipped 19 Feb 2026 as preview.
Artificial Analysis puts 3.8 Flash at high effort around 59 on the
Intelligence Index against roughly 48 for 3.1 Pro Preview. Flash is
also cheaper: $0.75 / $3.75 per 1M through 31 Dec 2026, then
$1.50 / $7.50. Pro is $2 / $12 up to 200K input, $4 / $18 above.

3.1 Pro is superseded by 4 Argon and stays out of the seats.

## Anthropic — checked 2026-10-08
source: `~/.claude/cache/model-catalog/fb970b08-ffd2-46f9-9597-73c46f5b70fe-362ba77bb602-cc.json`
tiers verified by web search 2026-10-06; Haiku 5.5 added 2026-10-08

| model id | context | tier | note |
|---|---|---|---|
| claude-opus-5-5 | 1,000,000 | high | Claude planning seat |
| claude-fable-5-1 | 1,000,000 | high | alternate — see below |
| claude-sonnet-5-5 | 1,000,000 | mid | new — see below |
| claude-opus-5 | 1,000,000 | high | superseded by 5.5 |
| claude-fable-5 | 1,000,000 | high | superseded by 5.1 |
| claude-sonnet-5 | 1,000,000 | mid | superseded by 5.5 |
| claude-opus-4-8 | 1,000,000 | high | previous gen |
| claude-opus-4-7 | 1,000,000 | high | previous gen |
| claude-opus-4-6 | 1,000,000 | high | previous gen |
| claude-sonnet-4-6 | 1,000,000 | mid | previous gen |
| claude-haiku-5-5 | 1,000,000 | low | implementation — new, see below |
| claude-haiku-4-5-20251001 | 200,000 | low | superseded by 5.5 |

The catalog's main picker is now Opus 5.5, Fable 5.1, Sonnet 5.5 and
Haiku 5.5; everything else (Haiku 4.5 included) sits in overflow. Effort
levels low / medium / high / xhigh / max on every 4.7-and-later model and
on Haiku 5.5; 4.6 has no xhigh; Haiku 4.5 has no thinking control.
Recommended default is medium on Opus 5.5, Sonnet 5.5 and Haiku 5.5, high
on Fable 5.1.

Opus 5.5 released 22 Sept 2026. Leads the Artificial Analysis
Intelligence Index at 58; Fable 5.1 and GPT-6 Astra sit at 53.
$4 / $20 per 1M, cache reads $0.20 (Opus 5 was $5 / $25 at $0.50).
Anthropic says it performs at Fable 5.1's level on most work at
roughly 40% less than Opus 5.

Fable 5.1 beat Opus 5 on all nine benchmarks Anthropic published at
its launch, but eight of nine margins were single digits. Its one
blowout was Terminal-Bench-Science — a scientific-research agentic
eval, which is not this work. At 2x list price it is not worth the
seat for frontend planning. Keep as alternate only.

Sonnet 5.5 released 28 Sept 2026. $2 / $10 per 1M, cache reads $0.20,
same rate as Sonnet 5 but Anthropic claims up to 30% less per task
from fewer tokens. Close to Opus 5.5 on agentic work: Terminal-Bench
4.0 70.6 (Opus 5.5 at xhigh 66.4, Sonnet 5 10.3), CursorBench 4.0
55.5 vs 57.8, OSWorld 2.1 80.1 vs 81.8. Still mid tier — it does not
take the Claude planning seat, but it is a strong Claude-family
implementer at half Opus price. Same-family as Opus 5.5, so it adds
nothing as a second planning voice.

Haiku 5.5 released 7 Oct 2026 (id `claude-haiku-5-5`, in the catalog's
main picker since). 1M context (Haiku 4.5 had 200K), 128K output, first
Haiku with effort levels (low to max, default medium). $0.10 / $0.50 per
1M for prompts up to 100K tokens; above 100K the whole request moves to
$0.50 / $2.50. Cache reads $0.01 / $0.05. Third-party reports of
Anthropic's table: OSWorld 72.4, Terminal-Bench 4.0 39.2 (Sonnet 5.5 at
70.6, Haiku 4.5 near zero); Artificial Analysis Index around 43, and
"very verbose". Benchmarks not checked against Anthropic's own page.
Low tier still: clearly below Sonnet 5.5 on agentic work. It replaces
haiku-4-5 as the Claude low seat. Keep prompts under 100K where it
matters — past that it costs as much as glm-5.3-flash's output rate.

## OpenAI Codex (ChatGPT Plus) — checked 2026-11-05
source: `~/.codex/models_cache.json` (`codex-cli 0.166.0`, fetched 2026-11-05)

The CEO subscribed to ChatGPT Plus on 2026-11-05 for the Codex CLI because
GLM Lite's 5-hour quota kept stopping the reviewer seat. Family `gpt`,
provider `codex`, headless `codex exec`; ChatGPT sign-in, not an API key.
Each run carries about 6.7k tokens of Codex's own instructions, measured
on a `reply OK` prompt.

| model | context window | tier high/mid/low | note |
|---|---|---|---|
| gpt-6.1-sol | 500,000 | high | no longer offered to this account (2026-12-13) |
| gpt-6-astra | 272,000 | high | frontier model for the most demanding work |
| gpt-6.1-terra | 500,000 | mid | fast, efficient model for visual reasoning and everyday work |
| gpt-6-sol | 272,000 | high | previous-generation workhorse |
| gpt-6-luna | 272,000 | low | seat model for every tier (high / mid / low) since 2026-12-13 |
| gpt-5.6-sol | 272,000 | high | older-generation workhorse |
| gpt-5.6-terra | 272,000 | mid | older balanced model for straightforward work |
| gpt-5.6-luna | 272,000 | low | older fast, efficient model |

Context windows are the CLI catalog values, not API limits. Only visible
models in this account's catalog are listed; tiers are ours.

## Planning seats

One seat per model family, not per CLI. Same-family models share blind
spots and will agree with each other for the wrong reasons.

- Claude — claude-opus-5-5 (either route)
- Gemini — gemini-3.8-flash-high (roles with `variant: pro`: gemini-4-argon-high; `variant: hydrogen`: gemini-4-hydrogen-high; `variant: orchestrator`: gemini-pro-orchestrator-g1-pro)
- GLM — glm-5.3

Antigravity's Claude models fill the Claude seat, not a fourth.
gpt-oss-120b is not flagship class — implementation only.

Both Claude routes are kept deliberately: Antigravity has its own quota.
Use either for work, but never seat both in the same planning meeting.

## GLM seats changed 2026-10-12

low glm-5-turbo -> glm-5.3-flash, mid glm-5.3-flash -> glm-5.3 (BenchLM, 2026-10-10). Flash ties
claude-haiku-5-5 on AA Terminal-Bench 4.0 (32.8% each; AA Intelligence Index 41.8 vs 43.4) and has
SWE-bench (Vals) 92.0%. glm-5-turbo has no coding scores and a 62.6% AA hallucination rate.
glm-5.2 beats flash only on Terminal-Bench 2.1 (Vals 67.8 vs 62.9); glm-5.1 is not on the plan.

## Quotas and the nightly switch (2026-10-12)

`quotas` in models.yml: plan, weekly reset, budget, switch rule per family. Plans: Claude Team, GLM Lite,
Google AI Pro (agy). Usage is counted in API-dollar equivalents (`prices`), so Opus weighs 2x Sonnet and 40x Haiku 5.5.

- Claude resets Mon 19:00 Asia/Riyadh (limit message of 2026-09-28). The week to that hit used $1,964 equivalent
  ($748 of it Fable, which also has its own limit); budget seeded at $1,950. The 2026-10-10 "weekly limit" down was
  marked by hand; that week went on to $1,301, so it is not used as a calibration.
- GLM Lite: no weekly limit seen, but its 5-hour limit was hit on 4 days in the week of 2026-10-05. The 5h window is
  its real bottleneck; `company run` already falls back on those 429s.
- agy (Gemini): no limit message in its logs yet.

`company usage nightly` (launchd, 23:30) reads the logs, adds every new weekly-limit message as a calibration (median
of the last three), and at 90% of the budget with more than 24 hours to the reset marks the family down so backups take
over; after the reset it marks it up again. It never lifts a down someone set by hand. `company usage` shows the week.

## Implementation defaults

- glm-5.3-flash — first choice on price-to-capability
- claude-haiku-5-5 — when the task needs Claude-family consistency
- gemini-3.8-flash-medium / gemini-4-hydrogen-medium — when 1M context matters

**Recommender order (2026-11-18).** `models.yml` `recommend.planning_order` lists the families from strongest to
weakest for planning seats; the console's "Auto-suggest seats" puts the lead on the first one the user can reach,
`not-lead` roles on the first other one, and builders on `implementation_order`. It is data: a model-list update
changes the suggestions without a code change.

## One family (2026-11-23)

A second AI family is recommended, not required (CEO 2026-11-23). On a machine where the lead's family is the only
one reachable (one AI tool), `not-lead` roles (the reviewer; the agency's fact-checker and qc) run on the lead's family
instead of failing, and `company seat`, `company run`, `company start`, `company refresh` and the console (Seats, Get
started) warn that a second family is recommended for independent reviews. `models.yml` `one_family_variant` names
the variant of a family's seat such a role takes, so the second opinion comes from another model when the family has
one: Gemini → `hydrogen` (gemini-4-hydrogen-high beside the lead's gemini-3.8-flash-high). Claude, GLM and GPT have no
second model at the planning seat (Sonnet and glm-5.3-flash are lower tiers), so there the reviewer runs on the lead's
own model in a separate session. With two or more reachable families nothing changes.

## Seats by job (company roles, 2026-10-07)

- Searching a big codebase or long logs (`scout`): glm-5.3-flash (1M context, rides the GLM plan);
  backup gemini-3.8-flash-medium (1M, separate agy quota). Haiku 5.5 now has 1M too, but over 100K tokens its
  price jumps fivefold; GLM stays first.
- Running and watching long commands (`runner`): claude-haiku-5-5 (fast, reliable tool use; reading output needs
  little reasoning); backup glm-5.3-flash. A command that only needs waiting needs no model at all: run it in the
  background and let a model read the result once.
- Builders: GLM by default; a task may ask for Gemini (3.8 Flash low/medium or 4 Hydrogen low/medium through agy, 1M context) or Claude
  (Haiku 5.5 low / Sonnet 5.5 mid, both through Claude Code) — see the
  lead role. GLM stays the default on price: glm-5.3-flash is the strongest implementation-tier model here and rides
  the GLM subscription.

## Backup seats

Every seat has a backup on another family at the same tier, so a spent quota or a provider outage moves work instead of
stopping it (`company seat <role>` prints both; rules in company/DESIGN.md §6). With today's order (glm, claude,
gemini): the reviewer (gpt-6-luna, never the lead's family) backs up to glm-5.3; GLM builders and devops back up to
Claude (claude-haiku-5-5 low / claude-sonnet-5-5 mid); scout backs up to Gemini first (its role sets `backup:
[gemini]`); runner (claude-haiku-5-5) backs up to glm-5.3-flash; high seats on Claude back up to gemini-3.8-flash-high
(their roles set `backup: [gemini]`). Same-family alternates (Fable 5.1, Gemini 3.1 Pro) are not backups: an outage or
quota usually takes the whole family. The exception is a seat variant: a role on Gemini 4 Argon (`variant: pro`) backs
up first to gemini-3.8-flash-high (its own, larger agy quota), then to its backup family. agy's second route to
Opus/Sonnet 5.5 is off since 2026-10-08 (its quota is too small), so a Claude Code quota stop goes straight to the
backup family.
