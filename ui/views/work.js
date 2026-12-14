// Work (v2 only, PLAN decision 15): every item of the company's state in five views: Waiting for you · In progress ·
// Blocked · Backlog · Done, with counts. Rows show title, kind, status, owner, age, the machine when it is not this
// one, "imported — still needed?", quiet items and the watcher's suggestions (Confirm / Dismiss). Backlog: add an
// idea at the top, Move up / Move down (buttons, keyboard; no drag), Drop, Send to pm. Waiting: Answer, and Keep /
// Drop on stale decisions. Re-reads on ctx.onChange (the live stream) and every 60 s as a fallback.
import { html, render, $, on } from "../lib/html.js";
import { has, fmtNumber, fmtAgo } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { roleBadge, pill, section, emptyState, errorState, busy } from "../lib/components.js";
import { inlineMd } from "../lib/text.js";
import { subtasksHtml } from "../lib/subtasks.js";

const VIEWS = ["live", "waiting", "backlog", "archive"];
const VIEW_KEY = "company.work.view";
const EVERY_MS = 60000;
const STATUS_PILL = { idea: "neutral", backlog: "neutral", spec: "info", approved: "info", planned: "info",
  in_progress: "accent", review: "accent", qa: "accent", blocked: "danger", done: "ok", dropped: "neutral",
  waiting_ceo: "warn", open: "warn" };
const TO_PM = { idea: ["idea", "backlog"], feature: ["backlog"] };   // kinds and statuses that can go to the pm

const POLL_MS = 10000;

const store = {
  get: () => { try { return localStorage.getItem(VIEW_KEY); } catch { return null; } },
  set: (v) => { try { localStorage.setItem(VIEW_KEY, v); } catch { /* private window: not kept */ } },
};

export async function view(root, ctx) {
  const { t } = ctx;
  const saved = store.get();
  const st = { view: VIEWS.includes(saved) ? saved : "live", data: null, counts: {}, open: new Set(), sub: new Map(), error: null, loading: false, cleanup: null };

  const word = (prefix, k) => (has(`${prefix}.${k}`) ? t(`${prefix}.${k}`) : k);
  const ageOf = (iso) => {
    const ms = Date.parse(iso || "");
    return Number.isFinite(ms) ? fmtAgo(Math.max(0, (Date.now() - ms) / 1000)) : "";
  };

  // A load answers for the view it was asked for: one that lands after the owner switched views is dropped.
  async function load() {
    const view = st.view;
    try {
      if (view === "live") {
        const [lv, c] = await Promise.all([ctx.get("live"), ctx.get("items?view=waiting")]);
        if (st.view !== view) return;
        st.data = { running: lv.running || [], waiting: lv.waiting || [], items: [...(lv.running || []), ...(lv.waiting || [])],
          counts: c.counts };
      } else {
        const d = await ctx.get(`items?view=${view}`);
        if (st.view !== view) return;
        st.data = d;
      }
      st.error = null;
    } catch (e) {
      if (st.view === view) st.error = e;
    }
  }

  function where(it) {
    if (!it.machine_name) return "";
    return html`<span class="work-row__where">${t("work.from_machine", { machine: it.machine_name })}${it.synced_s != null
      ? html` · ${t("work.synced", { ago: fmtAgo(it.synced_s) })}` : ""}</span>`;
  }

  function flags(it) {
    const out = [];
    if (it.stale) out.push(html`<span class="work-flag work-flag--warn">${icon("alert")}${t("work.stale")}</span>`);
    if (it.imported && !it.stale) out.push(html`<span class="work-flag">${t("work.imported")}</span>`);
    if (it.quiet_days) out.push(html`<span class="work-flag work-flag--warn">${t("work.quiet", { n: fmtNumber(it.quiet_days) })}</span>`);
    return out;
  }

  function suggestion(it) {
    const s = it.suggestion;
    if (!s || !s.status) return "";
    return html`<div class="work-sug" role="group" aria-label="${t("work.suggestion")}">
      ${icon("wand")}<span class="work-sug__text">${t("work.suggest", { status: word("item.status", s.status) })}
        ${s.reason ? html`<span class="muted" lang="en" dir="auto">${s.reason}</span>` : ""}</span>
      <span class="work-sug__actions">
        <button type="button" class="btn btn--secondary btn--sm" data-confirm="${it.id}" data-status="${s.status}">${icon("check")}${t("work.confirm")}</button>
        <button type="button" class="btn btn--quiet btn--sm" data-dismiss="${it.id}">${t("work.dismiss")}</button>
      </span>
    </div>`;
  }

  function actions(it, i, rows) {
    if (it.kind === "decision") {
      return html`${it.stale ? html`<button type="button" class="btn btn--secondary btn--sm" data-keep="${it.id}">${t("work.keep")}</button>` : ""}
        <button type="button" class="btn btn--quiet btn--sm" data-drop-d="${it.id}">${icon("trash")}${t("work.drop")}</button>
        <button type="button" class="btn btn--primary btn--sm" data-answer="${it.id}">${t("waiting.answer")}</button>`;
    }
    if (st.view === "backlog") {
      const label = it.title;
      return html`<button type="button" class="btn btn--quiet btn--icon btn--sm" data-move="${it.id}" data-dir="-1"${i === 0 ? html` disabled` : ""}
          aria-label="${t("work.up", { title: label })}" title="${t("work.up_short")}">${icon("up")}</button>
        <button type="button" class="btn btn--quiet btn--icon btn--sm" data-move="${it.id}" data-dir="1"${i === rows.length - 1 ? html` disabled` : ""}
          aria-label="${t("work.down", { title: label })}" title="${t("work.down_short")}">${icon("down")}</button>
        ${(TO_PM[it.kind] || []).includes(it.status) ? html`<button type="button" class="btn btn--secondary btn--sm" data-to-pm="${it.id}" title="${t("work.to_pm_hint")}">${t("work.to_pm")}</button>
          <button type="button" class="btn btn--quiet btn--sm" data-to-pm-skip="${it.id}">${t("work.to_pm_skip")}</button>` : ""}
        ${closeBtn(it)}`;
    }
    return closeBtn(it);
  }

  const closeBtn = (it) => (it.status === "done" || it.status === "dropped" ? ""
    : html`<button type="button" class="btn btn--quiet btn--sm" data-drop="${it.id}">${icon("trash")}${t("work.close")}</button>`);

  function expander(it) {
    if (it.kind === "decision") return "";
    const open = st.open.has(it.id);
    const n = it.tasks?.total;
    return html`<button type="button" class="btn btn--quiet btn--sm" data-expand="${it.id}" aria-expanded="${String(open)}" aria-controls="sub-${it.id}">${t("work.tasks")}${n != null ? html` <span class="num">${fmtNumber(n)}</span>` : ""}</button>`;
  }

  function row(it, i, rows) {
    const owner = it.kind === "decision" ? it.from : it.owner;
    const since = it.kind === "decision" ? it.created : it.status_since;
    const acts = actions(it, i, rows);
    const exp = expander(it);
    return html`<li class="work-row" data-id="${it.id}">
      <div class="work-row__main">
        <p class="work-row__title" lang="en" dir="auto">${inlineMd(it.title)}</p>
        <div class="work-row__meta">
          ${pill(word("item.kind", it.kind === "decision" ? `decision_${it.dkind || "other"}` : it.kind), "neutral")}
          ${pill(word("item.status", it.status), STATUS_PILL[it.status] || "neutral")}
          ${owner ? roleBadge({ role: owner, compact: true }) : ""}
          ${(it.roles || []).map((r) => roleBadge({ role: r.role, seat: r.model, status: "running", compact: true }))}
          ${it.waiting ? pill(t("live.waiting_you", { n: fmtNumber(it.waiting) }), "warn") : ""}
          ${since ? html`<time class="work-row__age" datetime="${since}">${ageOf(since)}</time>` : ""}
          ${where(it)}
          ${flags(it)}
        </div>
        ${suggestion(it)}
      </div>
      ${acts || exp ? html`<div class="work-row__actions">${exp}${acts}</div>` : ""}
      ${exp ? html`<div class="work-row__sub" id="sub-${it.id}"${st.open.has(it.id) ? "" : html` hidden`}>${st.open.has(it.id) && st.sub.has(it.id) ? subtasksHtml(st.sub.get(it.id)) : ""}</div>` : ""}
    </li>`;
  }

  function addBox() {
    return html`<form class="work-add" data-add>
      <label class="sr-only" for="work-idea">${t("idea.label")}</label>
      <input class="input" id="work-idea" name="idea" maxlength="2000" autocomplete="off" placeholder="${t("idea.placeholder")}">
      <button type="submit" class="btn btn--primary">${icon("plus")}${t("idea.add")}</button>
    </form>`;
  }

  function paint() {
    if (!ctx.live()) return;
    const d = st.data;
    if (!d) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    const keep = document.activeElement && root.contains(document.activeElement) ? document.activeElement : null;
    const keepSel = keep?.dataset?.view ? `[data-view="${keep.dataset.view}"]`
      : keep?.dataset?.move ? `[data-move="${keep.dataset.move}"][data-dir="${keep.dataset.dir}"]`
        : keep?.id === "work-idea" ? "#work-idea" : null;
    const draft = $("#work-idea", root)?.value || "";
    const counts = d.counts || {};
    const seg = html`<div class="seg work-seg" role="group" aria-label="${t("work.views")}">${VIEWS.map((v) =>
      html`<button type="button" class="seg__btn" data-view="${v}" aria-pressed="${String(st.view === v)}">${t(`work.view.${v}`)} <span class="seg__n num">${fmtNumber(counts[v] || 0)}</span></button>`)}</div>`;
    const tools = html`<div class="work-tools">${seg}
      <button type="button" class="btn btn--secondary btn--sm" data-cleanup${st.cleanup?.running ? html` disabled` : ""}>${icon("wand")}${t("work.cleanup")}</button>
      ${counts.suggested > 0 ? html`<button type="button" class="btn btn--primary btn--sm" data-approve-all>${t("work.approve_all", { n: fmtNumber(counts.suggested) })}</button>` : ""}</div>`;
    const rows = (st.view === "archive" ? sortArchive(d.items || []) : d.items || []);
    const listOf = (xs) => html`<ul class="work-list">${xs.map((it, i) => row(it, i, xs))}</ul>`;
    const group = (title, xs) => (xs?.length ? html`<h3 class="work-group">${title}</h3>${listOf(xs)}` : "");
    const list = !rows.length ? emptyState(t(`work.empty.${st.view}`))
      : st.view === "live" ? html`${group(t("work.running"), d.running)}${group(t("work.waiting_you"), d.waiting)}`
        : listOf(rows);
    const note = st.cleanup?.running ? html`<p class="work-cleanup" role="status">${t("work.cleanup_running", { n: fmtNumber(st.cleanup.count) })}</p>` : "";
    render(root, section(t(`work.view.${st.view}`), html`${note}${st.view === "backlog" ? addBox() : ""}${list}`, tools, "sec-work"));
    const box = $("#work-idea", root);
    if (box) box.value = draft;
    if (keepSel) {
      const el = $(keepSel, root);
      if (el && !el.disabled) el.focus();
    }
  }

  // Archive: items with a suggestion first, then newest first (the order the server gave stays within each group).
  const sortArchive = (xs) => [...xs.keys()].sort((a, b) => (xs[b].suggestion ? 1 : 0) - (xs[a].suggestion ? 1 : 0) || a - b).map((i) => xs[i]);

  let poll = null;
  let gone = false;
  function stopPoll() { if (poll) { clearInterval(poll); poll = null; } }
  async function checkCleanup(announce) {
    let job = null;
    try { job = (await ctx.get("items/cleanup")).job; } catch { return; }
    if (gone) return;
    const was = st.cleanup?.running;
    st.cleanup = job;
    if (job?.running) {
      if (!poll) poll = setInterval(() => { if (!document.hidden) checkCleanup(true); }, POLL_MS);
      paint();
      return;
    }
    stopPoll();
    if (was && announce) {
      ctx.toast(job?.exit === 0 ? t("work.cleanup_done", { n: fmtNumber(job.suggested) }) : t("work.cleanup_failed"),
        job?.exit === 0 ? {} : { kind: "error" });
      await reload();
    } else paint();
  }

  // a refresh: the shown sub-tasks are stale: drop the cache, re-read each open row (they stay open)
  function refreshSub() {
    [...st.sub.keys()].forEach((id) => { if (!st.open.has(id)) st.sub.delete(id); }); // open rows keep showing until the fresh read lands
    [...st.open].forEach(async (id) => {
      try { st.sub.set(id, (await ctx.get(`items/${id}`)).children || []); paint(); } catch { /* the row keeps its old look; the next refresh retries */ }
    });
  }

  async function reload() {
    await load();
    refreshSub();
    paint();
  }

  async function act(btn, fn, okKey) {
    busy(btn, true);
    try {
      await fn();
      if (okKey) ctx.toast(t(okKey));
      await reload();
    } catch (e) {
      busy(btn, false);
      ctx.toast(t("error.action", { message: e.message }), { kind: "error" });
    }
  }

  function move(id, dir) {
    const rows = st.data?.items || [];
    const i = rows.findIndex((r) => r.id === id);
    if (i < 0) return null;
    // Up: in front of the one above. Down: in front of the one two below, or last.
    const before = dir < 0 ? rows[i - 1]?.id : (rows[i + 2]?.id ?? null);
    if (dir < 0 && !before) return null;
    return ctx.post(`items/${id}/move`, { before });
  }

  function openAnswer(it) {
    ctx.openDialog({
      title: t("answer.title"),
      body: html`<p class="dlg-quote" lang="en" dir="auto">${inlineMd(it.title)}</p>
        <label class="field"><span class="field__label">${t("answer.label")}</span>
          <textarea class="input" id="work-answer" rows="5" maxlength="2000" autofocus></textarea></label>`,
      actions: [
        { label: t("action.cancel") },
        { label: t("answer.send"), kind: "primary", run: async (dlg) => {
          const text = $("#work-answer", dlg).value.trim();
          if (!text) throw new Error(t("answer.empty"));
          await ctx.post(`decisions/${it.id}/answer`, { text });
          ctx.toast(t("work.answered"));
          await reload();
        } },
      ],
    });
  }

  async function expand(id) {
    if (st.open.has(id)) st.open.delete(id);
    else {
      st.open.add(id);
      {
        try { st.sub.set(id, (await ctx.get(`items/${id}`)).children || []); } catch (e) { st.open.delete(id); ctx.toast(t("error.action", { message: e.message }), { kind: "error" }); }
      }
    }
    paint();
    $(`[data-expand="${id}"]`, root)?.focus();
  }

  const find = (id) => (st.data?.items || []).find((r) => r.id === id);
  const offs = [
    on(root, "click", "[data-view]", (e, b) => { st.view = b.dataset.view; store.set(st.view); reload(); }),
    on(root, "click", "[data-retry]", reload),
    on(root, "click", "[data-cleanup]", (e, b) => {
      ctx.openDialog({
        title: t("work.cleanup"),
        body: html`<p>${t("work.cleanup_confirm")}</p>`,
        actions: [
          { label: t("action.cancel") },
          { label: t("work.cleanup"), kind: "primary", run: async () => {
            const r = await ctx.post("items/cleanup", {});
            if (!r.count && r.count === 0) { ctx.toast(t("work.cleanup_none")); return; }
            st.cleanup = r;
            await checkCleanup(true);
          } },
        ],
      });
    }),
    on(root, "click", "[data-approve-all]", async (e, b) => {
      let items = [];
      try { items = (await ctx.get("items/suggestions")).items; } catch { /* the count still shows */ }
      const n = st.data?.counts?.suggested ?? items.length;
      ctx.openDialog({
        title: t("work.approve_all", { n: fmtNumber(n) }),
        body: html`<p>${t("work.approve_all_confirm", { n: fmtNumber(n) })}</p>
          <ul class="work-approve-list">${items.slice(0, 20).map((i) => html`<li><span lang="en" dir="auto">${inlineMd(i.title)}</span> → ${word("item.status", i.suggestion.status)}</li>`)}</ul>`,
        actions: [
          { label: t("action.cancel") },
          { label: t("work.approve_all", { n: fmtNumber(n) }), kind: "primary", run: async () => {
            const r = await ctx.post("items/suggestions/approve", {});
            ctx.toast(t("work.approve_all_done", { n: fmtNumber(r.approved.length) }));
            await reload();
          } },
        ],
      });
    }),
    on(root, "submit", "[data-add]", (e, f) => {
      e.preventDefault();
      const input = $("#work-idea", f);
      const text = input.value.trim();
      if (!text) { input.focus(); return; }
      act($('button[type="submit"]', f), async () => { await ctx.post("ideas", { text }); input.value = ""; }, "idea.added");
    }),
    on(root, "click", "[data-move]", (e, b) => act(b, () => move(b.dataset.move, Number(b.dataset.dir)))),
    on(root, "click", "[data-expand]", (e, b) => expand(b.dataset.expand)),
    on(root, "click", "[data-drop]", (e, b) => {
      const it = find(b.dataset.drop);
      ctx.openDialog({
        title: t("work.close"),
        body: html`<p lang="en" dir="auto">${t("work.close_confirm", { title: it?.title || b.dataset.drop })}</p>`,
        actions: [
          { label: t("action.cancel") },
          { label: t("work.close"), kind: "primary", run: async () => {
            await ctx.post(`items/${b.dataset.drop}/status`, { status: "dropped", note: "closed by owner" });
            ctx.toast(t("work.dropped"));
            await reload();
          } },
        ],
      });
    }),
    on(root, "click", "[data-to-pm]", (e, b) => act(b, () => ctx.post(`items/${b.dataset.toPm}/to-pm`, { questions: true }), "work.sent_pm_q")),
    on(root, "click", "[data-to-pm-skip]", (e, b) => act(b, () => ctx.post(`items/${b.dataset.toPmSkip}/to-pm`, { questions: false }), "work.sent_pm")),
    on(root, "click", "[data-confirm]", (e, b) => act(b, () => ctx.post(`items/${b.dataset.confirm}/status`, { status: b.dataset.status }), "work.confirmed")),
    on(root, "click", "[data-dismiss]", (e, b) => act(b, () => ctx.post(`items/${b.dataset.dismiss}/dismiss`))),
    on(root, "click", "[data-keep]", (e, b) => act(b, () => ctx.post(`decisions/${b.dataset.keep}/keep`), "work.kept")),
    on(root, "click", "[data-drop-d]", (e, b) => act(b, () => ctx.post(`decisions/${b.dataset.dropD}/drop`), "work.dropped")),
    on(root, "click", "[data-answer]", (e, b) => { const it = find(b.dataset.answer); if (it) openAnswer(it); }),
  ];

  await reload();
  checkCleanup(false);
  ctx.onChange(() => { if (!document.querySelector("dialog[open]")) reload(); });
  const timer = setInterval(() => { if (!document.hidden && !document.querySelector("dialog[open]")) reload(); }, EVERY_MS);
  return () => { gone = true; stopPoll(); clearInterval(timer); offs.forEach((f) => f()); };
}
