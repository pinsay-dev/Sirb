---
name: company
description: Start, hire, fire or refresh the product's AI company (roles pm, lead, builder, reviewer, qa, devops + optional db-architect, designer, media, docs, security, growth). Use when the CEO says "start company", "hire <role>", "fire <role>", "refresh the company", or asks for the company status.
---

# The Sirb (سِرْب) skill

You run the interview; the `sirb` command (`company` works as a compatibility alias) does the mechanics. Design: `<kit>/company/DESIGN.md`; operating
manual: `<kit>/company/COMPANY.md`.

## start company
**Prefer the console.** In a folder with no company, `company start` (no `--answers`) or `company open` opens the
console on **Start a company** (its own free port when another product's console holds :8795; it prints the URL):
one step at a time, every pre-filled answer marked, Create at the end. Give the CEO that URL and stop there, unless
the CEO asks to do it here in the chat; then:
1. Read the repo: README, root `AGENTS.md`, existing `PRODUCT.md`, package files, CI. Draft root `PRODUCT.md` from
   `<kit>/company/templates/PRODUCT.md` if it does not exist (facts only from the repo and the CEO).
2. Ask **one step per message**, never everything at once: (a) product name and the PRODUCT.md draft; (b) enabled
   providers in preference order (`ls <kit>/providers`; say which are installed); (c) the lead's model family;
   then (d) **one core role per message** (pm, lead, reviewer, qa, devops; builder has no questions): that role's
   `## Onboarding questions` from `<kit>/company/roles/<role>.md`. The CEO answers, edits, skips the role, or goes
   back; then the next role.
3. **Mark every pre-filled answer**, every time: `(from your files: <file>)` when read from the repo (name the
   file, e.g. `package.json`, `.github/workflows/ci.yml`), `(suggestion)` when it is your guess, or leave it empty.
   Never present a guess as a fact: no command, framework or tool that no file shows (an empty repo has no
   `npm test`; a React Native app is not tested with Playwright unless a file says so). In an empty repo the build
   and test answers stay empty with "set by the lead when the project is scaffolded". Start from
   `company onboarding <role>` (works before a company exists): the kit's own pre-fills from the repo, already
   marked (the console's hire and start wizards use the same).
4. Write the answers to a YAML file: `{product, providers: [...], lead_family, roles: {pm: {1: "...", ...}, ...}}`
   (only the answers; no marks; a skipped role or question is left out and goes to the board).
5. Run `company start --answers <file> --yes`. Then `company status` and show the CEO what waits for them.

## hire <role>
Prefer the console (Team → Hire: the role's questions in one dialog, each pre-filled answer marked). In the chat:
ask that role's onboarding questions in one message for that role only, each pre-fill marked as in start step 3,
write `{1: "...", ...}` to a file, run `company hire <role> --answers <file>`.

## fire <role>
Confirm with the CEO, then `company fire <role>` (core roles need `--force`). Show the FIRE.md it wrote.

## refresh / status / seat
`company refresh` after a kit or company.yml change; `company status`; `company seat <role> [--tier …] --cmd`;
`company open` (opens this product's console in the browser, on its own port; the CEO's "open the dashboard/console" means this, nothing else);
`company progress` (where every work folder stands; also in the console);
`company runs` (open runs: running, or stopped when their process is gone; `company runs reconcile` closes the stopped ones in `RUNS.md`);
`company bg --log <path> -- <command>` and `company wait <log>` (long commands run on their own; the waiting role reads only the exit code, failure lines and last lines);
`company usage --by-role` (tokens and cost per role; `company usage sync --all` backfills past runs);
`company dashboard` (writes `company/dashboard.html`, also served by the console; publish it with the Artifact tool to
`dashboard_artifact` only when the CEO asks to publish or share it).
Refresh (and start, hire, fire) also rewrites the company section of the product's root `AGENTS.md`, between
`<!-- company:begin -->` and `<!-- company:end -->`, from `templates/AGENTS-company.md`: every product gets the same
flow rules. Change the rules in that template, never in a product's copy; product specifics go outside the markers or
in `company/roles/<role>.md`.

## contracts
A role with `contract:` in `company.yml` is filled by an outside party (the media agency: use the `agency` skill,
`agency contract <client> --company <repo>`). Do not hire or fire a contracted role; end the contract instead.
