---
name: agency
description: Start the media agency, add a client (interview with suggested answers), sign or end a contract with a product company's media seat, open a brief, hire/fire agency roles.
---

# The agency skill

You run the interview; the `agency` command does the mechanics. Design: `<kit>/agency/SPEC.md`; manual:
`<kit>/agency/AGENCY.md`.

**Interview rule (every question):** never hand the owner a blank file to fill. Read what you can first, then ask each
question **with a suggested answer** (and one or two alternatives when they are real choices), using your tool's
question UI when it has one (e.g. AskUserQuestion, recommended option first), batching related questions. The owner
confirms, edits or skips. A skipped question stays unanswered (it lands on the board). If the owner gives a filled
`CLIENT.md` or an answers file, use it and ask **only** what is empty.

## start agency
1. Questions: `<kit>/agency/templates/questions-agency.yml` (each has `suggest` and `default`). Suggest providers and
   lead family from `ls <kit>/providers` and any `company/company.yml` the owner has.
2. Write `{name, home, providers: [...], lead_family, optional_roles: [...]}` to a YAML file in your scratch space.
3. Run `agency start --answers <file> --yes`, then `agency status`. If the home is not `~/agency`, tell the owner to set
   `AGENCY_HOME` (or always pass `--home`).

## add client
1. Ask for (suggest) the slug and the client's **media repo** (one repo per client; create an empty git repo if the
   owner agrees and none exists).
2. Read: the product repo (README, PRODUCT.md, source folders, design system), or the PRD; the media repo (AGENTS.md,
   guidelines, runbook, package.json, compositions, existing videos); an existing company media overlay
   (`company/roles/media.md`). An existing `<media repo>/agency/CLIENT.md` or a file the owner gives: keep its fields.
3. For each **empty** field, ask the question from `templates/questions-client.yml` with a suggestion drawn from what
   you read. Languages: ask voice languages and visual languages **separately**; any number, any language; one voice
   language is the source; suggest `visuals_per_language`.
4. Write the answers as YAML (`{key: value}`, `voice_languages` as a list of `{code, voice, dialect, pace, dir,
   source}`), run `agency client add <slug> --repo <media repo> --answers <file>` (add `--profile <file>` when the
   owner gave one). Put anything that does not fit a field under `## Notes` in the written CLIENT.md.
5. Show what is still unanswered (`agency status`).

## contract (a company's media seat)
1. Confirm with the owner (it changes the company). The client must exist.
2. `agency contract <slug> --company <product repo>`. It writes `company/contracts/media.yml`, sets the media role's
   `contract:` in `company.yml`, and runs `company refresh` (the company's `media` wrappers become the agency producer).
3. In the product: archive the old `company/roles/media.md` to `company/archive/media-overlay-<date>/` (its facts are
   now in CLIENT.md) and leave a short pointer overlay that names the contract and the CLIENT.md path. Nothing else in
   the company changes. Commit in the product repo, the media repo and the agency home separately.
4. End: `agency contract <slug> --company <repo> --end`, then restore the archived overlay if the owner wants the old
   media role back.

## brief / hire / fire / status / seat / run
`agency brief <slug> "<title>" [--voice …] [--visual …]` (refuses languages the client lacks: ask the owner);
`agency hire|fire <role>`; `agency status`; `agency seat <role> --cmd`; `agency run <role> --client <slug> --task-file F`.
