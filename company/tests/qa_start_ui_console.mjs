// qa's browser check for "start a company from the console" (work folder 2026-11-30-company-start-ui, QA-PLAN.md
// AC10-AC11), driven by test_qa_start_ui_console.py against throwaway folders' `company serve` on free ports (never
// :8795). Expected texts come from ui/i18n/{en,ar}.json. Prints one JSON line: {checks: [{name, ok, detail}], body}
// (`body`: the request Create sent, for the Python side to compare with `company start --answers … --yes`).
// Usage: node qa_start_ui_console.mjs <params.json>
//   params: {walk, empty, hired: console base URLs; kit, evidence, playwright, chromium (optional binary)}
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const params = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const require = createRequire(import.meta.url);
const { chromium } = require(params.playwright);
const I18N = Object.fromEntries(["en", "ar"].map((l) => [l, JSON.parse(fs.readFileSync(path.join(params.kit, "ui", "i18n", `${l}.json`), "utf8"))]));
const t = (lang, key, vars = {}) => String(I18N[lang][key] ?? `<missing ${key}>`).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
const norm = (s) => String(s).replace(/\s+/g, " ").trim();
const checks = [];
let createBody = null;
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name, ok: false, detail: String((e && e.message) || e).slice(0, 800) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const shot = (page, name, full = true) => page.screenshot({ path: path.join(params.evidence, `start-ui-${name}.png`), fullPage: full });

async function open(browser, base, { lang = "en", theme = "light", hash = "#/", width = 1440, height = 1000, reduce = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, reducedMotion: reduce ? "reduce" : "no-preference" });
  await ctx.addInitScript(([l, th]) => {
    try { if (!sessionStorage.getItem("qa.init")) { localStorage.setItem("company.lang", l); localStorage.setItem("company.theme", th); sessionStorage.setItem("qa.init", "1"); } } catch {}
  }, [lang, theme]);
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(base + "/app/" + hash);
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(800);
  return { ctx, page, errors };
}

const count = async (page) => norm(await page.locator(".setup__count").innerText());
const title = async (page) => norm(await page.locator("#setup-step-title").innerText());
const next = async (page) => { await page.locator("[data-next]").click(); await page.waitForTimeout(250); };
const back = async (page) => { await page.locator("[data-back]").click(); await page.waitForTimeout(250); };
const marks = (page) => page.locator(".setup__body .qmark, dialog .qmark, [role=dialog] .qmark");
const dir = (page) => page.evaluate(() => document.documentElement.dir || getComputedStyle(document.documentElement).direction);
const noSideScroll = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1);
const STEPS = 9; // product, tools, lead, pm, lead, reviewer, qa, devops, review

const browser = await chromium.launch(params.chromium ? { executablePath: params.chromium } : {});
try {
  // ---------------------------------------------------------------- AC10: the whole wizard on a React Native repo
  {
    const L = "en";
    const { ctx, page, errors } = await open(browser, params.walk, { lang: L });
    page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/api/setup/create")) createBody = JSON.parse(r.postData() || "null"); });
    await check("ac10 opens on Start a company, alone", async () => {
      await page.locator("#setup-step-title").waitFor({ timeout: 15000 });
      const nav = await page.locator(".nav__item").allInnerTexts();
      must(nav.length === 1 && norm(nav[0]) === t(L, "nav.setup"), `nav: ${JSON.stringify(nav)}`);
      must(await count(page) === t(L, "setup.count", { n: 1, of: STEPS }), `count: ${await count(page)}`);
      must(await page.locator(".setup-steps__item").count() === STEPS, "steps list");
      must(await page.locator(".setup-steps__item").first().getAttribute("aria-current") === "step", "aria-current");
      must(norm(await page.locator(".setup").innerText()).includes(norm(t(L, "setup.lead_text"))), "lead text");
      must(await page.locator("[data-back]").count() === 0, "Back on step 1");
      return "ok";
    });
    await check("ac10 product step: name and a PRODUCT.md draft marked from your files", async () => {
      must(await page.locator("#setup-name").inputValue() === "bakery", "name");
      const md = await page.locator("#setup-md").inputValue();
      must(md.includes("A small ordering app for local bakeries"), "draft has no README paragraph");
      const mark = norm(await page.locator("#setup-md-mark").innerText());
      must(mark.includes(t(L, "onboard.mark.files")) && mark.includes("README.md") && mark.includes("package.json"), `mark: ${mark}`);
      await page.locator("#setup-name").fill("");
      await next(page);
      must(await count(page) === t(L, "setup.count", { n: 1, of: STEPS }), "moved on with no name");
      must(norm(await page.locator("#setup-error").innerText()) === t(L, "setup.product.name_needed"), "no name error");
      must(await page.locator("#setup-name").getAttribute("aria-invalid") === "true", "aria-invalid");
      await page.locator("#setup-name").fill("Bakery");
      must((await page.locator("#setup-md").inputValue()).split("\n")[0] === "# Product: Bakery", "the draft's title does not follow the name");
      await shot(page, "walk-1-product-en-light");
      await next(page);
      return "ok";
    });
    await check("ac10 tools step: installed first, untick, reorder", async () => {
      must(await title(page) === t(L, "setup.tools.title"), "title");
      const order = await page.locator("[data-tool]").evaluateAll((els) => els.map((e) => [e.dataset.tool, e.checked]));
      must(JSON.stringify(order) === JSON.stringify([["agy", true], ["opencode", true], ["claude", false], ["codex", false]]), `tools: ${JSON.stringify(order)}`);
      const states = norm(await page.locator(".setup-tools").innerText());
      must(states.includes(t(L, "setup.tools.installed")) && states.includes(t(L, "setup.tools.missing")), "Installed / Not found");
      for (const n of ["agy", "opencode"]) await page.locator(`[data-tool="${n}"]`).uncheck();
      await next(page);
      must(norm(await page.locator("#setup-error").innerText()) === t(L, "setup.tools.needed"), "no tools error");
      for (const n of ["agy", "opencode", "claude"]) await page.locator(`[data-tool="${n}"]`).check();
      await page.getByRole("button", { name: t(L, "setup.tools.up", { tool: "OpenCode" }) }).click();
      const now = await page.locator("[data-tool]").evaluateAll((els) => els.map((e) => e.dataset.tool));
      must(JSON.stringify(now) === JSON.stringify(["opencode", "agy", "claude", "codex"]), `after move: ${now}`);
      await shot(page, "walk-2-tools-en-light");
      await next(page);
      return "ok";
    });
    await check("ac10 lead step: the suggested family is marked, with its rule", async () => {
      must(await title(page) === t(L, "setup.lead.title"), "title");
      const fams = await page.locator("input[name=setup-family]").evaluateAll((els) => els.map((e) => [e.value, e.checked]));
      must(JSON.stringify(fams.map((f) => f[0])) === JSON.stringify(["claude", "gpt", "gemini", "glm"]), `families: ${fams}`);
      must(fams.find((f) => f[1])[0] === "claude", "claude not picked");
      const claude = norm(await page.locator(".setup-fam", { has: page.locator("input[value=claude]") }).innerText());
      must(claude.includes(t(L, "onboard.mark.suggestion")), "claude has no Suggestion mark");
      const gpt = norm(await page.locator(".setup-fam", { has: page.locator("input[value=gpt]") }).innerText());
      must(!gpt.includes(t(L, "onboard.mark.suggestion")) && gpt.includes(t(L, "setup.lead.unreached")), `gpt: ${gpt}`);
      must(norm(await page.locator(".setup__body").innerText()).includes(norm(t(L, "setup.lead.rule", { family: "claude" }))), "no rule");
      await next(page);
      return "ok";
    });
    await check("ac10 one role per step, every answer marked", async () => {
      must(await count(page) === t(L, "setup.count", { n: 4, of: STEPS }), "pm is not step 4");
      const pmMarks = await marks(page).count();
      must(pmMarks === await page.locator(".setup__body textarea[data-n]").count() && pmMarks > 0, "a pm question without a mark");
      await next(page);
      must(await count(page) === t(L, "setup.count", { n: 5, of: STEPS }), "lead is not step 5");
      const qs = page.locator(".setup__body .qfield");
      const q1 = norm(await qs.nth(0).innerText()); const q2 = norm(await qs.nth(1).innerText()); const q3 = norm(await qs.nth(2).innerText());
      must(q1.includes(t(L, "onboard.mark.files")) && q1.includes("package.json"), `lead Q1: ${q1}`);
      must(await qs.nth(1).locator("textarea").inputValue() === "npm run test; npm run lint", "lead Q2 value");
      must(q2.includes(t(L, "onboard.mark.files")) && q2.includes("package.json"), `lead Q2: ${q2}`);
      must(q3.includes(t(L, "onboard.mark.suggestion")) && q3.includes(t(L, "onboard.mark.suggestion_hint")), `lead Q3: ${q3}`);
      for (const m of await marks(page).evaluateAll((els) => els.map((e) => e.dataset.source))) must(["files", "suggestion", ""].includes(m), `source ${m}`);
      must(!/playwright|cypress|detox/i.test(norm(await page.locator(".setup__body").innerText())), "a test tool no file shows");
      await qs.nth(2).locator("textarea").fill("auth, payments, the data layer");
      must(norm(await qs.nth(2).locator(".qmark").innerText()) === t(L, "onboard.mark.yours"), "edited answer is not Your answer");
      await shot(page, "walk-5-lead-en-light");
      return "ok";
    });
    await check("ac10 Skip a role, Back shows it skipped, Edit from the review keeps answers", async () => {
      await next(page); // reviewer
      await next(page); // qa
      must(await count(page) === t(L, "setup.count", { n: 7, of: STEPS }), "qa is not step 7");
      await page.locator("[data-skip]").click(); await page.waitForTimeout(250);
      must(await count(page) === t(L, "setup.count", { n: 8, of: STEPS }), "Skip did not move on");
      await back(page);
      must(norm(await page.locator(".setup__body").innerText()).includes(norm(t(L, "setup.role.was_skipped"))), "no skipped notice");
      await page.locator("[data-skip]").click(); await page.waitForTimeout(250);
      await next(page); // devops → review
      must(await count(page) === t(L, "setup.count", { n: 9, of: STEPS }), "review is not step 9");
      must(await title(page) === t(L, "setup.review.title"), "review title");
      const sum = norm(await page.locator(".setup-sum").innerText());
      must(sum.includes("Bakery") && sum.includes("OpenCode → Antigravity CLI → Claude Code") && sum.includes("claude"), `summary: ${sum}`);
      must(sum.includes(t(L, "setup.review.md_draft")), "PRODUCT.md line");
      const rows = await page.locator(".setup-role").allInnerTexts();
      must(rows.length === 6, `role rows ${rows.length}`);
      must(norm(rows[3]).includes(t(L, "setup.review.skipped")), `qa row: ${rows[3]}`);
      must(norm(rows[5]).includes(t(L, "setup.review.builder")), "builder row");
      must(rows.some((r) => /\d+ of \d+ answered/.test(norm(r))), "no answered count");
      await shot(page, "walk-9-review-en-light");
      await page.locator('[data-goto="lead"]').click(); await page.waitForTimeout(250);
      must(await page.locator(".setup__body .qfield").nth(2).locator("textarea").inputValue() === "auth, payments, the data layer", "edit lost");
      for (let i = 0; i < 2; i++) await next(page); // reviewer, qa
      await page.locator("[data-skip]").click(); await page.waitForTimeout(250); // qa stays skipped
      await next(page);
      must(await title(page) === t(L, "setup.review.title"), "back on the review");
      return "ok";
    });
    await check("ac10 Arabic keeps the answers, right to left", async () => {
      await page.selectOption("#lang", "ar");
      await page.waitForTimeout(1200);
      must(await dir(page) === "rtl", "not rtl");
      must(await title(page) === t("ar", "setup.review.title"), `ar review title: ${await title(page)}`);
      const rows = await page.locator(".setup-role").allInnerTexts();
      must(norm(rows[3]).includes(t("ar", "setup.review.skipped")), "qa no longer skipped after the switch");
      await page.locator('[data-goto="lead"]').click(); await page.waitForTimeout(250);
      must(await page.locator(".setup__body .qfield").nth(2).locator("textarea").inputValue() === "auth, payments, the data layer", "edit lost on the switch");
      must(norm(await page.locator(".setup__body .qfield").nth(0).innerText()).includes(t("ar", "onboard.mark.files")), "no ar mark");
      await page.selectOption("#theme", "dark"); await page.waitForTimeout(300);
      await shot(page, "walk-5-lead-ar-dark");
      await page.selectOption("#theme", "light");
      await page.selectOption("#lang", "en"); await page.waitForTimeout(1200);
      for (let i = 0; i < 2; i++) await next(page);
      await page.locator("[data-skip]").click(); await page.waitForTimeout(250);
      await next(page);
      must(await title(page) === t(L, "setup.review.title"), "not on the review");
      return "ok";
    });
    await check("ac10 nothing written before Create; Create lands on Get started with the full console", async () => {
      const before = await page.evaluate(async () => (await fetch("/api/meta", { headers: { "X-Company-Token": document.querySelector('meta[name="company-token"]').content } })).json());
      must(before.setup === true, "setup already over before Create");
      await page.locator("[data-create]").click();
      await page.waitForFunction(() => location.hash.startsWith("#/start"), null, { timeout: 30000 });
      await page.waitForTimeout(1500);
      const nav = (await page.locator(".nav__item").allInnerTexts()).map(norm);
      for (const k of ["nav.start", "nav.command", "nav.team", "nav.providers", "nav.seats", "nav.runs", "nav.usage", "nav.settings"]) must(nav.includes(t(L, k)), `nav lacks ${k}: ${nav}`);
      must(!nav.includes(t(L, "nav.setup")), "Start a company still in the nav");
      must(norm(await page.locator("body").innerText()).includes("Bakery"), "product name not shown");
      must(createBody && createBody.product === "Bakery", "no Create request seen");
      must(!("qa" in createBody.roles), "skipped qa sent answers");
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 400));
      await shot(page, "walk-10-get-started-en-light");
      return "ok";
    });
    await ctx.close();
  }

  // ---------------------------------------------------------------- AC10: an empty repo, en/ar × light/dark, widths, reduced motion
  const toLead = async (page) => {
    await page.locator("#setup-step-title").waitFor({ timeout: 15000 });
    for (let i = 0; i < 4; i++) await next(page); // product → tools → lead family → pm → lead
  };
  for (const [lang, theme] of [["en", "light"], ["en", "dark"], ["ar", "light"], ["ar", "dark"]]) {
    const tag = `${lang}-${theme}`;
    const { ctx, page, errors } = await open(browser, params.empty, { lang, theme });
    await check(`ac10 empty repo ${tag}`, async () => {
      await page.locator("#setup-step-title").waitFor({ timeout: 15000 });
      must(await dir(page) === (lang === "ar" ? "rtl" : "ltr"), "dir");
      must(norm(await page.locator("#setup-md-mark").innerText()) === norm(t(lang, "setup.product.md_template")), "template mark");
      await shot(page, `empty-1-product-${tag}`);
      await next(page);
      const tools = norm(await page.locator(".setup-tools").innerText());
      must(tools.includes(t(lang, "setup.tools.installed")), "no Installed pill");
      await shot(page, `empty-2-tools-${tag}`);
      await next(page);
      await shot(page, `empty-3-lead-family-${tag}`);
      await next(page); await next(page);
      const q2 = norm(await page.locator(".setup__body .qfield").nth(1).innerText());
      must(q2.includes(norm(t(lang, "onboard.mark.scaffold"))), `lead Q2: ${q2}`);
      must(await page.locator(".setup__body .qfield").nth(1).locator("textarea").inputValue() === "", "a guessed build/test command");
      const body = norm(await page.locator(".setup__body").innerText());
      // by the mark's source, not its words: in Arabic "من ملفاتك" is also inside the suggestion's hint
      must(await page.locator('.setup__body .qmark[data-source="files"]').count() === 0, "From your files in an empty repo");
      must(!/\bnpm\b|playwright|pytest|jest/i.test(body), "a guessed tool in an empty repo");
      must(body.includes(norm(t(lang, "onboard.mark.empty"))), "no Empty mark");
      await shot(page, `empty-5-lead-${tag}`);
      for (let i = 0; i < 4; i++) await next(page);
      await shot(page, `empty-9-review-${tag}`);
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 300));
      return "ok";
    });
    await ctx.close();
  }
  for (const [lang, theme, width, height, reduce] of [["en", "light", 900, 1000, false], ["ar", "light", 900, 1000, false],
    ["en", "dark", 1920, 1080, false], ["ar", "dark", 1440, 1000, true]]) {
    const tag = `${lang}-${theme}-${width}${reduce ? "-reduced-motion" : ""}`;
    const { ctx, page, errors } = await open(browser, params.empty, { lang, theme, width, height, reduce });
    await check(`ac10 layout ${tag}`, async () => {
      await toLead(page);
      must(await noSideScroll(page), "the page scrolls sideways");
      await shot(page, `empty-5-lead-${tag}`, width !== 1920);
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 300));
      return "ok";
    });
    await ctx.close();
  }

  // ---------------------------------------------------------------- AC11: the hire wizard marks its answers
  for (const [lang, theme] of [["en", "light"], ["ar", "dark"]]) {
    const tag = `${lang}-${theme}`;
    const { ctx, page, errors } = await open(browser, params.hired, { lang, theme, hash: "#/team" });
    await check(`ac11 hire wizard ${tag}`, async () => {
      await page.locator('[data-hire="db-architect"]').click({ timeout: 15000 });
      const dlg = page.locator("dialog[open], [role=dialog]").first();
      await dlg.locator(".qmark").first().waitFor({ timeout: 10000 });
      const n = await dlg.locator("textarea[data-n]").count();
      must(n > 0 && await dlg.locator(".qmark").count() === n, "a question without a mark");
      const texts = (await dlg.locator(".qmark").allInnerTexts()).map(norm);
      const known = [t(lang, "onboard.mark.files"), t(lang, "onboard.mark.suggestion"), norm(t(lang, "onboard.mark.empty")), norm(t(lang, "onboard.mark.scaffold"))];
      for (const x of texts) must(known.some((k) => x.includes(k)), `unmarked: ${x}`);
      const first = dlg.locator("textarea[data-n]").first();
      await first.fill("qa: my own answer");
      must(norm(await dlg.locator(".qmark").first().innerText()) === t(lang, "onboard.mark.yours"), "edited answer is not Your answer");
      await shot(page, `hire-db-architect-${tag}`, false);
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 300));
      return texts.join(" | ").slice(0, 300);
    });
    await ctx.close();
  }
  // ---------------------------------------------------------------- AC12: in Arabic, every role's wizard is Arabic
  const NOTE = /\(offer\b|offer what you detect|what you detect\)/i;
  let hireRoles = [];
  {
    const { ctx, page } = await open(browser, params.hired, { lang: "ar", theme: "light", hash: "#/team" });
    await page.locator("[data-hire]").first().waitFor({ timeout: 15000 }).catch(() => {});
    hireRoles = await page.locator("[data-hire]").evaluateAll((els) => els.map((e) => e.dataset.hire));
    await check("ac12 team cards in Arabic", async () => {
      must(hireRoles.length >= 8, `hire buttons: ${JSON.stringify(hireRoles)}`);
      const en = await page.locator('.role-card__desc span[lang="en"]').allInnerTexts();
      const all = await page.locator(".role-card__desc").count();
      await shot(page, "team-cards-ar-light");
      must(all > 0 && en.length === 0, `${en.length} of ${all} card(s) in English, e.g. ${(en[0] || "").slice(0, 80)}`);
      return `${all} cards Arabic`;
    });
    await ctx.close();
  }
  for (const role of hireRoles) {
    const { ctx, page } = await open(browser, params.hired, { lang: "ar", theme: "light", hash: "#/team" });
    await check(`ac12 hire wizard in Arabic ${role}`, async () => {
      await page.locator(`[data-hire="${role}"]`).click({ timeout: 15000 });
      const dlg = page.locator("dialog[open], [role=dialog]").first();
      await dlg.locator(".hire-head").waitFor({ timeout: 10000 });
      await page.waitForTimeout(400); // helpers (scout, runner) have no questions: the dialog holds the description only
      const en = await dlg.locator('.qfield .field__label span[lang="en"]').allInnerTexts();
      const desc = await dlg.locator('.hire-head span[lang="en"]').count();
      const text = await dlg.innerText();
      await shot(page, `hire-${role}-ar-light`, false);
      must(en.length === 0 && desc === 0, `English in the Arabic wizard: ${desc ? "the description; " : ""}${en.length} question(s), e.g. ${(en[0] || "").slice(0, 80)}`);
      must(!NOTE.test(text), "an agent note in the dialog: " + (text.match(NOTE) || [""])[0]);
      return `${await dlg.locator(".qfield").count()} questions`;
    });
    await ctx.close();
  }
  for (const lang of ["en", "ar"]) {
    // every hire dialog in this language, and every step of Start a company (the empty repo's console, still in setup)
    const { ctx, page } = await open(browser, params.hired, { lang, theme: "light", hash: "#/team" });
    await check(`ac12 no agent notes hire ${lang}`, async () => {
      const bad = [];
      for (const role of hireRoles) {
        await page.locator(`[data-hire="${role}"]`).click({ timeout: 15000 });
        const dlg = page.locator("dialog[open], [role=dialog]").first();
        await dlg.locator(".hire-head").waitFor({ timeout: 10000 });
        await page.waitForTimeout(400);
        const labels = await dlg.locator(".qfield .field__label").allInnerTexts();
        for (const l of labels) if (NOTE.test(l)) bad.push(`${role}: ${norm(l).slice(0, 80)}`);
        await page.keyboard.press("Escape");
        await page.waitForTimeout(250);
        must(await page.locator("dialog[open]").count() === 0, `the ${role} dialog did not close on Escape`);
      }
      must(bad.length === 0, bad.join(" | "));
      return `${hireRoles.length} roles`;
    });
    await ctx.close();
    const s2 = await open(browser, params.empty, { lang, theme: "light" });
    await check(`ac12 no agent notes start ${lang}`, async () => {
      await s2.page.locator("#setup-step-title").waitFor({ timeout: 15000 });
      const bad = [];
      let n = 0;
      for (let i = 0; i < STEPS; i++) {
        const labels = await s2.page.locator(".setup__body .field__label, .setup__body label, .setup__body legend").allInnerTexts();
        n += labels.length;
        for (const l of labels) if (NOTE.test(l)) bad.push(norm(l).slice(0, 80));
        if (lang === "ar") {
          const en = await s2.page.locator('.setup__body .qfield .field__label span[lang="en"]').allInnerTexts();
          for (const l of en) bad.push("English: " + norm(l).slice(0, 80));
        }
        if (i < STEPS - 1) await next(s2.page);
      }
      must(bad.length === 0, bad.join(" | "));
      return `${n} labels over ${STEPS} steps`;
    });
    await s2.ctx.close();
  }

  // ---------------------------------------------------------------- AC14: the Arabic font in dialogs and inputs
  const fontProbe = async (page) => {
    const dlg = page.locator("dialog[open], [role=dialog]").first();
    await dlg.locator("textarea[data-n]").first().fill("إجابتي: الاختبارات في مجلد tests");
    await page.waitForTimeout(300);
    return page.evaluate(async () => {
      await document.fonts.ready;
      const d = document.querySelector("dialog[open]") || document.querySelector("[role=dialog]");
      const first = (sel) => d.querySelector(sel);
      const ff = (el) => (el ? getComputedStyle(el).fontFamily : null);
      const els = { body: document.body, label: first(".field__label"), textarea: first("textarea"),
        input: first("input:not([type=checkbox]):not([type=radio]):not([type=hidden])"), button: first("button"), dialog: d };
      const fam = Object.fromEntries(Object.entries(els).filter(([, e]) => e).map(([k, e]) => [k, ff(e)]));
      const faces = [...document.fonts].map((f) => ({ family: f.family.replace(/["']/g, ""), weight: String(f.weight), status: f.status }));
      const sheet = await fetch("/app/fonts.css").then((r) => r.text());
      return { fam, faces, sheet };
    });
  };
  const external = (reqs) => reqs.filter((u) => !u.startsWith("http://127.0.0.1") && !u.startsWith("data:"));
  for (const which of ["font_first", "font_second"]) {
    const { ctx, page, errors } = await open(browser, params[which], { lang: "ar", theme: "light", hash: "#/team" });
    const reqs = [];
    page.on("request", (r) => reqs.push(r.url()));
    await check(`ac14 Thmanyah in the hire dialog on ${which}`, async () => {
      await page.locator('[data-hire="designer"]').click({ timeout: 15000 });
      await page.locator("dialog[open] .qfield, [role=dialog] .qfield").first().waitFor({ timeout: 10000 });
      const f = await fontProbe(page);
      await shot(page, `font-thmanyah-${which}-ar-light`, false);
      must(f.sheet.includes("Thmanyah Sans") && f.sheet.includes("@font-face"), "fonts.css has no Thmanyah rule: " + f.sheet.slice(0, 120));
      for (const [k, v] of Object.entries(f.fam)) must(/^"?Thmanyah Sans"?\s*,/.test(v || ""), `${k} font-family: ${v}`);
      must(f.fam.textarea && f.fam.label && f.fam.button, "dialog without a label, textarea or button: " + JSON.stringify(f.fam));
      const th = f.faces.filter((x) => x.family === "Thmanyah Sans" && x.status === "loaded").map((x) => x.weight);
      must(th.includes("400"), "Thmanyah Sans 400 not loaded: " + JSON.stringify(f.faces));
      const noto = f.faces.filter((x) => x.family === "Noto Sans Arabic" && x.status === "loaded");
      must(noto.length === 0, "the bundled Noto was needed although Thmanyah is set: " + JSON.stringify(noto));
      must(external(reqs).length === 0, "outside requests: " + external(reqs).join(" "));
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 300));
      return `${params[which]} loaded Thmanyah ${th.join("/")}; ${JSON.stringify(f.fam.textarea)}`;
    });
    await ctx.close();
  }
  {
    const { ctx, page, errors } = await open(browser, params.hired, { lang: "ar", theme: "dark", hash: "#/team" });
    const reqs = [];
    page.on("request", (r) => reqs.push(r.url()));
    await check("ac14 Noto bundled in the hire dialog with no font set", async () => {
      await page.locator('[data-hire="designer"]').click({ timeout: 15000 });
      await page.locator("dialog[open] .qfield, [role=dialog] .qfield").first().waitFor({ timeout: 10000 });
      const f = await fontProbe(page);
      await shot(page, "font-noto-ar-dark", false);
      must(!f.sheet.includes("@font-face"), "fonts.css not empty with no font set: " + f.sheet.slice(0, 120));
      const th = f.faces.filter((x) => x.family === "Thmanyah Sans");
      must(th.length === 0, "a Thmanyah face declared with no font set: " + JSON.stringify(th));
      const noto = f.faces.filter((x) => x.family === "Noto Sans Arabic" && x.status === "loaded").map((x) => x.weight);
      must(noto.includes("400"), "Noto Sans Arabic 400 not loaded: " + JSON.stringify(f.faces));
      for (const [k, v] of Object.entries(f.fam)) must(/"?Noto Sans Arabic"?/.test(v || ""), `${k} font-family lacks Noto: ${v}`);
      must(external(reqs).length === 0, "outside requests: " + external(reqs).join(" "));
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 300));
      return `loaded Noto ${noto.join("/")}`;
    });
    await ctx.close();
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify({ checks, body: createBody }));
