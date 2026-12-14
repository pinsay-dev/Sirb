// qa's browser check for work folder 2026-11-30-company-waiting-answered, item 3 (new companies start on v2), driven
// by test_qa_start_v2_default.py against throwaway folders' `company serve` on free ports (never :8795).
// Passes: the Start a company wizard on three empty repos (en 1440 light → v2; ar 900 dark → v2; en 1440 light with
// Advanced "files only" → v1), and an existing v1 product's Command center in en and ar. Expected texts come from
// ui/i18n/{en,ar}.json. Prints one JSON line: {checks: [{name, ok, detail}]}.
// Usage: node qa_start_v2_console.mjs <params.json>
import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const P = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const require = createRequire(import.meta.url);
const { chromium } = require(P.playwright);
const I18N = Object.fromEntries(["en", "ar"].map((l) => [l, JSON.parse(fs.readFileSync(path.join(P.kit, "ui", "i18n", `${l}.json`), "utf8"))]));
const t = (lang, key, vars = {}) => String(I18N[lang][key] ?? `<missing ${key}>`).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
const norm = (s) => String(s).replace(/\s+/g, " ").trim();
const checks = [];
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name, ok: false, detail: String((e && e.message) || e).slice(0, 900) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const shot = (page, name) => page.screenshot({ path: path.join(P.evidence, `start-v2-${name}.png`), fullPage: true });
const company = (cwd, ...args) => spawnSync(P.python[0], [...P.python.slice(1), P.company, ...args], { cwd, env: P.env, encoding: "utf8", timeout: 120000 });
const dir = (page) => page.evaluate(() => document.documentElement.dir || getComputedStyle(document.documentElement).direction);
const noSideScroll = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1);
const STEPS = 9; // product, tools, lead family, pm, lead, reviewer, qa, devops, review

async function open(browser, base, { lang = "en", theme = "light", width = 1440, hash = "#/" } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } });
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

const next = async (page) => { await page.locator("[data-next]").click(); await page.waitForTimeout(250); };
const dataInput = (page) => page.locator("#setup-data");
const dataSection = (page) => page.locator(".setup-data");

async function toReview(page, name) {
  await page.locator("#setup-step-title").waitFor({ timeout: 15000 });
  await page.locator("#setup-name").fill(name);
  for (let i = 0; i < STEPS - 1; i++) await next(page);
  await page.waitForTimeout(800); // GET setup/data
}

async function commandCenter(page) {
  await page.evaluate(() => { location.hash = "#/command"; });
  await page.locator("#sec-dispatch").waitFor({ timeout: 15000 });
  await page.waitForTimeout(1200);
}

async function floorLive(page) {
  const b = page.locator('[data-star-mode="live"]').first();
  if (await b.count()) { await b.click(); await page.waitForTimeout(600); }
}
const dispLine = async (page) => norm(await page.locator(".disp__line").innerText());
const waitingN = async (page) => Number((await page.locator("#sec-waiting .count").innerText()).replace(/[^\d٠-٩]/g, "").replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d)) || 0);

const api = (page, p) => page.evaluate(async (p) => (await fetch("/api/" + p, { headers: { "X-Company-Token": document.querySelector('meta[name="company-token"]').content } })).json(), p);
// GET /api/stream with the page's own cookie: 200 = the live stream, 204 = this server has none
const streamStatus = (page) => page.evaluate(async () => {
  const ac = new AbortController();
  const r = await fetch("/api/stream", { signal: ac.signal, credentials: "same-origin" });
  ac.abort();
  return r.status;
});
async function countUp(page, before) {
  const t0 = Date.now();
  while (Date.now() - t0 < 5000) {
    if (await waitingN(page) === before + 1) return Date.now() - t0;
    await page.waitForTimeout(100);
  }
  return null;
}
async function cardShown(page, q) {
  const more = page.locator("#sec-waiting [data-more], section[aria-labelledby=sec-waiting] [data-more]").first();
  if (await more.count()) { await more.click(); await page.waitForTimeout(400); }
  return norm(await page.locator("section[aria-labelledby=sec-waiting], #sec-waiting").first().evaluate((el) => (el.closest("section") || el).textContent)).includes(q);
}
const browser = await chromium.launch(P.chromium ? { executablePath: P.chromium } : {});
try {
  // ------------------------------------------------------------------ the wizard → v2, en and ar
  for (const [key, lang, width, theme] of [["wiz_en", "en", 1440, "light"], ["wiz_ar", "ar", 900, "dark"]]) {
    const tag = `${lang}-${width}-${theme}`;
    const root = P.roots[key];
    const want = P.data[key];
    const { ctx, page, errors } = await open(browser, P.bases[key], { lang, theme, width });
    await check(`review ${tag}: the data repo folder shown, default ~/company-data/<slug>`, async () => {
      await toReview(page, P.names[key]);
      must(norm(await page.locator("#setup-step-title").innerText()) === norm(t(lang, "setup.review.title")), "not on Review");
      const sec = norm(await dataSection(page).innerText());
      must(sec.includes(norm(t(lang, "setup.data.title"))), "no data title");
      must(sec.includes(norm(t(lang, "setup.data.hint"))), "no hint");
      must(await dataInput(page).inputValue() === want, `folder: ${await dataInput(page).inputValue()} (want ${want})`);
      must(await dataInput(page).getAttribute("dir") === "ltr", "the path is not ltr");
      must(await page.locator("label[for=setup-data]").innerText().then(norm) === norm(t(lang, "setup.data.folder")), "label");
      must(await dir(page) === (lang === "ar" ? "rtl" : "ltr"), "dir");
      await shot(page, `review-${tag}-0-default`);
      return want;
    });
    await check(`review ${tag}: the project folder is refused with a reason; clearing returns to the default`, async () => {
      await dataInput(page).fill(root);
      await dataInput(page).press("Tab");
      await page.waitForTimeout(800);
      const err = page.locator("#setup-data-problem");
      must(await err.count() === 1, "no error shown");
      must(await err.getAttribute("role") === "alert", "error is not role=alert");
      // the reason in the page's language (QA-BUG-02 "also seen"): the text after {path} in this language's string
      const tail = norm(t(lang, "setup.data.problem.project").split("{path}").pop());
      must(norm(await err.innerText()).includes(tail), `reason: ${await err.innerText()}`);
      must(await dataInput(page).getAttribute("aria-invalid") === "true", "aria-invalid");
      await shot(page, `review-${tag}-1-refused`);
      const sent = [];
      page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/api/setup/create")) sent.push(1); });
      await page.locator("[data-create]").click();
      await page.waitForTimeout(800);
      must(sent.length === 0, "Create sent with a refused folder");
      must(!fs.existsSync(path.join(root, "company", "company.yml")), "company.yml written");
      await dataInput(page).fill("");
      await dataInput(page).press("Tab");
      await page.waitForTimeout(800);
      must(await dataInput(page).inputValue() === want, `after clearing: ${await dataInput(page).inputValue()}`);
      must(await page.locator("#setup-data-problem").count() === 0, "error still shown");
      return "ok";
    });
    await check(`review ${tag}: Advanced "files only" checkbox, off by default, on hides the folder, off brings it back`, async () => {
      const adv = page.locator(".setup-data__adv");
      must(norm(await adv.locator("summary").innerText()) === norm(t(lang, "setup.data.advanced")), "summary");
      must(await adv.getAttribute("open") === null, "Advanced open by default");
      await adv.locator("summary").click();
      const box = page.locator("#setup-files");
      must(!(await box.isChecked()), "files ticked by default");
      must(norm(await page.locator(".setup-data__files").innerText()) === norm(t(lang, "setup.data.files")), "checkbox label");
      await box.check();
      await page.waitForTimeout(400);
      must(await dataInput(page).count() === 0, "folder still shown with files only");
      must(norm(await dataSection(page).innerText()).includes(norm(t(lang, "setup.data.files_on"))), "no files_on line");
      await shot(page, `review-${tag}-2-files`);
      await page.locator("#setup-files").uncheck();
      await page.waitForTimeout(400);
      must(await dataInput(page).inputValue() === want, "folder not back");
      return "ok";
    });
    await check(`create ${tag}: Create makes the company and lands on Get started`, async () => {
      let body = null;
      page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/api/setup/create")) body = JSON.parse(r.postData() || "null"); });
      await page.locator("[data-create]").click();
      await page.waitForFunction(() => location.hash.startsWith("#/start"), null, { timeout: 60000 });
      await page.waitForTimeout(1500);
      must(body && body.files === false && body.data === null, `body: ${JSON.stringify(body)}`);
      must(fs.existsSync(path.join(want, ".git")), "no data repo");
      return "ok";
    });
    // right after Create, no reload: the CEO's first minute
    await check(`dispatcher ${tag}: Command center shows the switch (Off), not "needs v2"`, async () => {
      await commandCenter(page);
      must(await dispLine(page) === norm(t(lang, "dispatch.state.off")), `line: ${await dispLine(page)}`);
      const radios = page.locator('#sec-dispatch [role=radio], section[aria-labelledby="sec-dispatch"] [role=radio]');
      must(await radios.count() === 3, `radios: ${await radios.count()}`);
      must(await page.locator('[data-disp-mode="off"]').getAttribute("aria-checked") === "true", "Off not checked");
      const put = page.waitForResponse((r) => r.url().endsWith("/api/dispatch") && r.request().method() === "PUT", { timeout: 10000 }).catch(() => null);
      await page.locator('[data-disp-mode="on"]').click();
      const res = await put;
      await page.waitForTimeout(800);
      const toast = norm(await page.locator(".toast, [role=status]").allInnerTexts().then((a) => a.join(" | ")).catch(() => ""));
      must(await page.locator('[data-disp-mode="on"]').getAttribute("aria-checked") === "true",
        `On not checked after click (PUT ${res ? res.status() + " " + (await res.text()).slice(0, 300) : "not sent"}; toast: ${toast.slice(0, 300)}; line: ${await dispLine(page)})`);
      // On must mean a dispatcher that ticks (company serve's thread), not only a saved switch
      const t0 = Date.now();
      let d = null;
      while (Date.now() - t0 < 12000) {
        d = await api(page, "dispatch");
        if (d.alive) break;
        await page.waitForTimeout(500);
      }
      const ticked = d && d.alive;
      const off = page.waitForResponse((r) => r.url().endsWith("/api/dispatch") && r.request().method() === "PUT", { timeout: 10000 }).catch(() => null);
      await page.locator('[data-disp-mode="off"]').click();
      await off;
      await page.waitForTimeout(800);
      must(await page.locator('[data-disp-mode="off"]').getAttribute("aria-checked") === "true", "Off not back");
      must(ticked, `On for 12 s and the dispatcher never ticked (alive ${d && d.alive}, ticked ${d && d.status && d.status.ticked}; tick 1 s in this test)`);
      return `ticked after ${Date.now() - t0} ms`;
    });
    await check(`live ${tag} (no reload after Create): the floor says live`, async () => {
      const sst = await streamStatus(page);
      const cap = page.locator("[data-floor-caption]").first();
      await floorLive(page);
      await page.waitForFunction(([s]) => (document.querySelector("[data-floor-caption]")?.textContent || "").includes(s),
        [`· ${t(lang, "floor.live")}`], { timeout: 8000 }).catch(() => {});
      const txt = norm(await cap.innerText());
      await shot(page, `live-${tag}-noreload`);
      must(sst === 200, `GET /api/stream: ${sst}`);
      must(txt.endsWith(`· ${t(lang, "floor.live")}`), `caption: "${txt}"`);
      return txt;
    });
    await check(`live ${tag} (no reload after Create): a new decision shows within 5 s`, async () => {
      const before = await waitingN(page);
      const q = `qa live ${tag}: which icon set?`;
      const r = company(root, "ask", "ceo", q, "--as", "lead");
      must(r.status === 0, r.stdout + r.stderr);
      const t0 = Date.now();
      const ms = await countUp(page, before);
      must(ms !== null, `count not up within 5 s (${before} → ${await waitingN(page)})`);
      must(await cardShown(page, q), "the card is not in the list");
      return `count ${before} → ${before + 1} after ${ms} ms`;
    });
    await check(`live ${tag} (after a reload): the floor says live and a new decision shows within 5 s`, async () => {
      await page.reload();
      await page.waitForLoadState("networkidle").catch(() => {});
      await commandCenter(page);
      await floorLive(page);
      await page.waitForFunction(([s]) => (document.querySelector("[data-floor-caption]")?.textContent || "").includes(s),
        [`· ${t(lang, "floor.live")}`], { timeout: 8000 }).catch(() => {});
      const txt = norm(await page.locator("[data-floor-caption]").first().innerText());
      const sst = await streamStatus(page);
      await shot(page, `live-${tag}-reloaded`);
      must(sst === 200, `GET /api/stream: ${sst}; caption: "${txt}"`);
      must(txt.endsWith(`· ${t(lang, "floor.live")}`), `caption: "${txt}"`);
      const before2 = await waitingN(page);
      const q = `qa live reloaded ${tag}: ship it?`;
      const r = company(root, "ask", "ceo", q, "--as", "lead");
      must(r.status === 0, r.stdout + r.stderr);
      const ms = await countUp(page, before2);
      must(ms !== null, `count not up within 5 s (${before2} → ${await waitingN(page)})`);
      must(await cardShown(page, q), "the card is not in the list");
      must(await waitingN(page) > 0, "Waiting count 0");
      must(await page.locator('.nav__item[href="#/work"], a[href="#/work"]').count() > 0, "no Work view in the nav (v2 only)");
      await shot(page, `live-${tag}-reloaded`);
      return `count up after ${ms} ms · ${txt}`;
    });
    await check(`pass ${tag}: no console errors, no sideways scroll`, async () => {
      must(await noSideScroll(page), "sideways scroll");
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 500));
      return "ok";
    });
    await ctx.close();
  }

  // ------------------------------------------------------------------ the wizard with Advanced "files only" → v1
  {
    const lang = "en", key = "wiz_files", tag = "en-1440-light";
    const { ctx, page, errors } = await open(browser, P.bases[key], { lang });
    await check(`files ${tag}: Create with "files only" makes a v1 company`, async () => {
      await toReview(page, P.names[key]);
      await page.locator(".setup-data__adv summary").click();
      await page.locator("#setup-files").check();
      await page.waitForTimeout(400);
      let body = null;
      page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/api/setup/create")) body = JSON.parse(r.postData() || "null"); });
      await page.locator("[data-create]").click();
      await page.waitForFunction(() => location.hash.startsWith("#/start"), null, { timeout: 60000 });
      must(body && body.files === true, `body: ${JSON.stringify(body)}`);
      must(!fs.existsSync(P.data[key]), "a data repo was made");
      return "ok";
    });
    await check(`files ${tag}: its dispatcher section says how to switch, with no switch`, async () => {
      await commandCenter(page);
      const line = await dispLine(page);
      must(line === norm(t(lang, "dispatch.state.file")), `line: ${line}`);
      must(line.includes("company state import") && line.includes("company state switch --yes"), "no how-to");
      must(await page.locator("[data-disp-mode]").count() === 0, "a switch on a files product");
      await shot(page, `files-${tag}-command`);
      return "ok";
    });
    await check(`pass files ${tag}: no console errors, no sideways scroll`, async () => {
      must(await noSideScroll(page), "sideways scroll");
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 500));
      return "ok";
    });
    await ctx.close();
  }

  // ------------------------------------------------------------------ an existing v1 product: the switch line
  for (const [lang, width, theme] of [["en", 1440, "light"], ["ar", 900, "dark"]]) {
    const tag = `${lang}-${width}-${theme}`;
    const { ctx, page, errors } = await open(browser, P.bases.v1, { lang, theme, width, hash: "#/command" });
    await check(`v1 ${tag}: Command center shows how to switch, no switch, no Work view`, async () => {
      await page.locator("#sec-dispatch").waitFor({ timeout: 15000 });
      await page.waitForTimeout(800);
      const line = await dispLine(page);
      must(line === norm(t(lang, "dispatch.state.file")), `line: ${line}`);
      must(line.includes("company state import") && line.includes("company state switch --yes"), "no how-to");
      must(await page.locator("[data-disp-mode]").count() === 0, "a switch on a v1 product");
      must(await page.locator('a[href="#/work"]').count() === 0, "Work view on v1");
      must(await dir(page) === (lang === "ar" ? "rtl" : "ltr"), "dir");
      await page.locator("#sec-dispatch").scrollIntoViewIfNeeded();
      await shot(page, `v1-${tag}-command`);
      return line;
    });
    await check(`pass v1 ${tag}: no console errors, no sideways scroll`, async () => {
      must(await noSideScroll(page), "sideways scroll");
      must(errors.length === 0, "console errors: " + errors.join(" | ").slice(0, 500));
      return "ok";
    });
    await ctx.close();
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify({ checks }));
