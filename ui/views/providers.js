// Providers: the AI tools (installed? signed in? on or off, subscription or API-key sign-in, which roles use them),
// the API keys (masked, never shown back; save, test, delete), where keys are stored, and the starter setup when no
// tool is ready yet. Links are plain sign-up / install pages from the provider data.
import { html, render, $, on } from "../lib/html.js";
import { fmtNumber, fmtDate } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { roleBadge, pill, mono, section, emptyState, errorState, busy } from "../lib/components.js";

const STORE_KIND = { keychain: "ok", "secret-service": "ok", wincred: "ok", file: "warn" };
// Printable ASCII, no spaces or quotes (PLAN "Risks": the keychain call); the server checks again.
const SECRET_OK = /^[!#-&(-~]{8,512}$/;

export async function view(root, ctx) {
  const { t } = ctx;
  const st = { data: null, error: null, verify: {}, tests: {}, models: null, find: null, add: null };

  async function load() {
    try {
      st.data = await ctx.get("providers");
      st.error = null;
    } catch (e) {
      st.error = e;
    }
  }

  async function loadModels() {
    try {
      st.models = (await ctx.get("models")).catalog;
    } catch (e) {
      st.models = null;
    }
  }

  const ext = (href, label) => href
    ? html`<a class="ext" href="${href}" target="_blank" rel="noopener noreferrer">${label}${icon("external")}</a>` : "";

  function starter() {
    const s = st.data.starter || {};
    if (!s.needed) return "";
    const tools = Object.fromEntries((st.data.tools || []).map((x) => [x.name, x]));
    const rec = (list, key) => {
      const first = (list || [])[0];
      if (!first) return "";
      return html`<li><strong>${t(key)}</strong> ${mono(first.family)} · ${first.tools.map((n) => html`<span class="starter__tool">${(tools[n] || {}).label || n}
        ${ext((tools[n]?.links || {}).install, t("prov.install"))} ${ext((tools[n]?.links || {}).signup, t("prov.signup"))}</span>`)}</li>`;
    };
    return html`<div class="card starter">
      <h2 class="starter__title">${t("prov.starter.title")}</h2>
      <p class="muted">${t("prov.starter.body")}</p>
      <ul class="starter__list">${rec(s.planning, "prov.starter.planning")}${rec(s.implementation, "prov.starter.building")}</ul>
    </div>`;
  }

  function verifyCell(tool) {
    const v = st.verify[tool.name];
    if (!v) return html`<span class="muted">${t("prov.not_checked")}</span>`;
    if (v.error) return pill(t("prov.check_failed"), "danger", html`title="${v.error}"`);
    if (!v.installed) return pill(t("prov.not_installed"), "warn");
    const signed = v.signed_in === true ? pill(t("prov.signed_in"), "ok")
      : v.signed_in === false ? pill(t("prov.signed_out"), "danger") : pill(t("prov.signin_unknown"), "neutral");
    return html`${signed} ${v.version ? mono(v.version) : ""}${v.detail ? html`<span class="verify__detail" lang="en" dir="auto">${v.detail}</span>` : ""}`;
  }

  function toolCard(x) {
    return html`<article class="card tool-card${x.enabled ? "" : " is-off"}">
      <div class="tool-card__head">
        <div class="tool-card__name"><h3>${x.label}</h3>${mono(x.name)}${x.families.map((f) => pill(f, "neutral"))}</div>
        <label class="switch"><input type="checkbox" role="switch" data-enable="${x.name}"${x.enabled ? html` checked` : ""}><span>${t(x.enabled ? "prov.on" : "prov.off")}</span></label>
      </div>
      <dl class="facts">
        <div><dt>${t("prov.installed")}</dt><dd>${x.installed ? pill(t("prov.yes"), "ok") : html`${pill(t("prov.not_installed"), "warn")} ${ext(x.links.install, t("prov.install"))}`}</dd></div>
        <div><dt>${t("prov.signin")}</dt><dd>
          <label class="select-inline"><span class="sr-only">${t("prov.signin_for", { tool: x.label })}</span>
            <select data-signin="${x.name}">
              <option value="subscription"${x.signin === "subscription" ? html` selected` : ""}>${t("prov.mode.subscription")}</option>
              <option value="api_key"${x.signin === "api_key" ? html` selected` : ""}${x.api_key ? "" : html` disabled`}>${t("prov.mode.api_key")}</option>
            </select></label>
          ${x.links.signup ? ext(x.links.signup, t("prov.signup")) : ""}</dd></div>
        <div><dt>${t("prov.check")}</dt><dd class="verify" aria-live="polite">${verifyCell(x)}
          <button type="button" class="btn btn--secondary btn--sm" data-verify="${x.name}">${icon("refresh")}${t("prov.verify")}</button></dd></div>
        <div><dt>${t("prov.used_by")}</dt><dd>${x.used_by.length
          ? html`<span class="used-by">${x.used_by.map((r) => roleBadge({ role: r, compact: true }))}</span>`
          : html`<span class="muted">${t("prov.unused")}</span>`}</dd></div>
      </dl>
    </article>`;
  }

  function testCell(k) {
    const r = st.tests[k.id];
    if (!r) return "";
    if (r.ok) return pill(t("keys.test_ok", { ms: fmtNumber(r.latency_ms || 0) }), "ok");
    return pill(t("keys.test_bad", { why: r.error || String(r.status || "") }), "danger");
  }

  function keyRow(k) {
    const s = k.saved;
    return html`<tr>
      <th scope="row"><div class="cell-work"><span class="cell-work__name">${k.label}</span>${mono(k.id)}</div></th>
      <td>${k.tools.length ? k.tools.map((n) => mono(n)) : html`<span class="muted">${t("keys.no_tool")}</span>`}</td>
      <td>${s ? html`${mono(s.masked)}<span class="muted key-meta">${t("keys.saved_on", { date: fmtDate(s.saved) })} · ${t(`store.${s.backend}`)}</span>` : html`<span class="muted">${t("keys.not_saved")}</span>`}</td>
      <td aria-live="polite">${testCell(k)}</td>
      <td><div class="row-actions">
        <button type="button" class="btn ${s ? "btn--secondary" : "btn--primary"} btn--sm" data-save="${k.id}">${icon("key")}${t(s ? "keys.replace" : "keys.save")}</button>
        ${s && k.testable ? html`<button type="button" class="btn btn--secondary btn--sm" data-test="${k.id}">${t("keys.test")}</button>` : ""}
        ${s ? html`<button type="button" class="btn btn--quiet btn--sm btn--icon" data-delete="${k.id}" aria-label="${t("keys.delete_label", { name: k.label })}">${icon("trash")}</button>` : ""}
        ${!s ? ext(k.signup, t("keys.get")) : ""}
      </div></td>
    </tr>`;
  }

  function downRow(x) {
    const reason = x.auto ? t("down.auto") : x.reason;
    return html`<li class="down-row">
      ${mono(x.name)}${pill(t(`down.kind.${x.kind}`), "warn")}
      <span class="muted">${t("down.since", { when: fmtDate(x.since) })}</span>
      ${reason ? html`<span lang="en" dir="auto">${reason}</span>` : ""}
      ${x.checked ? html`<span class="muted">${t("down.checked", { when: fmtDate(x.checked), detail: x.check_detail === "no_tool" ? t("down.no_tool") : x.check_detail })}</span>` : ""}
      <button type="button" class="btn btn--secondary btn--sm" data-check="${x.name}" data-kind="${x.kind}">${icon("refresh")}${t("down.check")}</button>
    </li>`;
  }

  const CHIPS_MAX = 12;
  const chips = (ids, kind) => html`${ids.slice(0, CHIPS_MAX).map((i) => pill(i, kind))}${ids.length > CHIPS_MAX ? html`<span class="muted">${t("models.more", { n: fmtNumber(ids.length - CHIPS_MAX) })}</span>` : ""}`;

  function modelRow(x) {
    const f = st.find?.tools?.[x.name];
    const c = st.models?.tools?.[x.name];
    const r = f || (c ? { listed: !!c.listed, at: c.at, error: c.error, count: (c.models || []).length, new: [], gone: [], hint: !c.listed && !c.error } : null);
    if (!r) return "";
    const status = r.listed ? html`<span class="muted">${t("models.listed", { n: fmtNumber(r.count), when: fmtDate(r.at, { dateStyle: "medium", timeStyle: "short" }) })}</span>`
      : r.error ? html`<span class="muted" lang="en" dir="auto">${t("models.error", { detail: r.error })}</span>`
      : html`<span class="muted">${t("models.not_listed")}</span>`;
    return html`<li class="models__row">
      <div class="models__head"><strong>${x.label}</strong> ${status}</div>
      ${(r.new || []).length ? html`<div class="models__chips"><span class="models__kind">${t("models.new")}</span>${chips(r.new, "ok")}</div>` : ""}
      ${(r.gone || []).length ? html`<div class="models__chips"><span class="models__kind">${t("models.gone")}</span>${chips(r.gone, "danger")}</div>` : ""}
    </li>`;
  }

  function affectedRow(a, i) {
    return html`<li class="models__affected">
      <p>${t("models.affected_line", { model: a.model, family: a.family, seat: t(`models.seat.${a.seat}`) })}</p>
      <div class="used-by">${(a.roles || []).map((u) => html`${roleBadge({ role: u.role, compact: true })}${u.as === "backup" ? html`<span class="muted">(${t("seats.backup")})</span>` : ""}`)}</div>
      ${(a.choices || []).length ? html`<div class="models__use">
        <label class="select-inline"><span class="sr-only">${t("models.use")}</span><select data-choice="${i}">${a.choices.map((m) => html`<option value="${m}">${m}</option>`)}</select></label>
        <button type="button" class="btn btn--secondary btn--sm" data-use="${i}">${t("models.use")}</button></div>` : ""}
    </li>`;
  }

  function modelsSection(d) {
    const rows = (d.tools || []).filter((x) => x.installed).map(modelRow);
    const aff = st.find?.affected || [];
    return section(t("models.title"), html`
      <div class="models__bar"><button type="button" class="btn btn--primary" data-find>${icon("refresh")}${t("models.find")}</button></div>
      <ul class="models__list" aria-live="polite">${rows}</ul>
      ${st.find ? html`<h3 class="models__sub">${t("models.affected")}</h3>
        ${aff.length ? html`<ul class="models__list">${aff.map(affectedRow)}</ul>` : html`<p class="muted">${t("models.none_affected")}</p>`}` : ""}`, "", "sec-models");
  }

  function addToolSection() {
    const a = st.add || {};
    const e = a.error;
    return section(t("addtool.title"), html`<form class="addtool" data-addtool>
      <p class="field__hint">${t("addtool.hint")}</p>
      <label class="field"><span class="field__label">${t("addtool.bin")}</span>
        <input class="input mono" name="bin" required pattern="[a-z][a-z0-9-]{0,31}" autocomplete="off" spellcheck="false" dir="ltr"></label>
      <label class="field"><span class="field__label">${t("addtool.model")}</span>
        <input class="input mono" name="model" autocomplete="off" spellcheck="false" dir="ltr" aria-describedby="addtool-model-hint">
        <span class="field__hint" id="addtool-model-hint">${t("addtool.model_hint")}</span></label>
      <div><button class="btn btn--primary"${a.busy ? html` disabled` : ""}>${icon("plus")}${t("addtool.go")}</button></div>
      <p class="muted" role="status">${a.busy ? t("addtool.working") : ""}</p>
      ${e ? html`<p class="notice notice--danger">${icon("alert")}<span>${t(`addtool.err.${e.code}`, e.params)}${e.params?.detail ? html` <span lang="en" dir="auto">${e.params.detail}</span>` : ""}</span></p>` : ""}
    </form>`, "", "sec-addtool");
  }

  function paint() {
    if (!ctx.live()) return;
    if (!st.data) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    const d = st.data;
    const be = d.storage?.backend || "file";
    render(root, html`${starter()}
      ${(d.downs || []).length ? section(t("down.title"), html`<ul class="down-list">${d.downs.map(downRow)}</ul>`, "", "sec-downs") : ""}
      ${section(t("prov.tools"), (d.tools || []).length ? html`<div class="tool-grid">${d.tools.map(toolCard)}</div>` : emptyState(t("prov.no_tools")), "", "sec-tools")}
      ${modelsSection(d)}
      ${addToolSection()}
      ${section(t("keys.title"), html`<p class="notice notice--${STORE_KIND[be] === "warn" ? "warn" : "ok"}">${icon(STORE_KIND[be] === "warn" ? "alert" : "check")}<span>${t(`store.note.${be}`)}</span></p>
        <p class="section__lead">${t("keys.lead")}</p>
        <div class="table-wrap"><table class="table">
          <thead><tr><th scope="col">${t("keys.provider")}</th><th scope="col">${t("keys.tools")}</th><th scope="col">${t("keys.key")}</th><th scope="col">${t("keys.last_test")}</th><th scope="col"><span class="sr-only">${t("keys.actions")}</span></th></tr></thead>
          <tbody>${(d.keys || []).map(keyRow)}</tbody>
        </table></div>`, "", "sec-keys")}`);
  }

  const keyOf = (id) => (st.data.keys || []).find((k) => k.id === id);
  const toolOf = (name) => (st.data.tools || []).find((x) => x.name === name);

  async function act(fn, el) {
    busy(el, true);
    try {
      await fn();
    } catch (e) {
      ctx.toast(e.message, { kind: "error" });
    } finally {
      busy(el, false);
    }
  }

  function openSave(k) {
    ctx.openDialog({
      title: t(k.saved ? "keys.replace_title" : "keys.save_title", { name: k.label }),
      body: html`<label class="field"><span class="field__label">${t("keys.secret")}</span>
          <input class="input mono" id="secret" type="password" autocomplete="off" spellcheck="false" dir="ltr" autofocus aria-describedby="secret-hint"></label>
        <p class="field__hint" id="secret-hint">${t("keys.secret_hint", { store: t(`store.${st.data.storage?.backend || "file"}`) })}</p>
        ${k.signup ? html`<p>${ext(k.signup, t("keys.get"))}</p>` : ""}`,
      actions: [
        { label: t("action.cancel") },
        { label: t("keys.save"), kind: "primary", run: async (d) => {
          const el = $("#secret", d);
          const secret = el.value.trim();
          if (!SECRET_OK.test(secret)) {
            el.setAttribute("aria-invalid", "true");
            throw new Error(t("keys.secret_bad"));
          }
          await ctx.put(`keys/${k.id}`, { secret });
          el.value = "";
          delete st.tests[k.id];
          await load();
          ctx.toast(t("keys.saved", { name: k.label }));
          paint();
        } },
      ],
    });
  }

  function openDelete(k) {
    ctx.openDialog({
      title: t("keys.delete_title", { name: k.label }),
      body: html`<p>${t("keys.delete_body")}</p>`,
      actions: [
        { label: t("action.cancel") },
        { label: t("keys.delete"), kind: "danger", run: async () => {
          try {
            st.data = await ctx.del(`keys/${k.id}`);
          } catch (err) {
            if (err.status === 409) throw new Error(t("keys.in_use", { tools: (err.details?.tools || []).join(", ") }));
            throw err;
          }
          delete st.tests[k.id];
          ctx.toast(t("keys.deleted", { name: k.label }));
          paint();
        } },
      ],
    });
  }

  const offs = [
    on(root, "click", "[data-verify]", (e, b) => act(async () => {
      const name = b.dataset.verify;
      try {
        st.verify[name] = await ctx.post(`providers/${name}/verify`);
      } catch (err) {
        st.verify[name] = { error: err.message };
      }
      paint();
      root.querySelector(`[data-verify="${name}"]`)?.focus();
    }, b)),
    on(root, "change", "[data-enable]", (e, el) => act(async () => {
      const name = el.dataset.enable;
      try {
        st.data = await ctx.post(`providers/${name}/enable`, { enabled: el.checked });
        ctx.toast(t(el.checked ? "prov.enabled" : "prov.disabled", { tool: toolOf(name)?.label || name }));
      } catch (err) {
        el.checked = !el.checked;
        const roles = err.details?.used_by;
        throw new Error(roles ? t("prov.in_use", { roles: roles.join(", ") }) : err.message);
      } finally {
        paint();
        root.querySelector(`[data-enable="${name}"]`)?.focus();
      }
    }, el)),
    on(root, "change", "[data-signin]", (e, el) => act(async () => {
      const name = el.dataset.signin;
      try {
        st.data = await ctx.post(`providers/${name}/signin`, { mode: el.value });
        ctx.toast(t("prov.mode_set", { tool: toolOf(name)?.label || name, mode: t(`prov.mode.${el.value}`) }));
      } catch (err) {
        throw new Error(err.status === 409 ? t("prov.need_key") : err.message);
      } finally {
        paint();
        root.querySelector(`[data-signin="${name}"]`)?.focus();
      }
    }, el)),
    on(root, "click", "[data-check]", (e, b) => {
      const { check: name, kind } = b.dataset;
      b.textContent = t("down.checking");
      return act(async () => {
        const r = await ctx.post("downs/check", { name, kind });
        ctx.toast(r.ok ? t("down.ok", { name }) : t("down.still", { name }));
        await load();
        paint();
      }, b);
    }),
    on(root, "click", "[data-find]", (e, b) => {
      b.textContent = t("models.finding");
      return act(async () => {
        st.find = await ctx.post("models/find");
        await loadModels();
        paint();
        root.querySelector("[data-find]")?.focus();
      }, b);
    }),
    on(root, "click", "[data-use]", (e, b) => act(async () => {
      const i = Number(b.dataset.use);
      const a = st.find.affected[i];
      const model = root.querySelector(`[data-choice="${i}"]`).value;
      await ctx.post("seats/model", { family: a.family, seat: a.seat, model });
      ctx.toast(t("models.used"));
      st.find = await ctx.post("models/find");
      await load();
      await loadModels();
      paint();
    }, b)),
    on(root, "submit", "[data-addtool]", async (ev, form) => {
      ev.preventDefault();
      const bin = form.elements.bin.value.trim();
      const model = form.elements.model.value.trim();
      st.add = { busy: true, bin, model };
      paint();
      try {
        const r = await ctx.post("tools/add", { bin, model });
        st.add = null;
        ctx.toast(t("addtool.ok", { tool: r.provider.label, s: fmtNumber(r.proof.seconds) }));
        await load();
        await loadModels();
      } catch (err) {
        st.add = { bin, model, error: { code: err.code || "bad_answer", params: err.details?.params || {} } };
      }
      paint();
      const f = root.querySelector("[data-addtool]");
      if (f && st.add) { f.elements.bin.value = st.add.bin; f.elements.model.value = st.add.model; }
    }),
    on(root, "click", "[data-save]", (e, b) => openSave(keyOf(b.dataset.save))),
    on(root, "click", "[data-delete]", (e, b) => openDelete(keyOf(b.dataset.delete))),
    on(root, "click", "[data-test]", (e, b) => act(async () => {
      const id = b.dataset.test;
      st.tests[id] = await ctx.post(`keys/${id}/test`);
      paint();
      root.querySelector(`[data-test="${id}"]`)?.focus();
    }, b)),
    on(root, "click", "[data-retry]", async () => { await load(); paint(); }),
  ];
  await load();
  await loadModels();
  paint();
  return () => offs.forEach((f) => f());
}
