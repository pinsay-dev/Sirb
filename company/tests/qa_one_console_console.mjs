// qa's browser checks for work folder 2026-12-07-company-one-console (PLAN.md § QA script; QA-PLAN.md), driven by
// test_qa_one_console.py against one shared `company serve` on a free port (never :8795) serving three throwaway
// companies: Alpha Test (home), Beta Test and Gamma Broken (its company.yml cannot be read).
//   phase "main":           S1 the header switcher (en/ar × light/dark × 390/1280, screenshots), S2 picking Beta keeps
//                           the screen, S3 two tabs add an idea each, S4 a question in Beta shows live in Beta only,
//                           S6 Gamma's page shows the error and links to the others.
//   phase "elsewhere-on"/"elsewhere-off": S9 Beta's page on the shared port shows (or no longer shows) the "runs in
//                           its own console" notice.
// Expected texts come from ui/i18n/{en,ar}.json; companies are found by their visible names. Prints one JSON line:
// {checks: [{name, ok, detail}], ideas?: {alpha, beta}, question?: text}.
// Usage: node qa_one_console_console.mjs <params.json>
//   params: {phase, port, kit, evidence, playwright, chromium?, roots: {slug: dir}, slugs: {alpha, beta, gamma},
//            names: {alpha, beta, gamma}, python: [...], company, env, url?}
import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const P = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const require = createRequire(import.meta.url);
const { chromium } = require(P.playwright);
const I18N = {};
for (const l of ["en", "ar"]) I18N[l] = JSON.parse(fs.readFileSync(path.join(P.kit, "ui", "i18n", `${l}.json`), "utf8"));
const t = (lang, key, vars = {}) => String(I18N[lang][key] ?? `<missing ${key}>`).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
const norm = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
const BASE = `http://127.0.0.1:${P.port}`;
const S = P.slugs, N = P.names;
const out = { checks: [] };
const check = async (name, fn) => {
  try { const detail = await fn(); out.checks.push({ name, ok: true, detail: detail ?? "" }); }
  catch (e) { out.checks.push({ name, ok: false, detail: String((e && e.message) || e).slice(0, 800) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const company = (slug, ...args) => {
  const r = spawnSync(P.python[0], [...P.python.slice(1), P.company, ...args], { cwd: P.roots[slug], env: P.env, encoding: "utf8", timeout: 120000 });
  if (r.status !== 0) throw new Error(`company ${args.join(" ")}: exit ${r.status}\n${(r.stdout || "").slice(-600)}${(r.stderr || "").slice(-600)}`);
  return r.stdout;
};

const browser = await chromium.launch(P.chromium ? { executablePath: P.chromium } : {});
const open = async ({ lang = "en", theme = "light", width = 1280 } = {}) => {
  const ctx = await browser.newContext({ viewport: { width, height: 900 } });
  await ctx.addInitScript(([l, th]) => {
    try { localStorage.setItem("company.lang", l); localStorage.setItem("company.theme", th); } catch {}
  }, [lang, theme]);
  const page = await ctx.newPage();
  page.qaErrors = [];
  page.qaLoads = 0;
  page.on("pageerror", (e) => page.qaErrors.push(String(e)));
  page.on("load", () => { page.qaLoads += 1; });
  return { ctx, page };
};
const shot = (page, name, full = false) => page.screenshot({ path: path.join(P.evidence, `one-console-${name}.png`), fullPage: full });
const options = (page) => page.locator("#company option").evaluateAll((os) => os.map((o) => ({ text: o.textContent.trim(), selected: o.selected })));
const until = async (page, fn, ms) => {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { if (await fn()) return Date.now() - t0; await page.waitForTimeout(150); }
  return -1;
};

try {
  if (P.phase === "main") {
    // ---- S1: the switcher on the old /app/ address (Alpha), every language, theme and width
    for (const lang of ["en", "ar"]) for (const theme of ["light", "dark"]) for (const width of [390, 1280]) {
      const tag = `${lang} ${theme} ${width}`;
      const { ctx, page } = await open({ lang, theme, width });
      await check(`s1 ${tag}: /app/ shows the switcher with Alpha, Beta, Gamma (cannot be read)`, async () => {
        await page.goto(`${BASE}/app/#/command`);
        await page.locator("#company").waitFor({ state: "attached", timeout: 20000 });
        const got = await options(page);
        const want = [N.alpha, N.beta, t(lang, "shell.company_error", { name: N.gamma })];
        must(JSON.stringify(got.map((o) => norm(o.text))) === JSON.stringify(want.map(norm)),
          `options ${JSON.stringify(got)} want ${JSON.stringify(want)}`);
        must(got.find((o) => o.selected)?.text === N.alpha, `selected ${JSON.stringify(got.find((o) => o.selected))}`);
        if (width >= 1280) must(await page.locator("#company").isVisible(), "the switcher is not visible at 1280 px");
        const label = await page.locator("label:has(#company)").innerText().catch(() => "");
        must(norm(label).includes(norm(t(lang, "shell.company"))) || (await page.locator("#company").getAttribute("aria-label")),
          `no accessible name "${t(lang, "shell.company")}" (label "${norm(label)}")`);
        const dir = await page.evaluate(() => document.documentElement.dir || getComputedStyle(document.documentElement).direction);
        must(dir === (lang === "ar" ? "rtl" : "ltr"), `dir ${dir}`);
        must(page.qaErrors.length === 0, `page errors: ${page.qaErrors.join(" | ")}`);
        await shot(page, `s1-${lang}-${theme}-${width}`);
        return `${got.length} options, dir ${dir}`;
      });
      await ctx.close();
    }

    // ---- S2: picking Beta on #/team keeps the screen; Beta's 4 roles
    {
      const { ctx, page } = await open();
      await check("s2 picking Beta on #/team goes to /p/beta-test/app/#/team with Beta's 4 roles", async () => {
        await page.goto(`${BASE}/app/#/team`);
        await page.locator(".role-card").first().waitFor({ timeout: 20000 });
        await page.locator("#company").selectOption({ label: N.beta });
        await page.waitForURL(`**/p/${S.beta}/app/#/team`, { timeout: 15000 });
        await page.locator(".role-card").first().waitFor({ timeout: 20000 });
        const hired = await page.locator(".role-card:not(.role-card--vacant)").count();
        must(hired === 4, `${hired} hired roles shown`);
        const sel = (await options(page)).find((o) => o.selected);
        must(sel?.text === N.beta, `selected ${JSON.stringify(sel)}`);
        return page.url();
      });
      await ctx.close();
    }

    // ---- S3: two tabs side by side, one idea each; each posts to its own company
    {
      const { ctx, page: pa } = await open();
      const pb = await ctx.newPage();
      const posted = { alpha: null, beta: null };
      const watch = (page, who) => page.on("response", async (r) => {
        const u = new URL(r.url());
        if (r.request().method() === "POST" && u.pathname.endsWith("/api/ideas")) {
          let id = null;
          try { id = (await r.json()).id; } catch {}
          posted[who] = { path: u.pathname, status: r.status(), id };
        }
      });
      watch(pa, "alpha");
      watch(pb, "beta");
      await pa.goto(`${BASE}/app/#/command`);
      await pb.goto(`${BASE}/p/${S.beta}/app/#/command`);
      for (const [who, page, base] of [["alpha", pa, "/api/ideas"], ["beta", pb, `/p/${S.beta}/api/ideas`]]) {
        await check(`s3 ${who} tab: an idea goes to ${base}`, async () => {
          const input = page.getByLabel(t("en", "idea.label"));
          await input.waitFor({ timeout: 20000 });
          await input.fill(`qa one-console idea from ${who} ${Date.now()}`);
          await page.getByRole("button", { name: t("en", "idea.add") }).click();
          const ms = await until(page, async () => posted[who], 8000);
          must(ms >= 0, "no POST …/api/ideas seen");
          must(posted[who].path === base, `posted to ${posted[who].path}`);
          must(posted[who].status === 200 && posted[who].id, `status ${posted[who].status}, id ${posted[who].id}`);
          return posted[who].id;
        });
      }
      out.ideas = { alpha: posted.alpha?.id, beta: posted.beta?.id };
      await ctx.close();
    }

    // ---- S4: a question asked in Beta shows live in Beta's Waiting, not Alpha's
    {
      const { ctx, page: pa } = await open();
      const pb = await ctx.newPage();
      let loadsB = 0;
      pb.on("load", () => { loadsB += 1; });
      const SEC = 'section[aria-labelledby="sec-waiting"]';
      await pa.goto(`${BASE}/app/#/command`);
      await pb.goto(`${BASE}/p/${S.beta}/app/#/command`);
      await pa.locator(SEC).waitFor({ timeout: 20000 });
      await pb.locator(SEC).waitFor({ timeout: 20000 });
      // a fresh company opens with ~25 onboarding cards and Waiting shows the first 6 (command.js FIRST): a new
      // question is last, so open "Show all" in both tabs first (the view keeps it across live re-reads)
      for (const pg of [pa, pb]) {
        const more = pg.locator(`${SEC} [data-more]`);
        if (await more.count()) await more.click();
      }
      await pb.waitForTimeout(800);
      const q =`Q? qa one-console: ship the Beta export on Monday (${Date.now()})`;
      out.question = q;
      const card = (page) => page.locator(`${SEC} .wait-card`).filter({ hasText: q.slice(0, 40) });
      await check("s4 the question appears in Beta's Waiting by itself, no reload", async () => {
        company(S.beta, "ask", "ceo", q, "--as", "lead");
        const ms = await until(pb, async () => (await card(pb).count()) === 1, 4000);
        must(ms >= 0, "no card in Beta within 4 s");
        must(loadsB === 1, `Beta's tab reloaded (${loadsB} loads)`);
        return `${ms} ms`;
      });
      await check("s4 the question does not appear in Alpha's Waiting", async () => {
        await pa.waitForTimeout(4000);
        const n = await card(pa).count();
        must(n === 0, `${n} cards in Alpha`);
      });
      await ctx.close();
    }

    // ---- S6: Gamma's page shows the error and links to the others
    {
      const { ctx, page } = await open();
      await check("s6 Gamma's page shows the error and links to Alpha and Beta", async () => {
        await page.goto(`${BASE}/p/${S.gamma}/app/`);
        // the error page (ui/app.js fatal()): .fatal with nav.fatal__companies listing the other companies' /p/<slug>/app/
        const links = { alpha: page.locator(`.fatal__companies a[href$="/p/${S.alpha}/app/"]`),
                        beta: page.locator(`.fatal__companies a[href$="/p/${S.beta}/app/"]`) };
        await links.beta.first().waitFor({ timeout: 20000 });
        must(await links.alpha.count() >= 1, "no link to Alpha");
        must(await links.beta.first().isVisible(), "the link to Beta is not visible");
        const err = page.locator(".fatal, .error-state, [role=alert]");
        must(await err.count() >= 1, "no error state on the page");
        await shot(page, "s6-gamma-error-en-1280", true);
        return norm(await err.first().innerText()).slice(0, 200);
      });
      await check("s6 Alpha still loads after Gamma's error", async () => {
        await page.goto(`${BASE}/app/#/command`);
        await page.locator("#company").waitFor({ state: "attached", timeout: 20000 });
      });
      await ctx.close();
    }
  } else if (P.phase === "elsewhere-on" || P.phase === "elsewhere-off") {
    // ---- S9: Beta's page on the shared port while another server runs Beta (on), and after it stopped (off)
    const on = P.phase === "elsewhere-on";
    const { ctx, page } = await open();
    const [before] = t("en", "console.elsewhere").split("{url}");
    await check(`s9 the "runs in its own console" notice is ${on ? "shown" : "gone"}`, async () => {
      await page.goto(`${BASE}/p/${S.beta}/app/#/command`);
      await page.locator("#company").waitFor({ state: "attached", timeout: 20000 });
      // the notice lives in #elsewhere (ui/app.js); found by its text (en)
      const notice = page.locator("#elsewhere").getByText(norm(before).slice(0, 40));
      if (on) {
        await notice.first().waitFor({ timeout: 10000 });
        const text = norm(await notice.first().innerText());
        if (P.url) must(text.includes(P.url) || (await page.locator(`a[href="${P.url}"]`).count()) >= 1, `no ${P.url} in "${text}"`);
        must(await page.getByRole("link", { name: t("en", "console.elsewhere_open") }).count() >= 1, "no \"Open it\" link");
        await shot(page, "s9-elsewhere-en-1280");
        return text.slice(0, 200);
      }
      await page.waitForTimeout(3000);
      must(await notice.count() === 0, "the notice is still shown");
    });
    await ctx.close();
  } else {
    throw new Error(`unknown phase ${P.phase}`);
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify(out));
