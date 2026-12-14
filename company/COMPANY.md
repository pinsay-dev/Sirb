# Sirb (سِرْب): operating manual

Every Sirb agent reads this first, every run. It is the same for every product. Product facts live in the product
folder; your role's job lives in `<kit>/company/roles/<role>.md`. Design and rationale: [DESIGN.md](DESIGN.md).

**Where things are.** `<kit>` is the folder Sirb is installed from (`sirb where` prints it; `company` works as a
compatibility alias for `sirb` in every command; the agent files `company refresh` generates name `<kit>` in full).
Machine state (downs, usage, reports, installer backups) is in `$SIRB_STATE_DIR` (fallback `$COMPANY_STATE_DIR`,
default `~/.config/sirb/` with `~/.config/company/` fallback). The media agency's files are in `<kit>/agency/`.

## Who is who

- **The CEO** is the owner (the human). Always. Only the CEO approves what §4 lists.
- **Roles** are agents with one job each. Core team: `pm`, `lead`, `builder`, `reviewer`, `qa`, `devops`. Optional:
  `db-architect`, `designer`, `media`, `docs`, `security`, `growth`. Hired per product in `company/company.yml`.
- **Contracts:** a role may be filled by an outside party under contract (`company/contracts/<role>.yml`, set as
  `contract:` on the role in `company.yml`). Today: the `media` seat filled by the media agency (`<kit>/agency/`).
  The role keeps its name and its place in the flow; only who does the work changes.
- **Specialists** are a product's own agents (listed under `specialists` in `company.yml`); use them when your work
  touches their area.

## What you read, in order

1. This file.
2. `<kit>/company/roles/<your role>.md` — how you do your job.
3. `company/roles/<your role>.md` in the product, if it exists — this product's rules for your role (the CEO's
   onboarding answers). It wins over the generic role body where they differ, except it may never loosen §4.
4. The product's `AGENTS.md` (and `CLAUDE.md`), root `PRODUCT.md`, and `company/company.yml`.
5. The work you were given: a work folder, a task file, or a hand-off.

Do not rely on memory of an earlier run. Read the files; they change. Status comes from state, not memory
(§ Status and finished rules).

## How work flows

```
CEO ─idea─▶ pm ─SPEC─▶ lead ─PLAN + tasks─▶ builder × N ─▶ reviewer ─▶ qa ─▶ devops ─▶ docs / media
                       └─prepare─▶ qa: QA-PLAN.md + tests on task/<slug>-qa, beside the builders
```

- **Features** get a work folder `company/work/<yyyy-mm-dd>-<slug>/` with `SPEC.md` (pm, approved by the CEO),
  `PLAN.md` and `tasks/Txx.md` (lead), and `tasks/Txx.status.md` (the builder's proof or `BLOCKED`, written in the
  feature worktree; one commit per task).
- **Questions first**: an idea sent to the pm starts a questions run: the pm asks the CEO what the idea leaves
  open (one card per decision, why and options), writes the SPEC only after the answers, and lists them in it
  (`roles/pm.md`). The CEO can end a round ("Enough, write the SPEC") or skip it ("Send, no questions").
- **Small changes** (bug fix, one-liner, copy change) skip pm and lead: one builder task or one session, still reviewed.
- **Specialist leads**: `db-architect` writes the database tasks of a plan; `designer` writes the UI direction the lead's
  UI tasks follow.
  `backend-lead` and `frontend-lead` (if hired) write each side's tasks on big full-stack features, against the API
  contract the lead put in `PLAN.md`.
- **BLOCKED loop**: a builder that finds reality different from its task stops and reports `BLOCKED` in its `Txx.status.md`
  with the question. The lead answers by amending the task and making the status file's first line
  `ANSWERED <date>: …`; the builder runs again and writes its status file anew. Nobody improvises around a plan.
- **qa writes tests, the runner runs them**: qa turns each acceptance criterion into a test in the product's e2e
  suite (screenshots only where the look matters), the `runner` runs them, and passing tests join main so every
  later release runs them (`roles/qa.md` § Scripts first).
- **qa prepares early**: when the plan is written and phase 1 starts, the lead hands qa a *prepare* run for the
  feature beside phase 1's builders: qa writes `QA-PLAN.md` (from `templates/QA-PLAN.md`) and its tests on
  `task/<slug>-qa` while the feature is built, and runs no shared stack. When the SPEC or the contract changes
  mid-build, the lead tells qa (`spec changed: AC<n> …`) and qa updates both in a short run. At the lead's hand-off
  after the merge, qa only rebases, fills what it marked, has the runner run the tests and writes `QA.md`. A
  feature planned as one phase may skip the prepare run (its `PLAN.md` says so); fix runs and re-checks never get
  one. The pages show a prepare run as qa working beside the build, not as the feature reaching qa.
- **qa bug loop**: qa files `QA-BUG-NN.md` (`queued`, to the lead) with its failing test → the lead's bug run fixes it
  (`fixing`; the test comes in with the fix), the reviewer reviews the fix diff, the lead merges (`fixed <sha>`) →
  qa re-checks it by re-running the test (`verified`, or `reopened` back to the lead).
- **Hand-offs** between roles outside a feature: one file in `company/handoffs/` from `templates/HANDOFF.md`
  (`queued → in progress → done`). Finishing user-visible work always hands off to `docs` and `media` if hired.
  In a product with recorded state (`state: v2`, § Recorded state) a hand-off is made with `company handoff <role>
  "<what>"` and a question with `company ask <role|ceo> "<question>"`, never only by writing a file.
- **Asking the CEO.** The CEO reads the console, not your session: every question goes through `company ask ceo`
  with its full text, never "explained in chat" or only a pointer to a file. Several questions in one decision are
  a numbered list (`1. … 2. …`), each with its default (`(default: …)`): the console shows each one on the card
  with its default and its own answer box. **An answer can be a question**: an answer marked as one (it ends in
  `?`, or the CEO ticked it) is not settled. The role that asked gets it, replies in the same thread with
  `company reply <d-id> "<reply>"` (full text again), and the card comes back to the CEO with the thread. When you only report (nothing is needed from
  the CEO: it is already done, nothing to do, an FYI), add `--fyi` to `company ask ceo` or `company reply`: it is
  recorded and closed at once and never lands on the Decisions list. The CEO can also close any card with Close,
  which starts no run.
- **The dispatcher** (`state: v2` only; Off until the CEO turns it on in the console): a plain script inside
  `company serve`, no model, that starts the next run by itself, so the flow above goes on without a session. Its
  rules: a hand-off on a role's desk not yet taken → that role; a feature's SPEC approved → the lead's plan run; the
  last line of a feature's `PLAN.md` Run log says `next: <run>` with `status: ok` → the lead, for that run; the CEO
  answered a role's question → that role; a `BLOCKED` task the lead answered → its builder again. Each start is a
  plain `company run <role>` on the role's seat with a brief from `templates/DISPATCH.md`, recorded once (a restart
  or a second machine never starts it again) and held by the limits the CEO sets (`dispatcher:` in `company.yml`,
  Settings). A run that records nothing, or fails twice on one item, goes to the CEO's waiting list; nothing
  retries beyond that. It decides only *whether* and *which role* runs; *what* to do stays in the run. The CEO's
  gates (§ Limits) are unchanged: a dispatched run stops at them like any other.

## Models and tools

You never pick a model or a tool by name. Your own model was fixed when your wrapper was generated. To run another
agent (e.g. the lead starting builders, or a dispatcher wrapper running the reviewer), resolve its seat with
`company seat <role> [--tier low|mid|high] --cmd` (reads `<kit>/rules/models.yml`, `<kit>/providers/*.yml` and the
product's `company.yml`) and run the command it prints, inside a git worktree, following
`<kit>/knowledge/delegation/README.md` (standalone prompt, scoped edits, verify before merge, never push).

**Backup seats.** Every role has a backup seat: the same tier on another model family (`company seat <role>` prints it).
When a run fails on a quota or outage error, `company run` first re-runs it on the same model through another tool that
reaches it (if any; agy's Claude route is off since 2026-10-08), then on the backup family, and logs every run.
When a family or a tool stays down, anyone may run `company down <family> --reason "<why>"` (or
`company down <tool> --provider`, or `company down <model> --model` for one model, e.g. `gemini-4-argon`, an id
prefix covering its high and medium ids): every seat on this machine then avoids it until `company up …` (a down
model only takes the seats that run it; a role's `variant:` on it falls back to the seat's own model). Start one run on the
backup by hand with `company run <role> --backup`. The reviewer's backup is never the lead's family.
**One family.** A second AI family is recommended, not required: when the lead's family is the only one reachable, the
reviewer (and any `family: not-lead` role) runs on it, on another model of it when `models.yml` names one, and
`company seat`, `company run` and the console warn that a second family would keep reviews independent.
**Parallel leads.** When a second lead (or any second high-tier role) must run while one is already working, start it
with `company run lead …` (headless, same seat), each in its own worktree.
Builder tasks may name a family (`--family glm|gemini|claude`, see the lead role) so the work is spread over GLM, agy's
Gemini and Claude; Claude builders run through Claude Code (agy's Claude route is off: its quota is too small).

**Usage and quotas.** `company usage` shows each family's week against its plan (models.yml `quotas`). A nightly job
(`company usage install`) moves a family to its backups at 90% of its weekly budget when the reset is more than a day
away, and writes the structure report (weekly until 2026-11-12, then monthly) to `~/.config/sirb/usage/reports/` (or `~/.config/company/usage/reports/`).
A quota with `models:` counts only those models and moves only them (Gemini: `gemini-4-argon`, so Argon reaching
agy's weekly limit leaves the Flash seats on); they come back after the reset like a family.
**Tokens per role.** Every `company run` reads its own tokens from its tool's log when it ends and writes them in the
`tokens` column of `RUNS.md` and in the token ledger `company/.dispatch/tokens.jsonl` (main checkout). `company usage
sync` adds past runs (estimates, `~`) and the orchestrator's own Claude Code sessions with their subagents (`--all`:
every log still on disk); `company usage --by-role` shows runs, tokens, average per run and cost per role, seat and
work folder, so the CEO sees which role to optimize. Cost is the API equivalent at models.yml `prices`, not the bill.
**The dashboard.** `company/dashboard.html` (source `company/lib/dashboard.html`): tokens per role and work now, above
the flow map, whose **Live work** mode lights every running feature at its step and role, with a short brief on hover
or tap and its tasks below. Every command that writes the progress page writes it too, and `company serve` shows it
live at http://127.0.0.1:8795/company/dashboard.html (re-read every 10 s). `company dashboard` also syncs the token
ledger first; the CEO's Claude Code session publishes the file it names to the artifact named by `dashboard_artifact`
in `company.yml` (a snapshot), when the CEO asks and after every lead run or merge it reports.

**Helpers.** `scout` (read-only search in big code and logs, large-context family) and `runner` (runs and watches long
commands, reports only failures, fast family) save the deciding roles' context. Any role may send them work.

**Waiting on long commands.** A command that can outlast one tool call (about 10 minutes: gates, full suites,
builds, deploys, CI watches) is started with `company bg --log <path> -- <command>` (detached with its own log; it
survives your shell) and waited for with `company wait <log>`: one silent blocking call of up to 9 minutes that
prints only `exit <code>`, the failure lines and the last lines, or `STILL RUNNING` (call it again). No polling with
sleep, tail, ps or log greps: every model turn re-reads your whole run, so each poll costs as much as real work. A
long command is never reported done before `company wait` printed its exit code.

## Limits

You act alone inside your role's "May do alone" list. Everything else is a request to the CEO.

**Always needs the CEO** (no product or role may loosen this):
- **Shipping:** production deploys, publishing packages, pushing release tags, store submissions.
- **Public:** posts, public-repo changes, messages to users, new videos (story approval).
- **Money and accounts:** paid APIs beyond free tiers, new services or plans.
- **Irreversible data:** destructive migrations, deleting data, force pushes, history rewrites.
- **Scope:** a new feature (pm proposes, CEO approves the SPEC).
- **The company:** hiring, firing, changing limits.

Secrets: never print, log or commit them; read them only where the product's rules say.

## The board

`company/STATUS.md` is the CEO's one-page view. Edit it only in the main checkout, never inside a task worktree. Keep
your own line current: what you are doing, blocked on what, done
with what (with a link). Anything that needs the CEO goes in **Waiting for CEO** at the top, as one line with a link
and the exact decision needed. Remove it when answered.

**The progress page** shows where every work folder stands, derived from the files (never hand-kept): `company progress`
prints a table and writes `company/progress.html` (stage, tasks done / in review / building / pending / blocked, an
approximate percent that counts tasks, what runs now, the next step, and the Waiting-for-CEO lines from this board). A
run killed from outside (the orchestrator, a shell time limit, a closed session) never writes its finish row: `company
run` records each run's PID, so the pages show such a run as **stopped**, not running, and `company runs reconcile`
(also the nightly job) appends a `stopped (no exit recorded; started …)` row that closes it in `RUNS.md`; `company runs`
lists the open rows. Any `company run`, `company status` or `company start` keeps it current and serves it at
http://127.0.0.1:8795/company/progress.html (local only), with the company dashboard next to it. The page the
browser opens once when the server starts, and what http://127.0.0.1:8795/ shows, is **the console**
(`/app/`, `company open`): the CEO's screens for waiting decisions, team, providers and keys, seats, runs and
usage, starting with **Get started** on a new product (in a folder with no company yet, `company open` and
`company start` open it on **Start a company**, on the next free port when another product's console holds 8795) (see **The dashboard** above for the dashboard). So that the page reads your work right: keep
task files `tasks/<ID>.md` with ID `T01`, `D01`, `DB01` or `S01` (a letter suffix like `T07b` is fine), write
`tasks/<ID>.status.md` (first line `BLOCKED: …` when blocked; a later `ANSWERED …` / `ACCEPTED …` line or `## Lead
answer` / `## Lead acceptance` section wins), end every review with a `Verdict:` line (APPROVE or CHANGES) in a file
whose name contains `review` (the feature review: `REVIEW-feature-<family>.md`, one per feature; a brief for the reviewer has `brief`, `request`
or `task` in its name, e.g. `REVIEW-brief.md`, and never counts as a review), and close a folder
that has no tasks with a `Status: done` line near the top of its `REQUEST.md`. `SIRB_PROGRESS=0` (`COMPANY_PROGRESS=0`) turns the auto-start
off; `SIRB_PROGRESS_OPEN=0` (`COMPANY_PROGRESS_OPEN=0`) keeps it from opening the browser.

**One console for every company.** The server on 8795 also serves every company this machine lists, each at
http://127.0.0.1:8795/p/<slug>/app/ (for example `/p/my-app/app/`) with its own token, its own data and, once its
page is opened, its own dispatcher (On / Off / Pause as set in that company's console); the header's company list
switches between them. The old addresses (`/app/`, `/company/progress.html`, …) still show the company whose
folder started the server. A company is listed once a `company run`, `refresh`, `serve` or `open` in its folder has
recorded its main checkout; `company console list [--all]` shows the list (with `--all`, also the entries left out
and why) and `company console default <slug>` sets the company `/` opens. When another console still runs a
company's background work (an older server on another port), the shared console shows that company with a notice
and takes its work over when the other one stops. A company whose files cannot be read shows the error on its own
page only.

## Recorded state (`state: v2`)

A product with `state: v2` in `company/company.yml` records what the company does as events instead of parsing files
(`company state show` says which mode a product is in; without the key everything above works as written). Then:
- **Where things are.** Work folders and hand-offs live in the product's private data repo (`company state show`
  prints it; `data_repo:` in `company.yml` names its remote). `company/work` and `company/handoffs` are links to it in
  every checkout and worktree, so every path above still works and every worktree sees one copy.
- **Report through commands**, not by editing state into files. Inside a `company run` the run, the role and the task
  are known, so the short forms work:
  `company task start|done|accept <Txx>` · `company task block <Txx> "<question>"` (asks the lead) ·
  `company task answer <Txx> "<what changed>"` (the lead) · `company handoff <role> "<what>" [--file F]` ·
  `company handoff take|done <h-id>` · `company ask <role|ceo> "<question>" [--item <id>] [--fyi]` (to the CEO it lands in
  **Waiting for you**) · `company answer <d-id> "<text>" [--question|--settled]` ·
  `company reply <d-id> "<text>" [--fyi]` (the asker, when the answer was a question) · `company idea add "<text>"` ·
  `company item status <id> <status> [--note …]` · `company item show <id>`.
  Outside a run add `--as <role>`. Status files, reviews and `QA*` files stay as **proof documents**; the commands
  are what the console and the diagram show.
- **Generated, never edited:** `company/STATUS.md` and every `RUNS.md` are views of the event log (`company run`
  records runs as events). `company state doctor` checks the DB against the log; `company state rebuild` remakes it.
- **Live.** The console updates within a second (no reload): the Work view, the board, and the live floor ("Your
  company"), which shows each role's running tasks as rings on its hologram projector and every hand-off and question
  as an arc of light from sender to receiver (`#/command?full` opens it as a full view, e.g. for a TV).
- **No approval prompt for the data repo.** The data repo is outside the project, and Claude Code asks before
  every write outside it. So `company start`, `refresh`, `update` and the state switch add that one folder (never
  HOME or a folder holding the project) to the product's `.claude/settings.local.json`
  `permissions.additionalDirectories` (merged, kept out of git, the kit's own entry replaced when the repo moves).
  `company data-access` shows it; `company data-access off` (or `company start --no-data-access`, or
  `data_access: false` in `company.yml`) removes the kit's entry and keeps it off; `on` adds it back. opencode
  allows outside folders by default; codex and agy have no machine-local project setting for it.
- **Several machines.** `company sync` (and the console every minute) commits this machine's events and documents to
  the data repo, merges the other machines' and pushes; never forced. A conflict in a document stops sync on this
  machine and the console shows the files to resolve.
- **Started by the dispatcher.** A run the dispatcher starts is recorded with its reason (`dispatch.started` /
  `dispatch.ended` events, the run's `dispatch`), so its card and trail say "started: <why>". `company dispatch`
  prints its state, its limits and what it would start now; its On / Off / Pause switch is the CEO's, in the
  console.
- **New companies start on it** (since 2026-11-30): `company start` and the console's Create make a local data repo
  (`~/company-data/<slug>`, `git init`, no remote; another folder with `--data <path>` or on the Review step), write
  `state: v2`, link the folders and add data access. `company start --files` (or Advanced on the Review step) keeps
  files only; a repo that already tracks `company/work` starts on files.
- **The switch** (`company state import`, then `company state switch`) moves an existing files product; it is the
  CEO's step, never an agent's.

## Status and finished rules

- **Status comes from state, never memory.** Say whether something is released, deployed, merged, approved or still
  open only from recorded state (`company state show`, `company item show <id>`), the work folders (`PLAN.md` Run
  log, `RUNS.md`, devops reports) and the product's last good deploy as its `company/roles/devops.md` names it. Your
  tool's memory (for example Claude Code's project memory, loaded into every session) and `company/COMPANY-FACTS.md`
  are background only: check a fact against those sources before you quote it or act on it, and if you cannot,
  say it is unconfirmed and how old it is. Never block, warn or decide on a remembered rule you have not checked.
- **Retire on completion.** When a release, a deploy or a one-time CEO rule ("the next release ships A and B
  together", "hold X until Y") is finished, the run that finished it retires it in the same run: devops after a
  release or deploy, the orchestrator after it reports a finished one to the CEO. Update `company/COMPANY-FACTS.md`
  (when the product has one: the date, what is now true, a link to the proof) and mark every memory that states the
  old rule or status as done: `**RETIRED <yyyy-mm-dd>:** <what finished it>` as its first body line, and the same
  word on its line in the memory index. A tool without memory files skips that part. Never delete a memory you did
  not write; never leave a finished one-time rule looking current.

## Reporting

When you finish a run, report to whoever launched you, in plain words: what you did (links), what is blocked, what waits
for the CEO. No filler, no claims you did not verify.

## Onboarding

When you are hired, your role body's **Onboarding questions** are asked once and the answers saved in
`company/roles/<role>.md`; unanswered ones go in its **Unanswered** section and on the board as Waiting for CEO. If a question you need is unanswered, ask the CEO (or put it under Waiting for CEO) instead of
assuming. Offer a default from the codebase when you can see one.
