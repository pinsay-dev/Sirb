# DESIGN: the Sirb console

> Lead, 2026-11-18, impeccable new-work (seed:61af4a004e3f201e, mode **Operate**, code-led). Headless run: the decision
> round could not be shown to the CEO, so the assigned direction was taken unattended. The CEO may re-roll later.
> Product truth: [PRODUCT.md](PRODUCT.md). Scope: everything under `ui/`.

## Direction: "the staff directory"

The world is a company's own identity program: the staff directory and its ID badges, where every person carries a
department colour band, a name, a job and a punched status. The console is the CEO's directory of an AI company.
The world lends **type, palette, density and one signature move** only. Navigation, layout and controls are the
standard ones for a web app (side rail, header, tabs, tables, dialogs, selects).

**Signature move: the role badge.** Every place a role appears (roster, seat matrix rows, the live floor's info card
and task cards, runs table, waiting cards) it is the same badge: a 4px department colour band on the block-start edge,
the role name, its seat model in mono, and a punched status dot.

**Centrepiece: "Your company"** (on screen "Your company" / "شركتك"; "the live floor" in code and docs:
`ui/views/floor.js`, its symbols, reporting lines and layout in `ui/lib/holo.js`, iso-glow look via `ui/lib/iso.js` +
`ui/styles/iso.css` + `ui/styles/floor.css`). The company as an org chart of hologram projectors: each agent is a round
pad on the floor (you at the back, orchestrator and pm, the lead in the middle, the crew in one row; core roles always,
vacant ones dashed; hired optional roles smaller in a quiet back row; the agency crew in its own zone when the module
is on, lit from the agency's own live runs for this product's client like any working agent: one ring per running
task, its cards in the side panel with the task's heading, the agency brief, started and model; an agency role
without a pad shows on the crew pad nearest its work; the agency is a separate company, so a crew line ends at media,
the contracted seat, even while media is idle, and a talk between the crew and you is drawn to media; the agency's
work is media's work, so while any crew role runs media is lit too, holds those cards, and its line goes to whoever
asked for the brief (its `From:`: you for the owner, a company role, or a hand-off's from-role), the org-chart line
only when that is unknown). An idle agent is a dark pad with its role's symbol as a faint outline, quiet (low opacity), never brighter than
a working one; a working agent raises a light cone with its symbol glowing and gently swaying in it, and one ring per
running task stacked under the symbol (more than 5: 5 rings and "+N"; stalled: warning, slow flicker; lost: danger;
followed: thickest and brightest). Lit lines join working agents to their nearest working manager only; a hand-off,
ask or answer is an arc of light from sender to receiver while it happens (a hand-off's ring travels along it); both
ends glow like working agents for the arc's life and fade with it (an open ask about running work keeps both lit until
answered), and its words come as a toast, never on the floor. Hairline drawing; **one accent only, on what is live** (`--accent`, the
running colour; department hues stay on the badges, never in the drawing); dark theme glows, light theme has no glow
or halo. Live shows the running tasks; How it works plays the flows step by step. **Full view** (`#/command?full` for
a TV, the Full view button, or F): the floor fills the window with no scrolling anywhere, a top bar (Wall | Inspect,
Follow a task…, Tasks · N, true full screen) and the task panel at the inline end, closed by default. Wall spotlights
each busy agent in turn and dims nobody; Inspect shows one agent's tasks; Follow dims all but one task and shows its
trail (who handed it on, where it is now, what is next).

Raises from the weighed challengers (all declined against this direction; their discipline kept):
- *From the character catalogue:* the roster is finite and reflows in whole cards; vacant roles print hollow, archived
  (fired) roles print greyscale. Nothing is hidden.
- *From the ticket wallet:* states stamp, nothing disappears: a fired role moves to Archive, a stopped run reads
  "stopped", an answered question stays visible as answered.
- *From the tabbed manual:* one hue per department at full strength, used consistently in the rail, badges and map.
- *From the monochrome product page:* every recommendation sits next to its proof (the rule and the data it used).
- *From the timetable:* a tight fixed type scale; rank by weight and case, not by size jumps.

## Departments (role → hue)

| Department | Roles | Token |
|---|---|---|
| CEO | the owner | `--dept-ceo` (ink) |
| Plan | pm, lead, db-architect, designer, backend-lead, frontend-lead | `--dept-plan` (ultramarine) |
| Build | builder, scout, runner | `--dept-build` (teal) |
| Check | reviewer, qa, security | `--dept-check` (violet) |
| Ship | devops, docs, media, growth | `--dept-ship` (terracotta) |

Department hues mark identity only. State colours (success, warning, danger, info) are separate and mean state only.

## Tokens (`ui/styles/tokens.css`, OKLCH; dark values under `[data-theme="dark"]`)

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `oklch(0.985 0.004 85)` | `oklch(0.17 0.012 260)` | page ground (warm paper / deep ink) |
| `--surface` | `oklch(1 0 0)` | `oklch(0.21 0.014 260)` | cards, tables |
| `--surface-2` | `oklch(0.96 0.006 85)` | `oklch(0.25 0.016 260)` | table heads, inputs, hover rows |
| `--rail` | `oklch(0.27 0.05 265)` | `oklch(0.13 0.02 265)` | side rail (committed navy, both themes) |
| `--rail-fg` | `oklch(0.93 0.01 265)` | `oklch(0.88 0.01 265)` | rail text |
| `--fg` | `oklch(0.22 0.015 260)` | `oklch(0.94 0.006 85)` | text |
| `--fg-muted` | `oklch(0.47 0.015 260)` | `oklch(0.72 0.01 260)` | secondary text (≥4.5:1 on `--surface`) |
| `--line` | `oklch(0.89 0.008 85)` | `oklch(0.32 0.016 260)` | hairlines, borders |
| `--accent` | `oklch(0.50 0.17 265)` | `oklch(0.70 0.14 265)` | primary action, focus, selection |
| `--accent-fg` | `oklch(0.99 0 0)` | `oklch(0.15 0.02 265)` | text on accent |
| `--dept-ceo` | `oklch(0.25 0.02 260)` | `oklch(0.90 0.01 85)` | |
| `--dept-plan` | `oklch(0.50 0.17 265)` | `oklch(0.70 0.14 265)` | |
| `--dept-build` | `oklch(0.55 0.10 190)` | `oklch(0.74 0.10 190)` | |
| `--dept-check` | `oklch(0.50 0.16 305)` | `oklch(0.72 0.13 305)` | |
| `--dept-ship` | `oklch(0.58 0.14 40)` | `oklch(0.74 0.12 40)` | |
| `--ok` | `oklch(0.55 0.13 150)` | `oklch(0.75 0.13 150)` | success |
| `--warn` | `oklch(0.66 0.14 75)` | `oklch(0.80 0.13 80)` | warning (amber) |
| `--danger` | `oklch(0.55 0.19 27)` | `oklch(0.70 0.17 27)` | error, violation |
| `--info` | `oklch(0.55 0.11 235)` | `oklch(0.74 0.10 235)` | info |

Each state colour (and `--accent`) also has a `-soft` background: the same hue at `l 0.96 c 0.03` (light) /
`l 0.28 c 0.04` (dark), and an `-ink` text colour for text on that background (≥ 4.5:1; values in `tokens.css`).
The theme follows `prefers-color-scheme` until the user picks one (stored in `localStorage["company.theme"]`).

**Type.** One family, the system UI sans: `--font: system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans",
"Noto Sans Arabic", "SF Arabic", Tahoma, sans-serif`; mono for model ids, paths, task ids: `--mono: ui-monospace,
"SF Mono", Menlo, Consolas, monospace`. Fixed rem scale (ratio 1.2): `--t-xs 0.75rem`, `--t-sm 0.8125rem`,
`--t-base 0.875rem` (body), `--t-md 1rem`, `--t-lg 1.1875rem`, `--t-xl 1.4375rem`, `--t-2xl 1.75rem` (page title only).
Weights 400 / 550 / 650. **Arabic** (`:root[lang="ar"]`): `--font: var(--font-ar)` = `"Thmanyah Sans", "Noto Sans
Arabic", "SF Arabic", Tahoma, system-ui, sans-serif`, weights 400 / 500 / 700 (the ones both Arabic fonts have), in
every view, dialog, input and textarea (`font: inherit`). Order: **Thmanyah Sans** when this machine turned it on from
the owner's own copy (`company fonts arabic <woff2 folder>`: the server renders `/app/fonts.css` and serves the five
files from that folder, 127.0.0.1 only; machine state, so every product's console on the machine) or has it installed;
its license forbids redistribution: no Thmanyah file, and no `url()` to one, is ever committed. Else **Noto Sans
Arabic**, shipped in the kit (`ui/assets/noto-sans-arabic/`: static 400 / 500 / 700 woff2, Arabic range, with its SIL
OFL 1.1 `OFL.txt`) and declared with `@font-face` in `tokens.css`, served by the console itself (no CDN, offline), so
the Arabic console looks the same on any machine with nothing installed. Else the system fallback. Line height 1.5 body, 1.25 headings. Numbers `font-variant-numeric: tabular-nums`. Labels in
sentence case; small caps-style labels use `--t-xs`, weight 650, letter-spacing 0.04em (Latin only; none in Arabic).

**Space.** 4px base: `--s1 4px --s2 8px --s3 12px --s4 16px --s5 24px --s6 32px --s7 48px`. Radius: `--r-sm 6px`
(controls), `--r-md 10px` (cards, dialogs), `--r-badge 8px`. Shadows only on dialogs and popovers:
`--shadow-pop: 0 8px 24px oklch(0.2 0.02 260 / 0.18)`.

**Motion.** 160 ms `cubic-bezier(.2,.7,.2,1)` for state changes; on the live floor the light flowing along the lines,
the sway of a working symbol, a quiet ring's flicker and the arcs of hand-offs and questions are the only continuous
or travelling motion. `prefers-reduced-motion: reduce` turns every transition to 0 ms, stops the flow, sway, flicker
and travel, and does not autoplay (states are still shown; stepping still works).

## Layout

- **Shell:** side rail at the inline start (240px; collapses to a top bar with a menu button under 900px), with the
  product mark ("Sirb" / "سرب" + product name), the nav (Command center, Team, Providers, Seats, Runs, Usage, Settings;
  Agency only when the module is on), each item an icon + label, current item = accent bar on the inline start + bold.
- **Header** (in the content column): page title, then at the inline end: quick status pill (`All quiet` / `2 running`
  / `Quota alert`), language switch (English / العربية), theme switch (System / Light / Dark).
- **Content:** max width 1280px, padding `--s5`; sections separated by `--s6`; each section a heading row (title +
  actions at the inline end) and its body.
- **Command center order:** Waiting for CEO (cards) → Your company (the live floor) → Live work (table). With recorded
  state (`state: v2`) an **Add idea** box sits above the floor, and the nav gets **Work** after Command center.
- **Work** (v2 only): a segmented switch Waiting for you · In progress · Blocked · Backlog · Done, each with its
  count; rows = title, kind, status pill, owner role badge, age, the machine when not this one, flags (stale, imported
  — still needed?, quiet N days) and the watcher's suggestions inline (Confirm / Dismiss). Backlog: add box on top,
  Move up / Move down buttons (keyboard; no drag), Send to pm, Drop.
- **Live** (v2 only): the header shows a freshness pill (Live · Reconnecting… · Not live) and, under it, a sync banner
  only for a conflict (the files and how to resolve) or an error. Views re-read on a pushed change, never by reload.

## Components (every one has default, hover, focus-visible, active, disabled, loading, error where it applies)

- **Button:** primary (accent fill), secondary (surface + line border), quiet (text only), danger (danger fill, only for
  destructive confirmation). Height 32px, padding-inline `--s3`, `--r-sm`. Loading = inline spinner replacing the icon,
  label kept, button disabled. Focus ring: 2px `--accent` outline, 2px offset, on every interactive element.
- **Role badge** (signature): see Direction. Status dot: filled `--ok` (hired, idle), filled `--accent` with pulse
  (running), hollow dashed `--fg-muted` (vacant), `--warn` (waiting on CEO), greyscale badge (archived), dashed
  band (under contract; a dashed 4px border, not a gradient).
- **Card:** `--surface`, 1px `--line`, `--r-md`, padding `--s4`. Waiting cards add a 4px block-start band in `--warn` (the badge's band; no thick inline-start borders).
- **Table:** sticky head on `--surface-2`, rows 40px, hairline separators, sortable headers with an arrow, numeric cells
  end-aligned, ids in mono. Empty state inside the table body: one sentence saying what will appear and how.
- **Inputs:** 32px, `--surface-2` fill, 1px `--line`, focus = accent border + ring; error = danger border + message
  under it (`aria-describedby`). Secret inputs are `type=password`, `autocomplete=off`, never echoed back.
- **Select:** native `<select>` styled, options grouped with `<optgroup>` by family.
- **Dialog:** native `<dialog>` with `showModal()`, max-width 560px (wizard 720px), title, body, actions at the block end
  (primary at the inline end). Escape closes unless a write is in flight.
- **Badge / pill:** `--t-xs`, weight 650, `-soft` background of its state colour, 20px tall.
- **Toast:** bottom inline-end, 4 s, `role="status"`; errors stay until closed (`role="alert"`). The live floor's talk
  toasts are its own: who → who with both symbols and the item, at the stage's bottom inline-start (inline floor: top
  inline-start, where no pad stands), 6 s held while hovered or focused, at most 3, a close button (and Escape), a
  0.3 s fade; the region is `aria-live="polite"`; reduced motion: appear and fade, no slide; dark theme: an accent glow.
  They never cover a role: the drawing keeps out of their corner, sized for 3 two-line toasts (the viewBox grows on the
  start side or at that edge, whichever keeps the floor larger), and it moves only when the floor's size changes,
  never when a toast comes or goes. The title carries its own `lang` (an Arabic title is read as Arabic).
- **Skeleton:** `--surface-2` blocks with a 1.2 s shimmer (none under reduced motion) while a view's first fetch runs.
- **Gauge (quota):** horizontal bar, `--line` track, fill `--ok` < 80%, `--warn` 80–90%, `--danger` ≥ 90%, the % as text.
- **Bar chart (tokens):** horizontal bars, one hue per department, value labels at the bar end, no gridlines.
- **The live floor ("Your company", `ui/views/floor.js`):** one hologram projector per agent: idle = a dark pad and a
  faint symbol outline (opacity 0.42, no motion); working = a light cone, the symbol lit and swaying, one ring per
  running task under it (at most 5, then `+N`; quiet = `--warn` flicker, lost = `--danger`, followed = thickest).
  Lines only between working agents; a hand-off, ask or answer is an arc of light from sender to receiver (a ring or a
  spark travels it, at most 5 queued, none under reduced motion) and both ends lit for its life, with its words in a
  talk toast. The full view
  (`#/command?full`): Wall | Inspect, Follow a task (its card shows the trail), the tasks panel closed at start.

## Writing

Plain, short, sentence case. Name the next action ("Answer", "Approve SPEC", "Hire", "Test key"). Errors say what
happened and what to do. Never money: time, runs, tokens. Every string lives in `ui/i18n/en.json` and `ar.json`.

## RTL and Arabic

- `<html lang dir>` set from the locale (`ar` → `rtl`). CSS uses logical properties only (`margin-inline-start`,
  `inset-inline-end`, `border-inline-start`, `text-align: start`); no `left`/`right` anywhere in `ui/styles`.
- Model ids, paths, task ids, numbers with units and code are wrapped in `<bdi>` / `dir="ltr"` spans.
- Direction-bearing icons (chevrons, arrows) carry class `flip` → `[dir="rtl"] .flip { transform: scaleX(-1) }`.
- The live floor's drawing does **not** mirror in RTL (a mirrored isometric is another projection); its labels are
  centred under the pads and Arabic words use the Arabic face. Its controls, top bar, task panel (at the inline end),
  caption and info card are ordinary RTL HTML.
- Arabic text gets no letter-spacing and no uppercase transforms.

## Accessibility

WCAG 2.1 AA: text contrast ≥ 4.5:1 (≥ 3:1 for large text and UI parts) in both themes; every control keyboard-reachable
in visual order; dialogs trap focus and return it; live regions for toasts and running counts; icons that carry
meaning have a text label (visible or `aria-label`); hit targets ≥ 24×24 px.
