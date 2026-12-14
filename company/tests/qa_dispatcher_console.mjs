// qa's console check for the dispatcher (work folder 2026-11-19-company-dispatcher, AC6 and AC9), driven by
// test_qa_dispatcher_console.py against a throwaway product's `company serve`. Reads the expected texts from
// ui/i18n/{en,ar}.json, so it follows the final wording. Prints one JSON object: {checks: [{name, ok, detail}]}.
// Usage: node qa_dispatcher_console.mjs <params.json>   (base, product, evidence, playwright, ideaBacklog, round)
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const params = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const require = createRequire(import.meta.url);
const { chromium } = require(params.playwright);
const KIT = params.kit;
const I18N = Object.fromEntries(["en", "ar"].map((l) => [l, flat(JSON.parse(fs.readFileSync(path.join(KIT, "ui", "i18n", `${l}.json`), "utf8")))]));
const checks = [];

function flat(o, pre = "", out = {}) {
  for (const [k, v] of Object.entries(o)) {
    const q = pre ? `${pre}.${k}` : k;
    if (v && typeof v === "object") flat(v, q, out); else out[q] = v;
  }
  return out;
}
const t = (lang, key, vars = {}) => String(I18N[lang][key] ?? `<missing ${key}>`).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name, ok: false, detail: String(e && e.message || e).slice(0, 600) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const api = async (page, p, init) => page.evaluate(async ([p, init]) => {
  const token = document.querySelector('meta[name="company-token"]')?.content;
  const headers = { "X-Company-Token": token, Accept: "application/json", ...(init ? { "Content-Type": "application/json" } : {}) };
  const r = await fetch(p, { cache: "no-store", ...(init || {}), headers });
  return { status: r.status, body: await r.json().catch(() => null) };
}, [p, init]);

async function open(browser, { lang = "en", theme = "light", width = 1440, height = 1000, hash = "#/command", reduce = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, reducedMotion: reduce ? "reduce" : "no-preference" });
  await ctx.addInitScript(([lang, theme, product]) => {
    localStorage.setItem("company.lang", lang);
    localStorage.setItem("company.theme", theme);
    localStorage.setItem(`company.setup.${product}`, "done");
  }, [lang, theme, params.product]);
  const page = await ctx.newPage();
  await page.goto(params.base + "/app/" + hash);
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(800);
  return { ctx, page };
}
// the run cards (floor.js): the full view lists them in its Tasks panel (`[data-floor-tasks]`); the Command center's
// floor shows them in the info card of the agent you select (`[data-agent="qa"]`, the dispatched run's role)
async function openTasks(page) {
  const b = page.locator("[data-floor-tasks]:visible").first();
  if (await b.count()) {
    if (await b.getAttribute("aria-pressed") !== "true") await b.click();
    return;
  }
  const qa = page.locator('[data-agent="qa"]').first();
  await qa.waitFor({ timeout: 8000 });
  await qa.scrollIntoViewIfNeeded();
  await qa.dispatchEvent("click");   // the floor's svg takes the pointer; its click handler is delegated (closest)
}
const shot = (page, name) => page.screenshot({ path: path.join(params.evidence, name), fullPage: false });
const noHScroll = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1);

const browser = await chromium.launch(params.chromium ? { executablePath: params.chromium } : {});
try {
  // ---- AC6 / AC9 read-only checks in every language and theme at 1440 ----
  for (const lang of ["en", "ar"]) {
    for (const theme of ["light", "dark"]) {
      const { ctx, page } = await open(browser, { lang, theme });
      const tag = `${lang}-${theme}`;
      await check(`ac6 switch ${tag}`, async () => {
        const group = page.getByRole("radiogroup").filter({ has: page.getByRole("radio", { name: t(lang, "dispatch.mode.pause") }) }).first();
        await group.waitFor({ timeout: 8000 });
        for (const m of ["off", "on", "pause"]) must(await group.getByRole("radio", { name: t(lang, `dispatch.mode.${m}`), exact: true }).count() === 1, `no ${m} radio`);
        const on = await group.getByRole("radio", { name: t(lang, "dispatch.mode.on"), exact: true }).getAttribute("aria-checked");
        must(on === "true", `On is not checked (aria-checked=${on})`);
      });
      await check(`ac6 direction ${tag}`, async () => {
        const dir = await page.evaluate(() => document.documentElement.dir || getComputedStyle(document.documentElement).direction);
        must(dir === (lang === "ar" ? "rtl" : "ltr"), `dir=${dir}`);
      });
      await check(`ac6 held line ${tag}`, async () => {
        const held = t(lang, "dispatch.held", { why: "" }).trim();
        await page.getByText(held, { exact: false }).first().waitFor({ timeout: 5000 });
      });
      await check(`ac6 started chip ${tag}`, async () => {
        const txt = t(lang, "floor.card.dispatched", { why: t(lang, "dispatch.rule.handoff") });
        await openTasks(page);
        await page.getByText(txt, { exact: false }).first().waitFor({ timeout: 5000 });
      });
      await check(`ac9 round ${tag}`, async () => {
        await page.getByText(t(lang, "waiting.round", { title: params.round.title }), { exact: false }).first().waitFor({ timeout: 5000 });
        must(await page.getByRole("button", { name: t(lang, "waiting.enough") }).count() >= 1, "no Enough button");
        must(await page.getByText(t(lang, "waiting.why"), { exact: false }).count() >= 2, "no why on the 2 cards");
        for (const o of params.round.options) must(await page.getByRole("button", { name: o, exact: false }).count() >= 1, `no option ${o}`);
        must(await page.getByText(t(lang, "waiting.pick", { role: "pm" }), { exact: false }).count() >= 1, "no pm's pick tag");
        must(await page.getByRole("button", { name: t(lang, "waiting.answer"), exact: true }).count() >= 2, "Answer (own text) is gone");
      });
      await shot(page, `command-${tag}-1440.png`);
      await ctx.close();
    }
  }
  // ---- 900 px, full view at 1920x1080, reduced motion ----
  {
    const { ctx, page } = await open(browser, { width: 900, height: 900 });
    await check("ac6 switch at 900", async () => {
      await page.getByRole("radio", { name: t("en", "dispatch.mode.on"), exact: true }).first().waitFor({ timeout: 8000 });
      must(await noHScroll(page), "horizontal scroll at 900 px");
    });
    await shot(page, "command-en-light-900.png");
    await ctx.close();
  }
  for (const theme of ["dark", "light"]) {
    const { ctx, page } = await open(browser, { theme, width: 1920, height: 1080, hash: "#/command?full" });
    await check(`ac6 full view switch ${theme}`, async () => {
      const r = page.getByRole("radio", { name: t("en", "dispatch.mode.on"), exact: true }).first();
      await r.waitFor({ timeout: 8000 });
      must(await r.getAttribute("aria-checked") === "true", "On not checked in the full view");
      await openTasks(page);
      await page.getByText(t("en", "floor.card.dispatched", { why: t("en", "dispatch.rule.handoff") }), { exact: false }).first().waitFor({ timeout: 5000 });
    });
    await shot(page, `full-en-${theme}-1920.png`);
    await ctx.close();
  }
  {
    const { ctx, page } = await open(browser, { reduce: true, lang: "ar", theme: "dark" });
    await check("ac6 reduced motion renders", async () => {
      await page.getByRole("radio", { name: t("ar", "dispatch.mode.on"), exact: true }).first().waitFor({ timeout: 8000 });
    });
    await shot(page, "command-ar-dark-1440-reduced-motion.png");
    await ctx.close();
  }
  // ---- Settings: the limits ----
  {
    const { ctx, page } = await open(browser, { hash: "#/settings" });
    await check("ac4 settings limits save", async () => {
      // the Settings limits card (settings.js limitsCard): four labelled numbers, the never-roles, "Save limits"
      const head = page.getByRole("heading", { name: t("en", "dispatch.title"), exact: true }).first();
      await head.waitFor({ timeout: 8000 });
      const section = page.locator("form[data-limits]");
      const nums = section.getByRole("spinbutton");
      must(await nums.count() === 4, `expected 4 number inputs, found ${await nums.count()}`);
      for (const k of ["max_runs", "max_per_family", "quota_stop", "daily_cap"])
        must(await section.getByLabel(t("en", `set.dispatch.${k}`), { exact: true }).count() === 1, `no input labelled set.dispatch.${k}`);
      must(await section.getByRole("group", { name: t("en", "set.dispatch.never") }).getByRole("checkbox").count() >= 1, "no never-role checkboxes");
      await section.getByLabel(t("en", "set.dispatch.max_runs"), { exact: true }).fill("2");
      await section.getByRole("button", { name: t("en", "set.dispatch.save"), exact: true }).click();
      await page.waitForTimeout(800);
      const s = await api(page, "/api/settings");
      must(s.body?.dispatcher?.max_runs === 2, `max_runs after save: ${JSON.stringify(s.body?.dispatcher)}`);
    });
    await shot(page, "settings-en-light-1440.png");
    await ctx.close();
  }
  // ---- interactions on the Command center (they change state: last) ----
  {
    const { ctx, page } = await open(browser);
    await check("ac6 switch clicks", async () => {
      const radio = (m) => page.getByRole("radio", { name: t("en", `dispatch.mode.${m}`), exact: true }).first();
      await radio("pause").click();
      await page.waitForTimeout(600);
      must((await api(page, "/api/dispatch")).body?.mode === "pause", "Pause not saved");
      must(await radio("pause").getAttribute("aria-checked") === "true", "Pause not checked");
      await radio("on").click();
      await page.waitForTimeout(600);
      must((await api(page, "/api/dispatch")).body?.mode === "on", "On not saved");
    });
    // each action waits for its POST and fails on a non-2xx (test_qa_dispatcher_console.py then checks the records)
    const posted = async (part, click) => {
      const [res] = await Promise.all([
        page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes(part), { timeout: 8000 }), click()]);
      must(res.ok(), `POST ${res.url()} → ${res.status()} ${(await res.text()).slice(0, 300)}`);
      return `${res.status()}`;
    };
    await check("ac9 option answers", async () => posted("/answer",
      () => page.getByRole("button", { name: params.round.options[0], exact: false }).first().click()));
    await check("ac9 enough", async () => {
      await page.getByRole("button", { name: t("en", "waiting.enough") }).first().click();
      const dlg = page.getByRole("dialog");
      await dlg.waitFor({ timeout: 5000 });
      return posted("/questions/end", () => dlg.getByRole("button", { name: t("en", "waiting.enough"), exact: true }).click());
    });
    await ctx.close();
  }
  // ---- Work: "Send, no questions" ----
  {
    const { ctx, page } = await open(browser, { hash: "#/work" });
    await check("ac9 send no questions", async () => {
      const skip = page.locator(`[data-to-pm-skip="${params.ideaBacklog}"]`);   // the backlog idea's button (work.js)
      for (const b of await page.locator("[data-view]").all()) {
        if (await skip.count()) break;
        await b.click();
        await page.waitForTimeout(500);
      }
      must(await skip.count() >= 1, "no Send, no questions button");
      must(await skip.first().innerText() === t("en", "work.to_pm_skip"), `button text: ${await skip.first().innerText()}`);
      must(await page.getByRole("button", { name: t("en", "work.to_pm"), exact: true }).count() >= 1, "Send to pm is gone");
      await shot(page, "work-en-light-1440.png");
      const [res] = await Promise.all([   // test_qa_dispatcher_console.py checks the hand-off
        page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/to-pm"), { timeout: 8000 }),
        skip.first().click()]);
      must(res.ok(), `POST ${res.url()} → ${res.status()} ${(await res.text()).slice(0, 300)}`);
    });
    await ctx.close();
  }
} finally {
  await browser.close();
}
process.stdout.write(JSON.stringify({ checks }) + "\n");
