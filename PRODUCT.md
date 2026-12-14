# Product

<!-- impeccable:product-schema 1 -->

> Written by the lead on 2026-11-18 from the approved SPEC and the CEO's answers.
> No interview could run in that headless session:
> facts marked *(inferred)* come from the brief, not from the CEO.

## Platform

web

## Stack

Delegated *(inferred)*: Python standard library + PyYAML backend (the Sirb kit, `sirb` / `company` CLI), a no-build console of
plain HTML, CSS and ES modules served by `sirb serve` (or `company serve`) on 127.0.0.1. Reasons in the v1 PLAN.md.

## Users

- Primary: a solo founder or indie developer acting as the **CEO** of their own software product, with a mix of AI
  subscriptions (Claude Code, Codex, Antigravity, OpenCode/GLM) and API keys.
- They may be non-technical: hiring roles, connecting providers and assigning models must need no terminal or YAML.
- Later (not v1): agencies, studios, small teams.

## Product Purpose

Run a software product as a small company of AI agents (pm, lead, builders, reviewer, qa, devops, optional
specialists) on the user's own machine and own AI accounts. The console is the CEO's control room: who is hired,
which model fills each seat and why, what is running, what waits for the CEO, what it used. Success: the CEO only
decides; the company does the rest, visibly.

## Positioning

The product carries a working operating model, not only a model picker: the expensive model thinks once, cheap models
build, the reviewer is always another model family, every seat has a backup on another family. It recommends seats
from the models the user actually has, from a live model list.

## Operating Context

- Runs on the user's own Mac or Linux machine, local only (`http://127.0.0.1:8795`), next to their git repos.
- Installed from a git checkout (`git clone` + `./install.sh`, updated with `git pull` or `company update`).
  One product (repo) per running console.
- Work happens in files: SPEC, PLAN, task and status files, `STATUS.md` board, `RUNS.md` ledger; the console reads
  and writes the same files the agents use. With recorded state (`state: v2`) those files live in a private data repo
  per product, every change is an event in its append-only log, and the console is live (changes within a second)
  and in step across the user's machines (`company sync`).
- Used in short check-ins between other work, often to answer one waiting question, in English or Arabic.

## Capabilities and Constraints

- Bring your own AI: no bundled tokens, no reselling.
- API keys live in the OS keychain (or an owner-only file), never in the repo.
- Local and open-source: no multi-user, no cloud hosting.
- Effort is shown in time, runs and tokens, never money.
- The media agency is a separate module that can be switched off.

## Brand Commitments

- Name: "Sirb" (سِرْب / سرب); the media part: "agency".
- English and Arabic (RTL), light and dark.

## Evidence on Hand

- Real data: the product's own company files (runs, tokens, work folders). No customers, testimonials or prices exist;
  never invent them.

## Product Principles

1. The CEO decides, the company works: every screen leads to the next decision.
2. Show the rule behind every recommendation, in plain words.
3. Files stay the truth: the console never keeps a second copy of state. With recorded state the event log files are
   the truth; the local database is a disposable index of them (`company state rebuild` remakes it).
4. Local and private: keys and code never leave the machine.
5. Time and runs, never money.

## Accessibility & Inclusion

WCAG 2.1 AA *(inferred)*; full RTL; keyboard-operable; respects reduced motion.
