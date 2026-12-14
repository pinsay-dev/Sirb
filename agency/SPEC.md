# SPEC: the media agency

Status: built (2026-10-04). First instance: "Media Agency" at ~/agency; example client: acme (contract with Acme's company)
Owner: pm · Kit: `<kit>/agency/`

A media agency of AI agents that makes videos (and later other media) for **many clients**. It works on its own, or
under a **contract** with a product's company, where it fills that company's `media` seat. It is built the same way as
the company (`<kit>/company/`): portable role bodies in the kit, client facts in the client's files, tiers instead of
model names, the owner approves what is public.

## Problem
- Media lives inside one product's company as a single `media` agent. It can't serve other products, PRDs or ideas
  that have no company.
- One agent does every job: story, scripts, facts, voices, motion, recording, QC, publishing. The expensive model
  ends up doing mechanical work, and nobody checks its claims independently.
- Languages are fixed to one setup (English and Arabic voices, English visuals). Other clients need one language,
  three or more, other languages entirely, and Arabic or mixed visuals.
- Onboarding means filling in a file by hand.

## Users and stories
- As the owner, I want to start an agency once and add clients to it, so one team makes media for every product.
- As the owner, I want the agency to **ask me** what it needs, with **suggestions** taken from what it can see (the code,
  the existing media repo, the PRD), so I mostly confirm. I can still hand it a filled file instead.
- As a product company (Acme), I want my `media` seat filled by the agency under a contract, with **no other change**
  to my workflow: hand-offs and "launch `media`" work exactly as before.
- As the owner, I want to use the agency without any company: give it a brief or a PRD for any product.
- As the owner, I want each client to say which languages its **voices** use and which its **visuals** use, separately,
  with any number of each, in any language.

## Design

### Two layers, like the company
```
<kit>/agency/            the kit (shared, same for every agency instance)
  SPEC.md  AGENCY.md (operating manual)  SKILL.md (the interview)  bin/agency (mechanics)
  roles/   index.yml + one body per role (no client facts, no tool names)
  templates/  agency.yml  STATUS.md  CLIENT.md  BRIEF.md  STORYBOARD.md  SCRIPT.md  TASK.md  QC.md  contract.yml
              questions-agency.yml  questions-client.yml   (interview questions, each with how to suggest an answer)

<agency home>/              one agency instance (a git repo; suggested ~/agency)
  agency.yml                name, providers, lead_family, hired roles
  clients.yml               client slug → media repo path, contract (company repo) or none
  STATUS.md                 the board across all clients; "Waiting for owner" first
  .claude/agents/ …         generated wrappers for the agency roles (`agency refresh`)

<client media repo>/        one per client (e.g. acme: acme-media)
  agency/CLIENT.md          the client profile (below); the client's own guide (AGENTS.md…) still applies
  agency/work/<date>-<slug>/  BRIEF.md → STORYBOARD.md → SCRIPT.<lang>.md → tasks/Txx.md (+ .status.md) → QC.md
  handoffs/                 the brief inbox (where a contracted company drops hand-offs; path set in CLIENT.md)
```

### Roles
Core (hired by `agency start`): six, some covering for optional roles until those are hired.

| Role | Tier | Job | Covers until hired |
|---|---|---|---|
| producer | high (the agency's lead) | brief → production plan; picks the pipeline; writes task files; runs builders; the board and the owner's approval points; **it is the contracted `media` seat** | — |
| creative-director | high | the story: concepts, storyboards, hooks, proposals for new videos; guards the client's positioning | writer, localizer |
| fact-checker | high, **family not-lead** | every claim against the client's code or PRD, as claim → source:line; checks scripts **before** rendering and the cut after | — |
| motion-builder | low/mid | one composition task at a time (HyperFrames/GSAP or the client's motion stack); BLOCKED instead of guessing | recorder, static-designer |
| audio | mid | TTS per voice language, pronunciation files, speech-to-text check, SFX/music levels, sync | — |
| qc | high, **family not-lead** | frames of every scene in every language: overlaps, captions, RTL, names, brand, aspect ratios; edits nothing | publisher |

Optional (`agency hire <role>`): writer, localizer, recorder, publisher, brand-designer, designer, social, static-designer.
- `designer` (high, added 2026-10-05): layout, type, colour and UX clarity per scene in the client's design system and
  design skill (CLIENT.md → `design`); `DESIGN.md` in the brief before build, review of frames after.
- Images (added 2026-10-05): `agency image` with generators in `tools/images.yml` (default gemini, tiers low/mid/high;
  client override in CLIENT.md → `images`). Generated images never show UI, logos, text or people; each keeps a
  `.prompt.md`; qc checks both.

Flow per brief:
```
brief ─▶ producer (accept, languages, pipeline) ─▶ creative-director STORYBOARD ─▶ owner approves (new videos only)
      ─▶ SCRIPT per voice language ─▶ fact-checker (script) ─▶ producer tasks ─▶ motion-builder / recorder / audio
      ─▶ fact-checker (cut) + qc ─▶ owner approves ─▶ publish (local unless the client says otherwise) ─▶ close brief
```
Updates to existing videos for a product change skip the storyboard approval (they keep the videos true), as today.

### Languages (per client, narrowed per brief)
`CLIENT.md` has two independent lists, any length, any language:
```yaml
voice_languages:            # narration + captions + transcripts
  - { code: en, voice: kokoro/am_puck, pace: normal, dir: ltr, source: true }
  - { code: ar, voice: voicetut/ahmed, dialect: egyptian, pace: "flow/reel videoTempo 1.1", dir: rtl }
visual_languages: [en]      # on-screen UI, titles, callouts
visuals_per_language: shared  # shared = one build for all voice languages; localized = one build per visual language
```
- A brief may narrow both (`Voice: en` / `Visual: ar, en`), never add a language the client lacks. A missing language
  is a question for the owner (voice choice) before work starts.
- One `source: true` voice language; other scripts are **adapted** from it (tone, dialect, terms), and the fact-checker
  confirms each adaptation makes the same claims.
- Cost rule the producer states in every plan: each extra **visual** language is another build and QC pass; each extra
  **voice** language is another voice-over, captions and speech-to-text check.

### Onboarding: ask with suggestions; a file is optional
- `agency start` and `agency client add` are run through the **agency skill**: the AI reads what it can (the agency
  folder; for a client its code, README, PRODUCT.md, PRD, existing media repo and guides, an existing company media
  overlay), then asks the owner each question from `templates/questions-*.yml` **with a suggested answer** (and
  alternatives where useful). The owner confirms, edits or skips. Skipped questions go in the profile's **Unanswered**
  section and on the board as "Waiting for owner".
- **Optional file:** if the owner provides a filled `CLIENT.md` (or answers YAML) — `--profile FILE`, or one already in
  `<media repo>/agency/CLIENT.md` — the agency uses it and asks **only** the missing or empty questions.
- The CLI itself stays mechanics: with `--answers`/`--profile` it is non-interactive; in a terminal without them it
  asks each question showing the suggestion as the default.

### Contract with a company (example: Acme)
- `agency contract <client> --company <product repo>` writes `company/contracts/media.yml` in the product
  (`agency`, `client`, `media_repo`, `since`) and sets `contract: company/contracts/media.yml` on the `media` role in
  `company/company.yml`, then runs `company refresh` there.
- `company refresh` gives a contracted role a **contract wrapper**: same name (`media`), same description, but its body
  says "you are <agency>'s producer serving <client> under contract": read `<kit>/agency/AGENCY.md`, the producer
  body, the client's `CLIENT.md`, then take the hand-off; delegate the other agency roles with `agency run`.
- Nothing else in the company changes: hand-off files, their path, the root `AGENTS.md` rule, the board line for media.
  The old overlay `company/roles/media.md` is archived (its facts move into `CLIENT.md`) and replaced by a 5-line
  pointer to the contract.
- Ending a contract: `agency contract <client> --end` removes the key and the file; `company refresh` brings back the
  plain media role wrapper (whose overlay must then be restored by the owner or re-hired).

### Commands (`agency`, linked into `~/.local/bin`)
| Command | Does |
|---|---|
| `agency start [--home DIR] [--name N] [--providers …] [--lead-family F] [--answers F] [--yes]` | creates an instance: agency.yml, clients.yml, STATUS.md, core roles, wrappers. Re-runs keep existing files. |
| `agency client add <slug> --repo DIR [--profile F] [--answers F]` | writes `<repo>/agency/CLIENT.md` from the template + answers (keeps an existing one, fills gaps), registers the client, lists unanswered on the board |
| `agency client list` | clients, their repos and contracts |
| `agency contract <slug> --company DIR [--end]` | above |
| `agency brief <slug> "<title>" [--voice en,ar] [--visual en]` | creates `agency/work/<date>-<slug>/BRIEF.md` in the client repo (languages validated against CLIENT.md) |
| `agency image "<prompt>" --out F [--client S] [--aspect 16:9] [--ref IMG] [--tier T] [--generator G]` | one generated image + `F.prompt.md` |
| `agency hire / fire / refresh / status / seat / run` | as in the company; `run` takes `--client` and adds the client profile to the role's reading order |
| Home lookup | `--home` › `$AGENCY_HOME` › nearest parent with `agency.yml` › `~/agency` |

Seats reuse the company resolver (`rules/models.yml`, `providers/`) unchanged.

## Acceptance criteria
1. Given an empty folder, when `agency start --answers a.yml --yes` runs, then agency.yml, clients.yml and STATUS.md
   exist, the six core roles are hired, and wrappers exist for every enabled provider (native or dispatcher), with
   fact-checker and qc on a family other than lead_family.
2. Given no answers file in a terminal, each start/client question shows a suggestion as its default; Enter accepts it.
3. Given a partially filled CLIENT.md in the client repo, when `agency client add` runs, then the filled fields are kept
   and only the empty ones are asked/listed as unanswered.
4. Given a client with `voice_languages: [fr]` and `visual_languages: [ar, en]`, `agency brief` accepts `--voice fr
   --visual ar` and refuses `--voice de` with a clear message.
5. Given `agency contract acme --company <Acme>`, then Acme's `company/company.yml` media role has `contract:`,
   `company/contracts/media.yml` exists, and `.claude/agents/media.md` (and the agy/opencode wrappers) tell the agent it
   is the agency producer for client acme. No other company file changes except the archived media overlay.
6. Given Acme after the contract, the root AGENTS.md hand-off rule still works unchanged: a file in
   `acme-media/handoffs/` + "launch `media`" reaches the agency producer.
7. `agency hire writer` / `agency fire writer` work like the company's (refuses unknown roles, archives on fire).
8. Every role body has "May do alone", "Needs the owner", "Never" and "Onboarding questions" (may be none).

## Out of scope
- Publishing to public platforms automatically (needs the owner; later, `publisher` + per-client rules).
- A cross-agency board, billing, multiple owners.
- Moving a client's existing pipelines out of its media repo (the agency uses the client's own pipelines).

## Constraints and notes
- A client's rules in `acme-media/AGENTS.md` and MEDIA-GUIDELINES.md stay the source of truth for its videos;
  `CLIENT.md` points to them and holds only the profile.
- Never overwrite approved media; storyboard first for new videos.

## Open questions for the owner
- (answered) name "Media Agency", home ~/agency, no optional roles yet.
