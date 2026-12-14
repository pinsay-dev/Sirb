// qa's browser check for work folder 2026-11-30-company-waiting-answered (REQUEST.md bugs 1-2), driven by
// test_qa_waiting_answered_console.py: one pass = one throwaway product (v1 or v2) seeded with three lead decisions
// (two long, one short), its `company serve` on a free port (never :8795), one language, one width, one theme.
// With `stale`, GET /api/waiting keeps returning the list as first loaded (the CEO's case: a re-read that still
// holds answered items). Expected texts come from ui/i18n/{en,ar}.json. Prints one JSON line: {checks: [{name, ok, detail}]}.
// Usage: node qa_waiting_answered_console.mjs <params.json>
//   params: {base, kit, evidence, playwright, chromium?, mode: v1|v2, lang, width, theme, stale, long: [full texts], short}
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const P = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const require = createRequire(import.meta.url);
const { chromium } = require(P.playwright);
const I18N = JSON.parse(fs.readFileSync(path.join(P.kit, "ui", "i18n", `${P.lang}.json`), "utf8"));
const t = (key, vars = {}) => String(I18N[key] ?? `<missing ${key}>`).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
const norm = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
const plain = (s) => String(s).replace(/\*\*([^*]+)\*\*|`([^`]+)`/g, (m, b, c) => (b !== undefined ? b : c));
const digits = (s) => Number(String(s).replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d)).replace(/[^\d]/g, ""));
const tag = `${P.mode}-${P.lang}-${P.width}-${P.theme}${P.stale ? "-stale" : ""}`;
const pre = `waiting-answered ${P.mode} ${P.lang} ${P.width} ${P.theme}${P.stale ? " stale" : ""}`;
const checks = [];
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name: `${pre}: ${name}`, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name: `${pre}: ${name}`, ok: false, detail: String((e && e.message) || e).slice(0, 800) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const shot = (page, name) => page.screenshot({ path: path.join(P.evidence, `waiting-${tag}-${name}.png`), fullPage: true });

const SEC = 'section[aria-labelledby="sec-waiting"]';
const browser = await chromium.launch(P.chromium ? { executablePath: P.chromium } : {});
try {
  const ctx = await browser.newContext({ viewport: { width: P.width, height: 1000 } });
  await ctx.addInitScript(([l, th]) => {
    try { localStorage.setItem("company.lang", l); localStorage.setItem("company.theme", th); } catch {}
  }, [P.lang, P.theme]);
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  let gets = 0;
  let snapshot = null;
  await page.route((u) => new URL(u).pathname === "/api/waiting", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    gets += 1;
    if (!P.stale) return route.fallback();
    if (!snapshot) { const r = await route.fetch(); snapshot = { status: r.status(), headers: r.headers(), body: await r.text() }; }
    return route.fulfill(snapshot);
  });
  await page.goto(P.base + "/app/#/command");
  await page.locator(SEC).waitFor({ timeout: 20000 });
  await page.waitForTimeout(600);

  const sec = page.locator(SEC);
  const titleN = async () => digits(await page.locator("#sec-waiting .count").innerText());
  const filterN = async (k) => digits(await sec.locator(`[data-filter="${k}"] .seg__n`).innerText());
  const cards = () => sec.locator(".wait-list .wait-card");
  const strip = () => sec.locator(".wait-done__item");
  const counts = async () => ({ title: await titleN(), cards: await cards().count(), strip: await strip().count(),
    filters: await sec.locator("[data-filter]").count() ? { all: await filterN("all"), spec: await filterN("spec"),
      blocked: await filterN("blocked"), other: await filterN("other") } : null });
  const cardOf = (needle) => cards().filter({ hasText: needle.slice(0, 40) });

  await check("direction and labels in the language", async () => {
    const dir = await page.evaluate(() => document.documentElement.dir || getComputedStyle(document.documentElement).direction);
    must(dir === (P.lang === "ar" ? "rtl" : "ltr"), `dir ${dir}`);
    must(norm(await page.locator("#sec-waiting").innerText()).startsWith(norm(t("waiting.title"))), "title text");
    return dir;
  });

  await check("bug1 before: title and filters count the three waiting, three cards, no Answered strip", async () => {
    const c = await counts();
    must(c.title === 3 && c.cards === 3 && c.strip === 0, JSON.stringify(c));
    must(c.filters && c.filters.all === 3 && c.filters.other === 3 && c.filters.spec === 0 && c.filters.blocked === 0, JSON.stringify(c));
    return JSON.stringify(c);
  });

  if (P.lang === "en" && P.mode === "v1") {
    await check("bug1 before: the floor counts three waiting for the CEO", async () => {
      const body = norm(await page.locator("body").innerText());
      must(body.includes(t("floor.state.waiting", { n: "3" })), "no '3 waiting for you' on the floor");
    });
  }

  // ---- bug 2: cut at a word with an ellipsis; the full text on hover (title) and on open
  for (const [i, full] of P.long.entries()) {
    await check(`bug2 long card ${i + 1}: cut at a word with "…", never after / or ;, full text as its title`, async () => {
      const card = cardOf(full);
      must(await card.count() === 1, "card not found");
      const p = card.locator(".wait-card__text");
      const shown = norm(await p.innerText());
      const src = norm(plain(full));
      must(shown.endsWith("…"), `no ellipsis: …${shown.slice(-60)}`);
      const head = shown.slice(0, -1);
      must(src.startsWith(head), `shown text is not the start of the full text: ${head.slice(-60)}`);
      must(head.length < src.length && head.length <= 230, `length ${head.length}`);
      must(!/[\s/;,:·(\-]$/.test(head), `ends on punctuation: …${head.slice(-30)}`);
      must(/[\s/;,:·(\-]/.test(src[head.length]), `cut mid-word: …${head.slice(-20)}|${src.slice(head.length, head.length + 10)}`);
      must(!shown.includes("`") && !shown.includes("**"), `a lone markdown mark in the cut text: …${shown.slice(-40)}`);
      must(norm(await p.getAttribute("title")) === src, "the title (hover) is not the full text");
      const lineClamp = await p.evaluate((el) => getComputedStyle(el).webkitLineClamp || getComputedStyle(el).getPropertyValue("-webkit-line-clamp"));
      must(!lineClamp || lineClamp === "none", `line-clamp ${lineClamp}`);
      return `…${head.slice(-40)}…`;
    });
    await check(`bug2 long card ${i + 1}: Show all text opens the full text, Show less closes it (aria-expanded)`, async () => {
      const card = cardOf(full);
      const btn = card.locator(".wait-card__more");
      must(norm(await btn.innerText()) === norm(t("waiting.more")), `button: ${await btn.innerText()}`);
      must(await btn.getAttribute("aria-expanded") === "false", "aria-expanded before");
      await btn.click();
      await page.waitForTimeout(200);
      const p = cardOf(full).locator(".wait-card__text");
      must(norm(await p.innerText()) === norm(plain(full)), `opened text: …${norm(await p.innerText()).slice(-60)}`);
      const b2 = cardOf(full).locator(".wait-card__more");
      must(norm(await b2.innerText()) === norm(t("waiting.less")) && await b2.getAttribute("aria-expanded") === "true", "Show less / aria-expanded true");
      if (i === 0) await shot(page, "1-opened");
      await b2.click();
      await page.waitForTimeout(200);
      must(norm(await cardOf(full).locator(".wait-card__text").innerText()).endsWith("…"), "Show less did not cut it again");
      must(await cardOf(full).locator(".wait-card__more").getAttribute("aria-expanded") === "false", "aria-expanded after");
    });
  }
  await check("bug2 the short card is whole, with no Show all text", async () => {
    const card = cardOf(P.short);
    must(norm(await card.locator(".wait-card__text").innerText()) === norm(plain(P.short)), "short text changed");
    must(await card.locator(".wait-card__more").count() === 0, "a Show all text on a short card");
    must(!(await card.locator(".wait-card__text").getAttribute("title")), "a title on a short card");
  });
  await check("no sideways scroll, before", async () => {
    must(await page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1), "page scrolls sideways");
  });
  await shot(page, "0-before");

  // ---- bug 1: each answer leaves Waiting for you at once; the count matches what is left
  const order = [P.long[0], P.short, P.long[1]];
  for (const [n, txt] of order.entries()) {
    await check(`bug1 answer ${n + 1}: the card leaves the list and every count at once, into the Answered strip`, async () => {
      const card = cardOf(txt);
      must(await card.count() === 1, "card to answer not found");
      await card.locator("[data-answer]").click();
      const dlg = page.locator("dialog[open]");
      await dlg.waitFor({ timeout: 5000 });
      await dlg.locator("#answer-text").fill(`qa answer ${n + 1}`);
      const t0 = Date.now();
      await dlg.locator(".dialog__actions .btn--primary").click();
      await page.waitForFunction(([s, want]) => {
        const el = document.querySelector("#sec-waiting .count");
        const v = el ? Number(el.textContent.replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d)).replace(/[^\d]/g, "")) : -1;
        return v === want && !document.querySelector("dialog[open]");
      }, [SEC, 2 - n], { timeout: 5000 });
      const ms = Date.now() - t0;
      const c = await counts();
      const left = 2 - n;
      must(c.title === left && c.cards === left && c.strip === n + 1, JSON.stringify(c));
      if (left) must(c.filters && c.filters.all === left && c.filters.other === left && c.filters.spec === 0 && c.filters.blocked === 0, `filters ${JSON.stringify(c.filters)}`);
      else must(c.filters === null, `filters still shown at 0: ${JSON.stringify(c.filters)}`);
      must(await cardOf(txt).count() === 0, "the answered card is still under Waiting for you");
      must(await sec.locator(".wait-list .pill", { hasText: t("waiting.answered") }).count() === 0, "an Answered pill inside the waiting list");
      const first = strip().first();   // newest first
      must(norm(await first.innerText()).includes(norm(t("waiting.answered"))), `strip pill: ${await first.innerText()}`);
      must(norm(plain(txt)).startsWith(norm(await first.locator(".wait-done__text").innerText()).replace(/…$/, "")), "strip text is not the answered item");
      return `${ms} ms; ${JSON.stringify(c)}`;
    });
  }
  await check("bug1 after three answers: 0 waiting, the empty state, the Answered strip titled with 3", async () => {
    const c = await counts();
    must(c.title === 0 && c.cards === 0 && c.strip === 3, JSON.stringify(c));
    must(norm(await sec.innerText()).includes(norm(t("waiting.empty"))), "no empty state");
    must(norm(await sec.locator(".wait-done__title").innerText()).startsWith(norm(t("waiting.answered_title"))), "strip title");
    must(digits(await sec.locator(".wait-done__title .count").innerText()) === 3, "strip count");
    for (const it of await strip().all()) {
      const s = norm(await it.locator(".wait-done__text").innerText());
      must(!/[/;]…$/.test(s) && (s.length <= 125), `strip line: ${s}`);
    }
    return JSON.stringify(c);
  });
  if (P.lang === "en" && P.mode === "v1") {
    await check("bug1 after: the floor no longer counts anything waiting", async () => {
      const body = norm(await page.locator("body").innerText());
      for (const n of [1, 2, 3]) must(!body.includes(t("floor.state.waiting", { n: String(n) })), `floor still says ${n} waiting`);
    });
  }
  await check("no sideways scroll, after", async () => {
    must(await page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1), "page scrolls sideways");
  });
  await shot(page, "2-answered");

  if (P.stale) {
    await check("bug1 stale re-read (the CEO's case): the server list still holds all three, the count stays 0", async () => {
      const g0 = gets;
      if (P.mode === "v1") await page.waitForTimeout(16500);           // v1 re-reads every 15 s
      else await page.waitForTimeout(3000);                             // v2 re-reads on every live event
      await page.waitForTimeout(1000);
      const c = await counts();
      must(c.title === 0 && c.cards === 0 && c.strip === 3, JSON.stringify(c));
      return `re-reads during the wait: ${gets - g0}; ${JSON.stringify(c)}`;
    });
    await check("bug1 stale: a re-read really ran with the stale list", async () => {
      must(gets >= 2, `GET /api/waiting ran ${gets} times`);
      return `${gets} GETs`;
    });
  } else {
    await check("bug1 after a reload: still 0 waiting, nothing comes back", async () => {
      await page.reload();
      await page.locator(SEC).waitFor({ timeout: 20000 });
      await page.waitForTimeout(600);
      const c = await counts();
      must(c.title === 0 && c.cards === 0, JSON.stringify(c));
      return JSON.stringify(c);
    });
  }

  await check("no console errors", async () => {
    const bad = errors.filter((e) => !/favicon|ERR_ABORTED|EventSource|net::ERR_/.test(e));
    must(!bad.length, bad.join(" | ").slice(0, 600));
  });
  await ctx.close();
} catch (e) {
  checks.push({ name: `${pre}: script`, ok: false, detail: String((e && e.stack) || e).slice(0, 1500) });
} finally {
  await browser.close();
}
console.log(JSON.stringify({ checks }));
