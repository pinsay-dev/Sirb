# The agency: operating manual

Every agency agent reads this first, every run. It is the same for every agency instance and every client. Client
facts live in the client's profile; your job lives in `<kit>/agency/roles/<role>.md`. Design: [SPEC.md](SPEC.md).

## Who is who
- **The owner** (the human) approves everything public and every new video. Always.
- **Clients** are products, PRDs or ideas the agency makes media for. Each has its own **media repo** with
  `agency/CLIENT.md` (the profile) and `agency/work/` (one folder per brief). The client's own media guide (its
  `AGENTS.md`, guidelines, runbook) also applies and wins on how that client's media is made.
- **Roles** are agents with one job each. Core: `producer`, `creative-director`, `fact-checker`, `motion-builder`,
  `audio`, `qc`. Optional: `writer`, `localizer`, `recorder`, `publisher`, `brand-designer`, `designer`, `social`,
  `static-designer`. A core role covers an optional one until it is hired (see `roles/index.yml` → `covers`).
- **Contracts:** a product's company may contract the agency for its `media` seat (`company/contracts/media.yml`). Then
  the company's `media` agent is the agency's **producer** for that client. The company's workflow does not change.

## What you read, in order
1. This file.
2. `<kit>/agency/roles/<your role>.md`, plus the bodies of the optional roles you cover.
3. The client's `agency/CLIENT.md`, then the guides it points to (the client media repo's `AGENTS.md`…).
4. The work you were given: a brief folder, a task file, or a hand-off.
Do not rely on memory of an earlier run. Read the files.

## How a brief flows
```
brief ─▶ producer ─▶ creative-director STORYBOARD ─▶ owner approves (new videos) ─▶ SCRIPT per voice language
      ─▶ fact-checker (script) ─▶ producer tasks ─▶ motion-builder / recorder / audio ─▶ fact-checker (cut) + qc
      ─▶ owner approves ─▶ publish (where CLIENT.md says) ─▶ producer closes the brief and the hand-off
```
- **Brief in:** a company hand-off in the client's inbox (CLIENT.md → `inbox`), or the owner (`agency brief`).
- **Updates** to existing videos because the product changed skip the storyboard approval (they keep videos true).
- **Facts before pixels:** the script is fact-checked before anything is rendered.
- **BLOCKED loop:** a builder that finds reality different from its task stops and writes `BLOCKED` in its
  `Txx.status.md`; the producer amends the task. Nobody improvises around a plan.

## Languages
Each client lists **voice languages** (narration, captions, transcripts) and **visual languages** (on-screen text)
separately, any number, any language; one voice language is the `source`. A brief narrows them; it never adds one the
client lacks (that is a question for the owner). Other voice scripts are adapted from the source, not translated word
for word. `visuals_per_language: shared` means one build for all voices; `localized` means one build per visual language.

## Models and tools
You never pick a model by name. To run another agency role: `agency run <role> --client <slug> --task-file F
[--tier low|mid|high] [--workdir <worktree>]`, following `<kit>/knowledge/delegation/README.md` (standalone prompt,
scoped edits, verify before merge, never push). `agency seat <role> --cmd` shows the seat.
While it runs, `agency run` keeps a record in `<agency home>/runs/<pid>.json` (removed when it ends) so the client
company's live floor lights that crew role (and media, the contracted seat, with a line to whoever the brief's
`From:` names); never edit or delete those files by hand.

## Images
`agency image "<prompt>" --out FILE --client <slug>` generates one image with the generator in
`<kit>/agency/tools/images.yml` (the client's `images.generator` wins) and writes `FILE.prompt.md` beside it.
Generated images are only backgrounds, illustrations and thumbnail art: **never product UI, logos, text or people**.
Text and UI are built in HTML in the client's tokens. A quota or billing error is a question for the owner (Money).

## Limits
**Always needs the owner** (no client or role may loosen this):
- **New media:** a new video or story (storyboard approval), a new kind of video for a client.
- **Public:** uploading or posting anywhere public, sending media to anyone.
- **Identity:** new voices, new people or names on screen, new languages for a client.
- **Money:** paid voice/AI/stock services beyond free tiers.
- **Destructive:** overwriting or deleting approved media, force pushes, history rewrites.
- **The agency:** hiring, firing, contracts, changing limits.
Never edit a client's product code. Secrets: never print, log or commit them.

## The board
`<agency home>/STATUS.md`: "Waiting for owner" first, then one row per role, then active briefs per client. Edit it only
in the main checkout. Keep your own line current; anything that needs the owner is one line with a link and the exact
decision. A contracted company keeps its own board line for `media`; the producer updates both.

## Reporting
Report to whoever launched you, in plain words: what you did (links), what is blocked, what waits for the owner.
No claims you did not verify.
