// Start a company: the console's wizard for a folder with no company yet (`company open` / `company start` there).
// One step at a time, Back / Next: the product (name + a PRODUCT.md draft from the repo), the AI tools (detected,
// in preference order), the lead's family, then one core role per step (its onboarding questions; every pre-filled
// answer marked "from your files" or "suggestion", lib/onboard.js; Skip leaves the role's questions for the board),
// then a review and Create (POST setup/create = `company start --answers … --yes`). The review shows where the company
// keeps its records: recorded state (v2, the default) in a local data repo whose folder the CEO may change (GET
// setup/data checks it), or files only (v1) under Advanced. Nothing is written before Create. After it the console opens on Get started (Providers, Seats, Team).
import { html, render, $, $$, on } from "../lib/html.js";
import { fmtNumber, fmtDate, tn } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { pill, mono, roleBadge, roleName, errorState, busy } from "../lib/components.js";
import { questionField, liveMarks, fileList, roleDescription } from "../lib/onboard.js";

// The answers survive leaving the screen in this tab (a language switch re-mounts the view): kept here, in memory only.
let kept = null;

export async function view(root, ctx) {
  const { t } = ctx;
  const st = kept || { data: null, error: null, i: 0, product: "", md: "", mdEdited: false, tools: [], on: {}, family: "",
    familyPicked: false, answers: {}, skipped: {}, dataPath: "", dataEdited: false, files: false, where: null,
    research: null, skip: false, poll: null };

  async function load() {
    try {
      st.data = await ctx.get("setup");
      st.error = null;
    } catch (e) {
      st.error = e;
      return;
    }
    if (!st.data.setup) return;
    st.product = st.data.product || "";
    st.md = st.data.product_md?.text || "";
    st.tools = (st.data.tools || []).map((x) => x.name);
    st.tools.forEach((n) => { st.on[n] = !!tool(n).installed; });
    st.family = "";
    if (st.data.research) {
      st.family = st.data.research.proposal.lead_family;
      st.research = st.data.research;
    }
    st.where = st.data.data_default || null;
  }

  // ---- where the records go (state: v2 by default): the folder shown follows the product name until edited
  async function checkData() {
    const q = new URLSearchParams({ product: st.product.trim() });
    if (st.dataEdited && st.dataPath.trim()) q.set("data", st.dataPath.trim());
    try {
      st.where = await ctx.get(`setup/data?${q}`);
      if (!st.dataEdited) st.dataPath = st.where.path || "";
    } catch (e) {
      st.where = { path: st.dataPath, problem: e.message, files: false };
    }
  }
  const forcedFiles = () => !!st.where?.files;

  const tool = (n) => (st.data.tools || []).find((x) => x.name === n) || {};
  const chosen = () => st.tools.filter((n) => st.on[n]);
  const roles = () => (st.data.roles || []).filter((r) => (r.questions || []).length);
  const reach = (fam) => chosen().filter((n) => (tool(n).families || []).includes(fam));
  const proposal = () => (st.research?.status === "done" ? st.research.proposal : null);

  // ---- the lead step's research: the same job as the Seats page (POST seats/research), reused when one is fresh
  const onLead = () => steps()[st.i]?.id === "lead";
  function stopPoll() { clearTimeout(st.poll); st.poll = null; }
  function schedulePoll() {
    stopPoll();
    if (st.research?.status !== "running" || st.skip || !onLead() || !ctx.live()) return;
    st.poll = setTimeout(async () => {
      try { st.research = (await ctx.get("seats/research")).research || null; } catch { /* keep polling */ }
      if (st.research?.status === "done" && !st.familyPicked && !st.skip) st.family = st.research.proposal.lead_family;
      if (!ctx.live()) return;
      if (onLead()) paint(false);
      schedulePoll();
    }, 5000);
  }
  async function startResearch() {
    try {
      st.research = (await ctx.post("seats/research")).research;
    } catch (e) {
      if (e.status !== 409) { st.research = { status: "failed", problems: [] }; } else {
        try { st.research = (await ctx.get("seats/research")).research || null; } catch { st.research = null; }
      }
    }
    if (st.research?.status === "done" && !st.familyPicked && !st.skip) st.family = st.research.proposal.lead_family;
    if (onLead()) paint(false);
    schedulePoll();
  }

  function steps() {
    return [{ id: "product" }, { id: "tools" }, { id: "lead" },
      ...roles().map((r) => ({ id: "role", role: r })), { id: "review" }];
  }
  const stepTitle = (s) => (s.id === "role" ? t("setup.role.title", { role: roleName(s.role.role) }) : t(`setup.${s.id}.title`));

  // ---- keep what the current step's fields hold before leaving it
  function collect() {
    const s = steps()[st.i];
    if (s.id === "product") {
      st.product = $("#setup-name", root)?.value ?? st.product;
      const md = $("#setup-md", root);
      if (md) { st.mdEdited = st.mdEdited || md.value !== st.md; st.md = md.value; }
    } else if (s.id === "tools") {
      $$("[data-tool]", root).forEach((el) => { st.on[el.dataset.tool] = el.checked; });
    } else if (s.id === "lead") {
      const picked = $("input[name=setup-family]:checked", root);
      if (picked && picked.value !== st.family) { st.family = picked.value; st.familyPicked = true; }
    } else if (s.id === "review") {
      const dp = $("#setup-data", root);
      if (dp && dp.value !== st.dataPath) { st.dataPath = dp.value; st.dataEdited = !!dp.value.trim(); } // empty: the default again
      const f = $("#setup-files", root);
      if (f) st.files = f.checked;
    } else if (s.id === "role") {
      const a = (st.answers[s.role.role] = st.answers[s.role.role] || {});
      $$("textarea[data-n]", root).forEach((el) => { a[el.dataset.n] = el.value; });
    }
  }

  function problem() {
    const s = steps()[st.i];
    if (s.id === "product" && !st.product.trim()) return { field: "#setup-name", text: t("setup.product.name_needed") };
    if (s.id === "tools" && !chosen().length) return { field: "[data-tool]", text: t("setup.tools.needed") };
    if (s.id === "lead" && !st.family) return { field: "input[name=setup-family]", text: t("setup.lead.needed") };
    return null;
  }

  // ---- the steps
  function productStep() {
    const d = st.data.product_md || {};
    const files = d.files || [];
    return html`<div class="field">
        <label class="field__label" for="setup-name">${t("setup.product.name")}</label>
        <input class="input" id="setup-name" value="${st.product}" maxlength="80" autocomplete="off" spellcheck="false" aria-describedby="setup-name-hint">
        <p class="field__hint" id="setup-name-hint">${t("setup.product.name_hint")}</p>
      </div>
      ${d.exists ? html`<p class="notice notice--ok">${icon("check")}<span>${t("setup.product.md_kept")}</span></p>`
        : html`<div class="field">
          <label class="field__label" for="setup-md">${t("setup.product.md")}</label>
          <textarea class="input setup__md" id="setup-md" rows="14" maxlength="20000" spellcheck="false" dir="auto" aria-describedby="setup-md-mark">${st.md}</textarea>
          <p class="qmark" id="setup-md-mark">${files.length
            ? html`${pill(t("onboard.mark.files"), "info")}<span class="qmark__what">${t("onboard.mark.files_from")} ${fileList(files)}</span>`
            : html`<span class="qmark__what">${t("setup.product.md_template")}</span>`}</p>
          <p class="field__hint">${t("setup.product.md_hint")}</p>
        </div>`}`;
  }

  function toolsStep() {
    const n = st.tools.length;
    return html`<p class="field__hint">${t("setup.tools.hint")}</p>
      <ol class="setup-tools">${st.tools.map((name, i) => {
        const x = tool(name);
        return html`<li class="setup-tool">
          <input type="checkbox" id="tool-${name}" data-tool="${name}"${st.on[name] ? html` checked` : ""}>
          <label class="setup-tool__name" for="tool-${name}"><span>${x.label || name}</span> ${mono(name)}</label>
          <span class="setup-tool__state">${x.installed ? pill(t("setup.tools.installed"), "ok") : pill(t("setup.tools.missing"), "neutral")}
            <span class="muted">${(x.families || []).map((f) => mono(f))}</span></span>
          <span class="setup-tool__move">
            <button type="button" class="btn btn--quiet btn--icon btn--sm" data-move="${i}" data-by="-1" aria-label="${t("setup.tools.up", { tool: x.label || name })}"${i === 0 ? html` disabled` : ""}>${icon("up")}</button>
            <button type="button" class="btn btn--quiet btn--icon btn--sm" data-move="${i}" data-by="1" aria-label="${t("setup.tools.down", { tool: x.label || name })}"${i === n - 1 ? html` disabled` : ""}>${icon("down")}</button>
          </span>
        </li>`;
      })}</ol>`;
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

  function leadStep() {
    const prop = st.skip ? null : proposal();
    const running = !st.skip && st.research?.status === "running";
    const names = [...new Set([...(st.data.families || []), ...Object.keys(prop?.seats || {})])]
      .sort((a, b) => a.localeCompare(b));
    const radios = html`<fieldset class="setup-fams">
        <legend class="field__label">${t("setup.lead.legend")}</legend>
        ${names.map((f) => {
          const via = reach(f).map((n) => tool(n).label || n);
          return html`<label class="setup-fam">
            <input type="radio" name="setup-family" value="${f}"${f === st.family ? html` checked` : ""}>
            <span class="setup-fam__name">${mono(f)}</span>
            ${prop && f === prop.lead_family ? pill(t("onboard.mark.suggestion"), "warn") : ""}
            <span class="setup-fam__via${via.length ? "" : " muted"}">${via.length ? t("setup.lead.via", { tools: via.join(t("list.sep")) }) : t("setup.lead.unreached")}</span>
          </label>`;
        })}
      </fieldset>`;
    if (running) {
      return html`<p role="status">${t("setup.lead.researching")}</p>${famList(st.research)}
        <p><button type="button" class="btn btn--quiet" data-skip>${t("setup.lead.skip")}</button></p>`;
    }
    if (prop) {
      return html`<p>${t("setup.lead.found", { family: prop.lead_family, model: prop.roles.lead?.model || "" })}</p>
        <p lang="en" dir="auto" class="muted">${prop.roles.lead?.why || ""}</p>
        <p class="field__hint">${byLine(st.research)}</p>${radios}`;
    }
    return html`<p class="field__hint">${t(st.skip ? "setup.lead.choose" : "setup.lead.failed")}</p>${radios}`;
  }

  function roleStep(r) {
    const kept = st.answers[r.role] || {};
    return html`<div class="hire-head">${roleBadge({ role: r.role, status: "vacant" })}<p class="muted">${roleDescription(r.description, r.description_ar)}</p></div>
      ${st.skipped[r.role] ? html`<p class="notice notice--warn">${icon("alert")}<span>${t("setup.role.was_skipped")}</span></p>` : ""}
      <p>${t("setup.role.intro")}</p>
      <ol class="hire-qs">${r.questions.map((q) => questionField(q, `q-${r.role}-${q.n}`, kept[q.n]))}</ol>`;
  }

  function answersOf(r) {
    const kept = st.answers[r.role] || {};
    return r.questions.map((q) => ({ q, v: (kept[q.n] === undefined ? q.default || "" : kept[q.n]).trim() }));
  }

  function reviewStep() {
    const d = st.data.product_md || {};
    const builder = (st.data.roles || []).find((r) => !(r.questions || []).length);
    return html`<dl class="setup-sum">
        <div><dt>${t("setup.product.name")}</dt><dd><bdi>${st.product.trim()}</bdi></dd></div>
        <div><dt>${mono("PRODUCT.md")}</dt><dd>${d.exists ? t("setup.review.md_kept") : st.mdEdited ? t("setup.review.md_yours") : t("setup.review.md_draft")}</dd></div>
        <div><dt>${t("setup.tools.title")}</dt><dd>${chosen().map((n, i) => html`${i ? " → " : ""}${tool(n).label || n}`)}</dd></div>
        <div><dt>${t("setup.lead.title")}</dt><dd>${mono(st.family)}</dd></div>
      </dl>
      ${dataBlock()}
      <ul class="setup-roles">${roles().map((r) => {
        const a = answersOf(r);
        const answered = a.filter((x) => x.v && !st.skipped[r.role]).length;
        const guesses = st.skipped[r.role] ? 0 : a.filter((x) => x.v && x.q.source === "suggestion" && x.v === x.q.default).length;
        return html`<li class="setup-role">
          ${roleBadge({ role: r.role, status: "vacant", compact: true })}
          <span>${st.skipped[r.role] ? t("setup.review.skipped") : t("setup.review.answered", { n: fmtNumber(answered), of: fmtNumber(a.length) })}</span>
          ${guesses ? pill(tn("setup.review.guesses", guesses), "warn") : ""}
          <button type="button" class="btn btn--quiet btn--sm" data-goto="${r.role}">${t("setup.review.edit")}</button>
        </li>`;
      })}
      ${builder ? html`<li class="setup-role">${roleBadge({ role: builder.role, status: "vacant", compact: true })}<span class="muted">${t("setup.review.builder")}</span></li>` : ""}
      </ul>
      <p class="field__hint">${t("setup.review.after")}</p>`;
  }

  function dataBlock() {
    if (forcedFiles()) {
      return html`<section class="setup-data" aria-labelledby="setup-data-title">
        <h3 class="setup-data__title" id="setup-data-title">${t("setup.data.title")}</h3>
        <p class="notice">${icon("info")}<span>${t(st.where.why === "name" ? "setup.data.forced_name" : "setup.data.forced_tracked")}</span></p>
      </section>`;
    }
    const w = st.where || {};
    // the server's reason in the page's language (problem_code); its English text only for a code this page lacks
    // folder paths keep their left-to-right order inside an Arabic sentence (Unicode LRI … PDI isolates)
    const args = Object.fromEntries(Object.entries(w.problem_args || {}).map(([k, v]) => [k, `\u2066${v}\u2069`]));
    const coded = w.problem_code && t(`setup.data.problem.${w.problem_code}`, args);
    const problem = !st.files && w.problem && (coded && coded !== `setup.data.problem.${w.problem_code}` ? coded : w.problem);
    return html`<section class="setup-data" aria-labelledby="setup-data-title">
      <h3 class="setup-data__title" id="setup-data-title">${t("setup.data.title")}</h3>
      ${st.files ? html`<p class="field__hint">${t("setup.data.files_on")}</p>` : html`<div class="field">
        <label class="field__label" for="setup-data">${t("setup.data.folder")}</label>
        <input class="input mono" id="setup-data" value="${st.dataPath}" autocomplete="off" spellcheck="false" dir="ltr"
          aria-describedby="setup-data-hint${problem ? " setup-data-problem" : ""}"${problem ? html` aria-invalid="true"` : ""}>
        <p class="field__hint" id="setup-data-hint">${t("setup.data.hint")}</p>
        ${problem ? html`<p class="field__error" id="setup-data-problem" role="alert">${problem}</p>` : ""}
      </div>`}
      <details class="setup-data__adv"${st.files ? html` open` : ""}>
        <summary>${t("setup.data.advanced")}</summary>
        <label class="setup-data__files"><input type="checkbox" id="setup-files"${st.files ? html` checked` : ""}>
          <span>${t("setup.data.files")}</span></label>
        <p class="field__hint">${t("setup.data.files_hint")}</p>
      </details>
    </section>`;
  }

  function body(s) {
    if (s.id === "product") return productStep();
    if (s.id === "tools") return toolsStep();
    if (s.id === "lead") return leadStep();
    if (s.id === "role") return roleStep(s.role);
    return reviewStep();
  }

  function paint(focus = true) {
    if (!ctx.live()) return;
    if (!st.data) {
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    if (!st.data.setup) {
      render(root, html`<p class="notice notice--ok">${icon("check")}<span>${t("setup.exists")}</span> <a href="#/start">${t("nav.start")}</a></p>`);
      return;
    }
    const all = steps();
    const s = all[st.i];
    const last = st.i === all.length - 1;
    render(root, html`<div class="setup">
      <p class="section__lead">${t("setup.lead_text")} ${mono(st.data.root || "")}</p>
      <ol class="setup-steps" aria-label="${t("setup.steps")}">${all.map((x, i) => html`<li class="setup-steps__item${i < st.i ? " is-done" : ""}"${i === st.i ? html` aria-current="step"` : ""}>
        <span class="setup-steps__n num">${fmtNumber(i + 1)}</span><span class="setup-steps__label">${x.id === "role" ? roleName(x.role.role) : stepTitle(x)}</span></li>`)}</ol>
      <section class="card setup__card" aria-labelledby="setup-step-title">
        <p class="setup__count">${t("setup.count", { n: fmtNumber(st.i + 1), of: fmtNumber(all.length) })}</p>
        <h2 class="section__title" id="setup-step-title" tabindex="-1">${stepTitle(s)}</h2>
        <div class="setup__body">${body(s)}</div>
        <p class="field__error" id="setup-error" role="alert" hidden></p>
        <div class="setup__actions">
          ${st.i > 0 ? html`<button type="button" class="btn btn--secondary" data-back>${icon("chevron", { cls: "icon--back" })}${t("setup.back")}</button>` : html`<span></span>`}
          <span class="setup__actions-end">
            ${s.id === "role" ? html`<button type="button" class="btn btn--quiet" data-skip>${t("setup.role.skip")}</button>` : ""}
            ${last ? html`<button type="button" class="btn btn--primary" data-create>${icon("check")}${t("setup.create")}</button>`
              : html`<button type="button" class="btn btn--primary" data-next>${t("setup.next")}${icon("chevron")}</button>`}
          </span>
        </div>
      </section>
    </div>`);
    if (s.id === "role") {
      offMarks();
      offMarks = liveMarks($(".setup__body", root), (n) => s.role.questions.find((q) => String(q.n) === String(n)));
    }
    if (focus) $("#setup-step-title", root)?.focus({ preventScroll: false });
  }
  let offMarks = () => {};

  function showError(text, field) {
    const el = $("#setup-error", root);
    if (el) { el.textContent = text || ""; el.hidden = !text; }
    const f = field && $(field, root);
    if (f) { f.setAttribute("aria-invalid", "true"); f.focus(); }
  }

  function go(to) {
    collect();
    const s = steps()[st.i];
    if (to > st.i) {
      const p = problem();
      if (p) { showError(p.text, p.field); return; }
      if (s.id === "role" && st.skipped[s.role.role]) delete st.skipped[s.role.role];
    }
    st.i = Math.max(0, Math.min(steps().length - 1, to));
    stopPoll();
    if (onLead() && !st.research && !st.skip) startResearch();
    else if (onLead()) schedulePoll();
    if (steps()[st.i].id === "review") checkData().then(() => paint(false));
    paint();
  }

  async function create(btn) {
    collect();
    const body = { product: st.product.trim(), providers: chosen(), lead_family: st.family,
      product_md: st.data.product_md?.exists ? null : st.md, roles: {}, files: st.files || forcedFiles(),
      research: st.research?.status === "done" && !st.skip ? st.research.id : null,
      data: !st.files && st.dataEdited && st.dataPath.trim() ? st.dataPath.trim() : null };
    if (!body.files) {
      await checkData();
      if (st.where?.problem) { paint(false); $("#setup-data", root)?.focus(); return; }
    }
    roles().forEach((r) => {
      if (st.skipped[r.role]) return;
      body.roles[r.role] = Object.fromEntries(answersOf(r).filter((x) => x.v).map((x) => [String(x.q.n), x.v]));
    });
    busy(btn, true);
    try {
      const res = await ctx.post("setup/create", body);
      st.created = true;
      ctx.toast(t("setup.done", { product: res.product }));
      (res.problems || []).forEach((m) => ctx.toast(m, { kind: "error" }));
      await ctx.refreshMeta();
      const mark = document.querySelector(".mark__product");
      if (mark) mark.textContent = res.product;
      location.hash = "#/start";
    } catch (e) {
      showError(t("setup.failed", { message: e.message }));
    } finally {
      busy(btn, false);
    }
  }

  const offs = [
    on(root, "click", "[data-next]", () => go(st.i + 1)),
    on(root, "click", "[data-back]", () => go(st.i - 1)),
    on(root, "click", "[data-skip]", () => {
      const s = steps()[st.i];
      if (s.id === "lead") { st.skip = true; stopPoll(); paint(false); return; }
      collect();
      st.skipped[s.role.role] = true;
      st.i += 1;
      paint();
    }),
    on(root, "change", "#setup-data", async () => { collect(); await checkData(); paint(false); $("#setup-data", root)?.focus(); }),
    on(root, "change", "#setup-files", () => { collect(); paint(false); $("#setup-files", root)?.focus(); }),
    on(root, "click", "[data-goto]", (e, b) => {
      collect();
      st.i = steps().findIndex((x) => x.id === "role" && x.role.role === b.dataset.goto);
      paint();
    }),
    on(root, "click", "[data-move]", (e, b) => {
      collect();
      const i = Number(b.dataset.move);
      const j = i + Number(b.dataset.by);
      if (j < 0 || j >= st.tools.length) return;
      [st.tools[i], st.tools[j]] = [st.tools[j], st.tools[i]];
      paint(false);
      $(`[data-move="${j}"][data-by="${b.dataset.by}"]`, root)?.focus() || $(`[data-move="${j}"]`, root)?.focus();
    }),
    on(root, "input", "#setup-name", (e, el) => {
      el.removeAttribute("aria-invalid");
      const md = $("#setup-md", root);
      // the draft's title follows the name until the CEO edits the draft
      if (md && !st.mdEdited && md.value === st.md) {
        st.md = st.md.replace(/^# Product: .*$/m, `# Product: ${el.value.trim()}`);
        md.value = st.md;
      }
    }),
    on(root, "input", "#setup-md", () => { st.mdEdited = true; }),
    on(root, "change", "[data-tool]", () => showError("")),
    on(root, "click", "[data-create]", (e, b) => create(b)),
    on(root, "click", "[data-retry]", async () => { await load(); paint(); }),
  ];
  if (!kept || !st.data?.setup) await load();
  paint(false);
  if (onLead()) schedulePoll();
  return () => {
    if (st.data?.setup && !st.created) { collect(); kept = st; } else kept = null;
    stopPoll();
    offMarks();
    offs.forEach((f) => f());
  };
}
