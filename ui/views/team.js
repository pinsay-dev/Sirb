// Team: the hired roster (cards by department), the roles you can hire (db-architect and security first), the hire
// wizard (the role's onboarding questions, each pre-filled answer marked "from your files" or "suggestion":
// lib/onboard.js) and the fire dialog (core guard, open work, typed confirmation).
import { html, render, $, on } from "../lib/html.js";
import { fmtNumber } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { roleBadge, roleName as name, pill, mono, section, emptyState, errorState, busy } from "../lib/components.js";
import { questionField, liveMarks, roleDescription } from "../lib/onboard.js";

const DEPTS = ["plan", "build", "check", "ship"];

export async function view(root, ctx) {
  const { t } = ctx;
  const st = { roles: null, error: null };

  async function load() {
    try {
      st.roles = (await ctx.get("team")).roles;
      st.error = null;
    } catch (e) {
      st.error = e;
    }
  }

  const byDept = (a, b) => DEPTS.indexOf(a.dept) - DEPTS.indexOf(b.dept);
  const seatText = (r) => (r.seat || []).map((s) => s.model_id || s.error || "").filter(Boolean).join(" / ");

  function tierPills(r) {
    return (r.tier || []).map((x) => pill(t(`tier.${x}`), "neutral"));
  }

  function hiredCard(r) {
    const work = (r.open_work || []).length;
    return html`<article class="card role-card" data-dept="${r.dept}">
      ${roleBadge({ role: r.role, dept: r.dept, seat: seatText(r), status: "idle", contract: !!r.contract })}
      <p class="role-card__desc">${roleDescription(r.description, r.description_ar)}</p>
      <dl class="role-card__facts">
        <div><dt>${t("team.tier")}</dt><dd>${tierPills(r)}</dd></div>
        <div><dt>${t("team.backup")}</dt><dd>${(r.backups || []).length ? mono(r.backups.join(" / ")) : html`<span class="muted">${t("team.none")}</span>`}</dd></div>
        <div><dt>${t("team.open_work")}</dt><dd><span class="num">${fmtNumber(work)}</span></dd></div>
      </dl>
      <div class="role-card__foot">
        <span class="role-card__tags">${r.core ? pill(t("team.core"), "info") : ""}${r.contract ? pill(t("team.contract"), "accent") : ""}</span>
        <button type="button" class="btn btn--quiet" data-fire="${r.role}">${icon("trash")}${t("team.fire")}</button>
      </div>
    </article>`;
  }

  function vacantCard(r) {
    return html`<article class="card role-card role-card--vacant" data-dept="${r.dept}">
      ${roleBadge({ role: r.role, dept: r.dept, status: "vacant" })}
      <p class="role-card__desc">${roleDescription(r.description, r.description_ar)}</p>
      <div class="role-card__foot">
        <span class="role-card__tags">${tierPills(r)}${r.core ? pill(t("team.core"), "info") : ""}${r.first_optional ? pill(t("team.recommended"), "ok") : ""}</span>
        <button type="button" class="btn ${r.first_optional || r.core ? "btn--primary" : "btn--secondary"}" data-hire="${r.role}">${icon("plus")}${t("team.hire")}</button>
      </div>
    </article>`;
  }

  function paint() {
    if (!ctx.live()) return;
    if (!st.roles) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    const shown = st.roles.filter((r) => !r.hidden);
    const hired = shown.filter((r) => r.hired).sort(byDept);
    const open = shown.filter((r) => !r.hired)
      .sort((a, b) => Number(b.core) - Number(a.core) || Number(b.first_optional) - Number(a.first_optional) || byDept(a, b));
    render(root, html`
      ${section(html`${t("team.hired")} <span class="count num">${fmtNumber(hired.length)}</span>`,
        hired.length ? html`<div class="role-grid">${hired.map(hiredCard)}</div>` : emptyState(t("team.none_hired")), "", "sec-hired")}
      ${section(html`${t("team.available")} <span class="count num">${fmtNumber(open.length)}</span>`,
        open.length ? html`<p class="section__lead">${t("team.available_lead")}</p><div class="role-grid">${open.map(vacantCard)}</div>`
          : emptyState(t("team.all_hired")), "", "sec-open")}`);
  }

  const find = (role) => st.roles.find((r) => r.role === role);

  async function openHire(role, btn) {
    const r = find(role);
    busy(btn, true);
    let ob;
    try {
      ob = await ctx.get(`roles/${role}/onboarding`);
    } catch (e) {
      ctx.toast(t("team.load_failed", { message: e.message }), { kind: "error" });
      return;
    } finally {
      busy(btn, false);
    }
    const det = ob.detected || {};
    const found = ["stack", "commands", "ci"].filter((k) => (det[k] || []).length);
    const dlg = ctx.openDialog({
      title: t("hire.title", { role: name(role) }),
      wide: true,
      body: html`<div class="hire-head">${roleBadge({ role, dept: r.dept, status: "vacant" })}<p class="muted">${roleDescription(r.description, ob.description_ar)}</p></div>
        ${found.length ? html`<div class="notice">${icon("info")}<div class="found"><strong>${t("hire.found")}</strong>
          ${found.map((k) => html`<p><span class="found__k">${t(`hire.found.${k}`)}</span> ${mono(det[k].join(" · "))}</p>`)}</div></div>` : ""}
        <p>${t("hire.intro")}</p>
        <ol class="hire-qs">${(ob.questions || []).map((q) => questionField(q, `q-${q.n}`))}</ol>
        <p class="field__hint">${t("hire.later")}</p>`,
      actions: [
        { label: t("action.cancel") },
        { label: t("hire.submit", { role: name(role) }), kind: "primary", run: async (d) => {
          const answers = {};
          d.querySelectorAll("textarea[data-n]").forEach((el) => { if (el.value.trim()) answers[el.dataset.n] = el.value.trim(); });
          const res = await ctx.post(`roles/${role}/hire`, { answers });
          st.roles = res.roles;
          ctx.toast(t("hire.done", { role: name(role) }));
          paint();
          ctx.refreshMeta().catch(() => {});
        } },
      ],
    });
    liveMarks(dlg.el, (n) => (ob.questions || []).find((q) => String(q.n) === String(n)));
  }

  async function openFire(role, btn) {
    busy(btn, true);
    let fc;
    try {
      fc = await ctx.get(`roles/${role}/fire-check`);
    } catch (e) {
      ctx.toast(t("team.load_failed", { message: e.message }), { kind: "error" });
      return;
    } finally {
      busy(btn, false);
    }
    const work = fc.open_work || [];
    ctx.openDialog({
      title: t("fire.title", { role: name(role) }),
      body: html`${fc.core ? html`<p class="notice notice--danger">${icon("alert")}<span>${t("fire.core")}</span></p>` : ""}
        ${work.length ? html`<div class="notice notice--warn">${icon("alert")}<div><p>${t("fire.open_work", { n: fmtNumber(work.length) })}</p>
          <ul class="paths">${work.map((p) => html`<li>${mono(p)}</li>`)}</ul></div></div>` : ""}
        <p>${t("fire.body")}</p>
        <label class="field"><span class="field__label">${t("fire.confirm_label", { role })}</span>
          <input class="input mono" id="fire-confirm" autocomplete="off" spellcheck="false" dir="ltr" autofocus></label>`,
      actions: [
        { label: t("action.cancel") },
        { label: t("fire.submit"), kind: "danger", run: async (d) => {
          const typed = $("#fire-confirm", d).value.trim();
          if (typed !== role) throw new Error(t("fire.mismatch", { role }));
          const res = await ctx.post(`roles/${role}/fire`, { confirm: typed, force: !!fc.core });
          st.roles = res.roles;
          ctx.toast(t("fire.done", { role: name(role), path: res.archive || "" }));
          paint();
          ctx.refreshMeta().catch(() => {});
        } },
      ],
    });
  }

  const offs = [
    on(root, "click", "[data-hire]", (e, b) => openHire(b.dataset.hire, b)),
    on(root, "click", "[data-fire]", (e, b) => openFire(b.dataset.fire, b)),
    on(root, "click", "[data-retry]", async () => { await load(); paint(); }),
  ];
  await load();
  paint();
  ctx.autoRefresh(async () => { await load(); paint(true); });
  return () => offs.forEach((f) => f());
}
