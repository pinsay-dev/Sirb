// Settings: the agency module switch, the dispatcher's limits (v2 only; its On/Off switch is on the Command
// center), and facts about this console (product, kit, version).
import { html, render, $, on } from "../lib/html.js";
import { icon } from "../lib/icons.js";
import { pill, mono, section, errorState } from "../lib/components.js";
import { mountUpdate, unmountUpdate, refreshUpdate } from "../lib/update.js";

const LIMITS = [["max_runs", 1, 20], ["max_per_family", 1, 20], ["quota_stop", 1, 100], ["daily_cap", 0, 500]];

export async function view(root, ctx) {
  const { t } = ctx;
  const st = { settings: null, error: null };

  async function load() {
    try {
      st.settings = await ctx.get("settings");
      st.error = null;
    } catch (e) {
      st.error = e;
    }
  }

  // The Arabic font is set on this machine (`company fonts arabic <folder>`), never from the browser: read-only here.
  function fontRow() {
    const f = st.settings?.fonts?.arabic || { on: false, found: false, missing: [] };
    const state = !f.on ? "off" : f.found ? "on" : "missing";
    return html`<div class="card setting-row">
      <div><h3 class="card__title">${t("set.font_ar")}</h3>
        <p class="muted">${t(`set.font_ar.${state}`)}</p>
        ${state === "missing" ? html`<p class="muted">${f.missing.map((n) => mono(n))}</p>` : ""}
        <p class="muted">${t("set.font_ar.how")}</p>
        <p class="font-how">${mono("company fonts arabic <folder>")}${f.link ? html`<a class="ext" href="${f.link}" target="_blank" rel="noopener noreferrer">${t("set.font_ar.link")}${icon("external")}</a>` : ""}</p></div>
      ${pill(t(`set.font_ar.pill.${state}`), { on: "ok", off: "neutral", missing: "danger" }[state])}
    </div>`;
  }

  // The dispatcher's limits (PLAN D8): four numbers and the roles it never starts, one Save (PUT /api/settings).
  function limitsCard() {
    const d = st.settings?.dispatcher || {};
    const never = new Set(d.never || []);
    return html`<form class="card disp-limits" data-limits novalidate>
      <p class="muted">${t("set.dispatch_body")}</p>
      <div class="disp-limits__grid">${LIMITS.map(([k, min, max]) => html`<label class="field"><span class="field__label">${t(`set.dispatch.${k}`)}</span>
        <input class="input num" type="number" inputmode="numeric" id="lim-${k}" name="${k}" min="${min}" max="${max}" step="1" value="${d[k] ?? ""}" required></label>`)}</div>
      <fieldset class="disp-limits__roles"><legend class="field__label">${t("set.dispatch.never")}</legend>
        ${(st.settings?.roles || []).map((r) => html`<label class="check"><input type="checkbox" name="never" value="${r}"${never.has(r) ? html` checked` : ""}> <span>${r}</span></label>`)}</fieldset>
      <div class="disp-limits__actions"><button type="submit" class="btn btn--primary">${t("set.dispatch.save")}</button></div>
    </form>`;
  }

  function paint() {
    if (!ctx.live()) return;
    if (!st.settings) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    const m = ctx.meta || {};
    const agency = !!st.settings?.modules?.agency;
    render(root, html`
      ${section(t("set.modules"), html`<div class="card setting-row">
        <div><h3 class="card__title">${t("set.agency")}</h3><p class="muted">${t("set.agency_body")}</p></div>
        <label class="switch"><input type="checkbox" role="switch" id="agency"${agency ? html` checked` : ""}><span>${t(agency ? "prov.on" : "prov.off")}</span></label>
      </div>`, "", "sec-modules")}
      ${ctx.v2 ? section(t("dispatch.title"), limitsCard(), "", "sec-dispatch-limits") : ""}
      ${section(t("set.fonts"), fontRow(), "", "sec-fonts")}
      ${section(t("set.about"), html`<div class="card"><dl class="facts">
        <div><dt>${t("set.product")}</dt><dd>${m.product || "–"}</dd></div>
        <div><dt>${t("set.version")}</dt><dd>${mono(m.version || "–")}</dd></div>
        <div><dt>${t("set.kit")}</dt><dd>${mono(m.kit || "–")}</dd></div>
        <div><dt>${t("set.lead_family")}</dt><dd>${mono(m.lead_family || "–")}</dd></div>
      </dl><div class="setting-row" id="set-update"></div></div>`, "", "sec-about")}`);
    mountUpdate($("#set-update", root), "settings");
  }

  async function after(msg) {
    ctx.toast(msg);
    await ctx.refreshMeta().catch(() => {});
    paint();
  }

  const offs = [
    on(root, "change", "#agency", async (e, el) => {
      el.disabled = true;
      try {
        st.settings = await ctx.put("settings", { modules: { agency: el.checked } });
        await after(t(el.checked ? "set.agency_on" : "set.agency_off"));
        root.querySelector("#agency")?.focus();
      } catch (err) {
        el.checked = !el.checked;
        el.disabled = false;
        ctx.toast(err.message, { kind: "error" });
      }
    }),
    on(root, "submit", "[data-limits]", async (e, form) => {
      e.preventDefault();
      const btn = form.querySelector('[type="submit"]');
      const body = { never: [...form.querySelectorAll('input[name="never"]:checked')].map((c) => c.value) };
      for (const [k, min, max] of LIMITS) {
        const el = form.querySelector(`#lim-${k}`);
        const n = Number(el.value);
        const bad = el.value.trim() === "" || !Number.isInteger(n) || n < min || n > max;
        el.setAttribute("aria-invalid", String(bad));
        if (bad) { el.focus(); ctx.toast(t("set.dispatch.range", { min, max }), { kind: "error" }); return; }
        body[k] = n;
      }
      btn.disabled = true;
      try {
        st.settings = await ctx.put("settings", { dispatcher: body });
        ctx.toast(t("set.dispatch.saved"));
        paint();
        root.querySelector("[data-limits] [type=submit]")?.focus();
      } catch (err) {
        ctx.toast(err.message, { kind: "error" });
        btn.disabled = false;
      }
    }),
    on(root, "click", "[data-retry]", async () => { await load(); paint(); }),
  ];
  await load();
  paint();
  refreshUpdate();
  return () => { offs.forEach((f) => f()); unmountUpdate("settings"); };
}
