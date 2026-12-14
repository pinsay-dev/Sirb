// qa's console check for the floor crew (work folder 2026-11-25-company-floor-crew), driven by
// test_qa_floor_crew_console.py against a throwaway v2 product's `company serve` (a free port, never :8795) whose
// media seat is contracted to a throwaway agency home with fake live runs (sleep processes, never a model).
// Expected texts come from ui/i18n/{en,ar}.json. Prints one JSON object: {checks: [{name, ok, detail}]}.
// Usage: node qa_floor_crew_console.mjs <params.json>   (base, product, kit, evidence, playwright, phase, tasks, brief, pids)
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const params = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const require = createRequire(import.meta.url);
const { chromium } = require(params.playwright);
const I18N = Object.fromEntries(["en", "ar"].map((l) => [l, JSON.parse(fs.readFileSync(path.join(params.kit, "ui", "i18n", `${l}.json`), "utf8"))]));
const checks = [];
const T = params.tasks;
const OWN = { "crew:motion-builder": ["AS03", "AS04"], "crew:qc": ["QC03"], "crew:creative-director": ["CD01"] };
const MODEL = "claude-haiku-5-5";

const t = (lang, key, vars = {}) => {
  let s = String(I18N[lang][key] ?? `<missing ${key}>`);
  for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, String(v));
  return s;
};
const AR_DIGITS = "٠١٢٣٤٥٦٧٨٩";
const forms = (n) => [String(n), String(n).replace(/\d/g, (d) => AR_DIGITS[d])];
const withN = (lang, key, n, vars = {}) => forms(n).map((f) => t(lang, key, { ...vars, n: f }));
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name, ok: false, detail: String(e && e.message || e).slice(0, 800) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const shot = (page, name) => page.screenshot({ path: path.join(params.evidence, name), fullPage: false });
const pad = (page, id) => page.locator(`[data-agent="${id}"]`).first();
const crewName = (lang, id) => t(lang, `crew.${id.slice(5)}`);

async function open(browser, { lang, theme, width, full }) {
  const ctx = await browser.newContext({ viewport: { width, height: full ? 900 : 1000 } });
  await ctx.addInitScript(([lang, theme, product]) => {
    localStorage.setItem("company.lang", lang);
    localStorage.setItem("company.theme", theme);
    localStorage.setItem(`company.setup.${product}`, "done");
    localStorage.setItem("company.star.mode", "live");
  }, [lang, theme, params.product]);
  const page = await ctx.newPage();
  await page.goto(params.base + "/app/#/command" + (full ? "?full" : ""));
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.locator('[data-agent="lead"]').first().waitFor({ timeout: 15000 });
  await page.locator("[data-floor-stage]").first().scrollIntoViewIfNeeded();
  await page.waitForTimeout(1500);   // the first desks read is in
  return { ctx, page };
}

const ringsOf = (page, id) => page.locator(`[data-agent="${id}"] .holo-ring:not([hidden])`).count();
const isOn = async (page, id) => /\bis-on\b/.test(await pad(page, id).getAttribute("class") || "");
const links = (page) => page.$$eval("[data-floor-svg] [data-link]", (ns) => ns.map((n) => n.dataset.link));
const CREW_OF = { AS03: "crew:motion-builder", AS04: "crew:motion-builder", QC03: "crew:qc", CD01: "crew:designer" };
const askerName = (lang, who) => (who === "ceo" ? t(lang, "floor.you") : t(lang, `role.${who}`));

// MEDIA lit while its crew works; its only upward line is params.want (to whoever asked, or the org chart when unknown)
async function mediaLine(page) {
  must(await isOn(page, "media"), `media is not lit while its crew works (class="${await pad(page, "media").getAttribute("class")}")`);
  const ls = await links(page);
  const up = ls.filter((l) => l.endsWith("|media"));
  must(JSON.stringify(up) === JSON.stringify([params.want]), `media's line goes to ${JSON.stringify(up)}, want [${params.want}] (all: ${JSON.stringify(ls)})`);
  const bad = ls.filter((l) => l.includes("crew:") && !l.startsWith("media|"));
  must(!bad.length, `crew lines not ending at media: ${JSON.stringify(bad)}`);
  return JSON.stringify(ls);
}

// clicking MEDIA's icon lists its crew's tasks: heading, brief, the crew role's name, and who asked (when known)
async function mediaCards(page, c, ids, png) {
  await pad(page, "media").locator(".holo-sym").click();
  await page.waitForTimeout(400);
  const box = c.full ? page.locator("[data-floor-panel]") : page.locator("[data-floor-info]");
  must(await box.isVisible(), `media: ${c.full ? "side panel" : "info card"} not shown`);
  if (c.full) {
    const h = (await page.locator("[data-floor-panel-h]").textContent()).trim();
    const wantH = withN(c.lang, "floor.panel.agent", ids.length, { role: t(c.lang, "role.media") });
    must(wantH.includes(h), `media: panel heading "${h}", want ${JSON.stringify(wantH)}`);
  }
  const cards = box.locator(".fcard");
  must(await cards.count() === ids.length, `media: ${await cards.count()} cards, want ${ids.length}`);
  if (c.full) {   // the panel lists every card that fits; four short cards fit a 900 px tall panel with room to spare
    const geo = await page.evaluate(() => {
      const box = document.querySelector("[data-floor-cards]");
      return { room: box.clientHeight, cards: [...box.querySelectorAll(".fcard")].map((n) => [n.hidden, n.offsetTop, n.offsetHeight, n.offsetParent && (n.offsetParent.className || n.offsetParent.tagName)]),
        more: document.querySelector("[data-floor-more]").hidden ? "" : document.querySelector("[data-floor-more]").textContent };
    });
    const shown = geo.cards.filter((x) => !x[0]);
    const need = geo.cards.reduce((s, x) => s + x[2], 0) + 8 * geo.cards.length;
    must(shown.length === ids.length || need > geo.room, `media panel shows ${shown.length} of ${ids.length} cards with room for all (${JSON.stringify(geo)})`);
  }
  const texts = [];
  for (let i = 0; i < ids.length; i++) texts.push(await cards.nth(i).innerText());
  const asked = params.asker ? t(c.lang, "floor.card.for", { who: askerName(c.lang, params.asker) }) : null;
  const askedAny = t(c.lang, "floor.card.for", { who: "" }).trim();
  for (const id of ids) {
    const txt = texts.find((x) => x.includes(T[id]));
    must(txt, `media: no card for ${T[id]}: ${JSON.stringify(texts)}`);
    must(txt.includes(params.brief), `media card ${id} lacks the brief: ${JSON.stringify(txt)}`);
    must(txt.includes(crewName(c.lang, CREW_OF[id])), `media card ${id} does not name ${CREW_OF[id]}: ${JSON.stringify(txt)}`);
    if (asked) must(txt.includes(asked), `media card ${id} lacks "${asked}": ${JSON.stringify(txt)}`);
    else must(!txt.includes(askedAny), `media card ${id} names a requester although none is known: ${JSON.stringify(txt)}`);
  }
  await shot(page, png);
  if (!c.full) { await page.locator("[data-floor-close]").click(); await page.waitForTimeout(200); }
  else { await pad(page, "media").locator(".holo-sym").click(); await page.waitForTimeout(200); }
  return `${ids.length} cards${asked ? `, "${asked}"` : ", no requester"}`;
}

async function phaseOn(browser) {
  const combos = [
    { full: true, lang: "en", theme: "dark", width: 1440 }, { full: true, lang: "en", theme: "light", width: 900 },
    { full: true, lang: "ar", theme: "light", width: 1440 }, { full: true, lang: "ar", theme: "dark", width: 900 },
    { full: false, lang: "en", theme: "light", width: 1440 }, { full: false, lang: "en", theme: "dark", width: 900 },
    { full: false, lang: "ar", theme: "dark", width: 1440 }, { full: false, lang: "ar", theme: "light", width: 900 },
  ];
  for (const c of combos) {
    const tag = `${c.full ? "full" : "inline"} ${c.lang} ${c.theme} ${c.width}`;
    const file = tag.replaceAll(" ", "-");
    const { ctx, page } = await open(browser, c);
    await shot(page, `crew-${file}.png`);
    if (c.lang === "ar") must(await page.evaluate(() => document.documentElement.dir) === "rtl", "ar page is not dir=rtl");

    await check(`rings ${tag}`, async () => {
      const got = {};
      for (const id of await page.$$eval("[data-agent^='crew:']", (ns) => ns.map((n) => n.dataset.agent))) {
        got[id] = [await ringsOf(page, id), await isOn(page, id)];
      }
      for (const [id, [n, on]] of Object.entries(got)) {
        const want = (OWN[id] || []).length;
        must(n === want, `${id}: ${n} rings, want ${want} (${JSON.stringify(got)})`);
        must(on === want > 0, `${id}: lit=${on}, want ${want > 0}`);
      }
      must(got["crew:audio"] && got["crew:audio"][0] === 0, "audio (another client's run) is not dark");
      return JSON.stringify(got);
    });

    await check(`names ${tag}`, async () => {
      for (const [id, ids] of Object.entries(OWN)) {
        const txt = (await pad(page, id).locator(".holo-name").textContent()).trim();
        const want = forms(ids.length).map((n) => `${crewName(c.lang, id)} · ${n}`);
        must(want.includes(txt), `${id} name "${txt}", want one of ${JSON.stringify(want)}`);
      }
      // no drawn text (a <text>/<tspan>, not a ring's hover <title>) holds a task id or title
      const drawn = await page.$$eval("[data-floor-svg] text", (ns) => ns.map((n) => n.textContent));
      const leak = drawn.filter((s) => Object.entries(T).some(([id, title]) => s.includes(id) || s.includes(title)));
      must(!leak.length, `task names drawn on the floor: ${JSON.stringify(leak)}`);
    });

    await check(`lines ${tag}`, async () => {
      const ls = await links(page);
      const crew = ls.filter((l) => l.includes("crew:"));
      must(crew.length >= 3, `only ${crew.length} crew lines: ${JSON.stringify(ls)}`);
      const bad = crew.filter((l) => !l.startsWith("media|"));
      must(!bad.length, `crew lines not ending at media: ${JSON.stringify(bad)}`);
      return JSON.stringify(ls);
    });

    await check(`media ${tag}`, async () => mediaLine(page));
    await check(`mediaclick ${tag}`, async () => mediaCards(page, c, ["AS03", "AS04", "QC03", "CD01"], `media-click-${file}.png`));

    if (c.full) {
      await check(`count ${tag}`, async () => {
        const txt = (await page.locator("[data-floor-tasks-n]").textContent()).trim();
        const want = withN(c.lang, "floor.tasks", 4);
        must(want.includes(txt), `Tasks button "${txt}", want one of ${JSON.stringify(want)}`);
        const opts = await page.$$eval("[data-floor-pick] option", (ns) => ns.map((n) => n.textContent));
        for (const id of ["AS03", "AS04", "QC03", "CD01"]) must(opts.some((o) => o.includes(T[id])), `picker lacks ${T[id]}: ${JSON.stringify(opts)}`);
        for (const id of ["AU01", "AS09"]) must(!opts.some((o) => o.includes(T[id])), `picker lists ${T[id]}`);
      });
    }

    await check(`click ${tag}`, async () => {
      for (const id of ["crew:motion-builder", "crew:creative-director"]) {
        await pad(page, id).locator(".holo-sym").click();   // the role's icon, as the CEO clicks it
        await page.waitForTimeout(400);
        const want = OWN[id];
        const box = c.full ? page.locator("[data-floor-panel]") : page.locator("[data-floor-info]");
        must(await box.isVisible(), `${id}: ${c.full ? "side panel" : "info card"} not shown`);
        if (c.full) {
          const h = (await page.locator("[data-floor-panel-h]").textContent()).trim();
          const wantH = withN(c.lang, "floor.panel.agent", want.length, { role: crewName(c.lang, id) });
          must(wantH.includes(h), `${id}: panel heading "${h}", want ${JSON.stringify(wantH)}`);
        } else {
          const h = (await box.locator(".floor__info-head strong").textContent()).trim();
          must(h === crewName(c.lang, id), `${id}: info head "${h}"`);
        }
        const cards = box.locator(".fcard");
        must(await cards.count() === want.length, `${id}: ${await cards.count()} cards, want ${want.length}`);
        for (let i = 0; i < want.length; i++) {
          const txt = await cards.nth(i).innerText();
          must(want.some((k) => txt.includes(T[k])), `${id} card ${i} lacks its heading: ${JSON.stringify(txt)}`);
          must(txt.includes(params.brief), `${id} card ${i} lacks the brief: ${JSON.stringify(txt)}`);
          must(txt.includes(MODEL), `${id} card ${i} lacks the model: ${JSON.stringify(txt)}`);
          must((await cards.nth(i).locator("[data-elapsed]").textContent()).trim() !== "", `${id} card ${i} no elapsed`);
          if (id === "crew:creative-director") must(txt.includes(t(c.lang, "crew.designer")), `hosted designer card does not name the designer: ${JSON.stringify(txt)}`);
        }
        await shot(page, `crew-click-${id.slice(5)}-${file}.png`);
        if (!c.full) { await page.locator("[data-floor-close]").click(); await page.waitForTimeout(200); }
        else { await pad(page, id).locator(".holo-sym").click(); await page.waitForTimeout(200); }   // un-inspect
      }
    });
    await ctx.close();
  }

  // a run ends: its ring drops off within one desks poll (15 s) — kept last, it changes the floor for good
  const { ctx, page } = await open(browser, { full: true, lang: "en", theme: "dark", width: 1440 });
  await check("drop finished run", async () => {
    must(await ringsOf(page, "crew:motion-builder") === 2, "motion builder not at 2 rings before the kill");
    process.kill(params.pids.AS04, "SIGKILL");
    const t0 = Date.now();
    await page.waitForFunction(() => document.querySelectorAll('[data-agent="crew:motion-builder"] .holo-ring:not([hidden])').length === 1, null, { timeout: 25000 });
    const s = (Date.now() - t0) / 1000;
    const txt = (await page.locator("[data-floor-tasks-n]").textContent()).trim();
    must(withN("en", "floor.tasks", 3).includes(txt), `Tasks after the kill "${txt}"`);
    await shot(page, "crew-after-kill.png");
    return `dropped in ${s.toFixed(1)} s`;
  });
  await ctx.close();
}

async function phaseOff(browser) {
  for (const c of [{ full: true, lang: "en", theme: "light", width: 1440 }, { full: false, lang: "ar", theme: "dark", width: 900 }]) {
    const tag = `${c.full ? "full" : "inline"} ${c.lang} ${c.theme} ${c.width}`;
    const { ctx, page } = await open(browser, c);
    await check(`off ${tag}`, async () => {
      const crew = await page.$$eval("[data-agent^='crew:']", (ns) => ns.map((n) => [n.dataset.agent, n.getAttribute("class")]));
      must(!crew.length, `crew pads drawn with the agency module off: ${JSON.stringify(crew)}`);
      const rings = await page.locator("[data-floor-svg] .holo-ring:not([hidden])").count();
      must(rings === 0, `${rings} rings lit with the module off`);
      if (c.full) {
        const txt = (await page.locator("[data-floor-tasks-n]").textContent()).trim();
        must(withN(c.lang, "floor.tasks", 0).includes(txt), `Tasks "${txt}" with the module off`);
      }
      await shot(page, `crew-off-${tag.replaceAll(" ", "-")}.png`);
    });
    await ctx.close();
  }
}

// after the off phase: the module on again, lead working; params.want / params.asker say whom media's line reaches
async function phaseAsker(browser) {
  const ph = params.phase;
  for (const c of [{ full: true, lang: "en", theme: "dark", width: 1440 }, { full: false, lang: "ar", theme: "light", width: 900 }]) {
    const tag = `${c.full ? "full" : "inline"} ${c.lang} ${c.theme} ${c.width}`;
    const file = tag.replaceAll(" ", "-");
    const { ctx, page } = await open(browser, c);
    await check(`${ph} line ${tag}`, async () => mediaLine(page));
    await check(`${ph} cards ${tag}`, async () => mediaCards(page, c, ["AS03", "QC03", "CD01"], `media-${ph}-${file}.png`));
    await ctx.close();
  }
}

const browser = await chromium.launch(params.chromium ? { executablePath: params.chromium } : {});
try {
  if (params.phase === "on") await phaseOn(browser);
  else if (params.phase === "off") await phaseOff(browser);
  else await phaseAsker(browser);
} finally {
  await browser.close();
}
console.log(JSON.stringify({ checks }));
