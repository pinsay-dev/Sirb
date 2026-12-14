// Seats: which model family each hired role runs on. The lead's family, then per role: runs on (automatic or a
// family), variant, backup; checked live against the same rules the server applies (recommend.validate), saved
// together with Apply. "Suggest seats with AI" runs the seat research (each family's model researches, the best-ranked
// one writes the table) and shows it with its sources; nothing changes until Apply.
import { html, render, on } from "../lib/html.js";
import { fmtNumber, fmtDate } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { roleBadge, roleName, pill, mono, section, emptyState, errorState, busy } from "../lib/components.js";

const SEAT_KEY = { high: "planning", mid: "mid", low: "low" };

export async function view(root, ctx) {
  const { t } = ctx;
  const st = { data: null, error: null, draft: null, serverIssues: [], research: null, poll: null };

  async function load() {
    try {
      st.data = await ctx.get("seats");
      st.error = null;
      reset();
      st.research = (await ctx.get("seats/research").catch(() => ({}))).research || null;
    } catch (e) {
      st.error = e;
    }
  }

  function reset() {
    const d = st.data;
    st.draft = { lead_family: d.lead_family, roles: {} };
    d.rows.forEach((r) => {
      st.draft.roles[r.role] = { seat_family: r.seat_family || null, variant: r.variant || null, backup: [...(r.backup || [])] };
    });
    st.serverIssues = [];
  }

  const fams = () => Object.keys(st.data.families || {});
  const keysOf = (row) => row.tier.map((x) => SEAT_KEY[x]).filter(Boolean);
  const reachable = (f, keys) => keys.every((k) => ((st.data.families[f] || {}).reach || {})[k]);
  const param = (p) => Object.fromEntries(Object.entries(p || {}).map(([k, v]) =>
    [k, Array.isArray(v) ? v.join(" / ") : k === "role" ? roleName(v) : v]));
  const say = (item) => t(item.key, param(item.params));

  function changedRoles() {
    const out = {};
    st.data.rows.forEach((r) => {
      const d = st.draft.roles[r.role];
      const o = { seat_family: r.seat_family || null, variant: r.variant || null, backup: r.backup || [] };
      if (d.seat_family !== o.seat_family || d.variant !== o.variant || d.backup.join() !== o.backup.join()) out[r.role] = d;
    });
    return out;
  }
  const leadChanged = () => st.draft.lead_family !== st.data.lead_family;

  // Same rules as company/lib/recommend.py validate(): violations block Apply, warnings do not.
  function check(row) {
    const lead = st.draft.lead_family;
    const d = st.draft.roles[row.role];
    const issues = [];
    const sf = d.seat_family;
    if (sf && row.not_lead && sf === lead) issues.push({ level: "danger", key: "seat.violation_lead_family", params: { family: sf } });
    const primary = sf || (row.tier.includes("high") && !row.not_lead ? lead : null);
    if (primary && d.backup.includes(primary)) issues.push({ level: "danger", key: "seat.backup_same", params: { family: primary } });
    if (row.not_lead && d.backup.includes(lead)) issues.push({ level: "danger", key: "seat.backup_lead", params: { family: lead } });
    if (sf && !reachable(sf, keysOf(row))) issues.push({ level: "warn", key: "seat.unreachable", params: { family: sf } });
    const shared = (row.seats || []).find((s) => s.one_family);
    if (shared) issues.push({ level: "warn", key: "seat.one_family_short", params: { family: shared.one_family } });
    st.serverIssues.filter((v) => v.role === row.role && !issues.some((i) => i.key === v.key))
      .forEach((v) => issues.push({ level: "danger", key: v.key, params: v.params }));
    return issues;
  }

  function variantsFor(row, fam) {
    if (!fam) return [];
    const v = (st.data.families[fam] || {}).variants || {};
    return [...new Set(keysOf(row).flatMap((k) => v[k] || []))];
  }

  function familyOptions(row, value, { auto }) {
    const lead = st.draft.lead_family;
    return html`${auto ? html`<option value=""${value ? "" : html` selected`}>${t(auto)}</option>` : ""}
      ${fams().map((f) => {
        const blocked = row && row.not_lead && f === lead;
        const down = row ? !reachable(f, keysOf(row)) : !reachable(f, ["planning"]);
        const label = blocked ? t("seats.opt_lead", { family: f }) : down ? t("seats.opt_down", { family: f }) : f;
        return html`<option value="${f}"${value === f ? html` selected` : ""}${blocked ? html` disabled` : ""}>${label}</option>`;
      })}`;
  }

  function seatNow(row) {
    return html`<div class="seat-now">${(row.seats || []).map((s) => html`<span>${s.error
      ? pill(t("seats.no_seat"), "danger", html`title="${s.error}"`)
      : html`<span class="muted">${t(`tier.${s.tier}`)}</span> ${mono(s.model_id)}`}</span>`)}</div>`;
  }

  function rowHtml(row) {
    const d = st.draft.roles[row.role];
    const issues = check(row);
    const vars = variantsFor(row, d.seat_family || (row.seats[0] || {}).family);
    const dirty = !!changedRoles()[row.role];
    return html`<tr class="${dirty ? "is-dirty" : ""}${issues.some((i) => i.level === "danger") ? " is-bad" : ""}">
      <th scope="row">${roleBadge({ role: row.role, dept: row.dept, compact: true })}</th>
      <td><span class="tiers">${row.tier.map((x) => pill(t(`tier.${x}`), "neutral"))}${row.not_lead ? pill(t("seats.not_lead"), "info") : ""}</span></td>
      <td><select class="select" data-k="seat_family" data-role="${row.role}" aria-label="${t("seats.runs_on_for", { role: roleName(row.role) })}">${familyOptions(row, d.seat_family, { auto: "seats.auto" })}</select></td>
      <td><select class="select" data-k="variant" data-role="${row.role}" aria-label="${t("seats.variant_for", { role: roleName(row.role) })}"${vars.length ? "" : html` disabled`}>
        <option value=""${d.variant ? "" : html` selected`}>${t("seats.default")}</option>
        ${[...new Set([...vars, ...(d.variant ? [d.variant] : [])])].map((v) => html`<option value="${v}"${d.variant === v ? html` selected` : ""}>${v}</option>`)}
      </select></td>
      <td><select class="select" data-k="backup" data-role="${row.role}" aria-label="${t("seats.backup_for", { role: roleName(row.role) })}">
        <option value=""${d.backup.length ? "" : html` selected`}>${t("seats.no_backup")}</option>
        ${fams().map((f) => html`<option value="${f}"${d.backup[0] === f ? html` selected` : ""}>${f}</option>`)}
      </select>${d.backup.length > 1 ? html`<span class="muted seat-more">+ ${mono(d.backup.slice(1).join(" / "))}</span>` : ""}</td>
      <td>${seatNow(row)}</td>
      <td class="seat-check" aria-live="polite">${issues.length
        ? issues.map((i) => html`<p class="seat-issue seat-issue--${i.level}">${icon("alert")}<span>${say(i)}</span></p>`)
        : dirty ? pill(t("seats.changed"), "accent") : html`<span class="ok-mark">${icon("check", { label: t("seats.ok") })}</span>`}</td>
    </tr>`;
  }

  function familiesTable() {
    const f = st.data.families || {};
    return html`<div class="table-wrap"><table class="table">
      <thead><tr><th scope="col">${t("seats.family")}</th><th scope="col">${t("tier.high")}</th><th scope="col">${t("tier.mid")}</th><th scope="col">${t("tier.low")}</th></tr></thead>
      <tbody>${Object.entries(f).map(([name, x]) => html`<tr>
        <th scope="row">${mono(name)}${name === st.draft.lead_family ? html` ${pill(t("seats.lead_family_pill"), "accent")}` : ""}</th>
        ${["planning", "mid", "low"].map((k) => html`<td>${x.seats[k] ? mono(x.seats[k]) : "–"} ${x.reach[k] ? "" : pill(t("seats.down"), "danger")}</td>`)}
      </tr>`)}</tbody>
    </table></div>`;
  }

  const famList = (r) => html`<ul class="research-fams">${Object.entries(r.families || {}).map(([family, f]) => html`<li>
    ${mono(family)} ${mono(f.model)} <span class="muted">${t("research.via", { tool: f.tool })}</span>
    ${pill(t(`research.state.${f.state}`), f.state === "done" ? "ok" : f.state === "failed" ? "danger" : "info")}
    ${f.state === "failed" && f.detail ? html`<span lang="en" dir="auto" class="muted">${f.detail}</span>` : ""}</li>`)}</ul>`;

  const byLine = (r) => {
    const fams = Object.entries(r.families || {}).filter(([, f]) => f.state === "done")
      .map(([family, f]) => `${family} · ${f.model}`).join(t("list.sep"));
    const w = r.writer || {};
    return t("research.by", { families: fams, writer: `${w.family} · ${w.model}`, when: fmtDate(r.finished) });
  };

  const sourcesOf = (list) => (list || []).length ? html`<ul class="research-sources">${list.map((x) => html`<li>
    ${/^https?:\/\//i.test(x.url || "") ? html`<a href="${x.url}" target="_blank" rel="noopener noreferrer">${x.title}</a>` : x.title}
    <span class="muted">${x.date || ""}</span></li>`)}</ul>` : "–";

  // one model, or each tier's model when the role runs on several tiers (a builder on low and mid)
  const perTier = (tm, model) => Object.keys(tm || {}).length > 1
    ? html`${Object.entries(tm).map(([tr, m], i) => html`${i ? " / " : ""}<span class="muted">${t(`tier.${tr}`)}</span> ${mono(m)}`)}`
    : mono(model);

  function researchRows(r) {
    const roles = r.proposal?.roles || {};
    return st.data.rows.filter((row) => roles[row.role]).map((row) => {
      const e = roles[row.role];
      return html`<tr>
        <th scope="row">${roleBadge({ role: row.role, compact: true })}</th>
        <td>${mono(e.family)}</td><td>${perTier(e.tier_models, e.model)}</td>
        <td>${e.backup_family ? html`${mono(e.backup_family)} · ${perTier(e.backup_tier_models, e.backup_model)}` : "–"}</td>
        <td><span lang="en" dir="auto">${e.why || ""}</span></td>
        <td>${sourcesOf(e.sources)}</td></tr>`;
    });
  }

  function researchSection() {
    const r = st.research;
    if (!r) return "";
    let body;
    if (r.status === "running") {
      body = html`<p role="status">${t("research.running")}</p>${famList(r)}`;
    } else if (r.status === "done") {
      body = html`<p>${byLine(r)}</p>
        <div class="table-wrap"><table class="table research-table">
          <thead><tr><th scope="col">${t("seats.role")}</th><th scope="col">${t("research.family")}</th><th scope="col">${t("research.model")}</th><th scope="col">${t("seats.backup")}</th><th scope="col">${t("research.why")}</th><th scope="col">${t("research.sources")}</th></tr></thead>
          <tbody>${researchRows(r)}</tbody></table></div>
        <p><button type="button" class="btn btn--primary" data-research-apply>${icon("check")}${t("research.apply")}</button>
          <button type="button" class="btn btn--quiet" data-suggest>${t("research.again")}</button></p>`;
    } else {
      body = html`<div class="notice notice--danger"><p>${t("research.failed")}</p>
        <ul>${(r.problems || []).map((p) => html`<li>${p.key.startsWith("seat.") ? say(p) : t(`research.problem.${p.key.replace(/^research\./, "")}`, p.params)}</li>`)}</ul></div>
        <p><button type="button" class="btn btn--secondary" data-suggest>${t("research.again")}</button></p>`;
    }
    return section(t("research.title"), body, "", "sec-research");
  }

  function schedulePoll() {
    clearTimeout(st.poll);
    st.poll = null;
    if (st.research?.status !== "running" || !ctx.live()) return;
    st.poll = setTimeout(async () => {
      try { st.research = (await ctx.get("seats/research")).research || null; } catch { /* keep polling */ }
      paint();
      schedulePoll();
    }, 5000);
  }

  async function startResearch(btn) {
    busy(btn, true);
    try {
      st.research = (await ctx.post("seats/research")).research;
    } catch (e) {
      if (e.status === 409) {
        try { st.research = (await ctx.get("seats/research")).research || null; } catch (e2) { ctx.toast(e2.message, { kind: "error" }); }
      } else {
        ctx.toast(e.message, { kind: "error" });
      }
    } finally {
      busy(btn, false);
    }
    paint();
    schedulePoll();
  }

  async function applyResearch(btn) {
    busy(btn, true);
    try {
      st.data = await ctx.post("seats/research/apply", { id: st.research.id });
      reset();
      ctx.toast(t("seats.applied"));
      paint();
    } catch (e) {
      if (e.status === 422 && e.details?.violations) {
        st.serverIssues = e.details.violations;
        paint();
        ctx.toast(t("seats.rejected"), { kind: "error" });
      } else {
        ctx.toast(e.message, { kind: "error" });
      }
    } finally {
      busy(btn, false);
    }
  }

  function paint() {
    if (!ctx.live()) return;
    if (!st.data) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    const d = st.data;
    const nChanged = Object.keys(changedRoles()).length + (leadChanged() ? 1 : 0);
    const bad = d.rows.some((r) => check(r).some((i) => i.level === "danger"));
    const focusSel = document.activeElement?.dataset?.role
      ? `[data-k="${document.activeElement.dataset.k}"][data-role="${document.activeElement.dataset.role}"]`
      : document.activeElement?.id === "lead-family" ? "#lead-family" : null;
    const warnings = [...(d.warnings || [])];
    render(root, html`
      ${researchSection()}
      ${warnings.length ? html`<div class="notice notice--warn">${icon("alert")}<ul>${warnings.map((w) => html`<li>${roleName(w.role)}: ${say(w)}</li>`)}</ul></div>` : ""}
      ${section(t("seats.title"), html`
        <div class="lead-row">
          <label class="field lead-field"><span class="field__label">${t("seats.lead_family")}</span>
            <select class="select" id="lead-family" aria-describedby="lead-hint">${familyOptions(null, st.draft.lead_family, {})}</select>
            <span class="field__hint" id="lead-hint">${t("seats.lead_hint")}</span></label>
        </div>
        ${d.rows.length ? html`<div class="table-wrap"><table class="table seat-table">
          <thead><tr><th scope="col">${t("seats.role")}</th><th scope="col">${t("team.tier")}</th><th scope="col">${t("seats.runs_on")}</th><th scope="col">${t("seats.variant")}</th><th scope="col">${t("seats.backup")}</th><th scope="col">${t("seats.now")}</th><th scope="col">${t("seats.check")}</th></tr></thead>
          <tbody>${d.rows.map(rowHtml)}</tbody>
        </table></div>` : emptyState(t("seats.empty"))}
        ${nChanged ? html`<div class="changebar" role="region" aria-label="${t("seats.pending")}">
          <span>${t("seats.n_changes", { n: fmtNumber(nChanged) })}${bad ? html` · <strong>${t("seats.fix_first")}</strong>` : ""}</span>
          <span class="changebar__actions">
            <button type="button" class="btn btn--quiet" data-discard>${t("seats.discard")}</button>
            <button type="button" class="btn btn--primary" data-apply${bad ? html` disabled` : ""}>${icon("check")}${t("seats.apply")}</button>
          </span></div>` : ""}`,
        html`<button type="button" class="btn btn--secondary" data-suggest>${icon("wand")}${t("seats.suggest")}</button>`, "sec-seats")}
      ${section(t("seats.families"), html`<p class="section__lead">${t("seats.families_lead")}</p>${familiesTable()}`, "", "sec-families")}`);
    if (focusSel) root.querySelector(focusSel)?.focus();
  }

  function setField(role, k, v) {
    const d = st.draft.roles[role];
    if (k === "backup") d.backup = v ? [v] : [];
    else d[k] = v || null;
    if (k === "seat_family") {
      const row = st.data.rows.find((r) => r.role === role);
      if (d.variant && !variantsFor(row, d.seat_family || (row.seats[0] || {}).family).includes(d.variant)) d.variant = null;
    }
    st.serverIssues = st.serverIssues.filter((i) => i.role !== role);
  }

  async function apply(body, btn) {
    busy(btn, true);
    try {
      st.data = await ctx.post("seats/apply", body);
      reset();
      ctx.toast(t("seats.applied"));
      paint();
      root.querySelector("[data-suggest]")?.focus();
      return true;
    } catch (e) {
      if (e.status === 422 && e.details?.violations) {
        st.serverIssues = e.details.violations;
        paint();
      }
      throw new Error(e.status === 422 ? t("seats.rejected") : e.message);
    } finally {
      busy(btn, false);
    }
  }

  const offs = [
    on(root, "change", "select[data-k]", (e, el) => { setField(el.dataset.role, el.dataset.k, el.value); paint(); }),
    on(root, "change", "#lead-family", (e, el) => { st.draft.lead_family = el.value; paint(); }),
    on(root, "click", "[data-discard]", () => { reset(); paint(); }),
    on(root, "click", "[data-apply]", (e, b) => {
      const body = { roles: changedRoles() };
      if (leadChanged()) body.lead_family = st.draft.lead_family;
      apply(body, b).catch((err) => ctx.toast(err.message, { kind: "error" }));
    }),
    on(root, "click", "[data-suggest]", (e, b) => startResearch(b)),
    on(root, "click", "[data-research-apply]", (e, b) => applyResearch(b)),
    on(root, "click", "[data-retry]", async () => { await load(); paint(); }),
  ];
  await load();
  paint();
  schedulePoll();
  return () => { clearTimeout(st.poll); st.poll = null; offs.forEach((f) => f()); };
}
