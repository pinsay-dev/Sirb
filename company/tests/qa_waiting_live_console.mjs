// qa's browser check for work folder 2026-11-30-company-waiting-answered, REQUEST.md items 4-6 (the bug+change run),
// driven by test_qa_waiting_live.py. One pass = one language, width and theme on two throwaway products served by
// `company serve` on free ports (never :8795): v1 (state in files) and v2 (recorded state). The role's side is played
// with the real CLI (`company ask|answer|reply … --as lead`) or, on v1, by editing the board the way a role does.
//   item 4: the Waiting list, its counts and the cards follow the company with no page reload (v2 stream, v1 poll).
//   item 5: an answer can be a question: the lead replies in the same thread, the card comes back as "the lead
//           replied" with the thread, until the CEO settles it (v2); on v1 the hand-off tells the lead to reply.
//   item 6: a decision with several questions lists each on the card with its default and its own answer box.
// Expected texts come from ui/i18n/{en,ar}.json. Prints one JSON line: {checks: [{name, ok, detail}]}.
// Usage: node qa_waiting_live_console.mjs <params.json>
//   params: {bases: {v1, v2}, roots: {v1, v2}, kit, evidence, playwright, chromium?, lang, width, theme, n, python, company, env}
import { createRequire } from "node:module";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const P = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const require = createRequire(import.meta.url);
const { chromium } = require(P.playwright);
const I18N = JSON.parse(fs.readFileSync(path.join(P.kit, "ui", "i18n", `${P.lang}.json`), "utf8"));
const t = (key, vars = {}) => String(I18N[key] ?? `<missing ${key}>`).replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? `{${k}}`);
const norm = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
const ascii = (s) => String(s).replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)));
const digits = (s) => Number(ascii(s).replace(/[^\d]/g, ""));
const tag = `${P.lang}-${P.width}-${P.theme}`;
const checks = [];
let pre = "";
const check = async (name, fn) => {
  try { const detail = await fn(); checks.push({ name: `${pre}: ${name}`, ok: true, detail: detail ?? "" }); }
  catch (e) { checks.push({ name: `${pre}: ${name}`, ok: false, detail: String((e && e.message) || e).slice(0, 800) }); }
};
const must = (cond, msg) => { if (!cond) throw new Error(msg); };
const company = (mode, ...args) => {
  const r = spawnSync(P.python[0], [...P.python.slice(1), P.company, ...args], { cwd: P.roots[mode], env: P.env, encoding: "utf8", timeout: 120000 });
  if (r.status !== 0) throw new Error(`company ${args.join(" ")}: exit ${r.status}\n${(r.stdout || "").slice(-600)}${(r.stderr || "").slice(-600)}`);
  return r.stdout;
};
const didOf = (out) => out.trim().split(/\s+/)[0];
const board = (mode) => path.join(P.roots[mode], "company", "STATUS.md");
const boardAdd = (mode, text) => {   // the lead puts a line on a v1 board
  const f = board(mode);
  const s = fs.readFileSync(f, "utf8").replace(/(## Waiting for CEO[^\n]*\n)/, `$1- 2026-11-30 lead · ${text}\n`);
  fs.writeFileSync(f, s);
};
const boardDrop = (mode, text) => {  // the lead takes a line off a v1 board
  const f = board(mode);
  fs.writeFileSync(f, fs.readFileSync(f, "utf8").split("\n").filter((l) => !l.includes(text)).join("\n"));
};

const SEC = 'section[aria-labelledby="sec-waiting"]';
const browser = await chromium.launch(P.chromium ? { executablePath: P.chromium } : {});
try {
  for (const mode of ["v1", "v2"]) {
    pre = `waiting-live ${mode} ${P.lang} ${P.width} ${P.theme}`;
    const n = `${P.n}${mode}`;
    const shot = (page, name) => page.screenshot({ path: path.join(P.evidence, `live-${mode}-${tag}-${name}.png`), fullPage: true });
    const ctx = await browser.newContext({ viewport: { width: P.width, height: 1000 } });
    await ctx.addInitScript(([l, th]) => {
      try { localStorage.setItem("company.lang", l); localStorage.setItem("company.theme", th); } catch {}
    }, [P.lang, P.theme]);
    const page = await ctx.newPage();
    const errors = [];
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    page.on("pageerror", (e) => errors.push(String(e)));
    let loads = 0;
    page.on("load", () => { loads += 1; });
    const posts = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && /\/api\/waiting\/[^/]+\/answer$/.test(new URL(r.url()).pathname)) {
        try { posts.push(JSON.parse(r.postData() || "{}")); } catch { posts.push({ raw: r.postData() }); }
      }
    });
    const statuses = [];
    page.on("response", (r) => {
      if (r.request().method() === "POST" && /\/api\/waiting\/[^/]+\/answer$/.test(new URL(r.url()).pathname)) statuses.push(r.status());
    });
    await page.goto(P.bases[mode] + "/app/#/command");
    await page.locator(SEC).waitFor({ timeout: 20000 });
    await page.waitForTimeout(800);
    await page.evaluate(() => { window.__qaSamePage = true; });

    const sec = page.locator(SEC);
    const titleN = async () => { const c = page.locator("#sec-waiting .count"); return (await c.count()) ? digits(await c.innerText()) : 0; };
    const cards = () => sec.locator(".wait-list .wait-card");
    const cardOf = (needle) => cards().filter({ hasText: needle.slice(0, 40) });
    const samePage = async () => loads === 1 && await page.evaluate(() => window.__qaSamePage === true);
    const waitFor = async (fn, ms) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) { if (await fn()) return Date.now() - t0; await page.waitForTimeout(150); }
      return -1;
    };
    const LIMIT = mode === "v2" ? 4000 : 8000;   // v2: the stream; v1: the 5 s re-read

    await check("direction in the language", async () => {
      const dir = await page.evaluate(() => document.documentElement.dir || getComputedStyle(document.documentElement).direction);
      must(dir === (P.lang === "ar" ? "rtl" : "ltr"), `dir ${dir}`);
      return dir;
    });

    // ---- item 4: no refresh needed
    const t4 = `(${n}) Pick the launch city for the beta: Riyadh or Jeddah`;
    let d4 = null;
    await check("item4 a new decision appears by itself: card and title count, no reload", async () => {
      const before = await titleN();
      if (mode === "v2") d4 = didOf(company(mode, "ask", "ceo", t4, "--as", "lead"));
      else boardAdd(mode, t4);
      const ms = await waitFor(async () => (await cardOf(t4).count()) === 1 && (await titleN()) === before + 1, LIMIT);
      must(ms >= 0, `no card after ${LIMIT} ms (title ${await titleN()}, was ${before})`);
      must(await samePage(), `the page reloaded (${loads} loads)`);
      await shot(page, "4-appeared");
      return `${ms} ms; ${before} → ${before + 1}`;
    });
    await check("item4 the decision settled elsewhere leaves by itself: card and count, no reload", async () => {
      const before = await titleN();
      if (mode === "v2") company(mode, "answer", d4, "Riyadh", "--settled", "--as", "ceo");
      else boardDrop(mode, t4);
      const ms = await waitFor(async () => (await cardOf(t4).count()) === 0 && (await titleN()) === before - 1, LIMIT);
      must(ms >= 0, `still shown after ${LIMIT} ms (title ${await titleN()}, was ${before})`);
      must(await samePage(), `the page reloaded (${loads} loads)`);
      return `${ms} ms; ${before} → ${before - 1}`;
    });

    // ---- item 5: an answer can be a question
    const q5 = `(${n}) Font for the Arabic size labels: Noto Sans Arabic or IBM Plex Sans Arabic?`;
    const a5 = `(${n}) Which one reads better at 12 px on a phone?`;
    const answerCard = async (needle, text, tick) => {
      const card = cardOf(needle);
      must(await card.count() === 1, `card not found: ${needle.slice(0, 40)}`);
      await card.locator("[data-answer]").click();
      const dlg = page.locator("dialog[open]");
      await dlg.waitFor({ timeout: 5000 });
      const box = dlg.locator("#answer-asks");
      must(await box.count() === 1, "no 'my answer is a question' checkbox in the answer dialog");
      const label = norm(await dlg.locator(".answer-asks").innerText());
      must(label === norm(t("answer.asks", { role: "lead" })), `checkbox label: ${label}`);
      must(!(await box.isChecked()), "the checkbox is ticked by default");
      if (tick) await box.check();
      await dlg.locator("#answer-text").fill(text);
      const before = posts.length;
      await dlg.locator(".dialog__actions .btn--primary").click();
      must(await waitFor(async () => posts.length > before && !(await page.locator("dialog[open]").count()), 5000) >= 0, "the answer was not sent");
      must(await waitFor(async () => (await cardOf(needle).count()) === 0, 3000) >= 0, "the answered card is still under Waiting for you");
      return posts[posts.length - 1];
    };
    if (mode === "v2") {
      let d5 = null;
      let r1 = null;
      let r2 = null;
      const reply1 = `(${n}) Noto: it covers every glyph we use and reads cleaner at 12 px. Keep Noto?`;
      const a5b = `(${n}) Show me both side by side on the size chart first`;
      const reply2 = `(${n}) Side by side is in the Figma frame "labels-12px": Noto stays sharper. Noto then?`;
      await check("item5 the CEO answers with a question (ends in ?): it leaves Waiting for you, not settled", async () => {
        d5 = didOf(company(mode, "ask", "ceo", q5, "--as", "lead"));
        must(await waitFor(async () => (await cardOf(q5).count()) === 1, LIMIT) >= 0, "the question did not appear");
        const body = await answerCard(q5, a5, false);
        must(body.text === a5, `sent ${JSON.stringify(body)}`);
        must(statuses[statuses.length - 1] === 200, `answer status ${statuses[statuses.length - 1]}`);
        return `${d5}; ${JSON.stringify(body)}`;
      });
      await check("item5 the lead replies (company reply): the card comes back by itself as 'the lead replied' with the thread", async () => {
        const out = company(mode, "reply", d5, reply1, "--as", "lead");
        r1 = didOf(out);
        must(r1 && r1 !== d5, `reply id: ${out}`);
        const ms = await waitFor(async () => (await cardOf(reply1).count()) === 1, LIMIT);
        must(ms >= 0, "the reply did not reach Waiting for you without a reload");
        must(await samePage(), "the page reloaded");
        const card = cardOf(reply1);
        const pill = norm(await card.locator(".wait-card__head").innerText());
        must(pill.includes(norm(t("waiting.replied", { role: "lead" }))), `no '${t("waiting.replied", { role: "lead" })}' pill: ${pill}`);
        const turns = card.locator(".wait-thread .wait-thread__turn");
        must(await turns.count() === 2, `thread turns: ${await turns.count()}`);
        must(norm(await card.locator(".wait-thread").getAttribute("aria-label")) === norm(t("waiting.thread")), "thread label");
        const who = await turns.locator(".wait-thread__who").allInnerTexts();
        const txt = await turns.locator(".wait-thread__text").allInnerTexts();
        must(norm(who[0]) === "lead" && norm(txt[0]) === norm(q5), `turn 1: ${who[0]} / ${txt[0]}`);
        must(norm(who[1]) === norm(t("waiting.you")) && norm(txt[1]) === norm(a5), `turn 2: ${who[1]} / ${txt[1]}`);
        must(await turns.nth(1).evaluate((el) => el.classList.contains("is-ceo")), "the CEO's turn is not marked");
        return `${ms} ms`;
      });
      await check("item5 a question without '?' (the checkbox ticked) is sent as a question; the lead's second reply shows the 4-turn thread", async () => {
        const body = await answerCard(reply1, a5b, true);
        must(body.asks === true && body.text === a5b, `sent ${JSON.stringify(body)}`);
        const out = company(mode, "reply", r1, reply2, "--as", "lead");
        r2 = didOf(out);
        must(await waitFor(async () => (await cardOf(reply2).count()) === 1, LIMIT) >= 0, "the second reply did not appear");
        const turns = cardOf(reply2).locator(".wait-thread .wait-thread__turn");
        const txt = (await turns.locator(".wait-thread__text").allInnerTexts()).map(norm);
        must(JSON.stringify(txt) === JSON.stringify([q5, a5, reply1, a5b].map(norm)), `thread: ${JSON.stringify(txt)}`);
        await shot(page, "5-thread");
        return `${txt.length} turns`;
      });
      await check("item5 the CEO settles it: it leaves and nothing comes back (no reply asked for)", async () => {
        const body = await answerCard(reply2, `(${n}) Yes, Noto.`, false);
        must(!body.asks, `sent as a question: ${JSON.stringify(body)}`);
        await page.waitForTimeout(mode === "v2" ? 2000 : 6000);
        must(await cardOf(reply2).count() === 0 && await cardOf(q5).count() === 0, "a turn of the thread came back");
        must(statuses[statuses.length - 1] === 200, `answer status ${statuses[statuses.length - 1]}`);
        return "settled";
      });
    } else {
      await check("item5 v1: an answer that is a question goes to the lead as a question back, with how to reply", async () => {
        boardAdd(mode, q5);
        must(await waitFor(async () => (await cardOf(q5).count()) === 1, LIMIT) >= 0, "the board line did not appear");
        const hdir = path.join(P.roots[mode], "company", "handoffs");
        const had = new Set(fs.existsSync(hdir) ? fs.readdirSync(hdir) : []);
        const body = await answerCard(q5, a5, false);
        must(body.text === a5, `sent ${JSON.stringify(body)}`);
        const fresh = fs.readdirSync(hdir).filter((f) => !had.has(f));
        must(fresh.length === 1, `new hand-offs: ${fresh}`);
        const h = fs.readFileSync(path.join(hdir, fresh[0]), "utf8");
        must(/CEO question/.test(h) && /question back/.test(h) && /new board line/.test(h), `hand-off: ${h.slice(0, 500)}`);
        must(h.includes(a5), "the CEO's question is not in the hand-off");
        must(!fs.readFileSync(board(mode), "utf8").includes(q5), "the line is still on the board");
        return fresh[0];
      });
    }

    // ---- item 6: every question on the card, with its default and its own answer box
    const intro = `(${n}) MVP plan: 3 open questions`;
    const qs = [
      ["Payments at launch: Moyasar or Stripe?", "Moyasar"],
      ["How long is the beta?", "four weeks"],
      ["Sizes shown in EU or US units?", "EU"],
    ];
    const text6 = mode === "v2"
      ? `${intro}\n${qs.map(([q, d], i) => `${i + 1}. ${q} (default: ${d})`).join("\n")}`
      : `${intro}: ${qs.map(([q, d], i) => `${i + 1}. ${q} (default: ${d})`).join(" ")}`;   // a board line: inline list
    await check("item6 each question on the card: its text, the default that stands and its own answer box", async () => {
      if (mode === "v2") company(mode, "ask", "ceo", text6, "--as", "lead");
      else boardAdd(mode, text6);
      must(await waitFor(async () => (await cardOf(intro).count()) === 1, LIMIT) >= 0, "the decision did not appear");
      const card = cardOf(intro);
      const items = card.locator(".wait-qs .wait-qs__item");
      must(await items.count() === 3, `questions on the card: ${await items.count()}`);
      for (const [i, [q, d]] of qs.entries()) {
        const it = items.nth(i);
        must(norm(await it.locator(".wait-qs__q").innerText()) === q, `question ${i + 1}: ${await it.locator(".wait-qs__q").innerText()}`);
        const def = norm(await it.locator(".wait-qs__def").innerText());
        must(def === norm(`${t("waiting.default")} ${d}`), `default ${i + 1}: ${def}`);
        const inp = it.locator("input");
        must(await inp.getAttribute("placeholder") === t("waiting.keep_default"), `placeholder ${i + 1}`);
        const id = await inp.getAttribute("id");
        must(await card.locator(`label[for="${id}"]`).count() === 1, `question ${i + 1} is not the input's label`);
      }
      const send = norm(await card.locator("[data-send-qs]").innerText());
      must(ascii(send) === ascii(norm(t("waiting.send_answers", { n: "3" }))) || digits(send) === 3, `send button: ${send}`);
      must(!/explained (to the CEO )?in chat/i.test(await card.innerText()), "a pointer to the chat");
      await shot(page, "6-questions");
      return "3 questions";
    });
    await check("item6 a typed answer survives the screen's re-reads (no lost draft)", async () => {
      const inp = cardOf(intro).locator(".wait-qs__item").nth(1).locator("input");
      await inp.fill("two weeks");
      await page.locator("#sec-waiting").click();   // leave the field: re-reads may repaint now
      await page.waitForTimeout(mode === "v2" ? 1500 : 6500);
      if (mode === "v2") { company(mode, "ask", "ceo", `(${n}) A side question while typing`, "--as", "lead"); await page.waitForTimeout(2500); }
      const v = await cardOf(intro).locator(".wait-qs__item").nth(1).locator("input").inputValue();
      must(v === "two weeks", `draft after re-read: ${JSON.stringify(v)}`);
    });
    await check("item6 Send: one answer, numbered, empty boxes keep their default; the card leaves", async () => {
      const before = posts.length;
      await cardOf(intro).locator("[data-send-qs]").click();
      must(await waitFor(async () => posts.length > before, 5000) >= 0, "nothing sent");
      const body = posts[posts.length - 1];
      const want = "1. default: Moyasar\n2. two weeks\n3. default: EU";
      must(body.text === want, `sent ${JSON.stringify(body)}`);
      must(await waitFor(async () => (await cardOf(intro).count()) === 0, 3000) >= 0, "the card is still waiting");
      return JSON.stringify(body.text);
    });

    await check("no sideways scroll", async () => {
      must(await page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth + 1), "page scrolls sideways");
    });
    await check("still the same page, never reloaded", async () => {
      must(await samePage(), `${loads} loads`);
    });
    await check("no console errors", async () => {
      const bad = errors.filter((e) => !/favicon|ERR_ABORTED|EventSource|net::ERR_/.test(e));
      must(!bad.length, bad.join(" | ").slice(0, 600));
    });
    await ctx.close();
  }
} catch (e) {
  checks.push({ name: `${pre}: script`, ok: false, detail: String((e && e.stack) || e).slice(0, 1500) });
} finally {
  await browser.close();
}
console.log(JSON.stringify({ checks }));
