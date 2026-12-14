// qa's console check for the floor talk (work folder 2026-11-23-company-floor-talk), driven by
// test_qa_floor_talk_console.py against a throwaway v2 product's `company serve` (a free port, never :8795). Fake
// hand-offs, asks and answers are recorded with qa_floor_talk_fire.py while the page is open, so they reach the floor
// on the live stream. Expected texts come from ui/i18n/{en,ar}.json. Prints one JSON object: {checks: [{name, ok, detail}]}.
// Usage: node qa_floor_talk_console.mjs <params.json>   (base, product, root, kit, evidence, playwright, fid)
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const PF = process.argv[2];
const params = JSON.parse(fs.readFileSync(PF, "utf8"));
const HERE = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const { chromium } = require(params.playwright);
const I18N = Object.fromEntries(["en", "ar"].map((l) => [l, flat(JSON.parse(fs.readFileSync(path.join(params.kit, "ui", "i18n", `${l}.json`), "utf8")))]));
const checks = [];

function flat(o, pre = "", out = {}) {
  for (const [k, v] of Object.entries(o)) {
    const q = pre ? `${pre}.${k}` : k;
    if (v && typeof v === "object") flat(v, q, out); else out[q] = v;
  }
  return out;
}
const t = (lang, key) => String(I18N[lang][key] ?? `<missing ${key}>`);
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name, ok: false, detail: String(e && e.message || e).slice(0, 800) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const near = (a, b, tol) => Math.abs(a - b) <= tol;
let fired = 0;
const fire = (...args) => execFileSync("python3", [path.join(HERE, "qa_floor_talk_fire.py"), PF, ...args], { encoding: "utf8" }).trim();
const handoff = (from, to, title) => fire("handoff", to, from, title);

async function open(browser, { lang = "en", theme = "light", width = 1440, height = 1000, full = false, reduce = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, reducedMotion: reduce ? "reduce" : "no-preference" });
  await ctx.addInitScript(([lang, theme, product]) => {
    localStorage.setItem("company.lang", lang);
    localStorage.setItem("company.theme", theme);
    localStorage.setItem(`company.setup.${product}`, "done");
    localStorage.setItem("company.star.mode", "live");
  }, [lang, theme, params.product]);
  const page = await ctx.newPage();
  await page.goto(params.base + "/app/#/command" + (full ? "?full" : ""));
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.locator('[data-agent="lead"]').first().waitFor({ timeout: 10000 });
  await page.locator("[data-floor-stage]").first().scrollIntoViewIfNeeded();
  await page.waitForTimeout(1200);   // the live stream is open and the first desks read is in
  await record(page);
  return { ctx, page };
}

// A frame-exact log in the page: every class change of the agents and arcs, every toast added or removed.
async function record(page) {
  await page.evaluate(() => {
    window.__rec = [];
    const stage = document.querySelector("[data-floor-stage]");
    const log = (e) => window.__rec.push({ t: performance.now(), ...e });
    new MutationObserver((ms) => ms.forEach((m) => {
      if (m.type === "attributes") {
        const n = m.target;
        const cls = n.getAttribute("class") || "";
        if (n.dataset?.agent) log({ k: "agent", id: n.dataset.agent, on: /\bis-on\b/.test(cls), talk: /\bis-talk\b/.test(cls) });
        else if (cls.includes("holo-arc") && cls.includes("is-fading")) log({ k: "arc-fade" });
        else if (n.dataset?.toast) log({ k: "toast-class", id: n.dataset.toast, out: /\bis-out\b/.test(cls) });
      } else {
        m.addedNodes.forEach((n) => { if (n.dataset?.toast) log({ k: "toast+", id: n.dataset.toast, text: n.textContent });
          else if (n.getAttribute?.("class") === "holo-arc") log({ k: "arc+" }); });
        m.removedNodes.forEach((n) => { if (n.dataset?.toast) log({ k: "toast-", id: n.dataset.toast }); });
        log({ k: "count", n: document.querySelectorAll("[data-floor-toasts] .ftoast").length });
      }
    })).observe(stage, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
  });
}
const rec = (page) => page.evaluate(() => window.__rec.slice());
const cls = (page, id) => page.locator(`[data-agent="${id}"]`).first().getAttribute("class");
const toastWith = (page, text) => page.locator("[data-floor-toasts] .ftoast", { hasText: text }).first();
const shot = (page, name) => page.screenshot({ path: path.join(params.evidence, name), fullPage: false });
const box = (loc) => loc.boundingBox();

// One talk qa → lead: both ends glow (is-on + is-talk) while the arc flies and holds, and go dark together as it fades.
async function talk(page, { tag, lang, reduce = false, full = false }) {
  const title = `Floor talk ${tag} ${++fired}`;
  await page.evaluate(() => { window.__rec.length = 0; });
  handoff("qa", "lead", title);
  const toast = toastWith(page, title);
  await toast.waitFor({ timeout: 8000 });
  const qa = await cls(page, "qa"), lead = await cls(page, "lead");
  must(/\bis-on\b/.test(qa) && /\bis-talk\b/.test(qa), `sender qa not lit mid-talk: class="${qa}"`);
  must(/\bis-on\b/.test(lead) && /\bis-talk\b/.test(lead), `receiver lead not lit mid-talk: class="${lead}"`);
  await shot(page, `talk-${tag}.png`);
  await page.waitForFunction(() => !/\bis-on\b/.test(document.querySelector('[data-agent="qa"]').getAttribute("class"))
    && !/\bis-on\b/.test(document.querySelector('[data-agent="lead"]').getAttribute("class")), null, { timeout: 8000 });
  const r = await rec(page);
  const first = (id, on) => r.find((e) => e.k === "agent" && e.id === id && e.on === on);
  const onQ = first("qa", true), onL = first("lead", true), offQ = first("qa", false), offL = first("lead", false);
  must(onQ && onL && offQ && offL, `missing on/off frames: ${JSON.stringify({ onQ, onL, offQ, offL })}`);
  must(near(onQ.t, onL.t, 50), `ends lit apart: qa ${onQ.t.toFixed(0)} lead ${onL.t.toFixed(0)}`);
  must(near(offQ.t, offL.t, 50), `ends faded apart: qa ${offQ.t.toFixed(0)} lead ${offL.t.toFixed(0)}`);
  const lit = offQ.t - onQ.t;
  must(lit > 2800 && lit < 4000, `lit for ${lit.toFixed(0)} ms, expected the arc's fly + hold (3.2 s)`);
  const arcAdded = r.some((e) => e.k === "arc+"), fade = r.find((e) => e.k === "arc-fade");
  if (reduce) must(!arcAdded, "an arc was drawn under reduced motion");
  else {
    must(arcAdded, "no arc drawn");
    must(fade && near(fade.t, offQ.t, 50), `the ends did not go dark with the arc's fade (fade ${fade?.t?.toFixed(0)}, off ${offQ.t.toFixed(0)})`);
  }
  // after the fade transition (0.5 s) both cones are out
  await page.waitForTimeout(700);
  const cones = await page.evaluate(() => ["qa", "lead"].map((id) => getComputedStyle(document.querySelector(`[data-agent="${id}"] .holo-cone`)).opacity));
  must(cones.every((o) => Number(o) === 0), `cones still visible after the fade: ${cones}`);
  return { title, toast, detail: `lit ${lit.toFixed(0)} ms, off Δ ${Math.abs(offQ.t - offL.t).toFixed(0)} ms` };
}

// The toast: who → who with both symbols, the kind, the title, a close button; the polite region; where it sits.
async function toastLooks(page, { lang, title, full, reduce, tag }) {
  const region = page.locator("[data-floor-toasts]").first();
  must(await region.getAttribute("aria-live") === "polite", "region not aria-live=polite");
  must(await region.getAttribute("aria-label") === t(lang, "floor.toast.region"), "region label");
  must(await page.locator(".floor__talk, [data-floor-talk]").count() === 0, "the old bottom talk line is still there");
  const toast = toastWith(page, title);
  await toast.waitFor({ timeout: 3000 });
  await shot(page, `toast-${tag}.png`);
  const txt = await toast.innerText();
  for (const want of [t(lang, "role.qa"), t(lang, "role.lead"), t(lang, "floor.toast.arrow"), t(lang, "floor.talk.handoff"), title])
    must(txt.includes(want), `toast text lacks "${want}": ${JSON.stringify(txt)}`);
  must(await toast.locator("svg.ftoast__sym").count() === 2, "not two role symbols");
  must(await toast.getByRole("button", { name: t(lang, "floor.toast.dismiss"), exact: true }).count() === 1, "no Dismiss button");
  must(await toast.locator(".sr-only").innerText() === t(lang, "floor.toast.to"), "no spoken 'to'");
  // reading order: sender at the start side, receiver after it (RTL: right to left)
  const [a, b] = await toast.locator(".ftoast__who strong").all();
  const ba = await box(a), bb = await box(b);
  must(lang === "ar" ? ba.x > bb.x : ba.x < bb.x, `names not start → end (${ba.x} / ${bb.x})`);
  const anim = await toast.evaluate((n) => getComputedStyle(n).animationName);
  must(anim === (reduce ? "ftoast-appear" : "ftoast-in"), `animation ${anim}`);
  // placement: start side of the stage; full view bottom above the bar, inline top
  const s = await box(page.locator("[data-floor-stage]").first()), tb = await box(toast);
  const startGap = lang === "ar" ? (s.x + s.width) - (tb.x + tb.width) : tb.x - s.x;
  must(startGap >= 0 && startGap < 40, `not at the start side (gap ${startGap.toFixed(0)})`);
  if (full) {
    must(s.y + s.height - (tb.y + tb.height) < 60, "full view: not at the bottom of the stage");
    const bar = await box(page.locator(".floor__bottom").first());
    must(tb.y + tb.height <= bar.y + 1, `full view: toast overlaps the bottom bar (${(tb.y + tb.height).toFixed(0)} > ${bar.y.toFixed(0)})`);
  } else {   // the region's top (a toast shown earlier may still stand above this one)
    const rb = await box(region);
    must(rb.y - s.y < 40, `inline: not at the top of the stage (${(rb.y - s.y).toFixed(0)} px down)`);
  }
  must(tb.x >= 0 && tb.x + tb.width <= (await page.viewportSize()).width, "toast off screen");
  // pads under the toast (dark agents only: a lit one's cone is tall and may pass behind)
  // no role's pad or name under the toasts (a toast must not hide a role's state, nor take its clicks)
  const under = await page.evaluate((r) => [...document.querySelectorAll("[data-agent]")].filter((g) =>
    [g.querySelector(".holo-pad"), g.querySelector(".holo-name")].filter(Boolean).some((n) => {
      const p = n.getBoundingClientRect();
      return p.right > r.x && p.left < r.x + r.width && p.bottom > r.y && p.top < r.y + r.height;
    })).map((g) => g.dataset.agent), await box(region));
  must(under.length === 0, `the toasts cover the pad or name of: ${under.join(", ")}`);
  must(await page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1), "horizontal scroll");
  return `"${txt.replace(/\s+/g, " ")}" · ${anim} · pads under it: ${under.join(",") || "none"}`;
}

// QA-BUG-01 re-check: with 3 two-line toasts held on screen (the most the floor shows), no role's pad, name, symbol
// or shown run ring is under them, and a click on any of those lands on the role, never on a toast. The empty region
// takes no clicks. Each toast's title carries the language of its own script (`lang` on .ftoast__msg).
const ROLE_PARTS = ".holo-pad, .holo-pad-side, .holo-name, .holo-sym, .holo-ring:not([hidden])";
async function clearOfToasts(page) {
  return page.evaluate((parts) => {
    const toasts = [...document.querySelectorAll("[data-floor-toasts] .ftoast")].map((n) => n.getBoundingClientRect());
    const covered = [], stolen = [];
    let probes = 0;
    for (const g of document.querySelectorAll("[data-agent]")) for (const n of g.querySelectorAll(parts)) {
      const p = n.getBoundingClientRect();
      if (!p.width || !p.height) continue;
      if (toasts.some((r) => p.right > r.left && p.left < r.right && p.bottom > r.top && p.top < r.bottom))
        covered.push(`${g.dataset.agent} ${n.getAttribute("class").split(" ")[0]}`);
      // a click on the part's centre and inner corners: the hit element is inside the role, not a toast
      const ix = Math.min(3, p.width / 4), iy = Math.min(3, p.height / 4);
      for (const [x, y] of [[(p.left + p.right) / 2, (p.top + p.bottom) / 2], [p.left + ix, p.top + iy], [p.right - ix, p.top + iy], [p.left + ix, p.bottom - iy], [p.right - ix, p.bottom - iy]]) {
        if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
        probes++;
        const hit = document.elementFromPoint(x, y);
        if (hit && hit.closest("[data-floor-toasts]")) stolen.push(`${g.dataset.agent} ${n.getAttribute("class").split(" ")[0]} @${x.toFixed(0)},${y.toFixed(0)}`);
      }
    }
    return { covered: [...new Set(covered)], stolen, probes, shown: toasts.length };
  }, ROLE_PARTS);
}
const LONG = {
  en: (x) => `Check the settings screen in both languages and both themes before the release goes out (${x})`,
  ar: (x) => `راجع شاشة الإعدادات باللغتين وبالسمتين الفاتحة والداكنة قبل أن يخرج الإصدار للمستخدمين (${x})`,
};
async function coverCheck(page, { lang, tag }) {
  // the empty region: laid out (it is measured) but takes no clicks
  await page.locator("[data-floor-toasts] .ftoast").first().waitFor({ state: "detached", timeout: 12000 }).catch(() => {});
  const empty = await page.evaluate(() => {
    const r = document.querySelector("[data-floor-toasts]"), b = r.getBoundingClientRect();
    const hit = b.width && b.height ? document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2) : null;
    return { pe: getComputedStyle(r).pointerEvents, takes: !!(hit && hit.closest("[data-floor-toasts]")) };
  });
  must(empty.pe === "none" && !empty.takes, `the empty toast region takes clicks (pointer-events ${empty.pe})`);
  const other = lang === "ar" ? "en" : "ar", n = ++fired;
  const titles = [LONG[lang](`${n}A`), LONG[lang](`${n}B`), LONG[other](`${n}C`)];
  titles.forEach((x) => handoff("qa", "lead", x));
  const [A, B, C] = titles.map((x) => toastWith(page, `(${x.match(/\((\w+)\)$/)[1]})`));
  await A.waitFor({ timeout: 8000 });
  await A.hover();                       // held by the pointer
  await B.waitFor({ timeout: 8000 });
  await B.getByRole("button").focus();   // held by focus
  await C.waitFor({ timeout: 10000 });
  await page.waitForTimeout(400);        // C's slide-in is over
  await shot(page, `cover-${tag}.png`);
  const res = await clearOfToasts(page);
  const lines = await Promise.all([A, B, C].map((x) => x.locator(".ftoast__msg").evaluate((m) => Math.round(m.getBoundingClientRect().height / parseFloat(getComputedStyle(m).lineHeight)))));
  const langs = await Promise.all([A, B, C].map((x) => x.locator(".ftoast__msg").getAttribute("lang")));
  await page.mouse.move(2, 2);
  await page.locator("body").focus().catch(() => {});
  must(res.shown === 3, `${res.shown} toasts shown, expected 3 held`);
  must(lines.every((l) => l === 2), `titles not two lines: ${lines}`);
  must(res.covered.length === 0, `the toasts cover: ${res.covered.join(", ")}`);
  must(res.stolen.length === 0, `a toast takes the click meant for: ${res.stolen.join("; ")}`);
  return { detail: `3 toasts × 2 lines; nothing under them; ${res.probes} click probes all reach the roles`, langs, other };
}

// $QA_CHROMIUM picks the browser; else Playwright's own, else the newest headless shell in its cache (an updated
// playwright package may ask for a build not downloaded yet)
async function launch() {
  if (params.chromium) return chromium.launch({ executablePath: params.chromium });
  try { return await chromium.launch(); } catch (e) {
    const cache = path.join(process.env.HOME || "", "Library/Caches/ms-playwright");
    const linux = path.join(process.env.HOME || "", ".cache/ms-playwright");
    const base = fs.existsSync(cache) ? cache : linux;
    const shells = fs.existsSync(base) ? fs.readdirSync(base).filter((d) => d.startsWith("chromium_headless_shell-")).sort((a, b) => Number(b.split("-")[1]) - Number(a.split("-")[1])) : [];
    for (const d of shells) for (const sub of fs.readdirSync(path.join(base, d))) {
      const exe = path.join(base, d, sub, "chrome-headless-shell");
      if (fs.existsSync(exe)) return chromium.launch({ executablePath: exe });
    }
    throw e;
  }
}
const browser = await launch();
try {
  // ---- both ends glow + the toast: inline at 1440, en/ar × light/dark ----
  for (const lang of ["en", "ar"]) for (const theme of ["light", "dark"]) {
    const tag = `inline-${lang}-${theme}-1440`;
    const { ctx, page } = await open(browser, { lang, theme });
    let res;
    await check(`glow ${tag}`, async () => { res = await talk(page, { tag, lang }); return res.detail; });
    // a second talk to look at the toast while it is shown
    await check(`toast ${tag}`, async () => {
      const title = `Toast look ${tag}`;
      handoff("qa", "lead", title);
      await toastWith(page, title).waitFor({ timeout: 8000 });
      const d = await toastLooks(page, { lang, title, tag });
      return d;
    });
    await ctx.close();
  }
  // ---- 900 px inline ----
  for (const [lang, theme] of [["en", "light"], ["ar", "dark"]]) {
    const tag = `inline-${lang}-${theme}-900`;
    const { ctx, page } = await open(browser, { lang, theme, width: 900, height: 900 });
    await check(`glow ${tag}`, async () => (await talk(page, { tag, lang })).detail);
    await check(`toast ${tag}`, async () => {
      const title = `Toast look ${tag}`;
      handoff("qa", "lead", title);
      await toastWith(page, title).waitFor({ timeout: 8000 });
      const d = await toastLooks(page, { lang, title, tag });
      return d;
    });
    await ctx.close();
  }
  // ---- full view: 1440 en dark / ar light, 900 en light, 1920x1080 en dark ----
  for (const [lang, theme, width, height] of [["en", "dark", 1440, 1000], ["ar", "light", 1440, 1000], ["en", "light", 900, 900], ["en", "dark", 1920, 1080]]) {
    const tag = `full-${lang}-${theme}-${width}`;
    const { ctx, page } = await open(browser, { lang, theme, width, height, full: true });
    await check(`glow ${tag}`, async () => (await talk(page, { tag, lang, full: true })).detail);
    await check(`toast ${tag}`, async () => {
      const title = `Toast look ${tag}`;
      handoff("qa", "lead", title);
      await toastWith(page, title).waitFor({ timeout: 8000 });
      const d = await toastLooks(page, { lang, title, full: true, tag });
      return d;
    });
    await ctx.close();
  }
  // ---- reduced motion: no arc travels, both ends still glow; the toast appears, never slides ----
  for (const full of [false, true]) {
    const tag = `${full ? "full" : "inline"}-ar-dark-1440-reduced`;
    const { ctx, page } = await open(browser, { lang: "ar", theme: "dark", reduce: true, full });
    await check(`glow ${tag}`, async () => (await talk(page, { tag, lang: "ar", reduce: true, full })).detail);
    await check(`toast ${tag}`, async () => {
      const title = `Toast look ${tag}`;
      handoff("qa", "lead", title);
      await toastWith(page, title).waitFor({ timeout: 8000 });
      const d = await toastLooks(page, { lang: "ar", title, full, reduce: true, tag });
      return d;
    });
    await ctx.close();
  }
  // ---- QA-BUG-01 re-check: 3 two-line toasts held clear of every role, and the title's lang; 1920/1440/900,
  //      inline and full, en and ar ----
  for (const [width, height] of [[1920, 1080], [1440, 1000], [900, 900]]) for (const full of [false, true]) for (const lang of ["en", "ar"]) {
    const tag = `${full ? "full" : "inline"}-${lang}-${lang === "en" ? "light" : "dark"}-${width}`;
    const { ctx, page } = await open(browser, { lang, theme: lang === "en" ? "light" : "dark", width, height, full });
    let got;
    await check(`cover ${tag}`, async () => { got = await coverCheck(page, { lang, tag }); return got.detail; });
    await check(`lang ${tag}`, async () => {
      must(got, "no toasts to read (see the cover check)");
      must(got.langs[0] === lang && got.langs[1] === lang && got.langs[2] === got.other,
        `title lang ${got.langs.join("/")}, expected ${lang}/${lang}/${got.other}`);
      return `lang ${got.langs.join("/")}`;
    });
    await ctx.close();
  }
  // ---- the toast's life (en light, inline and full) ----
  for (const full of [false, true]) {
    const where = full ? "full" : "inline";
    const { ctx, page } = await open(browser, { full });
    await check(`life 6s ${where}`, async () => {
      await page.evaluate(() => { window.__rec.length = 0; });
      const title = `Life ${where} ${++fired}`;
      handoff("qa", "lead", title);
      await toastWith(page, title).waitFor({ timeout: 8000 });
      await page.mouse.move(2, 2);
      await toastWith(page, title).waitFor({ state: "detached", timeout: 10000 });
      const r = await rec(page);
      const add = r.find((e) => e.k === "toast+"), out = r.find((e) => e.k === "toast-class" && e.out), gone = r.find((e) => e.k === "toast-");
      must(add && out && gone, "missing toast frames");
      const shown = out.t - add.t, fadeMs = gone.t - out.t;
      must(shown > 5800 && shown < 6400, `shown ${shown.toFixed(0)} ms, expected ~6000`);
      must(fadeMs > 250 && fadeMs < 600, `fade-out ${fadeMs.toFixed(0)} ms, expected ~300`);
      return `shown ${shown.toFixed(0)} ms, fade ${fadeMs.toFixed(0)} ms`;
    });
    await check(`hover pauses ${where}`, async () => {
      const title = `Hover ${where} ${++fired}`;
      handoff("qa", "lead", title);
      const toast = toastWith(page, title);
      await toast.waitFor({ timeout: 8000 });
      await toast.hover();
      await page.waitForTimeout(8000);
      must(await toast.count() === 1 && !/\bis-out\b/.test(await toast.getAttribute("class")), "toast left while hovered");
      const t0 = Date.now();
      await page.mouse.move(2, 2);
      await toast.waitFor({ state: "detached", timeout: 10000 });
      const left = Date.now() - t0;
      must(left > 3500, `went ${left} ms after the hover ended: the pause did not hold its time`);
      return `held 8 s; went ${left} ms after the pointer left`;
    });
    await check(`focus pauses, Escape dismisses ${where}`, async () => {
      const title = `Focus ${where} ${++fired}`;
      handoff("qa", "lead", title);
      const toast = toastWith(page, title);
      await toast.waitFor({ timeout: 8000 });
      await toast.getByRole("button").focus();
      await page.waitForTimeout(7500);
      must(await toast.count() === 1, "toast left while focused");
      await page.keyboard.press("Escape");
      await page.waitForTimeout(150);
      must(await toast.count() === 0, "Escape did not dismiss");
      const where2 = await page.evaluate(() => {
        const a = document.activeElement;
        return a === document.body ? "body" : a.closest("[data-floor-stage]") ? "stage" : a.closest("[data-floor]") ? "floor" : a.tagName;
      });
      must(where2 === "stage" || where2 === "floor", `focus went to ${where2}`);
      must(await page.locator("[data-floor]").count() === 1, "Escape left the floor");
      return `focus → ${where2}`;
    });
    await check(`click dismisses ${where}`, async () => {
      const title = `Click ${where} ${++fired}`;
      handoff("qa", "lead", title);
      const toast = toastWith(page, title);
      await toast.waitFor({ timeout: 8000 });
      await toast.getByRole("button", { name: t("en", "floor.toast.dismiss") }).click();
      await page.waitForTimeout(150);
      must(await toast.count() === 0, "click did not dismiss");
    });
    await page.waitForTimeout(4500);   // the last arc ends before the next check
    await check(`max 3 ${where}`, async () => {
      await page.evaluate(() => { window.__rec.length = 0; });
      const n = ++fired, titles = ["A", "B", "C", "D"].map((x) => `Cap ${where} ${n} ${x}`);
      titles.forEach((x) => handoff("qa", "lead", x));
      const [A, B, C, D] = titles.map((x) => toastWith(page, x));
      await A.waitFor({ timeout: 8000 });
      await A.hover();                                   // A held by the pointer…
      await B.waitFor({ timeout: 8000 });
      await B.getByRole("button").focus();               // …B by focus; C runs; D comes while C is still shown
      await D.waitFor({ timeout: 10000 });
      await page.waitForTimeout(200);
      const shown = await page.locator("[data-floor-toasts] .ftoast").count();
      await shot(page, `max3-${where}.png`);
      const r = await rec(page);
      const most = Math.max(0, ...r.filter((e) => e.k === "count").map((e) => e.n));
      must(most <= 3, `${most} toasts shown at once`);
      must(shown === 3, `${shown} shown after the 4th`);
      must(await A.count() === 0 && await B.count() === 1 && await C.count() === 1, "the oldest (A) did not go first");
      await page.mouse.move(2, 2);
      return `most at once ${most}; A dropped for D`;
    });
    await ctx.close();
  }
  // ---- an open ask about running work keeps both lit until answered (full view, en dark) ----
  {
    const { ctx, page } = await open(browser, { theme: "dark", full: true, width: 1920, height: 1080 });
    let did = "";
    await check("open ask lit until answered", async () => {
      did = fire("ask", "lead", "qa", "Floor ask: which build do I check?", params.fid);
      await toastWith(page, t("en", "floor.talk.ask")).waitFor({ timeout: 8000 });
      await page.waitForTimeout(9000);   // the arc (4 s) is long gone; the ask is still open
      const qa = await cls(page, "qa"), lead = await cls(page, "lead");
      must(/\bis-talk\b/.test(qa) && /\bis-talk\b/.test(lead), `open ask not lit: qa="${qa}" lead="${lead}"`);
      await shot(page, "open-ask-full-en-dark-1920.png");
      fire("answer", did, "lead", "Check main.");
      await page.waitForTimeout(6500);   // the answer's arc lives 4 s
      const qa2 = await cls(page, "qa"), lead2 = await cls(page, "lead");
      must(!/\bis-on\b/.test(qa2) && !/\bis-on\b/.test(lead2), `still lit after the answer: qa="${qa2}" lead="${lead2}"`);
      return did;
    });
    await ctx.close();
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify({ checks }));
