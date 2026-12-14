# Sirb (سِرْب): design

Status: **approved with changes** (2026-10-04, §11). Build in the order of §10.

A small company of AI agents that any product can "start": the same roles, the same way of working, the same
approval points, filled with each product's own facts. The owner is the CEO.

## 1. Principles

1. **Two layers.** The company (roles, flow, rules) lives in `<kit>/company/` and is the same for every product.
   The product (what it is, its stack, its role-specific rules) lives in the product folder. A role never contains
   product facts; a product never redefines a role.
2. **Roles ask for a tier, never a tool.** A role says "high tier, different family from the lead", not "Opus" or
   "opencode". Which tool and model fill that seat is resolved from the kit files at run time (§6). Swapping opencode for
   Codex is an edit to the kit, not a rewrite.
3. **The expensive model thinks once.** High-tier roles decide and write precise plans; low/mid builders follow them
   literally and stop when reality does not match (§4).
4. **Agents act within limits.** Each role has a written list of what it may do alone and what needs the CEO (§5).
5. **Files are the memory.** Specs, plans, tasks, hand-offs and the board are files in the product repo, so any tool,
   any model and any machine can pick up the work.
6. **Per project.** Agents are installed into each product folder by `start-company`; they appear only there and always
   know which product they serve.

## 2. Layout

### In `<kit>` (the company, shared)

```
company/
  DESIGN.md              this file
  COMPANY.md             the operating manual every agent reads: roles, flow, approvals, hand-offs, board
  roles/                 portable role bodies (no product facts, no tool names)
    pm.md  lead.md  builder.md  reviewer.md  qa.md  devops.md            ← core team
    db-architect.md  designer.md  media.md  docs.md  security.md  growth.md  ← optional hires
  templates/             contracts every product uses
    SPEC.md  PLAN.md  TASK.md  HANDOFF.md  STATUS.md  PRODUCT.md  company.yml  role-overlay.md
  bin/
    company              one CLI (`sirb`, with `company` as compatibility alias): start | hire | fire | refresh | status | seat | run | runs | down | up | progress | serve | bg | wait
  lib/                   modules the CLI imports (not linked into ~/.local/bin)
    progress.py          the progress model and terminal table (`company progress`)
    progress_html.py     company/progress.html, the self-contained progress page
    progress_serve.py    the local server on 127.0.0.1:8795 and the auto-start; /api (api.py) and /app (ui/)
    api.py               the console's JSON API (token, Origin, one write at a time); board.py: waiting lines
    recommend.py keystore.py detect.py   seats suggest/validate, API keys, tool checks
    runs.py              run PIDs (company/.dispatch/run-pids.jsonl), running vs stopped runs, `company runs reconcile`
    jobs.py              long commands: `company bg` (detached, log, exit-code file) and `company wait` (silent wait, result only)
  tests/                 python3 -m unittest discover -s company/tests
rules/models.md          tiers, families, seats explained for humans (exists)
rules/models.yml         the same facts, machine-readable: model id, family, tier, provider ids/aliases (to build, step 2)
providers/               one file per tool that can run agents (to build, step 2)
  claude.yml  agy.yml  opencode.yml        (later: codex.yml)
knowledge/delegation/    how each tool behaves (exists); providers/*.yml point here
adapters/<tool>/         global wrappers (exist); company roles do NOT go here — they are generated per project
```

### In a product (example: my-app)

```
company/
  company.yml            who is hired, tier per role, limits, schedules, enabled providers
  STATUS.md              the board: per agent what it is doing, blocked, waiting for the CEO
  roles/                 product overlays: this product's rules for a role (only roles with onboarding questions)
    media.md             e.g. my-app: the media repo, voices, names, sound effects, design system
    devops.md            e.g. my-app: the VM, deploy scripts, mirror sync for my-app-cli
    db-architect.md      e.g. my-app: docs/db/DB-RULES.md, migrations via EF
    qa.md                e.g. my-app: the e2e suite, dogfooding my-app on its own sites
  work/<date>-<slug>/    one folder per feature (SPEC, PLAN, tasks, per-task status files) — created on first use
  handoffs/              cross-role hand-offs (queued → in progress → done) — created on first use
  archive/<role>-<yyyy-mm-dd>/   what `company fire` keeps
PRODUCT.md               at the repo root (one place; no copy or symlink in company/)
.claude/agents/<role>.md        ┐
.agents/agents/<role>/agent.md  ├ generated thin wrappers, one per hired role per enabled provider
.opencode/agent/<role>.md       ┘ (never edited by hand; `company refresh` rewrites them)
```

Every generated wrapper's body says only: read `<kit>/company/COMPANY.md`, then `<kit>/company/roles/<role>.md`,
then `company/roles/<role>.md` if it exists, then the product's `AGENTS.md` and root `PRODUCT.md`.

**The model is fixed when the wrapper is generated, not chosen by the running agent** (an agent cannot switch its own
model). `company start / hire / refresh` resolves each role's seat (§6) and writes one of two wrapper kinds per tool:
- **native** — the tool can run the seat's model: the model goes into the frontmatter in that tool's format
  (from `rules/models.yml`: Claude alias, agy family alias, opencode full id);
- **dispatcher** — the tool cannot reach the seat's family (e.g. the reviewer must be non-Claude but you are in Claude
  Code): the wrapper's body tells the agent to run the seat's headless command (`company seat <role> --cmd`) in a
  worktree with the task, wait, and relay the result. Same role, right model, from any tool.
`company refresh` rewrites all wrappers after a change to `models.yml`, `providers/` or `company.yml`.

## 3. Roles

Plain names inside the project.

### Core team (every product)

| Role | Tier | Produces | Never |
|---|---|---|---|
| **pm** | high | `SPEC.md`: problem, users, stories, acceptance criteria, out of scope; keeps `PRODUCT.md` and the roadmap current; writes hand-offs | decides how to build |
| **lead** | high | reads the code once, makes every design decision, writes `PLAN.md` and one `tasks/Txx.md` per builder run; picks the tier per task; answers BLOCKED reports | writes feature code (except tasks it marks lead-only) |
| **builder** | low / mid (per task) | carries out one task literally; pastes the proof (command outputs) | designs, refactors, renames, touches files outside the task, guesses |
| **reviewer** | high, **different family from the lead** | checks the diff against the plan and the spec; numbered findings with file:line and a fix | approves anything outside the plan |
| **qa** | high | writes `QA-PLAN.md` and a test per acceptance criterion while the feature is built (a prepare run beside phase 1), adjusts them at the hand-off and the runner runs them; triages failures (product / test / environment / flake) | edits product code (tests are not product code) |
| **devops** | mid | CI/CD, versions, changelogs, publishing, deploys and their checks, infrastructure, backups, environments | deploys to production or publishes without the CEO's OK |

### Optional hires (per product)

| Role | Tier | Owns |
|---|---|---|
| **db-architect** | high | data-layer plans: a lead for the database part of a feature (exists today, moves here) |
| **designer** | high | UI direction and design-system consistency (uses the impeccable skill) |
| **media** | high (delegates production as mid tasks, like a lead) | product videos: keeps them true to the product, proposes new ones (generalised from `acme-media`) |
| **docs** | mid | public docs, READMEs, release notes, announcements |
| **security** | high | periodic review: secrets, dependencies, auth, CSP, exposure |
| **growth** | mid | landing copy, SEO and AI-search readiness, usage insights → suggestions for the pm |

### Onboarding questions (every role)

Each role body ends with **"Onboarding questions"**: what that role must learn from the CEO before its first job. They
are asked once, when the role is hired (`company start` for the core team, `company hire <role>` later), and the answers
are written into the product overlay `company/roles/<role>.md`. A role re-asks only when an answer is missing or the CEO
changes it. Questions offer defaults from the codebase where it can tell (stack, scripts, CI) so the CEO mostly confirms.
- Roles with no questions (builder) get no overlay file.
- An unanswered question is written in the overlay's **Unanswered** section and becomes one **Waiting for CEO** line on
  the board at hire time; the role asks again before the first job that needs it.
- `hire` refuses a role whose body is not in `<kit>/company/roles/` (the questions live there).

| Role | Asks, for example |
|---|---|
| pm | who the users are, the problem, positioning, what is out of scope, where the roadmap lives |
| lead | stack and conventions to keep, test commands, risky areas that are always lead-only |
| builder | (nothing: it follows tasks; the lead's answers apply) |
| reviewer | review priorities (security, performance, accessibility), house style |
| qa | test suites and how to run them, environments, what "done" means for a feature |
| devops | where it deploys, how (scripts, hosts), what needs approval, release channels (npm, stores), backups |
| media | people and names shown in videos, voices per language, languages, intro/outro, sound effects, design system, where videos live |
| db-architect | database and ORM, migration rules, backup/restore procedure |
| designer | design system source, brand colours/fonts, accessibility and RTL needs |
| docs | where docs live, tone, languages |
| security | threat model highlights, compliance needs, what must never leave the machine |
| growth | analytics source, target audience, channels |

### Product specialists

A product may keep its own agents that are not company roles (for example `dashboard-agent` for the generated API client,
the `impeccable-*` helpers). They live in the product's `.claude/agents/` as today and are listed in `company.yml` under
`specialists` so the board knows them.

## 4. Feature flow (plan high, build low)

```
CEO ─idea─▶ pm ─SPEC─▶ lead ─PLAN + tasks─▶ builder × N (ordered phases, one feature worktree) ─▶ reviewer ─▶ qa ─▶ devops ─▶ docs/media
                       └─prepare─▶ qa (QA-PLAN.md + tests on task/<slug>-qa beside phase 1; adjusts and runs them at the hand-off)
```

- **Small changes** (bug fixes, one-liners) skip pm and lead: a builder or a single session does them, reviewer still checks.
- **Specialists act as a lead for their area:** db-architect writes the database tasks of a feature's plan.
- **Optional plan review:** for big features the lead's PLAN goes to a second high-tier seat of another family before
  builders start (the "planning meeting" in `rules/workflow.md`).

### The task contract (`templates/TASK.md`) — what makes a low model follow instead of think

1. **Goal** — one sentence; link to the SPEC criterion it serves.
2. **Read first** — exact files and line anchors; nothing else is needed.
3. **Steps** — numbered; each names the file and location and gives the exact change (full code for anything
   non-trivial), then the command to run.
4. **Done when** — commands with expected output (tests, typecheck, build, curl); the builder pastes the real output.
5. **Do not touch** — files and areas outside the task, lockfiles, other projects.
6. **Stop and report BLOCKED if** — a file differs from the plan, a check fails for another reason, a step is
   ambiguous. Report what was found and the question; change nothing further.
7. **Tier** — chosen by the lead: `low` (mechanical), `mid` (normal logic), `lead-only` (security, migrations,
   concurrency, anything where a wrong guess is expensive).

The builder body is strict: follow the task literally, no extra files, no refactors, no renames, report BLOCKED instead
of improvising. A BLOCKED report goes back to the lead, who answers and amends the task; the builder runs again. The
expensive model re-engages only on surprises.

### Work folder

```
company/work/2026-10-04-quick-reply/
  SPEC.md   PLAN.md   tasks/T01.md … T07.md
  status.md            per task: queued → in progress → blocked | done (+ builder proof, lead's re-run)
```

## 5. Limits and approvals

Agents act alone within their limits; everything else waits for the CEO on the board (`STATUS.md` → "Waiting for CEO").

| Always needs the CEO | Examples |
|---|---|
| Shipping | production deploys, publishing packages, pushing tags, store submissions |
| Anything public | posts, public repo changes, emails to users, new videos (story approval) |
| Money and accounts | paid APIs beyond the free tiers, new services, plan changes |
| Irreversible data | destructive migrations, deleting data, force pushes, history rewrites |
| Scope | new features (the pm proposes; the CEO approves the SPEC) |
| The company itself | hire, fire, changing a role's limits |

Each role body adds its own "may do alone" list, e.g. builder: edit files in its task; qa: fix test-only bugs and
re-run; devops: fix CI, deploy to staging/previews, bump versions on approved releases. A product can tighten (never
loosen) these in `company.yml`.

## 6. Models and tools: the abstraction

Three files decide who runs what. Roles and products never name a tool or model id.

1. **`rules/models.yml`** (new, beside the human `models.md`, kept in sync in the same commit): the machine-readable
   facts the resolver uses — one entry per model with `id`, `family` (vocabulary: `claude`, `gemini`, `glm`, `openai`…),
   `tier`, `seat` (planning / implementation-default / alternate / superseded) and, per provider, the id or alias that
   tool expects (`claude: opus`, `agy: flash` + `--model gemini-3.8-flash-high`, `opencode: zai-coding-plan/glm-5.3`).
2. **`providers/<tool>.yml`** (new): one per tool that can run an agent.

   ```yaml
   name: opencode
   enabled: true
   families: [glm]                       # model families it can reach (ids/aliases come from models.yml)
   headless: 'opencode run -m {model} --dir {workdir} --dangerously-skip-permissions "$(cat {prompt_file})"'
   worktree: required
   agents:                               # how to install a per-project wrapper, if the tool supports agents
     path: .opencode/agent/{role}.md
     template: <kit>/adapters/opencode/role-wrapper.md.tmpl
   knowledge: <kit>/knowledge/delegation/glm.md
   ```

   Adding **Codex** = `providers/codex.yml` (+ `knowledge/delegation/codex.md`, its models in `models.yml`/`models.md`, a wrapper
   template if Codex supports per-project agents; if not, `agents:` is omitted and Codex is used headless only).
   Removing **opencode** = `enabled: false` (or delete the file). Then `company refresh` in each product regenerates the
   wrappers. No role, plan or product file changes.
3. **`company.yml`** (per product): what each role needs, not which tool.

   ```yaml
   product: my-app
   lead_family: claude                 # chosen at start; reviewer resolves to another family
   roles:
     pm:       { tier: high }
     lead:     { tier: high }
     builder:  { tier: [low, mid], prefer: [glm, claude] }   # the lead picks low or mid per task
     reviewer: { tier: high, family: not-lead }
     qa:       { tier: high }
     devops:   { tier: mid }
     media:    { tier: high }             # overlays are always company/roles/<role>.md
     db-architect: { tier: high }
   providers: [claude, agy, opencode]   # enabled here (subset of the kit's)
   specialists: [dashboard-agent, impeccable-asset-producer, impeccable-documenter, impeccable-finish-reviewer, impeccable-manual-edit-applier]
   schedules: {}                         # e.g. qa: nightly, security: weekly
   limits: {}                            # tightenings only
   ```

**Seat resolution — `company seat <role> [--tier mid] [--cmd]`** is deterministic: same files, same answer. It prints
the provider, model id and (with `--cmd`) the headless command, e.g. `opencode · zai-coding-plan/glm-5.3-flash ·
opencode run -m … --dir …`. The lead's PLAN records the resolved seat per task. Rules, in order:
1. **Tier** from the task (builder) or the role in `company.yml`.
2. **Family:** `high` roles use `lead_family`'s planning seat, except `family: not-lead` (reviewer), which takes the
   first family in the product's `providers` order that is not `lead_family`. `prefer: [...]` (builder) orders families
   for low/mid. No reachable family but the lead's (one AI tool) → the `not-lead` role runs on the lead's family,
   on `models.yml` `one_family_variant` of it when one is named, and every place that shows the seat (`company seat`,
   `company run`, `start`, `refresh`, the console's Seats and Get started) warns that a second family is recommended
   for independent reviews (CEO 2026-11-23: recommended, not required). A second family that is reachable but
   avoided (`--avoid`) still fails loudly.
3. **Model:** the family's planning seat (high) or implementation default (low/mid) from `models.yml`.
4. **Provider:** the first enabled provider in the product's `providers` order that reaches that family.
When a model or tool changes, only `models.yml`/`models.md` and `providers/` change, then `company refresh`.

**Family per task.** `--family <f>` (`company seat` / `company run`) asks for one family at the role's tier, e.g. a
builder task marked `Family: claude` runs on Haiku (low) or Sonnet (mid). It fails loudly when that family is not
reachable, and a `not-lead` role can never be sent to the lead's family while another family is reachable.

**Seat variants.** A seat in `models.yml` may list `variants:` (other models of the same seat, by name), e.g. the
Gemini high seat's `pro` = gemini-4-argon-high. A role takes one only with `variant: <name>` on it in `company.yml`;
it applies when the role's primary family has that variant at its tier, otherwise the role gets the plain seat. A role
on a variant has two backups: the same family's plain seat (e.g. gemini-3.8-flash-high, a separate quota), then the
usual backup family. `company seat` prints them as `backup:` and `then:`, and `company run` falls back through both.

**Backup seats.** Every seat has a backup: same tier, the first family in the role's `backup: [...]`, then
`implementation_order`, then any reachable family, that is not the primary family (and, for `not-lead`, not the lead's).
`company run` re-runs once on the backup when the run exits non-zero and its last output lines match a quota/outage
pattern (rate limit, 429, 5xx, overloaded, connection refused…), telling the backup to continue from the worktree;
`--no-fallback` turns it off, `--backup` starts there. `company down|up <family>` keeps a machine-wide list
(`$SIRB_STATE_DIR/down.yml`, default `~/.config/sirb/down.yml` with `~/.config/company/down.yml` fallback) of families to skip: resolution treats them as unreachable, so every seat moves to what
was its backup (the lead's high seats move along `implementation_order`). `company down|up <model> --model` keeps
`down_models` in the same file: a model id or an id prefix ending at a `-` (`gemini-4-argon` covers
`gemini-4-argon-high` and `-medium`). A family whose seat model is down is unreachable at that seat only; a role's
`variant:` whose model is down is ignored (the seat's own model, backups as without a variant). The usage switch
uses it for quotas with `models:` (models.yml: only those models count toward the weekly budget, and only they go
down). Refresh regenerates the wrappers.

**Routes.** A provider reaches its `families` natively and its `headless_families` only through `company run`, for
seats with an `<provider>_cli` id in models.yml (agy can serve Claude Opus/Sonnet 5.5 but that route is off since 2026-10-08: `headless_families: []`). A role's
`providers: [...]` (builder: opencode, agy, claude) orders the routes; otherwise the product's `providers` order. On a
quota/outage failure `company run` tries the same model on the next route, then the backup family. `company down
<tool> --provider` skips a tool; `--avoid <family>` skips a family for one seat (reviewing a gemini-built task).

Delegation mechanics (worktrees, standalone prompts, verify-before-merge) stay in `knowledge/delegation/README.md`;
COMPANY.md points there.

## 7. Commands

One script, `<kit>/company/bin/company`, linked as `sirb` (and `company` as a compatibility alias) into `~/.local/bin` by `install.sh`; also exposed as a skill /
slash command in tools that support them, so it can be run from inside a session.

| Command | Does |
|---|---|
| `company start` | In a new or existing folder. Interview = product name and one-line purpose, enabled providers (order matters), `lead_family`, then the pm and lead onboarding questions, then the other core roles'. For an existing codebase it reads the code and README first and drafts root `PRODUCT.md` for approval. Writes `company/company.yml`, `STATUS.md`, overlays, and wrappers. **Re-runs** skip every file that exists, list what they skipped, and point to `company refresh` for wrappers. |
| `company hire <role> [--tier …]` | Refuses if `<kit>/company/roles/<role>.md` does not exist. Adds the role to `company.yml`, runs the role's onboarding questions and writes the answers into `company/roles/<role>.md`, generates its wrappers, adds it to the board. Needs the CEO (it is the CEO's command). |
| `company fire <role>` | Removes the role from `company.yml` and deletes its generated wrappers. Archives to `company/archive/<role>-<yyyy-mm-dd>/`, mirroring company-relative paths (`roles/<role>.md`, …), plus `FIRE.md`: what was archived, which wrappers were deleted, and open work found by scanning `work/*/tasks/*.status.md` and `handoffs/*.md` for the role, each with a reassignment line (or "none"). Removes the role's board row and its Waiting-for-CEO lines (they survive in the archive). Core roles only with `--force`. |
| `company refresh` | Re-resolves every seat and regenerates every wrapper (native or dispatcher) from `company.yml`, `providers/` and `models.yml`; deletes wrappers of providers no longer enabled. |
| `company status` | Prints the board: per role what it is doing, what is blocked, what waits for the CEO. |
| `company seat <role>` | Resolves the provider/model/command for a role or tier (§6). |
| `company progress [--all] [--json] [--no-html] [--open]` | Derives the state of every work folder from the files and git (no hand-kept state): copies in the main checkout and in worktrees whose branch touched the folder, open runs from `RUNS.md`, task and status files, review verdicts, deploy reports, the board's Waiting-for-CEO lines. Per folder: stage (request, spec, plan, build, review, finishing, blocked, done), tasks done / in review / building / pending / blocked, an approximate percent (`done + ½ in review` over all work tasks; 100 when finished), what runs now and the next step. Prints a table (active folders; `--all` adds finished ones; `--json` the model) and writes `company/progress.html` (git-ignored). Rules: the work folder's `PLAN.md`, `company/work/2026-10-08-progress-page/`. |
| `company runs [list \| reconcile] [--dry-run]` | Open `RUNS.md` rows (a `started` row no later row closes) with their state: **running** (the PID `company run` recorded in `company/.dispatch/run-pids.jsonl` is alive, same start time, this host), **stopped** (that process is gone; for rows from before PIDs were recorded: no `company run <role>` process for its workdir), **unknown** (no `ps`, another host). `reconcile` appends `stopped (no exit recorded; started <when>)` for each stopped row to every `RUNS.md` holding it; it never rewrites a row. The nightly usage job runs it for every product. The pages show stopped runs of the last 6 hours apart from running ones. Work folder: `company/work/2026-10-21-dashboard-stale-runs/`. |
| `company bg [--log PATH] [--cwd DIR] -- COMMAND…` / `company wait LOG [--max S] [--tail N] [--grep RE]` | Long commands run on their own (COMPANY.md § Waiting on long commands). `bg` starts the command detached in its own session (it survives the role's shell), output to the log (default `/tmp/company-bg/<time>-<slug>.log`), and when it ends writes its exit code to `<log>.exit`; the job record is `<log>.job`. `wait` blocks silently (checks every 5 s, prints nothing) until the exit file appears, the process is gone, or `--max` seconds pass (default 540, under the ~10 min one headless tool call may block; 0 = no limit, for a tool that runs it in the background and wakes the role when it ends). It then prints `exit <code> · <min> · <cmd>`, for a non-zero exit the last 30 failure lines (`--grep` replaces the pattern), and the last `--tail` lines; status = the command's code, 75 while still running, 125 when the process ended without an exit code (`exit unknown`, treat as failed). The job is running while a non-zombie process of its process group is left (so killing only the wrapper does not end it); a record from an earlier boot, or a group whose leader has another start time (a reused pid), is not the job's; one `<log>.lock` makes two starts on one log impossible, and each job's exit file carries its id (`<log>.<id>.exit`). The boot is Linux's `boot_id` or macOS's `kern.bootsessionuuid` (not `kern.boottime`, which moves when the clock is set); unknown → not checked. Known limits: a command that leaves its process group (`setsid`, a daemon) is not followed; and once the job's wrapper is gone, a process group with its id is taken as the job's, so a reused pid whose new leader also died while its children run reads as still running (never as ended). Why: on 2026-11-13 a devops release run spent ~9 of its 26 model turns polling a 38-min gate, each turn re-reading ~80k tokens. Work folder: `company/work/2026-11-13-cheaper-test-waiting/`. |
| `company state [show\|rebuild\|doctor\|init\|import\|switch\|adopt <branch>]` | Recorded state (`state: v2`; COMPANY.md § Recorded state). `show` the mode, machine, data repo and counts; `rebuild` replays the event log into a fresh DB; `doctor` checks the DB equals that replay; `init` makes (or clones from `data_repo`) the data repo; `import` reads the product's work folders, hand-offs, board and `RUNS.md` once into events (deterministic ids: a re-run adds nothing); `switch` (the CEO's step) untracks `company/work` and `company/handoffs`, links them to the data repo and sets `state: v2` in one commit; `adopt` moves an open branch's work-folder changes into the data repo. Work folder: `company/work/2026-11-18-company-state/`. |
| `company idea \| item \| task \| ask \| answer \| handoff` | v2 only: write events (`company/lib/state_cmds.py`): `idea add`, `item status\|show`, `task start\|done\|block\|answer\|accept`, `ask <role\|ceo>`, `answer <d-id>`, `handoff <role>` (+ `take`/`done <h-id>`). The actor is `--as`, else the role `company run` started, else `ceo`. Hand-offs and asks carry `from` and `to`, which the diagram draws. |
| `company sync` | v2 only: commit this machine's events and documents in the data repo, merge the other machines' (`git merge`, never rebase), push (never forced); a document conflict stops sync on this machine until resolved. The console runs it every 60 s when `data_repo` is set. |
| `sirb open [--no-browser]` | Starts the server when nothing answers on `SIRB_PORT` (or `COMPANY_PORT`, default 8795) and opens the console; prints its URL. |
| `sirb serve [--port 8795]` | Serves the main checkout on 127.0.0.1 only (Host-checked, no dot paths, no listings); `/` goes to the console (`/app/`, static files in `<kit>/ui/`, API under `/api/`, every API call carries the token written into the served page); the progress page is regenerated when older than 10 s and refreshes itself every 30 s. Exits after 2 hours without a request. **Auto-start:** `sirb run`, `status`, `start` and `progress` start it detached when nothing answers on :8795 and regenerate the page (`run` also when it ends); the browser opens only when the server was just started and not in the last 8 hours (`SIRB_PROGRESS_OPEN=0` / `COMPANY_PROGRESS_OPEN=0` never, `sirb progress --open` always). Every hook is best effort: it never blocks or fails a run. `SIRB_PROGRESS=0` / `COMPANY_PROGRESS=0` turns it off. |

## 8. Coordination

- **Board** (`company/STATUS.md`): one page; "Waiting for CEO" is always the first section. **Edited only in the main
  checkout, never inside a task worktree** (so parallel branches never conflict on it): the lead updates it for work in
  flight; other roles update their own line when they work in the main checkout.
- **Per-task status** lives in `work/<…>/tasks/Txx.status.md`, written by the builder in the feature worktree (proof,
  `BLOCKED: …`), one commit per task. The lead summarises them on the board.
- **Progress page** (`company progress`, §7): the derived view of every work folder, so the CEO can see where work
  stands without anyone keeping it by hand. STATUS.md stays the place for decisions (Waiting for CEO) and role lines.
- **Hand-offs** (`company/handoffs/`): one file per cross-role task (template from `templates/HANDOFF.md`, same shape as
  the media hand-offs today). A role that finishes user-visible work hands off to docs and media; devops hands back
  deploy results.
- **Work folders** (§4) for features.
- **Recorded state** (`state: v2`): the files above move to a private data repo per product, and every change is an
  event in `events/<machine>/<yyyy-mm>.jsonl` there (append-only; the truth). A local SQLite DB
  (`$SIRB_STATE_DIR/products/<product>/state.db`, default `~/.config/sirb/`, falling back to `$COMPANY_STATE_DIR` / `~/.config/company/`) is a disposable index of the log that the console, the progress
  page and the dashboard read; the board and `RUNS.md` become generated views; `company run` records runs with a
  heartbeat, so a dead run shows as stopped within seconds; the console is pushed changes (Server-Sent Events) instead
  of polling. Design and decisions: `company/work/2026-11-18-company-state/PLAN.md`.
- **Schedules** (`company.yml` → `schedules`): recurring runs (nightly qa, weekly security) via the tool's scheduler;
  results land on the board.

## 9. Example: migrating an existing setup

| Today | Becomes |
|---|---|
| `acme-media` (body in acme-media/agents/) | role **media** + overlay `company/roles/media.md` (the product specifics; the media repo keeps its AGENTS.md) |
| `db-architect` (<kit>/agents) | role **db-architect** (body moves to `company/roles/`) + overlay pointing at `acme-api/docs/db/DB-RULES.md` |
| `e2e-tester-agent` | folds into **qa** overlay (the e2e suite, triage rules) |
| `code-reviewer`, `test-runner` (<kit>/agents) | stay as general helpers; **reviewer** role uses the review checklist |
| `dashboard-agent`, `impeccable-*` | product specialists (stay in `.claude/agents/`, listed in `company.yml`) |
| `rebranding-agent` | removed (owner, 2026-10-04) |
| root `AGENTS.md` media hand-off rule | becomes the generic hand-off rule in COMPANY.md |

`company start` on an existing repo would find the existing root `AGENTS.md`, `PRODUCT.md` and agents and propose this mapping
instead of starting blank.

## 10. Build order (after approval)

1. ✅ `templates/` + `COMPANY.md` + the six core role bodies (`pm`, `lead`, `builder`, `reviewer`, `qa`, `devops`).
   ✅ Trial: GLM and agy each ran start / hire media / fire media by hand from these files (§12).
2. Optional role bodies (`db-architect` moved, `media` generalised, `designer`, `docs`, `security`, `growth`) — before
   the commands, so `hire` never meets a missing body. Templates fixed per §12.
3. `rules/models.yml`, `providers/*.yml` for claude, agy, opencode, native and dispatcher wrapper templates per tool;
   `company seat`.
4. `company start | hire | fire | refresh | status`; link via `install.sh`; skill wrappers.
5. Product overlays; run `company start` on the product; remove the old global `acme-media` / `db-architect` wrappers.
6. A trial feature end to end (small, real) to tune the task contract and the limits.

## 11. Decisions (CEO, 2026-10-04)

1. **Board:** per product (`company/STATUS.md`). It is a status page for the CEO, not an agent; the CEO is always the
   owner. No cross-product board for now.
2. **Schedules (example)** (proposed by the kit, owner left it to judgement): nightly **qa** (the e2e suite, triaged
   onto the board), daily **devops** health check (backup freshness, disk space, certificate expiry, site status codes),
   weekly **security** review. Runs only report; fixes go through the normal flow.
3. **Codex:** later (`providers/codex.yml` when it is installed).
4. **Existing global wrappers** (`acme-media`, `db-architect`): kept until the product runs on the company, then removed
   in favour of the per-project roles.
5. Per project, core team as in §3, plain names, agents act within their limits, `devops` (not "release"),
   `rebranding-agent` removed, `hire` / `fire` commands, onboarding questions per role.

## 11b. Contracts (2026-10-04)

A role can be filled under contract by an outside party with its own team. `company.yml` → `roles.<role>.contract:
company/contracts/<role>.yml`; `company refresh` then writes that role's wrappers from the contractor's body template
(native) or the usual dispatcher, and `company run <role>` uses the contract prompt. First use: the **media agency**
(`<kit>/agency/SPEC.md`) fills `media` via `agency contract <client> --company <repo>`; hand-offs, paths and the
flow are unchanged.

## 12. Trial findings (2026-10-03: GLM glm-5.3 and agy gemini-3.8-flash-high, by hand, on a sample product)

Both completed start / hire media / fire media from the files alone, wrote the same product facts, flagged the two
unanswered devops questions on the board instead of guessing, and left the kit untouched. Their reports agreed on the gaps
below; each is now fixed in this document.

| Gap (found by) | Fix |
|---|---|
| Running agents told to "resolve your model" — impossible mid-session (both) | Model fixed at generation; native vs dispatcher wrappers (§2) |
| Reviewer "different family" cannot hold inside one tool (agy) | Dispatcher wrapper runs the other family headless (§2, §6) |
| `not-lead` needs state; no role→family policy (GLM) | `lead_family` in company.yml; deterministic resolution rules (§6) |
| models.md is prose, not machine-readable (GLM) | `rules/models.yml` with family vocabulary and per-provider ids (§6) |
| `hire media` possible before the media body exists (both) | Optional bodies built first; `hire` refuses unknown roles (§3, §7, §10) |
| PRODUCT.md root vs symlink (both) | Root only (§2) |
| Unanswered questions had no format (both) | Overlay "Unanswered" section + one board line each (§3, templates) |
| Fire: archive layout, open-work scan, board cleanup unspecified (both) | Specified in §7 |
| Board merge conflicts from parallel branches (agy) | Board only in main checkout; per-task status files (§8) |
| Start's interview and re-run behaviour undefined (GLM) | Specified in §7 |
| Builder overlay? `overlay:` key inconsistent; media's two tiers (both / GLM) | No builder overlay; key dropped; media high + delegates (§3, §6) |
| Empty work/handoffs need .gitkeep (both) | Created on first use (§2) |
| Roadmap has no home (GLM) | pm creates it on first use at the path the CEO gave (pm overlay) |

