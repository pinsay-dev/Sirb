// Get started: the first-run guide. Three steps from a fresh install to a working team, each read from the live data
// (never a stored checkbox): 1 an AI tool on and installed, 2 seats applied with no problem (both needed; one AI
// family works, with a note recommending a second one for independent reviews), 3 the
// specialists (optional), then the first idea for the pm. When 1 and 2 are done the console
// remembers it for this product, and "#/" opens the command center instead of this page.
import { html, render, on } from "../lib/html.js";
import { icon } from "../lib/icons.js";
import { pill, mono, section, errorState } from "../lib/components.js";

export const setupKey = (product) => `company.setup.${product || ""}`;

export async function view(root, ctx) {
  const { t } = ctx;
  const st = { providers: null, seats: null, team: null, error: null };

  async function load() {
    try {
      const [p, s, m] = await Promise.all([ctx.get("providers"), ctx.get("seats"), ctx.get("team")]);
      st.providers = p;
      st.seats = s;
      st.team = m;
      st.error = null;
    } catch (e) {
      st.error = e;
    }
  }

  function steps() {
    const ready = (st.providers.tools || []).filter((x) => x.enabled && x.installed).map((x) => x.label);
    const rows = st.seats.rows || [];
    const chosen = rows.filter((r) => r.seat_family).length;
    const problems = (st.seats.violations || []).length + rows.filter((r) => (r.seats || []).some((s) => s.error)).length;
    const shared = rows.flatMap((r) => r.seats || []).find((s) => s.one_family);
    const roles = st.team.roles || [];
    const hired = roles.filter((r) => r.hired).length;
    const specialists = roles.filter((r) => r.first_optional && r.hired).length;
    return [
      { id: "tools", needed: true, done: !st.providers.starter?.needed, href: "#/providers",
        fact: ready.length ? t("start.tools.fact", { tools: ready.join(t("list.sep")) }) : t("start.tools.none") },
      { id: "seats", needed: true, done: chosen > 0 && problems === 0, href: "#/seats",
        fact: problems ? t("start.seats.problems", { n: problems })
          : chosen ? t("start.seats.fact", { n: chosen }) : t("start.seats.none"),
        note: shared ? t("start.seats.one_family", { family: shared.one_family }) : "" },
      { id: "team", needed: false, done: specialists > 0, href: "#/team", fact: t("start.team.fact", { n: hired }) },
    ];
  }

  function step(s, n) {
    const state = s.done ? pill(t("start.done"), "ok") : pill(t(s.needed ? "start.needed" : "start.optional"),
      s.needed ? "accent" : "neutral");
    return html`<li class="step${s.done ? " step--done" : ""}">
      <span class="step__mark" aria-hidden="true">${s.done ? icon("check") : n}</span>
      <div class="step__text">
        <h3 class="step__title">${t(`start.${s.id}.title`)} ${state}</h3>
        <p class="step__body">${t(`start.${s.id}.body`)}</p>
        <p class="step__fact">${s.fact}</p>
        ${s.note ? html`<p class="notice notice--warn">${icon("alert")}<span>${s.note}</span></p>` : ""}
      </div>
      <a class="btn ${s.done ? "btn--quiet" : s.needed ? "btn--primary" : "btn--secondary"} step__go" href="${s.href}">${t(`start.${s.id}.go`)}${icon("chevron")}</a>
    </li>`;
  }

  function paint() {
    if (!ctx.live()) return;
    if (!st.providers) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    const list = steps();
    const ready = list.filter((s) => s.needed).every((s) => s.done);
    try {
      if (ready) localStorage.setItem(setupKey(ctx.meta?.product), "done");
      else localStorage.removeItem(setupKey(ctx.meta?.product));
    } catch { /* storage off: the guide stays the start page */ }
    render(root, html`<div class="start">
      <p class="section__lead">${t("start.lead")}</p>
      ${ready ? html`<p class="notice notice--ok">${icon("check")}<span>${t("start.ready")}</span>
        <a href="#/command">${t("start.home")}</a></p>` : ""}
      <ol class="steps">${list.map((s, i) => step(s, i + 1))}</ol>
      ${section(t("start.next.title"), html`<div class="card next">
        <p>${t("start.next.body")}</p>
        <p class="next__cmd">${mono(t("start.next.cmd"))}</p>
        <p class="step__fact">${t("start.next.after")}</p>
      </div>`, "", "start-next")}
    </div>`);
  }

  on(root, "click", "[data-retry]", async () => {
    await load();
    paint();
  });

  await load();
  paint();
  ctx.autoRefresh(async () => { await load(); paint(); });
}
