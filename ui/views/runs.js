// Runs: the run log (newest first), filtered by text, role and result, sortable by time, minutes and tokens;
// "Close stopped runs" records the runs that ended without an exit (company runs reconcile).
import { html, render, on } from "../lib/html.js";
import { fmtNumber, has } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { roleBadge, roleName, pill, mono, section, errorState, busy } from "../lib/components.js";

const RESULT_PILL = { ok: "ok", failed: "danger", stopped: "warn", started: "neutral" };
const SORTS = { when: (r) => r.when || "", minutes: (r) => r.minutes ?? -1, tokens: (r) => r.tokens ?? -1 };

export async function view(root, ctx) {
  const { t } = ctx;
  const st = { data: null, error: null, q: "", role: "", status: "", sort: "when", dir: -1 };

  async function load() {
    try {
      st.data = await ctx.get("runs");
      st.error = null;
    } catch (e) {
      st.error = e;
    }
  }

  function rows() {
    const q = st.q.trim().toLowerCase();
    const list = (st.data.rows || []).filter((r) => (!st.role || r.role === st.role) && (!st.status || r.status === st.status)
      && (!q || [r.role, r.family, r.model_id, r.work, r.result, r.kind].join(" ").toLowerCase().includes(q)));
    const key = SORTS[st.sort];
    return list.sort((a, b) => {
      const x = key(a);
      const y = key(b);
      return (x < y ? -1 : x > y ? 1 : 0) * st.dir;
    });
  }

  function sortHead(id, label, num) {
    const active = st.sort === id;
    const sortState = active ? (st.dir < 0 ? "descending" : "ascending") : "none";
    return html`<th scope="col" class="${num ? "num" : ""}" aria-sort="${sortState}"><button type="button" data-sort="${id}">${label}${active
      ? icon(st.dir < 0 ? "down" : "up", { cls: "sort-arrow" }) : ""}</button></th>`;
  }

  function table() {
    const list = rows();
    return html`<div class="table-wrap"><table class="table runs-table">
      <thead><tr>${sortHead("when", t("runs.when"))}<th scope="col">${t("runs.role")}</th><th scope="col">${t("runs.model")}</th><th scope="col">${t("runs.work")}</th><th scope="col">${t("runs.result")}</th>${sortHead("minutes", t("runs.minutes"), true)}${sortHead("tokens", t("runs.tokens"), true)}</tr></thead>
      <tbody>${list.length ? list.map((r) => html`<tr>
        <td class="nowrap">${mono(r.when)}</td>
        <td>${roleBadge({ role: r.role, compact: true })}</td>
        <td><span class="cell-model">${mono(r.model_id || r.family || "–")}<span class="muted">${r.tier ? t(`tier.${r.tier}`) : ""}${r.kind ? html` · ${has(`runs.kind.${r.kind}`) ? t(`runs.kind.${r.kind}`) : r.kind}` : ""}</span></span></td>
        <td class="cell-path">${r.work ? mono(r.work) : html`<span class="muted">–</span>`}</td>
        <td>${pill(t(`runs.status.${r.status}`), RESULT_PILL[r.status] || "neutral", html`title="${r.result || ""}"`)}</td>
        <td class="num">${r.minutes == null ? "–" : fmtNumber(r.minutes)}</td>
        <td class="num">${r.tokens == null ? "–" : fmtNumber(r.tokens, { notation: "compact", maximumFractionDigits: 1 })}</td>
      </tr>`) : html`<tr><td colspan="7" class="table-empty">${t(st.data.rows?.length ? "runs.none_match" : "runs.empty")}</td></tr>`}</tbody>
    </table></div>
    <p class="muted table-note">${t("runs.showing", { n: fmtNumber(list.length), total: fmtNumber(st.data.total ?? (st.data.rows || []).length) })}</p>`;
  }

  function paint(keepFocus) {
    if (!ctx.live()) return;
    if (!st.data) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    if (keepFocus) {
      render(root.querySelector("#runs-body"), table());
      return;
    }
    const open = st.data.open || {};
    const roles = [...new Set((st.data.rows || []).map((r) => r.role))].sort();
    render(root, html`
      ${open.stopped ? html`<p class="notice notice--warn">${icon("alert")}<span>${t("runs.stopped_note", { n: fmtNumber(open.stopped) })}</span>
        <button type="button" class="btn btn--secondary btn--sm" data-reconcile>${t("runs.reconcile")}</button></p>` : ""}
      ${section(t("runs.title"), html`
        <div class="filters" role="search">
          <label class="search"><span class="sr-only">${t("runs.search")}</span>${icon("search")}
            <input class="input" type="search" id="runs-q" value="${st.q}" placeholder="${t("runs.search_ph")}"></label>
          <label class="select-inline"><span class="sr-only">${t("runs.role")}</span><select id="runs-role">
            <option value="">${t("runs.all_roles")}</option>${roles.map((r) => html`<option value="${r}"${st.role === r ? html` selected` : ""}>${roleName(r)}</option>`)}</select></label>
          <label class="select-inline"><span class="sr-only">${t("runs.result")}</span><select id="runs-status">
            <option value="">${t("runs.all_results")}</option>${["ok", "failed", "stopped", "started"].map((s) => html`<option value="${s}"${st.status === s ? html` selected` : ""}>${t(`runs.status.${s}`)}</option>`)}</select></label>
          <span class="filters__live">${pill(t("runs.running_n", { n: fmtNumber(open.running || 0) }), open.running ? "accent" : "neutral")}</span>
        </div>
        <div id="runs-body">${table()}</div>`, "", "sec-runs")}`);
  }

  let typing = null;
  const offs = [
    on(root, "input", "#runs-q", (e, el) => { clearTimeout(typing); typing = setTimeout(() => { st.q = el.value; paint(true); }, 150); }),
    on(root, "change", "#runs-role", (e, el) => { st.role = el.value; paint(true); }),
    on(root, "change", "#runs-status", (e, el) => { st.status = el.value; paint(true); }),
    on(root, "click", "[data-sort]", (e, b) => {
      const id = b.dataset.sort;
      st.dir = st.sort === id ? -st.dir : -1;
      st.sort = id;
      paint(true);
      root.querySelector(`[data-sort="${id}"]`)?.focus();
    }),
    on(root, "click", "[data-reconcile]", async (e, b) => {
      busy(b, true);
      try {
        const r = await ctx.post("runs/reconcile");
        if (r.rows) st.data = r; else await load();
        ctx.toast(t("runs.reconciled", { n: fmtNumber(r.closed || 0) }));
        ctx.refreshQuick();
        paint();
      } catch (err) {
        ctx.toast(err.message, { kind: "error" });
        busy(b, false);
      }
    }),
    on(root, "click", "[data-retry]", async () => { await load(); paint(); }),
  ];
  await load();
  paint();
  ctx.autoRefresh(async () => { await load(); paint(true); });
  return () => { clearTimeout(typing); offs.forEach((f) => f()); };
}
