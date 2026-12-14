// Usage: quota gauges per family (from the nightly quota check) and tokens by role, family and work, as bars.
// Never money: tokens, runs and % of quota only.
import { html, render, on } from "../lib/html.js";
import { fmtNumber, fmtDate } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { roleName, deptOf, pill, mono, section, emptyState, errorState, gauge, busy } from "../lib/components.js";

const TOP = 10;

export async function view(root, ctx) {
  const { t } = ctx;
  const st = { data: null, error: null };

  async function load() {
    try {
      st.data = await ctx.get("usage");
      st.error = null;
    } catch (e) {
      st.error = e;
    }
  }

  const compact = (n) => fmtNumber(n || 0, { notation: "compact", maximumFractionDigits: 1 });

  function quota(q) {
    const head = html`<div class="quota__head"><strong>${mono(q.family)}</strong><span class="muted">${q.plan || ""}</span>${q.down ? pill(t("usage.down"), "danger") : ""}</div>`;
    const body = q.percent == null
      ? html`<p class="muted">${t("usage.no_quota")}</p>`
      : html`${gauge(q.percent, t("usage.used"))}${q.resets ? html`<p class="muted quota__reset">${t("usage.resets", { when: fmtDate(q.resets, { dateStyle: "medium", timeStyle: "short" }) })}</p>` : ""}`;
    return html`<div class="card quota">${head}${body}</div>`;
  }

  function bars(rows, key, label, dept) {
    if (!rows.length) return emptyState(t("usage.no_tokens"));
    const top = rows.slice(0, TOP);
    const max = Math.max(...top.map((r) => r.tokens || 0), 1);
    return html`<ul class="bars" aria-label="${label}">${top.map((r) => html`<li class="bar" data-dept="${dept ? deptOf(r[key]) : "none"}">
        <span class="bar__label">${key === "role" ? roleName(r[key]) : mono(r[key])}</span>
        <span class="bar__track"><span class="bar__fill" style="inline-size:${Math.max(0.5, (100 * (r.tokens || 0)) / max)}%"></span></span>
        <span class="bar__value num">${compact(r.tokens)} <span class="muted">${t("usage.runs_n", { n: fmtNumber(r.runs || 0) })}</span></span>
      </li>`)}</ul>${rows.length > TOP ? html`<p class="muted table-note">${t("usage.more", { n: fmtNumber(rows.length - TOP) })}</p>` : ""}`;
  }

  function paint() {
    if (!ctx.live()) return;
    if (!st.data) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    const d = st.data;
    render(root, html`
      ${section(t("usage.quotas"), html`<p class="section__lead">${d.updated
        ? t("usage.updated", { when: fmtDate(d.updated, { dateStyle: "medium", timeStyle: "short" }) }) : t("usage.never")}</p>
        ${(d.quotas || []).length ? html`<div class="quota-grid">${d.quotas.map(quota)}</div>` : emptyState(t("usage.no_quotas"))}`,
        html`<button type="button" class="btn btn--secondary" data-refresh>${icon("refresh")}${t("usage.refresh")}</button>`, "sec-quotas")}
      ${section(t("usage.tokens"), html`<p class="section__lead">${t("usage.totals", { tokens: compact(d.tokens), runs: fmtNumber(d.runs || 0) })}</p>
        <div class="bar-grid">
          <div class="card"><h3 class="card__title">${t("usage.by_role")}</h3>${bars(d.by_role || [], "role", t("usage.by_role"), true)}</div>
          <div class="card"><h3 class="card__title">${t("usage.by_family")}</h3>${bars(d.by_family || [], "family", t("usage.by_family"), false)}</div>
        </div>
        <div class="card"><h3 class="card__title">${t("usage.by_work")}</h3>${bars(d.by_work || [], "work", t("usage.by_work"), false)}</div>`, "", "sec-tokens")}`);
  }

  const offs = [
    on(root, "click", "[data-refresh]", async (e, b) => {
      busy(b, true);
      try {
        st.data = await ctx.post("usage/refresh");
        ctx.toast(t("usage.refreshed"));
        ctx.refreshQuick();
        paint();
        root.querySelector("[data-refresh]")?.focus();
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
  return () => offs.forEach((f) => f());
}
