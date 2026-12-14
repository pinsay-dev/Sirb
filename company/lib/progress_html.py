"""The company progress page: render(model) -> one self-contained HTML document."""

from html import escape


_STAGE_LABELS = {
    "request": "Request",
    "spec": "Spec",
    "plan": "Planning",
    "build": "Building",
    "review": "In review",
    "finishing": "Finishing",
    "blocked": "Blocked",
    "done": "Done",
}

_STATE_LABELS = {
    "done": "done",
    "review": "in review",
    "building": "building",
    "pending": "pending",
    "blocked": "blocked",
}

_CSS = """
:root {
  --bg: #ffffff;
  --fg: #1a1a1a;
  --muted: #5c5c5c;
  --card: #f6f6f4;
  --line: #e2e2de;
  --accent: #2f6fdb;
  --ok: #1f7a3a;
  --warn: #a15c00;
  --bad: #b42318;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #141414;
    --fg: #ececec;
    --muted: #a3a3a3;
    --card: #1f1f1f;
    --line: #333;
    --accent: #6ea0ff;
    --ok: #4cc27a;
    --warn: #f0a940;
    --bad: #ff6b5e;
  }
}
body {
  margin: 0;
  background: var(--bg);
  color: var(--fg);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 16px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
main {
  max-width: 960px;
  margin: 0 auto;
  padding: 16px;
}
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px 16px;
  margin: 12px 0;
}
.card-top {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
}
.bar-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 8px 0;
}
.bar {
  height: 8px;
  background: var(--line);
  border-radius: 4px;
  overflow: hidden;
  flex: 1;
}
.bar span {
  display: block;
  background: var(--accent);
  height: 100%;
}
.stage {
  font-size: 12px;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid currentColor;
  color: var(--accent);
}
.stage-done {
  color: var(--ok);
}
.stage-blocked {
  color: var(--bad);
}
.stage-waiting {
  color: var(--warn);
}
.waiting {
  border-left: 4px solid var(--warn);
  padding-left: 12px;
}
.t-done .state {
  color: var(--ok);
}
.t-blocked .state {
  color: var(--bad);
}
.t-review .state {
  color: var(--accent);
}
.t-building .state, .t-pending .state {
  color: var(--muted);
}
.meta, .date, .copies {
  color: var(--muted);
  font-size: 14px;
}
a {
  color: var(--accent);
}
@media (max-width: 600px) {
  main {
    padding: 12px;
  }
  h1 {
    font-size: 22px;
  }
  .card {
    padding: 10px 12px;
  }
}
.tokwrap { overflow-x: auto; }
.tok { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; font-size: 14px; }
.tok th, .tok td { padding: 4px 8px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
.tok th:first-child, .tok td:first-child { text-align: left; }
.tok th { color: var(--muted); font-weight: 500; }
"""


def _tok(n):
    if n is None:
        return "–"
    for div, unit in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if n >= div:
            return "%.1f%s" % (n / div, unit)
    return str(int(n))


def _usd(x):
    if x is None:
        return "–"
    return "$%s" % format(int(round(x)), ",") if x >= 10 else "$%.2f" % x


def render(model):
    product = escape(str(model.get("product", "")), quote=True)
    generated = escape(str(model.get("generated", "")), quote=True)
    waiting_items = model.get("waiting") or []
    running_items = model.get("running") or []
    stopped_items = model.get("stopped") or []
    items = model.get("items") or []

    lines = []
    lines.append("<!doctype html>")
    lines.append('<html lang="en">')
    lines.append("<head>")
    lines.append('<meta charset="utf-8">')
    lines.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    lines.append('<meta http-equiv="refresh" content="30">')
    lines.append(f"<title>{product} progress</title>")
    lines.append('<meta name="color-scheme" content="light dark">')
    lines.append("<style>")
    lines.append(_CSS.strip())
    lines.append("</style>")
    lines.append("</head>")
    lines.append("<body>")
    lines.append("<main>")

    # Header
    lines.append("<header>")
    lines.append(f"<h1>{product} progress</h1>")
    lines.append(f'<p class="meta">Updated {generated} · refreshes every 30 s</p>')
    lines.append("</header>")

    # Waiting for CEO
    if waiting_items:
        lines.append('<section class="waiting">')
        lines.append(f"<h2>Waiting for CEO ({len(waiting_items)})</h2>")
        lines.append("<ul>")
        for item in waiting_items:
            text_esc = escape(str(item.get("text", "")), quote=True)
            href = item.get("href")
            if href:
                href_esc = escape(str(href), quote=True)
                lines.append(f'<li><a href="{href_esc}">{text_esc}</a></li>')
            else:
                lines.append(f"<li>{text_esc}</li>")
        lines.append("</ul>")
        lines.append("</section>")

    # Running now
    if running_items:
        lines.append("<section>")
        lines.append(f"<h2>Running now ({len(running_items)})</h2>")
        lines.append("<ul>")
        for item in running_items:
            role = escape(str(item.get("role", "")), quote=True)
            task_val = item.get("task")
            task_str = f" {escape(str(task_val), quote=True)}" if task_val else ""
            slug = str(item.get("slug", ""))
            folder_name = escape(slug[11:] if len(slug) > 11 else slug, quote=True)
            seat = escape(str(item.get("seat", "")), quote=True)
            minutes = escape(str(item.get("minutes", "")), quote=True)
            lines.append(f"<li><b>{role}</b>{task_str} · {folder_name} · {seat} · {minutes} min</li>")
        lines.append("</ul>")
        lines.append("</section>")

    # Stopped without an exit row (their process is gone; `company runs reconcile` closes them)
    if stopped_items:
        lines.append("<section>")
        lines.append(f"<h2>Stopped, no exit recorded ({len(stopped_items)})</h2>")
        lines.append("<ul>")
        for item in stopped_items:
            role = escape(str(item.get("role", "")), quote=True)
            task_val = item.get("task")
            task_str = f" {escape(str(task_val), quote=True)}" if task_val else ""
            slug = str(item.get("slug", ""))
            folder_name = escape(slug[11:] if len(slug) > 11 else slug, quote=True)
            seat = escape(str(item.get("seat", "")), quote=True)
            since = escape(str(item.get("since", "")), quote=True)
            lines.append(f"<li><b>{role}</b>{task_str} · {folder_name} · {seat} · started {since}, process gone</li>")
        lines.append("</ul>")
        lines.append("<p>The log closes them with <code>company runs reconcile</code> (also nightly).</p>")
        lines.append("</section>")

    # Active work
    active_items = [it for it in items if not it.get("finished", False)]
    lines.append("<section>")
    lines.append(f"<h2>Active work ({len(active_items)})</h2>")
    if not active_items:
        lines.append("<p>No active work.</p>")
    else:
        for it in active_items:
            lines.append('<article class="card">')
            name = escape(str(it.get("name", "")), quote=True)
            date = escape(str(it.get("date", "")), quote=True)
            stage_key = str(it.get("stage", ""))
            stage_class = escape(stage_key, quote=True)
            stage_label = escape(_STAGE_LABELS.get(stage_key, stage_key), quote=True)
            is_waiting = bool(it.get("waiting", False))

            # Top row
            top_parts = [
                f"<h3>{name}</h3>",
                f'<span class="date">{date}</span>',
                f'<span class="stage stage-{stage_class}">{stage_label}</span>',
            ]
            if is_waiting:
                top_parts.append('<span class="stage stage-waiting">Waiting for CEO</span>')
            lines.append(f'<div class="card-top">{"".join(top_parts)}</div>')

            # Progress bar
            raw_percent = it.get("percent", 0)
            try:
                p = int(raw_percent)
            except (ValueError, TypeError):
                p = 0
            p = max(0, min(100, p))

            lines.append('<div class="bar-row">')
            lines.append(
                f'<div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" '
                f'aria-valuenow="{p}" aria-label="{name} {p}%"><span style="width:{p}%"></span></div>'
            )
            lines.append(f'<span class="pct">{p}%</span>')
            lines.append("</div>")

            # Counts line
            counts = it.get("counts") or {}
            total = counts.get("total", 0)
            if total > 0:
                done_c = counts.get("done", 0)
                review_c = counts.get("review", 0)
                bld_c = counts.get("building", 0)
                pend_c = counts.get("pending", 0)
                blk_c = counts.get("blocked", 0)
                counts_text = (
                    f"{done_c} done · {review_c} in review · {bld_c} building · {pend_c} pending"
                )
                if blk_c > 0:
                    counts_text += f" · {blk_c} blocked"
                counts_text += f" (of {total})"
                lines.append(f"<p>{counts_text}</p>")
            else:
                lines.append("<p>No tasks yet</p>")

            # Now: line per item running entry
            it_running = it.get("running") or []
            for r_entry in it_running:
                r_role = escape(str(r_entry.get("role", "")), quote=True)
                r_seat = escape(str(r_entry.get("seat", "")), quote=True)
                r_min = escape(str(r_entry.get("minutes", "")), quote=True)
                r_task_val = r_entry.get("task")
                if r_task_val:
                    r_task = escape(str(r_task_val), quote=True)
                    lines.append(f"<p>Now: {r_role} on {r_task} · {r_seat} · {r_min} min</p>")
                else:
                    lines.append(f"<p>Now: {r_role} · {r_seat} · {r_min} min</p>")

            # Next: line
            next_val = it.get("next")
            if next_val:
                next_esc = escape(str(next_val), quote=True)
                lines.append(f"<p>Next: {next_esc}</p>")

            # Tasks details
            tasks = it.get("tasks") or []
            if tasks:
                lines.append('<details><summary>Tasks</summary><ul class="tasks">')
                for t in tasks:
                    t_id = escape(str(t.get("id", "")), quote=True)
                    t_title = escape(str(t.get("title", "")), quote=True)
                    t_state = str(t.get("state", ""))
                    t_state_cls = escape(t_state, quote=True)
                    t_state_lbl = escape(_STATE_LABELS.get(t_state, t_state), quote=True)
                    t_note = t.get("note", "")
                    note_str = ""
                    if t_note:
                        note_str = f" · {escape(str(t_note), quote=True)}"
                    lines.append(
                        f'<li class="t t-{t_state_cls}"><code>{t_id}</code> {t_title} '
                        f'<span class="state">{t_state_lbl}</span>{note_str}</li>'
                    )
                lines.append("</ul></details>")

            # Links line
            item_links = it.get("links") or {}
            link_tags = []
            if item_links.get("request"):
                link_tags.append(f'<a href="{escape(str(item_links["request"]), quote=True)}">REQUEST</a>')
            if item_links.get("spec"):
                link_tags.append(f'<a href="{escape(str(item_links["spec"]), quote=True)}">SPEC</a>')
            if item_links.get("plan"):
                link_tags.append(f'<a href="{escape(str(item_links["plan"]), quote=True)}">PLAN</a>')

            if link_tags:
                lines.append(f'<p>{" · ".join(link_tags)}</p>')

            # Copies
            copies = it.get("copies") or []
            if len(copies) > 1:
                copies_str = escape(", ".join(str(c) for c in copies), quote=True)
                lines.append(f'<p class="copies">In: {copies_str}</p>')

            lines.append("</article>")
    lines.append("</section>")

    # Tokens by role (the token ledger; `company usage --by-role` has the full tables)
    tokens = model.get("tokens") or {}
    if tokens.get("runs"):
        lines.append("<section>")
        lines.append("<h2>Tokens by role</h2>")
        lines.append('<p class="meta">Since %s · %d runs (%d estimated, %d without token data) · %s API-equivalent</p>' % (
            escape(str(tokens.get("since") or "–"), quote=True), tokens["runs"], tokens.get("estimated", 0),
            tokens.get("unknown", 0), _usd(tokens.get("usd"))))
        lines.append('<div class="tokwrap"><table class="tok"><thead><tr><th>Role</th><th>Runs</th><th>Avg tokens / run</th>'
                     '<th>Avg cost / run</th><th>Cost</th><th>Share</th></tr></thead><tbody>')
        for r in tokens.get("roles") or []:
            est = "~" if r.get("estimated") else ""
            lines.append("<tr><td>%s</td><td>%d</td><td>%s%s</td><td>%s%s</td><td>%s</td><td>%d%%</td></tr>" % (
                escape(str(r.get("role", "")), quote=True), r.get("runs", 0), est, _tok(r.get("avg_tokens")), est,
                _usd(r.get("avg_usd")), _usd(r.get("usd")), round((r.get("share") or 0) * 100)))
        lines.append("</tbody></table></div>")
        lines.append('<p class="meta">~ includes estimates from past session logs · details: '
                     '<code>company usage --by-role</code></p>')
        lines.append("</section>")

    # Finished section
    finished_items = [it for it in items if it.get("finished", False)]
    if finished_items:
        lines.append("<section>")
        lines.append(f"<details><summary>Finished ({len(finished_items)})</summary><ul>")
        for f_it in finished_items:
            f_name = escape(str(f_it.get("name", "")), quote=True)
            f_date = escape(str(f_it.get("date", "")), quote=True)
            f_counts = f_it.get("counts") or {}
            f_total = f_counts.get("total", 0)
            f_links = f_it.get("links") or {}
            target_link = f_links.get("plan") or f_links.get("request")
            link_part = ""
            if target_link:
                link_part = f' · <a href="{escape(str(target_link), quote=True)}">files</a>'
            lines.append(f"<li><b>{f_name}</b> {f_date} · {f_total} tasks{link_part}</li>")
        lines.append("</ul></details>")
        lines.append("</section>")

    lines.append("</main>")
    lines.append("</body>")
    lines.append("</html>")

    return "\n".join(lines) + "\n"
