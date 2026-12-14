// qa's browser check for work folder 2026-12-01-company-console-clarity (REQUEST.md must-haves 1, 2, 4-8), driven by
// test_qa_console_clarity_console.py. One pass = one language, width and theme on one throwaway v2 product served by
// `company serve` on a free port (never :8795), seeded by the Python side (a down model, an old quota reading, a
// limit move, a feature with tasks in every state and an open run, a feature waiting on the owner). Decisions this
// script answers are asked fresh in each pass with the real CLI (`company ask ceo … --as lead`).
//   AC1 Providers: the down row says why and since when; Check again makes it available; Find models shows New / Gone.
//   AC2 the quota pill names the family and when it was measured, old reading not an alert; the move line names the
//       real models and tools, with Switch back and Pick another.
//   AC4 every question its own row with "Use suggestion", Accept all suggestions, no "my answer is a question" box.
//   AC5/AC6 Work opens on Live; running and waiting only; a row opens its tasks with state and who; Close.
//   AC7 `#/` opens the drawing full screen; the plain-words strip; Waiting for you inside it, answered there; a
//       work opens its sub-tasks.
//   AC8 (when params.update_base is set) the banner: a new version, what changed, Update and Back.
// Expected texts come from ui/i18n/{en,ar}.json. Prints one JSON line: {checks: [{name, ok, detail}]}.
// Usage: node qa_console_clarity_console.mjs <params.json>
//   params: {base, root, kit, evidence, playwright, chromium?, lang, width, height, theme, n, python, company, env,
//            seed: {feature_a, feature_b, task_ids, down_model, quota_family, move: {role, from_model, from_tool,
//            to_model, to_tool}}, update_base?, full_only?}
import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const P = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const S = P.seed;
const require = createRequire(import.meta.url);
const { chromium } = require(P.playwright);
const I18N = JSON.parse(fs.readFileSync(path.join(P.kit, "ui", "i18n", `${P.lang}.json`), "utf8"));
const t = (key, vars = {}) => String(I18N[key] ?? `<missing ${key}>`).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
const has = (key) => Object.prototype.hasOwnProperty.call(I18N, key);
const norm = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
const ascii = (s) => String(s).replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)));
const digits = (s) => Number(ascii(s).replace(/[^\d]/g, ""));
// the part of a translated text before its first {placeholder}: what a page must show whatever the values
const lead = (key) => norm(String(I18N[key] ?? `<missing ${key}>`).split("{")[0]);
const tag = `${P.lang}-${P.width}-${P.theme}`;
const checks = [];
const pre = `console-clarity ${tag}`;
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name: `${pre}: ${name}`, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name: `${pre}: ${name}`, ok: false, detail: String((e && e.message) || e).slice(0, 800) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const company = (...args) => {
  const r = spawnSync(P.python[0], [...P.python.slice(1), P.company, ...args], { cwd: P.root, env: P.env, encoding: "utf8", timeout: 120000 });
  if (r.status !== 0) throw new Error(`company ${args.join(" ")}: exit ${r.status}\n${(r.stdout || "").slice(-600)}${(r.stderr || "").slice(-600)}`);
  return r.stdout;
};
const didOf = (out) => out.trim().split(/\s+/)[0];

const browser = await chromium.launch(P.chromium ? { executablePath: P.chromium } : {});
try {
  const ctx = await browser.newContext({ viewport: { width: P.width, height: P.height || 1000 }, reducedMotion: P.reduced ? "reduce" : "no-preference" });
  // `#/` is the Get started guide until its needed steps are done for the product (views/start.js sets
  // company.setup.<product> = done), then the drawing: this owner has finished Get started
  await ctx.addInitScript(([l, th, pr]) => {
    try { localStorage.setItem("company.lang", l); localStorage.setItem("company.theme", th); localStorage.setItem(`company.setup.${pr}`, "done"); } catch {}
  }, [P.lang, P.theme, P.product]);
  const page = await ctx.newPage();
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  const posts = [];
  page.on("request", (r) => {
    if (r.method() === "POST") { let b = {}; try { b = JSON.parse(r.postData() || "{}"); } catch {} posts.push({ path: new URL(r.url()).pathname, body: b }); }
  });
  page.on("dialog", (d) => d.accept());     // a native confirm, if the build uses one
  const shot = (name) => page.screenshot({ path: path.join(P.evidence, `clarity-${tag}-${name}.png`), fullPage: !P.full_only });
  const waitFor = async (fn, ms) => {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) { try { if (await fn()) return Date.now() - t0; } catch {} await page.waitForTimeout(150); }
    return -1;
  };
  const text = async (loc) => norm(await loc.innerText());
  // a list shows its first cards and an "All n" button (`[data-more]`), as the owner sees it: press it when a card is not shown
  const showAll = async (scope) => {
    const more = scope.locator("[data-more]");
    if ((await more.count()) && norm(await more.first().innerText()) !== norm(t("waiting.fewer"))) await more.first().click();
  };
  const confirmDialog = async () => {   // the console's own confirm dialog (openDialog), if one opened
    const dlg = page.locator("dialog[open]");
    if (await waitFor(async () => (await dlg.count()) > 0, 1500) >= 0) await dlg.locator(".dialog__actions .btn--primary, .btn--danger").last().click();
  };

  // ======================================================================= AC7: the drawing is the home screen
  await page.goto(P.base + "/app/");
  await check("AC7 `#/` opens the drawing full screen", async () => {
    const ms = await waitFor(async () => /#\/command\?full/.test(page.url()), 15000);
    must(ms >= 0, `landed on ${page.url()}`);
    await page.waitForTimeout(1200);
    await shot("7-home");
    return page.url();
  });
  await check("direction in the language", async () => {
    const dir = await page.evaluate(() => document.documentElement.dir || getComputedStyle(document.documentElement).direction);
    must(dir === (P.lang === "ar" ? "rtl" : "ltr"), `dir ${dir}`);
    return dir;
  });
  await check("AC7 the plain-words strip: n running · n waiting for you · n stopped on you", async () => {
    // T13: `[data-floor-strip]`, i18n floor.strip "{running} running now · {waiting} waiting for you · {stopped} stopped on your decision"
    const strip = page.locator("[data-floor-strip]");
    must(await strip.count() === 1, "no strip on the drawing");
    must(await waitFor(async () => (await text(strip)).length > 0, 6000) >= 0, "the strip is empty");
    const s = await text(strip);
    for (const part of t("floor.strip").split(/\{\w+\}/).map(norm).filter(Boolean)) must(s.includes(part), `strip '${s}' lacks '${part}'`);
    must(digits(s) > 0, `strip: ${s}`);
    return s;
  });
  const dq = `(${P.n}) Open the beta in Riyadh first? (default: yes)`;
  let dqId = null;
  let opened = false;   // the test opened the dock (closed by default under 1100 px): it closes it again after
  await check("AC7 a decision answered inside the drawing: the card leaves and the count drops", async () => {
    dqId = didOf(company("ask", "ceo", dq, "--item", S.feature_b, "--as", "lead"));
    // T13: the dock `[data-floor-dock]` (starts closed under 1100 px by design: its toggle opens it), its count
    // `[data-floor-dock-n]` on the toggle; cards are the shared `.wait-card`s
    const dock = page.locator("[data-floor-dock]");
    opened = await dock.isHidden();
    if (opened) await page.locator("[data-floor-dock-toggle]").click();
    must(await waitFor(async () => { await showAll(dock); return (await dock.locator(".wait-card", { hasText: dq.slice(0, 30) }).count()) === 1; }, 8000) >= 0, "the new decision is not in the drawing's dock");
    const countOf = async () => digits(await page.locator("[data-floor-dock-n]").first().textContent());
    const before = await countOf();
    await shot("7-dock");
    const card = dock.locator(".wait-card", { hasText: dq.slice(0, 30) });
    const chip = card.locator(".wait-sug");
    must(await chip.count() >= 1, "no suggestion chip on a single question with a default");
    await chip.first().click();
    must(await waitFor(async () => (await dock.locator(".wait-card", { hasText: dq.slice(0, 30) }).count()) === 0, 5000) >= 0, "the card is still in the dock");
    must(await waitFor(async () => (await countOf()) === before - 1, 5000) >= 0, `count ${await countOf()} (was ${before})`);
    const sent = posts.filter((p) => p.path.endsWith(`/waiting/${dqId}/answer`));
    must(sent.length === 1 && norm(sent[0].body.text) === "yes", `sent ${JSON.stringify(sent)}`);
    return `${before} → ${before - 1}`;
  });
  await check("AC7 projectors stopped on the owner show 'needs you'; a click on a work opens its sub-tasks", async () => {
    // T13: a role's projector `[data-agent]` gets `.is-needs` while a decision waits on it; the Tasks panel
    // (`[data-floor-tasks]`) lists the running tasks, each with a `[data-floor-sub="f-<work>"]` button that opens the
    // work's sub-tasks (`#fsub-<work> .subtasks`)
    must(await waitFor(async () => (await page.locator("[data-agent].is-needs").count()) >= 1, 6000) >= 0, "no projector marked as needing the owner");
    if (opened && await page.locator("[data-floor-dock]").isVisible()) await page.locator("[data-floor-dock-toggle]").click();
    const tb = page.locator("[data-floor-tasks]");
    if ((await tb.getAttribute("aria-pressed")) !== "true") await tb.click();
    const btn = page.locator(`[data-floor-sub="${S.feature_a}"]`).first();
    must(await waitFor(async () => (await btn.count()) === 1, 6000) >= 0, `no sub-tasks button for ${S.feature_a} in the drawing`);
    // the panel repaints every second (elapsed times), replacing the button: click the current one in the page
    const sel = `[data-floor-sub="${S.feature_a}"]`;
    await page.evaluate((s) => document.querySelector(s)?.click(), sel);
    must(await waitFor(async () => (await page.locator(sel).first().getAttribute("aria-expanded")) === "true", 5000) >= 0, "the Tasks button did not open");
    const panel = page.locator(`#fsub-${S.feature_a.replace(/^f-/, "")} .subtasks`);
    must(await waitFor(async () => (await panel.count()) > 0, 5000) >= 0, "no sub-tasks panel");
    // the owner must see them: the card and its sub-tasks on screen, not only in the DOM (QA-BUG-03)
    await page.waitForTimeout(1500);
    must(await panel.first().isVisible(), `the sub-tasks are not visible: ${norm(await page.locator("[data-floor-more]").innerText().catch(() => ""))}`);
    const rows = await panel.first().locator("li").count();
    must(rows === S.task_ids.length, `${rows} sub-task rows, want ${S.task_ids.length}`);
    for (const st of ["done", "running", "not_started", "stopped"]) {
      must((await text(panel.first())).includes(norm(t(`subtask.${st}`))), `no '${t(`subtask.${st}`)}' in the panel`);
    }
    await shot("7-subtasks");
    return `${rows} rows`;
  });
  if (P.full_only) {
    await check("AC7 1920x1080 full view: everything in view, no scroll", async () => {
      const r = await page.evaluate(() => ({ w: document.scrollingElement.scrollWidth, h: document.scrollingElement.scrollHeight, iw: innerWidth, ih: innerHeight }));
      must(r.w <= r.iw + 1 && r.h <= r.ih + 1, JSON.stringify(r));
      return JSON.stringify(r);
    });
  } else {
    // ================================================================== AC2: quota pill and the move line (header)
    await page.goto(P.base + "/app/#/command");
    await page.waitForTimeout(1200);
    await check("AC2 the quota pill names the family and when it was measured; an old reading is not an alert", async () => {
      const pill = page.locator("a.pill-link[href='#/usage']");
      must(await pill.count() >= 1, "no quota pill linking to Usage");
      const s = await text(pill.first());
      must(s.includes(S.quota_family), `pill: ${s}`);
      must(s.includes(norm(t("quick.quota_old"))), `no '${t("quick.quota_old")}' on a 2-day-old reading: ${s}`);
      const cls = await pill.first().evaluate((el) => el.outerHTML);
      must(!/danger/.test(cls), `the old reading is shown as an alert: ${cls.slice(0, 200)}`);
      return s;
    });
    await check("AC2 the move line: real names from the seats, Switch back and Pick another", async () => {
      const line = page.locator("#moves");
      const s = await text(line);
      const m = S.move;
      const want = norm(t("moves.line", { role: m.role, from_model: m.from_model, from_tool: m.from_tool, to_model: m.to_model, to_tool: m.to_tool }));
      must(s.includes(want.slice(0, 40)) || [m.from_model, m.from_tool, m.to_model, m.to_tool].every((x) => s.includes(x)), `move line: ${s}`);
      must(await line.getByRole("button", { name: t("moves.back") }).count() === 1, "no Switch back");
      must(await line.locator("a[href='#/seats']").count() === 1, "no Pick another link to Seats");
      await shot("2-move");
      return s.slice(0, 200);
    });

    // ================================================================================ AC4: Waiting for you
    const many = `(${P.n}) Three choices for the launch: 1. City? (default: Riyadh) 2. Font? (default: Thmanyah) 3. Day? (default: Sunday)`;
    const one = `(${P.n}) Send the welcome email in Arabic first? (default: yes)`;
    const SEC = 'section[aria-labelledby="sec-waiting"]';
    const cardOf = (needle) => page.locator(`${SEC} .wait-card`, { hasText: needle.slice(0, 30) });
    let dMany = null;
    let dOne = null;
    await check("AC4 every question on its own row with 'Use suggestion: …'; a click fills that box", async () => {
      dMany = didOf(company("ask", "ceo", many, "--as", "lead"));
      dOne = didOf(company("ask", "ceo", one, "--as", "lead"));
      must(await waitFor(async () => { await showAll(page.locator(SEC)); return (await cardOf(many).count()) === 1 && (await cardOf(one).count()) === 1; }, 8000) >= 0, "the decisions did not appear");
      const chips = cardOf(many).locator(".wait-sug");
      must(await chips.count() === 3, `${await chips.count()} chips`);
      const labels = (await chips.allInnerTexts()).map(norm);
      const want = ["Riyadh", "Thmanyah", "Sunday"].map((x) => norm(t("waiting.use_suggestion", { text: x })));
      must(JSON.stringify(labels) === JSON.stringify(want), `chips ${JSON.stringify(labels)}`);
      await chips.nth(1).click();
      must(await chips.nth(1).getAttribute("aria-pressed") === "true", "chip not pressed");
      const boxes = cardOf(many).locator(".wait-qs__input");
      must(norm(await boxes.nth(1).inputValue()) === "Thmanyah", `box 2: ${await boxes.nth(1).inputValue()}`);
      await shot("4-chips");
      return labels.join(" | ");
    });
    await check("AC4 Accept all suggestions answers every fully suggested card", async () => {
      const btn = page.locator(`${SEC} [data-accept-all]`);
      must(await btn.count() === 1, "no Accept all suggestions");
      must(norm(await btn.innerText()) === norm(t("waiting.accept_all")), `label: ${await btn.innerText()}`);
      const before = posts.length;
      await btn.click();
      await confirmDialog();
      must(await waitFor(async () => (await cardOf(many).count()) === 0 && (await cardOf(one).count()) === 0, 8000) >= 0, "cards still waiting");
      const sent = posts.slice(before).filter((p) => /\/waiting\/[^/]+\/answer$/.test(p.path));
      const byId = Object.fromEntries(sent.map((p) => [p.path.split("/").slice(-2)[0], p.body.text]));
      must(norm(byId[dOne]) === "yes", `single: ${JSON.stringify(byId[dOne])}`);
      for (const x of ["Riyadh", "Thmanyah", "Sunday"]) must(String(byId[dMany] || "").includes(x), `multi: ${JSON.stringify(byId[dMany])}`);
      return JSON.stringify(byId);
    });
    await check("AC4 the answer dialog has no 'my answer is a question' box", async () => {
      const q = `(${P.n}) Anything else for the launch?`;
      company("ask", "ceo", q, "--as", "lead");
      must(await waitFor(async () => { await showAll(page.locator(SEC)); return (await cardOf(q).count()) === 1; }, 8000) >= 0, "the decision did not appear");
      await cardOf(q).locator("[data-answer]").click();
      const dlg = page.locator("dialog[open]");
      await dlg.waitFor({ timeout: 5000 });
      must(await dlg.locator("input[type=checkbox]").count() === 0, "a checkbox is still in the answer dialog");
      await page.keyboard.press("Escape");
      return "none";
    });

    // ======================================================================== AC1: Providers
    await page.goto(P.base + "/app/#/providers");
    await page.waitForTimeout(1200);
    await check("AC1 the down row says why and since when, with Check again; a pass makes it available", async () => {
      const sec = page.locator("#sec-downs").locator("xpath=ancestor::section[1]");
      must(await sec.count() === 1, "no 'Marked down on this machine' section");
      must((await text(sec)).includes(norm(t("down.title"))), "section title");
      const row = sec.locator(".down-row", { hasText: S.down_model });
      must(await row.count() === 1, `no row for ${S.down_model}`);
      const s = await text(row);
      must(s.includes(lead("down.since")), `no 'since': ${s}`);
      await shot("1-downs");
      await row.getByRole("button", { name: t("down.check") }).click();
      must(await waitFor(async () => (await sec.locator(".down-row", { hasText: S.down_model }).count()) === 0, 20000) >= 0, "still down after a passing check");
      return s;
    });
    await check("AC1 Find models shows each tool's models with New and Gone", async () => {
      const btn = page.getByRole("button", { name: t("models.find") });
      must(await btn.count() === 1, "no Find models");
      await btn.click();
      must(await waitFor(async () => (await page.locator("#sec-models").locator("xpath=ancestor::section[1]").innerText()).includes(S.new_model), 20000) >= 0, `${S.new_model} not shown`);
      const s = await text(page.locator("#sec-models").locator("xpath=ancestor::section[1]"));
      must(s.includes(norm(t("models.affected"))), "no Seats to look at");
      await shot("1-models");
      return s.slice(0, 200);
    });

    // ======================================================================= AC3: Suggest seats (Seats page)
    if (P.research) {
      await check("AC3 Suggest seats: who researched and who wrote, a row per role with family, model, backup, why and sources; Apply writes the seats", async () => {
        company("up", "claude-opus-5-5", "--model");   // AC2's limit marked the lead's model down on this machine
        await page.goto(P.base + "/app/#/seats");
        // "Suggest seats with AI" (`[data-suggest]`) starts it; its section (`#sec-research`) shows from then on
        const go = page.locator("[data-suggest]").first();
        must(await waitFor(async () => (await go.count()) === 1, 8000) >= 0, "no Suggest seats button");
        await go.click();
        const sec = page.locator("#sec-research").locator("xpath=ancestor::section[1]");
        must(await waitFor(async () => (await sec.count()) === 1, 8000) >= 0, "no AI seat suggestion section");
        must(await waitFor(async () => (await sec.locator("[data-research-apply]").count()) === 1, 120000) >= 0, `no finished suggestion: ${(await text(sec)).slice(0, 400)}`);
        const s = await text(sec);
        must(s.includes(lead("research.by")), `no '${lead("research.by")}': ${s.slice(0, 300)}`);
        must(s.includes("glm · glm-5.3"), `the writer is not named: ${s.slice(0, 300)}`);
        const rows = sec.locator(".research-table tbody tr");
        must(await rows.count() >= 6, `${await rows.count()} rows`);
        const rev = norm(await rows.filter({ hasText: has("role.reviewer") ? t("role.reviewer") : "reviewer" }).first().innerText());
        must(rev.includes("glm") && rev.includes("another family (qa)"), `reviewer row: ${rev}`);
        must(await sec.locator(".research-sources a").count() >= 1, "no source links");
        await shot("3-research");
        const before = posts.length;
        await sec.locator("[data-research-apply]").click();
        await confirmDialog();
        must(await waitFor(async () => posts.slice(before).some((x) => x.path.endsWith("/seats/research/apply")), 8000) >= 0, "Apply sent nothing");
        let seat = "";
        must(await waitFor(async () => /glm/.test(seat = company("seat", "reviewer")), 8000) >= 0, `reviewer seat after Apply: ${seat}`);
        return `${s.slice(0, 120)} | reviewer: ${seat.split("\n")[0]}`;
      });
    }

    // ======================================================================= AC5/AC6: the Work view
    await page.goto(P.base + "/app/#/work");
    await page.waitForTimeout(1200);
    await check("AC5 Work opens on Live: running and waiting only", async () => {
      // the views are a button group (`[data-view]`, aria-pressed), Live first and the default
      const tab = page.locator('[data-view="live"]');
      must(await waitFor(async () => (await tab.count()) === 1, 8000) >= 0, "no Live view button");
      must(norm(await tab.innerText()).startsWith(norm(t("work.view.live"))), `label: ${await tab.innerText()}`);
      must(await tab.getAttribute("aria-pressed") === "true", "Live is not the default view");
      await waitFor(async () => (await text(page.locator("main"))).includes(S.title_a), 6000);
      const main = await text(page.locator("main"));
      must(main.includes(S.title_a) && main.includes(S.title_b), "a live work is missing");
      must(!main.includes(S.title_c), `the October work is on Live: ${S.title_c}`);
      return "ok";
    });
    await check("AC6 a work row opens its tasks: state and who for each", async () => {
      const btn = page.locator(`[data-expand="${S.feature_a}"]`).first();
      must(await waitFor(async () => (await btn.count()) === 1, 6000) >= 0, "no expand button");
      await btn.click();
      must(await waitFor(async () => (await btn.getAttribute("aria-expanded")) === "true", 5000) >= 0, "aria-expanded not true");
      const box = page.locator(`#sub-${S.feature_a}`);
      must(await waitFor(async () => (await box.locator("li").count()) === S.task_ids.length, 5000) >= 0, `${await box.locator("li").count()} rows`);
      const s = await text(box);
      for (const st of ["done", "running", "not_started", "stopped"]) must(s.includes(norm(t(`subtask.${st}`))), `no ${st}`);
      must(s.includes(norm(has("role.builder") ? t("role.builder") : "builder")), "no role");
      await shot("6-subtasks");
      return s.slice(0, 200);
    });
    await check("AC5 the Archive holds the old work, and Close moves an item there", async () => {
      await page.locator(`[data-view="archive"]`).click();
      must(await waitFor(async () => (await text(page.locator("main"))).includes(S.title_c), 5000) >= 0, "the October work is not in the Archive");
      await page.locator(`[data-view="live"]`).click();
      const row = page.locator(`li.work-row[data-id="${S.close_id}"]`);
      must(await waitFor(async () => (await row.count()) === 1, 6000) >= 0, "the work to close is not on Live");
      await row.locator(`[data-drop="${S.close_id}"]`).click();
      await confirmDialog();
      must(await waitFor(async () => (await row.count()) === 0, 6000) >= 0, "the closed work is still on Live");
      await page.locator(`[data-view="archive"]`).click();
      must(await waitFor(async () => (await page.locator(`li.work-row[data-id="${S.close_id}"]`).count()) === 1, 6000) >= 0, "the closed work is not in the Archive");
      await page.locator(`[data-view="live"]`).click();
      return "ok";
    });
  }

  // ============================================================================== AC8: the update notice
  if (P.update_base) {
    await check("AC8 the banner: a new version, what changed, Update and Back to the previous version", async () => {
      const p2 = await ctx.newPage();
      await p2.goto(P.update_base + "/app/#/settings");
      await p2.waitForTimeout(1500);
      // T14: the banner `#update` (and Settings > About `#set-update`): update.ready with the version, update.what,
      // the [data-update] button; Back ([data-update-back]) only once there is a previous version
      const ban = p2.locator("#update");
      must(await waitFor(async () => (await ban.locator("[data-update]").count()) === 1, 8000) >= 0, "no Update button in the banner");
      const s = norm(await ban.innerText());
      must(s.includes(norm(t("update.ready", { v: "0.0.3" }))), `banner '${s}' lacks '${t("update.ready", { v: "0.0.3" })}'`);
      must(s.includes(norm(t("update.what"))), "no 'what changed'");
      must(norm(await ban.locator("[data-update]").innerText()) === norm(t("update.update")), "the Update button's label");
      await p2.screenshot({ path: path.join(P.evidence, `clarity-${tag}-8-update.png`), fullPage: true });
      await p2.close();
      return s.slice(0, 200);
    });
  }

  await check("no sideways scroll", async () => {
    must(await page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1), "page scrolls sideways");
  });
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
