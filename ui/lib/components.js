// Shared pieces every screen uses, so the role badge, pills, gauges and states look the same everywhere.
import { html } from "./html.js";
import { t, has, fmtNumber } from "./i18n.js";
import { icon } from "./icons.js";

// Same mapping as DEPT in company/lib/api.py (the API sends `dept` on team rows; other rows use this).
export const DEPT = {
  pm: "plan", lead: "plan", "db-architect": "plan", designer: "plan", "backend-lead": "plan", "frontend-lead": "plan",
  builder: "build", scout: "build", runner: "build", reviewer: "check", qa: "check", security: "check",
  devops: "ship", docs: "ship", media: "ship", growth: "ship", ceo: "ceo",
};
export const deptOf = (role) => DEPT[role] || "plan";
export const roleName = (role) => (has(`role.${role}`) ? t(`role.${role}`) : role);

// Ids, model names, paths, numbers with units: always left-to-right, also inside Arabic text.
export const mono = (text) => html`<bdi class="mono" dir="ltr">${text}</bdi>`;

// The signature: department band on top, status dot, role name, seat model.
// status: idle | running | vacant | waiting | archived. contract: true prints the band dashed.
export function roleBadge({ role, dept, seat, status = "idle", contract = false, compact = false }) {
  const d = dept || deptOf(role);
  return html`<span class="badge-role${compact ? " badge-role--compact" : ""}" data-dept="${d}" data-status="${status}"${contract ? html` data-contract` : ""}>
    <span class="badge-role__dot" role="img" aria-label="${t(`status.${status}`)}"></span>
    <span class="badge-role__name">${roleName(role)}</span>
    ${seat ? html`<bdi class="badge-role__seat mono" dir="ltr">${seat}</bdi>` : ""}
  </span>`;
}

// kind: ok | warn | danger | info | neutral | accent
export const pill = (text, kind = "neutral", attrs = "") =>
  html`<span class="pill pill--${kind}"${attrs ? html` ${attrs}` : ""}>${text}</span>`;

export const emptyState = (text, action = "") =>
  html`<div class="empty">${icon("info")}<p>${text}</p>${action}</div>`;

export const errorState = (text, action = "") =>
  html`<div class="empty empty--error" role="alert">${icon("alert")}<p>${text}</p>${action}</div>`;

export function skeleton(rows = 4) {
  return html`<div class="skeleton" aria-busy="true" aria-label="${t("state.loading")}">
    ${Array.from({ length: rows }, (_, i) => html`<span class="skeleton__line" style="inline-size:${92 - i * 11}%"></span>`)}
  </div>`;
}

// Quota gauge: ok under 80 %, warn 80–90 %, danger at 90 % and above.
export function gauge(percent, label) {
  const p = Math.max(0, Math.min(100, Number(percent) || 0));
  const kind = p >= 90 ? "danger" : p >= 80 ? "warn" : "ok";
  return html`<div class="gauge gauge--${kind}">
    <div class="gauge__head"><span>${label}</span><bdi class="num" dir="ltr">${fmtNumber(p, { maximumFractionDigits: 0 })}%</bdi></div>
    <div class="gauge__track" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${p}" aria-label="${label}">
      <span class="gauge__fill" style="inline-size:${p}%"></span>
    </div>
  </div>`;
}

// A page section: heading row (title + actions at the inline end) and its body.
export const section = (title, body, actions = "", id = "") =>
  html`<section class="section"${id ? html` aria-labelledby="${id}"` : ""}>
    <div class="section__head"><h2 class="section__title"${id ? html` id="${id}"` : ""}>${title}</h2><div class="section__actions">${actions}</div></div>
    ${body}
  </section>`;

// Loading state of a button: spinner replaces its icon, label kept, disabled.
export function busy(btn, on = true) {
  if (!btn) return;
  btn.disabled = on;
  if (on) btn.setAttribute("aria-busy", "true");
  else btn.removeAttribute("aria-busy");
}
