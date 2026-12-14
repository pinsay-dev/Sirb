// qa's console check for "one family" (work folder 2026-11-22-company-windows, PLAN.md § One family, D11), driven by
// test_qa_one_family_console.py against a throwaway product's `company serve`. Expected texts come from
// ui/i18n/{en,ar}.json. Prints one JSON object: {checks: [{name, ok, detail}]}.
// Usage: node qa_one_family_console.mjs <params.json>   (products: [{name, base, one}], kit, evidence, playwright,
// chromium: an optional browser binary when Playwright's own is not downloaded)
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const params = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const require = createRequire(import.meta.url);
const { chromium } = require(params.playwright);
const I18N = Object.fromEntries(["en", "ar"].map((l) => [l, JSON.parse(fs.readFileSync(path.join(params.kit, "ui", "i18n", `${l}.json`), "utf8"))]));
const t = (lang, key, vars = {}) => String(I18N[lang][key] ?? `<missing ${key}>`).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
const checks = [];
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name, ok: false, detail: String(e && e.message || e).slice(0, 600) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const norm = (s) => s.replace(/\s+/g, " ").trim();

async function open(browser, pr, { lang, theme, hash, width = 1440 }) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } });
  await ctx.addInitScript(([lang, theme]) => {
    localStorage.setItem("company.lang", lang);
    localStorage.setItem("company.theme", theme);
  }, [lang, theme]);
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error" || m.type() === "warning") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(pr.base + "/app/" + hash);
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(1000);
  return { ctx, page, errors };
}

const browser = await chromium.launch(params.chromium ? { executablePath: params.chromium } : {});
try {
  for (const pr of params.products) {
    for (const [lang, theme] of [["en", "light"], ["en", "dark"], ["ar", "light"], ["ar", "dark"]]) {
      const tag = `${pr.name}-${lang}-${theme}`;
      const notice = norm(t(lang, "seat.one_family", { family: "claude" }));
      const short = norm(t(lang, "seat.one_family_short", { family: "claude" }));
      const start = norm(t(lang, "start.seats.one_family", { family: "claude" }));
      // Seats: the top notice and the reviewer's check cell
      {
        const { ctx, page, errors } = await open(browser, pr, { lang, theme, hash: "#/seats" });
        await check(`seats ${tag}`, async () => {
          await page.locator("table.seat-table").waitFor({ timeout: 10000 });
          const body = norm(await page.locator("body").innerText());
          const dir = await page.evaluate(() => document.documentElement.dir || getComputedStyle(document.documentElement).direction);
          must(dir === (lang === "ar" ? "rtl" : "ltr"), `dir ${dir}`);
          if (pr.one) {
            must(body.includes(notice), `no Seats notice "${notice.slice(0, 60)}…"`);
            must(body.includes(short), `no check-cell note "${short.slice(0, 60)}…"`);
            must((await page.locator(".seat-issue--warn").count()) === 1, "not exactly one warn in the check column");
            must((await page.locator(".seat-issue--danger").count()) === 0, "a danger issue on one family");
          } else {
            must(!body.includes(notice) && !body.includes(short), "a one-family note with two families");
          }
          must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 300));
          return dir;
        });
        await page.screenshot({ path: path.join(params.evidence, `onefam-seats-${tag}.png`), fullPage: true });
        if (pr.one) {
          await check(`suggest ${tag}`, async () => {
            await page.locator("[data-suggest]").click();
            await page.waitForTimeout(1500);
            const dlg = norm(await page.locator("dialog, [role=dialog]").first().innerText());
            must(dlg.includes(norm(t(lang, "rec.single_family", { family: "claude" }))), "no rec.single_family in Suggest");
            return "ok";
          });
          await page.screenshot({ path: path.join(params.evidence, `onefam-suggest-${tag}.png`), fullPage: false });
        }
        await ctx.close();
      }
      // Get started: the note under the Seats step
      {
        const { ctx, page, errors } = await open(browser, pr, { lang, theme, hash: "#/start" });
        await check(`start ${tag}`, async () => {
          await page.locator(".step__title").first().waitFor({ timeout: 10000 });
          const body = norm(await page.locator("body").innerText());
          must(pr.one ? body.includes(start) : !body.includes(start), pr.one ? "no Get started note" : "a Get started note with two families");
          must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 300));
          return "ok";
        });
        await page.screenshot({ path: path.join(params.evidence, `onefam-start-${tag}.png`), fullPage: true });
        await ctx.close();
      }
    }
    // 900 px, Arabic: the notice wraps and the page does not scroll sideways
    if (pr.one) {
      const { ctx, page } = await open(browser, pr, { lang: "ar", theme: "light", hash: "#/seats", width: 900 });
      await check(`seats-900 ${pr.name}`, async () => {
        await page.locator("table.seat-table").waitFor({ timeout: 10000 });
        const ok = await page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1);
        must(ok, "the page scrolls sideways at 900 px");
        return "ok";
      });
      await page.screenshot({ path: path.join(params.evidence, `onefam-seats-${pr.name}-ar-900.png`), fullPage: true });
      await ctx.close();
    }
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify({ checks }));
