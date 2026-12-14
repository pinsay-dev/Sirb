// Command center: what waits for the CEO (cards with Approve / Answer), on a product on the state (v2) an Add idea box,
// the live floor (views/floor.js: the company as hologram projectors, live and "how it works") and the live work
// table. Re-reads every 15 s while the screen is open (v2: on every live change, and every 60 s as a fallback); a
// re-read repaints the waiting cards and the table, and only updates the floor (it is mounted once).
// `#/command?full` (the floor's Full view button, or a link a TV opens) shows only the floor, as its full view.
// Above the waiting cards, the dispatcher (PLAN D17): the CEO's Off / On / Pause switch, what it does now, what it
// holds and why; the full view has the same switch in the floor's header.
import { html, render, $, on } from "../lib/html.js";
import { has, fmtNumber, fmtDate } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { roleBadge, pill, mono, section, emptyState, errorState, busy } from "../lib/components.js";
import { inlineMd, splitBoardLine, cutAtWord, plainMd, splitQuestions, defaultOf, joinAnswers } from "../lib/text.js";
import { waitingModel } from "../lib/waiting.js";
import { subtasksHtml } from "../lib/subtasks.js";
import { mountFloor } from "./floor.js";

const EVERY_MS = 5000; // v1 has no stream: a short re-read, so nothing needs a page reload
const EVERY_V2_MS = 60000;
const DISP_MS = 10000; // the dispatcher's status is a file its thread rewrites every tick (no event): read it on its own
const FIRST = 6;
const CUT = 220; // a card shows this much of a long line (cut at a word, "…"); the rest on hover and "Show all text"
const KIND_PILL = { spec: "accent", blocked: "danger", other: "warn" };
const DISP_MODES = ["off", "on", "pause"];
const STAGE_PILL = { request: "neutral", spec: "info", plan: "info", build: "accent", review: "accent", qa: "accent",
  blocked: "danger", done: "ok" };

export async function view(root, ctx) {
  const { t } = ctx;
  const st = { live: null, liveOpen: new Set(), liveSub: new Map(), overview: null, waiting: [], dispatch: null, answered: new Map(), open: new Set(), filter: "all", all: false, error: null,
    drafts: new Map() }; // drafts: a split decision's per-question answers being typed (kept across re-reads)
  const full = /[?&]full\b/.test(location.hash);
  let floor = null; // the live floor, mounted once into its slot; paint() never replaces it

  async function load() {
    try {
      const [o, w, d] = await Promise.all([ctx.get("overview"), ctx.get("waiting"), ctx.get("dispatch").catch(() => null)]);
      st.overview = o;
      st.waiting = w;
      st.dispatch = d;
      st.live = ctx.v2 ? await ctx.get("live").catch(() => null) : null;
      st.error = null;
    } catch (e) {
      st.error = e;
    }
  }

  function waitingCard(it) {
    const done = st.answered.get(it.id)?.state;
    const line = splitBoardLine(it.text);
    const role = it.role || line.role || "lead";
    const q = it.task?.question;
    const qs = !done && it.kind !== "spec" ? (it.section?.questions?.length ? { intro: t("waiting.from_section", { file: it.section.file, title: it.section.title }), questions: it.section.questions } : splitQuestions(line.rest)) : null;
    const one = !done && !qs && it.kind !== "spec" && !(it.options || []).length ? defaultOf(line.rest) : null;
    return html`<article class="card wait-card${done ? " is-answered" : ""}" data-id="${it.id}">
      <div class="wait-card__head">
        ${roleBadge({ role, status: done ? "idle" : "waiting", compact: true })}
        ${pill(t(`waiting.kind.${it.kind}`), KIND_PILL[it.kind] || "warn")}
        ${it.reply ? pill(t("waiting.replied", { role }), "info") : ""}
        ${it.task ? mono(`${it.task.id}`) : ""}
        ${line.date ? html`<time class="wait-card__date" datetime="${line.date}">${fmtDate(line.date)}</time>` : ""}
      </div>
      ${threadHtml(it)}
      ${qs ? questionsHtml(it, qs) : cardText(it.id, line.rest)}
      ${one?.default ? html`<button type="button" class="chip wait-sug" data-sug="${it.id}">${icon("wand")}${t("waiting.use_suggestion", { text: one.default })}</button>` : ""}
      ${it.why ? html`<p class="wait-card__why"><span class="wait-card__qlabel">${t("waiting.why")}</span> <span lang="en" dir="auto">${inlineMd(it.why)}</span></p>` : ""}
      ${q ? html`<p class="wait-card__q"><span class="wait-card__qlabel">${t("waiting.question")}</span> <span lang="en" dir="auto">${inlineMd(q)}</span></p>` : ""}
      <div class="wait-card__foot">
        ${it.href ? html`<span class="wait-card__file" title="${t("waiting.file")}">${icon("file")}${mono(it.href)}</span>` : html`<span></span>`}
        <div class="wait-card__actions">${done
          ? pill(t(done === "approved" ? "waiting.approved" : "waiting.answered"), "ok")
          : html`${(it.options || []).map((o, i) => html`<button type="button" class="btn ${i === 0 ? "btn--primary" : "btn--secondary"} wait-card__opt" data-option="${it.id}" data-n="${i}"><span lang="en" dir="auto">${o}</span>${i === 0 ? html`<span class="wait-card__pick">${t("waiting.pick", { role })}</span>` : ""}</button>`)}
            ${it.kind === "spec" ? html`<button type="button" class="btn btn--primary" data-approve="${it.id}">${icon("check")}${t("waiting.approve")}</button>` : ""}
            ${ctx.v2 ? html`<button type="button" class="btn btn--quiet" data-close-d="${it.id}">${icon("trash")}${t("waiting.close")}</button>` : ""}
            <button type="button" class="btn ${it.kind === "spec" || (it.options || []).length || qs ? "btn--secondary" : "btn--primary"}" data-answer="${it.id}">${t("waiting.answer")}</button>`}
        </div>
      </div>
    </article>`;
  }

  // A reply in a thread (the CEO answered with a question): the earlier turns, oldest first, above the reply.
  function threadHtml(it) {
    const turns = it.thread || [];
    if (!turns.length) return "";
    return html`<ol class="wait-thread" aria-label="${t("waiting.thread")}">${turns.map((x) => html`<li class="wait-thread__turn${x.who === "ceo" ? " is-ceo" : ""}">
      <span class="wait-thread__who">${x.who === "ceo" ? t("waiting.you") : x.who}</span>
      <span class="wait-thread__text" lang="en" dir="auto">${inlineMd(x.text)}</span></li>`)}</ol>`;
  }

  // A decision that holds several questions: each one, its default and its own answer box (empty keeps the default).
  function questionsHtml(it, qs) {
    const d = st.drafts.get(it.id) || [];
    return html`${qs.intro ? cardText(it.id, qs.intro) : ""}
      <ol class="wait-qs">${qs.questions.map((x, i) => html`<li class="wait-qs__item">
        <label class="wait-qs__q" for="wq-${it.id}-${i}" lang="en" dir="auto">${inlineMd(x.text)}</label>
        ${x.default ? html`<button type="button" class="chip wait-sug" data-use-def="${it.id}" data-i="${i}" aria-pressed="${String((d[i] || "").trim() === x.default)}">${t("waiting.use_suggestion", { text: x.default })}</button>` : ""}
        <input class="input wait-qs__input" id="wq-${it.id}-${i}" data-q="${it.id}" data-i="${i}" maxlength="400" autocomplete="off" dir="auto"
          value="${d[i] || ""}" placeholder="${x.default ? t("waiting.keep_default") : t("waiting.your_answer")}">
      </li>`)}</ol>
      <div class="wait-qs__send"><button type="button" class="btn btn--primary btn--sm" data-send-qs="${it.id}">${t("waiting.send_answers", { n: fmtNumber(qs.questions.length) })}</button></div>`;
  }

  // A long line is cut at a word with "…"; the full text is its title (hover) and opens with "Show all text".
  function cardText(id, text) {
    const c = cutAtWord(text, CUT);
    const full = !c.cut || st.open.has(id);
    return html`<p class="wait-card__text" lang="en" dir="auto" title="${c.cut ? plainMd(text) : ""}">${inlineMd(full ? text : c.text)}</p>
      ${c.cut ? html`<button type="button" class="btn btn--quiet btn--sm wait-card__more" data-expand="${id}" aria-expanded="${String(full)}">${t(full ? "waiting.less" : "waiting.more")}</button>` : ""}`;
  }

  // A round of the pm's questions about one idea (PLAN D21): its cards under one header, with "Enough, write the SPEC".
  function grouped(cards) {
    const out = [];
    const rounds = new Map();
    cards.forEach((w) => {
      if (w.role !== "pm" || !w.about || w.kind === "spec") { out.push(w); return; }
      let g = rounds.get(w.about);
      if (!g) { g = { about: w.about, title: w.about_title || w.about, cards: [] }; rounds.set(w.about, g); out.push(g); }
      g.cards.push(w);
    });
    return out.map((x) => (x.cards ? roundHtml(x) : waitingCard(x)));
  }

  function roundHtml(g) {
    const open = g.cards.some((w) => !st.answered.has(w.id));
    const title = t("waiting.round", { title: g.title });
    return html`<section class="wait-round" aria-label="${title}">
      <div class="wait-round__head"><h3 class="wait-round__title" dir="auto">${title}</h3>
        ${open ? html`<button type="button" class="btn btn--secondary btn--sm" data-enough="${g.about}">${t("waiting.enough")}</button>` : ""}</div>
      <div class="wait-list">${g.cards.map(waitingCard)}</div>
    </section>`;
  }

  // What the CEO answered on this screen: a quiet strip under the list, never counted as waiting.
  function answeredStrip(done) {
    if (!done.length) return "";
    return html`<section class="wait-done" aria-label="${t("waiting.answered_title")}">
      <h3 class="wait-done__title">${t("waiting.answered_title")} <span class="count num">${fmtNumber(done.length)}</span></h3>
      <ul class="wait-done__list">${done.map(({ state, it }) => {
        const line = splitBoardLine(it.text);
        const short = cutAtWord(line.rest, 120);
        return html`<li class="wait-done__item" data-id="${it.id}">
          ${pill(t(state === "approved" ? "waiting.approved" : "waiting.answered"), "ok")}
          <span class="wait-done__text" lang="en" dir="auto" title="${short.cut ? plainMd(line.rest) : ""}">${inlineMd(short.text)}</span></li>`;
      })}</ul>
    </section>`;
  }

  // The questions of a card (its file section's, or split from its text), or null for one question.
  const cardQs = (it) => (it.section?.questions?.length ? { questions: it.section.questions } : splitQuestions(splitBoardLine(it.text).rest));

  // The answer that takes every suggestion of an open card, or null when the card is not fully suggested.
  function suggestedAnswer(it) {
    if (it.kind === "spec") return null;
    if ((it.options || []).length) return it.options[0];
    const qs = cardQs(it);
    if (qs) return qs.questions.every((q) => q.default) ? joinAnswers(qs.questions, qs.questions.map((q) => q.default)) : null;
    return defaultOf(splitBoardLine(it.text).rest).default || null;
  }

  function waitingSection() {
    // An answered item leaves the list and every count at once (a re-read may still return it for a while).
    const m = waitingModel(st.waiting, st.answered, st.filter);
    const shown = st.all ? m.list : m.list.slice(0, FIRST);
    const filters = html`<div class="seg" role="group" aria-label="${t("waiting.filter")}">${["all", "spec", "blocked", "other"].map((k) =>
      html`<button type="button" class="seg__btn" data-filter="${k}" aria-pressed="${String(st.filter === k)}">${t(`waiting.filter.${k}`)} <span class="seg__n num">${fmtNumber(m.counts[k] || 0)}</span></button>`)}</div>`;
    const body = html`${!m.open.length
      ? emptyState(t("waiting.empty"))
      : html`<div class="wait-list">${grouped(shown)}</div>
        ${m.list.length > FIRST ? html`<button type="button" class="btn btn--secondary wait-more" data-more>${st.all
          ? t("waiting.fewer") : t("waiting.all", { n: fmtNumber(m.list.length) })}</button>` : ""}
        ${!m.list.length ? emptyState(t("waiting.empty_filter")) : ""}`}
      ${answeredStrip(m.done)}`;
    const sugg = m.open.filter((it) => suggestedAnswer(it) !== null).length;
    const accept = sugg ? html`<button type="button" class="btn btn--secondary btn--sm" data-accept-all>${icon("wand")}${t("waiting.accept_all")}</button>` : "";
    return section(html`${t("waiting.title")} <span class="count num">${fmtNumber(m.counts.all)}</span>`, body,
      m.open.length ? html`${accept}${filters}` : "", "sec-waiting");
  }

  // ---- the dispatcher (PLAN D12, D17) ----
  const ruleText = (rule) => (has(`dispatch.rule.${rule}`) ? t(`dispatch.rule.${rule}`) : rule);

  function dispSwitch() {
    const d = st.dispatch;
    if (!d || d.mode === "file") return "";
    return html`<div class="seg" role="radiogroup" aria-label="${t("dispatch.title")}">${DISP_MODES.map((m) =>
      html`<button type="button" class="seg__btn" role="radio" data-disp-mode="${m}" aria-checked="${String(d.mode === m)}">${t(`dispatch.mode.${m}`)}</button>`)}</div>`;
  }

  function dispLine() {
    const d = st.dispatch;
    const s = d.status || {};
    const running = fmtNumber((s.running || []).length);
    if (d.mode === "file") return t("dispatch.state.file");
    if (d.mode === "on" && d.elsewhere) return t("dispatch.state.elsewhere", { machine: d.machine });
    if (d.mode === "on") return t("dispatch.state.on", { running, today: fmtNumber(s.today || 0), cap: fmtNumber(d.limits?.daily_cap ?? 0) });
    if (d.mode === "pause") return t("dispatch.state.pause", { running });
    return t("dispatch.state.off");
  }

  function dispatchSection() {
    const d = st.dispatch;
    if (!d) return "";
    const s = d.status || {};
    const held = d.mode === "on" ? s.held || [] : [];
    const stuck = (s.stuck || []).length;
    const body = html`<div class="card disp">
      <p class="disp__line">${dispLine()}</p>
      ${held.length ? html`<ul class="disp__held">${held.map((h) => html`<li class="disp__item">
        ${roleBadge({ role: h.role, status: "waiting", compact: true })}
        <span class="disp__title" lang="en" dir="auto">${h.title || h.item}</span>
        <span class="muted">${t("dispatch.held")} <bdi lang="en">${h.why}</bdi></span></li>`)}</ul>` : ""}
      ${s.before ? html`<p class="muted">${t("dispatch.before", { n: fmtNumber(s.before) })}</p>` : ""}
      ${stuck ? html`<p class="notice notice--warn">${icon("alert")}<span>${t("dispatch.stuck", { n: fmtNumber(stuck) })}</span></p>` : ""}
    </div>`;
    return section(t("dispatch.title"), body, dispSwitch(), "sec-dispatch");
  }

  async function setMode(mode, btn) {
    if (!st.dispatch || st.dispatch.mode === mode) return;
    busy(btn, true);
    try {
      st.dispatch = await ctx.put("dispatch", { mode });
      ctx.toast(t("dispatch.set", { mode: t(`dispatch.mode.${mode}`) }));
    } catch (err) {
      ctx.toast(t("error.action", { message: err.message }), { kind: "error" });
    } finally {
      busy(btn, false);
    }
    paint();
    root.querySelector(`[data-disp-mode="${mode}"]`)?.focus();
  }

  function progressCell(it) {
    const c = it.counts || {};
    if (!c.total) return html`<span class="muted">${t("live.no_tasks")}</span>`;
    return html`<div class="progress" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${it.percent}" aria-label="${t("live.progress")}">
      <span class="progress__track"><span class="progress__fill" style="inline-size:${Math.max(0, Math.min(100, it.percent))}%"></span></span>
      <bdi class="num" dir="ltr">${fmtNumber(c.done)}/${fmtNumber(c.total)}</bdi>
    </div>`;
  }

  function liveRowsV2() {
    const lv = st.live;
    const one = (it) => {
      const open = st.liveOpen.has(it.id);
      const c = it.tasks || {};
      return html`<li class="live-row" data-id="${it.id}">
        <div class="live-row__main">
          <span class="cell-work__name" lang="en" dir="auto">${it.title}</span>
          ${it.stage ? pill(has(`stage.${it.stage}`) ? t(`stage.${it.stage}`) : it.stage, STAGE_PILL[it.stage] || "neutral") : ""}
          <span class="muted">${t("live.tasks_sum", { done: fmtNumber(c.done || 0), total: fmtNumber(c.total || 0) })}</span>
          ${(it.roles || []).map((r) => roleBadge({ role: r.role, seat: r.model, status: "running", compact: true }))}
          ${it.waiting ? pill(t("live.waiting_you", { n: fmtNumber(it.waiting) }), "warn") : ""}
          <button type="button" class="btn btn--quiet btn--sm" data-live-expand="${it.id}" aria-expanded="${String(open)}" aria-controls="sub-${it.id}">${t("work.tasks")}</button>
        </div>
        <div id="sub-${it.id}"${open ? "" : html` hidden`}>${open && st.liveSub.has(it.id) ? subtasksHtml(st.liveSub.get(it.id)) : ""}</div>
      </li>`;
    };
    const rows = [...(lv.running || []), ...(lv.waiting || [])];
    return rows.length ? html`<ul class="live-list">${rows.map(one)}</ul>` : html`<p class="table-empty">${t("live.empty")}</p>`;
  }

  function liveSection() {
    if (ctx.v2 && st.live) return section(t("live.title"), liveRowsV2(), "", "sec-live");
    const o = st.overview;
    const items = (o.items || []).filter((i) => !i.finished)
      .sort((a, b) => Number(b.active_now) - Number(a.active_now) || String(b.date).localeCompare(String(a.date)));
    const stopped = (o.stopped || []).length;
    const rows = items.map((it) => html`<tr>
      <td><div class="cell-work"><span class="cell-work__name">${it.name}</span>${mono(it.slug)}</div></td>
      <td>${pill(has(`stage.${it.stage}`) ? t(`stage.${it.stage}`) : it.stage, STAGE_PILL[it.stage] || "neutral")}</td>
      <td>${progressCell(it)}</td>
      <td><div class="cell-roles">${(it.running || []).length
        ? it.running.map((r) => roleBadge({ role: r.role, seat: (r.prepare ? `${t("floor.card.prepare")} · ${r.since}` : r.task ? `${r.task} · ${r.since}` : r.since)
          + (r.dispatch ? ` · ${t("floor.card.dispatched", { why: ruleText(r.dispatch.rule) })}` : ""), status: "running", compact: true }))
        : html`<span class="muted">${t("live.idle")}</span>`}</div></td>
      <td class="cell-next" lang="en" dir="auto">${it.next || "–"}</td>
    </tr>`);
    const body = html`${stopped ? html`<p class="notice notice--warn">${icon("alert")}<span>${t("live.stopped", { n: fmtNumber(stopped) })}</span> <a href="#/runs">${t("live.to_runs")}</a></p>` : ""}
      <div class="table-wrap"><table class="table">
        <thead><tr><th scope="col">${t("live.work")}</th><th scope="col">${t("live.stage")}</th><th scope="col">${t("live.tasks")}</th><th scope="col">${t("live.now")}</th><th scope="col">${t("live.next")}</th></tr></thead>
        <tbody>${rows.length ? rows : html`<tr><td colspan="5" class="table-empty">${t("live.empty")}</td></tr>`}</tbody>
      </table></div>`;
    return section(t("live.title"), body, "", "sec-live");
  }

  function paint() {
    if (!ctx.live()) return;
    if (!st.overview) {
      floor?.destroy();
      floor = null;
      render(root, errorState(t("error.view", { message: st.error?.message || "" }),
        html`<button type="button" class="btn btn--secondary" data-retry>${icon("refresh")}${t("action.retry")}</button>`));
      return;
    }
    const focusKey = document.activeElement?.closest?.("[data-filter],[data-more]") ? document.activeElement.outerHTML.slice(0, 60) : null;
    if (full) {
      if (!floor) {
        render(root, html`<div class="slot" data-slot="floor"></div>`);
        floor = mountFloor($('[data-slot="floor"]', root), ctx, { full: true });
      }
      floor.update(st.overview, waitingModel(st.waiting, st.answered).open);
      floor.setLive(st.live);
      if (floor.dockBody) {
        render(floor.dockBody, waitingSection());
        if (focusKey) {
          const el = [...root.querySelectorAll("[data-filter],[data-more]")].find((b) => b.outerHTML.slice(0, 60) === focusKey);
          if (el) el.focus();
        }
      }
      const ds = root.querySelector("[data-floor-disp]");
      if (ds) render(ds, dispSwitch());
      return;
    }
    if (!floor) {
      render(root, html`<div class="slot" data-slot="dispatch"></div><div class="slot" data-slot="waiting"></div><div class="slot" data-slot="idea"></div><div class="slot" data-slot="floor"></div><div class="slot" data-slot="live"></div>`);
      if (ctx.v2) render($('[data-slot="idea"]', root), ideaBox());
      floor = mountFloor($('[data-slot="floor"]', root), ctx);
    }
    render($('[data-slot="dispatch"]', root), dispatchSection());
    render($('[data-slot="waiting"]', root), waitingSection());
    render($('[data-slot="live"]', root), liveSection());
    floor.update(st.overview, waitingModel(st.waiting, st.answered).open);
    if (focusKey) {
      const el = [...root.querySelectorAll("[data-filter],[data-more]")].find((b) => b.outerHTML.slice(0, 60) === focusKey);
      if (el) el.focus();
    }
  }

  // The idea box (v2): drawn once with the floor, so a re-read never clears what the CEO is typing.
  function ideaBox() {
    return html`<form class="idea-add" data-idea>
      <label class="idea-add__label" for="idea-text">${t("idea.label")}</label>
      <div class="idea-add__row">
        <input class="input" id="idea-text" maxlength="2000" autocomplete="off" placeholder="${t("idea.placeholder")}" aria-describedby="idea-hint">
        <button type="submit" class="btn btn--primary">${icon("plus")}${t("idea.add")}</button>
      </div>
      <p class="field__hint" id="idea-hint">${t("idea.hint")}</p>
    </form>`;
  }

  const item = (id) => st.waiting.find((w) => w.id === id) || st.answered.get(id)?.it;

  function openAnswer(it) {
    const line = splitBoardLine(it.text);
    ctx.openDialog({
      title: t("answer.title"),
      body: html`<p class="dlg-quote" lang="en" dir="auto">${inlineMd(it.task?.question || line.rest)}</p>
        <label class="field"><span class="field__label">${t("answer.label")}</span>
          <textarea class="input" id="answer-text" rows="5" maxlength="4000" autofocus aria-describedby="answer-hint"></textarea>
          <span class="field__hint" id="answer-hint">${t(it.kind === "blocked" ? "answer.hint_blocked" : "answer.hint")}</span></label>`,
      actions: [
        { label: t("action.cancel") },
        { label: t("answer.send"), kind: "primary", run: async (d) => {
          const text = $("#answer-text", d).value.trim();
          if (!text) throw new Error(t("answer.empty"));
          const r = await ctx.post(`waiting/${it.id}/answer`, { text });
          st.answered.set(it.id, { state: "answered", it });
          ctx.toast(t("answer.sent", { path: r.handoff || "" }));
          paint();
        } },
      ],
    });
  }

  async function answerWith(it, text, btn) {
    busy(btn, true);
    try {
      await ctx.post(`waiting/${it.id}/answer`, { text });
      st.answered.set(it.id, { state: "answered", it });
      ctx.toast(t("waiting.picked", { answer: text }));
    } catch (err) {
      ctx.toast(t("error.action", { message: err.message }), { kind: "error" });
    } finally {
      busy(btn, false);
    }
    paint();
  }

  function openAcceptAll() {
    const cards = waitingModel(st.waiting, st.answered).open.filter((it) => suggestedAnswer(it) !== null);
    if (!cards.length) return;
    ctx.openDialog({
      title: t("waiting.accept_all"),
      body: html`<p>${t("waiting.accept_all_confirm", { n: fmtNumber(cards.length) })}</p>`,
      actions: [
        { label: t("action.cancel") },
        { label: t("waiting.accept_all"), kind: "primary", run: async () => {
          let n = 0;
          for (const it of cards) {
            try {
              await ctx.post(`waiting/${it.id}/answer`, { text: suggestedAnswer(it) });
              st.answered.set(it.id, { state: "answered", it });
              st.drafts.delete(it.id);
              n++;
            } catch (err) {
              ctx.toast(t("error.action", { message: err.message }), { kind: "error" });
            }
          }
          ctx.toast(t("waiting.accept_all_done", { n: fmtNumber(n), m: fmtNumber(waitingModel(st.waiting, st.answered).open.length) }));
          paint();
        } },
      ],
    });
  }

  function openEnough(about) {
    const cards = st.waiting.filter((w) => w.about === about && w.role === "pm" && !st.answered.has(w.id));
    ctx.openDialog({
      title: t("waiting.enough"),
      body: html`<p>${t("waiting.enough_body", { n: fmtNumber(cards.length) })}</p>`,
      actions: [
        { label: t("action.cancel") },
        { label: t("waiting.enough"), kind: "primary", run: async () => {
          const r = await ctx.post(`items/${about}/questions/end`);
          (r.answered || []).forEach((id) => { const it = item(id); if (it) st.answered.set(id, { state: "answered", it }); });
          ctx.toast(t("waiting.enough_done"));
          paint();
        } },
      ],
    });
  }

  function openApprove(it) {
    ctx.openDialog({
      title: t("approve.title"),
      body: html`<p>${t("approve.body")}</p>${it.href ? html`<p>${mono(it.href)}</p>` : ""}`,
      actions: [
        { label: t("action.cancel") },
        { label: t("waiting.approve"), kind: "primary", run: async () => {
          await ctx.post(`waiting/${it.id}/approve`);
          st.answered.set(it.id, { state: "approved", it });
          ctx.toast(t("approve.done"));
          paint();
        } },
      ],
    });
  }

  const offs = [
    on(root, "click", "[data-filter]", (e, b) => { st.filter = b.dataset.filter; st.all = false; paint(); }),
    on(root, "click", "[data-more]", () => { st.all = !st.all; paint(); }),
    on(root, "click", "[data-live-expand]", async (e, b) => {
      const id = b.dataset.liveExpand;
      if (st.liveOpen.has(id)) st.liveOpen.delete(id);
      else {
        st.liveOpen.add(id);
        {
          try { st.liveSub.set(id, (await ctx.get(`items/${id}`)).children || []); } catch { st.liveOpen.delete(id); }
        }
      }
      paint();
      root.querySelector(`[data-live-expand="${id}"]`)?.focus();
    }),
    on(root, "click", "[data-expand]", (e, b) => {
      const id = b.dataset.expand;
      if (st.open.has(id)) st.open.delete(id); else st.open.add(id);
      paint();
    }),
    on(root, "click", "[data-answer]", (e, b) => { const it = item(b.dataset.answer); if (it) openAnswer(it); }),
    on(root, "click", "[data-approve]", (e, b) => { const it = item(b.dataset.approve); if (it) openApprove(it); }),
    on(root, "click", "[data-option]", (e, b) => {
      const it = item(b.dataset.option);
      const text = it?.options?.[Number(b.dataset.n)];
      if (it && text && !st.answered.has(it.id)) answerWith(it, text, b);
    }),
    on(root, "click", "[data-close-d]", (e, b) => {
      const id = b.dataset.closeD;
      ctx.openDialog({
        title: t("waiting.close"),
        body: html`<p>${t("waiting.close_confirm")}</p>`,
        actions: [
          { label: t("action.cancel") },
          { label: t("waiting.close"), kind: "primary", run: async () => {
            await ctx.post(`decisions/${id}/drop`);
            ctx.toast(t("waiting.closed_toast"));
            await load();
            paint();
          } },
        ],
      });
    }),
    on(root, "click", "[data-enough]", (e, b) => openEnough(b.dataset.enough)),
    on(root, "click", "[data-accept-all]", () => openAcceptAll()),
    on(root, "click", "[data-sug]", (e, b) => {
      const it = item(b.dataset.sug);
      const def = it && defaultOf(splitBoardLine(it.text).rest).default;
      if (it && def && !st.answered.has(it.id)) answerWith(it, def, b);
    }),
    on(root, "click", "[data-use-def]", (e, b) => {
      const it = item(b.dataset.useDef);
      const q = it && cardQs(it)?.questions[Number(b.dataset.i)];
      if (!q?.default) return;
      const d = st.drafts.get(it.id) || [];
      d[Number(b.dataset.i)] = q.default;
      st.drafts.set(it.id, d);
      const box = $(`#wq-${it.id}-${b.dataset.i}`, root);
      if (box) box.value = q.default;
      b.setAttribute("aria-pressed", "true");
    }),
    on(root, "input", "[data-q]", (e, el) => {
      const d = st.drafts.get(el.dataset.q) || [];
      d[Number(el.dataset.i)] = el.value;
      st.drafts.set(el.dataset.q, d);
      const sug = $(`[data-use-def="${el.dataset.q}"][data-i="${el.dataset.i}"]`, root);
      const q = sug && cardQs(item(el.dataset.q) || {})?.questions[Number(el.dataset.i)];
      if (sug && q) sug.setAttribute("aria-pressed", String(el.value.trim() === q.default));
    }),
    on(root, "click", "[data-send-qs]", (e, b) => {
      const it = item(b.dataset.sendQs);
      const qs = it && cardQs(it);
      if (!it || !qs || st.answered.has(it.id)) return;
      const text = joinAnswers(qs.questions, st.drafts.get(it.id) || []); // English "default: X": the role reads it
      answerWith(it, text, b).then(() => { if (st.answered.has(it.id)) st.drafts.delete(it.id); });
    }),
    on(root, "click", "[data-disp-mode]", (e, b) => setMode(b.dataset.dispMode, b)),
    on(root, "click", "[data-retry]", async () => { await load(); paint(); }),
    on(root, "submit", "[data-idea]", async (e, f) => {
      e.preventDefault();
      const input = $("#idea-text", f);
      const btn = $('button[type="submit"]', f);
      const text = input.value.trim();
      if (!text) { input.focus(); return; }
      busy(btn, true);
      try {
        await ctx.post("ideas", { text });
        input.value = "";
        ctx.toast(t("idea.added"));
      } catch (err) {
        ctx.toast(t("error.action", { message: err.message }), { kind: "error" });
      } finally {
        busy(btn, false);
      }
    }),
  ];

  await load();
  paint();
  const reread = async () => {
    if (document.hidden || document.querySelector("dialog[open]")) return;
    // the CEO is typing an answer on a card: re-read after (the drafts survive a repaint, the caret would not)
    if (document.activeElement?.matches?.("[data-q]") && root.contains(document.activeElement)) return;
    await load();
    [...st.liveSub.keys()].forEach((id) => { if (!st.liveOpen.has(id)) st.liveSub.delete(id); }); // open rows keep showing until the fresh read lands
    [...st.liveOpen].forEach(async (id) => {
      try { st.liveSub.set(id, (await ctx.get(`items/${id}`)).children || []); paint(); } catch { /* the next refresh retries */ }
    });
    paint();
  };
  ctx.onChange(reread);
  const timer = setInterval(reread, ctx.v2 ? EVERY_V2_MS : EVERY_MS);
  const dispTimer = ctx.v2 ? setInterval(async () => {
    if (document.hidden || document.querySelector("dialog[open]") || !ctx.live() || !st.overview) return;
    try { st.dispatch = await ctx.get("dispatch"); } catch { return; }
    const ds = full ? root.querySelector("[data-floor-disp]") : root.querySelector('[data-slot="dispatch"]');
    const keep = document.activeElement?.dataset?.dispMode;
    if (ds) render(ds, full ? dispSwitch() : dispatchSection());
    if (keep) root.querySelector(`[data-disp-mode="${keep}"]`)?.focus();
  }, DISP_MS) : null;
  return () => { clearInterval(timer); clearInterval(dispTimer); offs.forEach((f) => f()); floor?.destroy(); };
}
