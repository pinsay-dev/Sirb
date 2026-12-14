// The console shell: side rail, header (title, quick status, language, theme) and a hash router that loads
// one view module per screen from views/<id>.js. A view module exports
//   view(root, ctx) → optional cleanup function
// and writes into `root` itself. ctx = {t, get, post, put, del, toast, openDialog, meta, refreshMeta, refreshQuick,
// live, v2, machine, onChange, autoRefresh}; live() is false once the user has left the screen (check it after every await before
// writing). On a product on the state (v2) the console keeps one live stream (lib/live.js): ctx.onChange(fn) calls
// fn(changes) after writes (debounced) and is removed when the screen is left; the header shows its freshness and a
// banner shows a sync that needs a person. In legacy mode ctx.v2 is false and onChange never fires; ctx.autoRefresh(fn)
// re-reads on both (the stream, or a short poll), so no screen needs a page reload.
// A folder with no company yet (meta.setup) shows one screen only: "Start a company" (views/setup.js).
import { html, render, $ } from "./lib/html.js";
import { t, fmtNumber, fmtAgo, loadLocale, pickLocale, saveLocale, getLocale, LOCALES } from "./lib/i18n.js";
import { applyTheme, getTheme, setTheme, THEMES } from "./lib/theme.js";
import { get, post, put, del } from "./lib/api.js";
import { icon } from "./lib/icons.js";
import { toast } from "./lib/toast.js";
import { openDialog } from "./lib/dialog.js";
import { pill, skeleton, errorState } from "./lib/components.js";
import { setupKey } from "./views/start.js";
import * as live from "./lib/live.js";
import { mountUpdate, refreshUpdate } from "./lib/update.js";

applyTheme();

const ROUTES = [
  { id: "setup", setup: true }, { id: "start" }, { id: "command" }, { id: "work", v2: true }, { id: "team" }, { id: "providers" }, { id: "seats" },
  { id: "runs" }, { id: "usage" }, { id: "settings" }, { id: "agency", module: "agency" },
];
const QUICK_EVERY_MS = 30000;
const STATE_EVERY_MS = 60000;
const UPDATE_EVERY_MS = 6 * 3600 * 1000;
const REFRESH_MS = 5000;     // ctx.autoRefresh on v1 (no stream): a short re-read
const REFRESH_V2_MS = 30000; // and on v2, a fallback beside the stream
const FRESH_KIND = { live: "ok", reconnecting: "warn", off: "danger" };
const state = { meta: null, quick: null, cleanup: null, seq: 0, routed: false, st: null, offs: [], consoles: null };
const isV2 = () => state.st?.mode === "v2";

const visibleRoutes = () => (state.meta?.setup ? ROUTES.filter((r) => r.setup)
  : ROUTES.filter((r) => !r.setup && (!r.module || (state.meta?.modules || {})[r.module]) && (!r.v2 || isV2())));
const product = () => state.meta?.product || t("brand.name");

function shell() {
  render($("#app"), html`<div class="shell">
    <aside class="rail" data-open="false">
      <div class="rail__top">
        <a class="mark" href="#/">
          <span class="mark__name">${t("brand.name")}</span>
          <bdi class="mark__product">${product()}</bdi>
        </a>
        <button type="button" class="btn btn--quiet btn--icon rail__menu" aria-expanded="false" aria-controls="nav" aria-label="${t("shell.menu")}">${icon("menu")}</button>
      </div>
      <nav id="nav" class="nav" aria-label="${t("shell.nav")}"></nav>
      <p class="rail__foot">${t("shell.version")} <bdi class="mono" dir="ltr">${state.meta?.version || ""}</bdi></p>
    </aside>
    <div class="main">
      <header class="header">
        <h1 class="header__title" id="page-title" tabindex="-1"></h1>
        <div class="header__tools">
          <span id="company-switch"></span>
          <span id="fresh" class="header__fresh"></span>
          <span id="quick" class="header__quick" aria-live="polite"></span>
          <label class="select-inline"><span class="sr-only">${t("shell.language")}</span>
            <select id="lang">${Object.entries(LOCALES).map(([k, v]) =>
              html`<option value="${k}" lang="${k}"${k === getLocale() ? html` selected` : ""}>${v.name}</option>`)}</select>
          </label>
          <label class="select-inline"><span class="sr-only">${t("shell.theme")}</span>
            <select id="theme">${THEMES.map((k) =>
              html`<option value="${k}"${k === getTheme() ? html` selected` : ""}>${t(`theme.${k}`)}</option>`)}</select>
          </label>
        </div>
      </header>
      <div id="moves" class="moves" role="status" aria-live="polite"></div>
      <div id="update" class="update-banner" role="status" aria-live="polite"></div>
      <div id="sync-banner" class="sync-banner"></div>
      <div id="elsewhere" class="sync-banner"></div>
      <main id="view" class="content" tabindex="-1"></main>
    </div>
  </div>`);
  paintNav();
  paintSwitch();
  paintQuick();
  paintMoves();
  mountUpdate($("#update"), "banner");
  paintFresh();
  paintBanner();
  paintElsewhere();
  const rail = $(".rail");
  const menu = $(".rail__menu");
  menu.addEventListener("click", () => {
    const open = rail.dataset.open !== "true";
    rail.dataset.open = String(open);
    menu.setAttribute("aria-expanded", String(open));
  });
  $("#lang").addEventListener("change", async (e) => {
    saveLocale(e.target.value);
    await loadLocale(e.target.value);
    shell();
    route();
  });
  $("#theme").addEventListener("change", (e) => setTheme(e.target.value));
}

function paintNav() {
  render($("#nav"), html`<ul class="nav__list">${visibleRoutes().map((r) => html`<li>
    <a class="nav__item" href="#/${r.id}" data-route="${r.id}">${icon(r.id)}<span>${t(`nav.${r.id}`)}</span></a>
  </li>`)}</ul>`);
}

// The company switcher (PLAN D6): every company this machine lists, from GET consoles; shown only with 2 or more.
function paintSwitch() {
  const el = $("#company-switch");
  if (!el) return;
  const c = state.consoles;
  if (!c || (c.items || []).length < 2) { render(el, ""); return; }
  render(el, html`<label class="select-inline header__company"><span class="sr-only">${t("shell.company")}</span>
    <select id="company">${c.items.map((it) => html`<option value="${it.url}"${it.slug === c.current ? html` selected` : ""}>${
      it.error ? t("shell.company_error", { name: it.name }) : it.name}</option>`)}</select></label>`);
  $("#company").addEventListener("change", (e) => {
    const id = currentId();
    location.assign(e.target.value + (id ? `#/${id}` : ""));
  });
}

async function refreshConsoles() {
  try { state.consoles = await get("consoles"); } catch { state.consoles = null; }
  paintSwitch();
}

// Another console still runs this company's dispatcher and sync (PLAN D5): say where, until it stops.
function paintElsewhere() {
  const el = $("#elsewhere");
  if (!el) return;
  const w = state.meta?.console?.elsewhere;
  if (!w) { render(el, ""); return; }
  render(el, html`<div class="notice notice--warn" role="status">${icon("alert")}<div class="sync-banner__body">
    <p>${t("console.elsewhere", { url: w.url })} <a href="${w.url}">${t("console.elsewhere_open")}</a></p></div></div>`);
}

function paintQuick() {
  const q = state.quick;
  const el = $("#quick");
  if (!el) return;
  if (!q) { render(el, ""); return; }
  if ((q.quota || []).length) {
    const stale = q.quota.every((x) => x.stale);
    const top = Math.max(...q.quota.map((x) => x.percent));
    const ms = Date.parse(q.quota[0].measured || "");
    const when = Number.isFinite(ms) ? fmtAgo(Math.max(0, (Date.now() - ms) / 1000)) : t("quick.quota_unknown");
    const pct = (x) => fmtNumber(Math.round(x.percent));
    let text = q.quota.length === 1
      ? t("quick.quota_one", { family: q.quota[0].family, n: pct(q.quota[0]), when })
      : t("quick.quota_many", { list: q.quota.map((x) => `${x.family} ${pct(x)}%`).join(", "), when });
    if (stale) text += " " + t("quick.quota_old");
    const kind = stale ? "neutral" : top >= 90 ? "danger" : "warn";
    render(el, html`<a class="pill-link" href="#/usage">${pill(text, kind, html`title="${text}"`)}</a>`);
  } else if (q.running) {
    render(el, pill(t("quick.running", { n: q.running }), "accent"));
  } else {
    render(el, pill(t("quick.quiet"), "ok"));
  }
}

function paintFresh() {
  const el = $("#fresh");
  if (!el) return;
  if (!isV2()) { render(el, ""); return; }
  const s = live.liveStatus();
  render(el, pill(t(`fresh.${s}`), FRESH_KIND[s] || "neutral", html`title="${t(`fresh.${s}_title`)}"`));
}

// A sync that needs a person: a merge conflict (the files, and how to resolve) or an error. Nothing otherwise.
function paintBanner() {
  const el = $("#sync-banner");
  if (!el) return;
  const s = isV2() ? state.st.sync || {} : {};
  if (s.state === "conflict") {
    render(el, html`<div class="notice notice--danger" role="alert">${icon("alert")}<div class="sync-banner__body">
      <strong>${t("sync.conflict")}</strong>
      <ul class="sync-banner__files">${(s.conflict || []).map((f) => html`<li><bdi class="mono" dir="ltr">${f}</bdi></li>`)}</ul>
      <p>${t("sync.resolve", { data: state.st.data || "" })}</p></div></div>`);
  } else if (s.state === "error" || s.state === "offline") {
    render(el, html`<div class="notice notice--warn" role="status">${icon("alert")}<div class="sync-banner__body">
      <strong>${t(`sync.${s.state}`)}</strong>${s.error ? html` <span lang="en" dir="auto">${s.error}</span>` : ""}</div></div>`);
  } else {
    render(el, "");
  }
}

async function refreshState() {
  try {
    state.st = await get("state");
  } catch {
    return;
  }
  paintBanner();
}

// T05: a role that moved to its backup because a tool said its limit is reached: one line per move, Switch back
// (checks the old model again), Pick another (the seats screen) and a quiet × to hide it.
// "HH:MM" today, "YYYY-MM-DD HH:MM" for an earlier day (a back line stays up to 12 hours).
function backTime(at) {
  const s = String(at || "");
  const d = new Date();
  const today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return s.slice(0, 10) === today ? s.slice(11, 16) : s.slice(0, 16).replace("T", " ");
}

function paintMoves() {
  const el = $("#moves");
  if (!el) return;
  const list = state.moves || [];
  render(el, list.map((m) => m.back_at ? html`<div class="moves__row moves__row--back" data-move="${m.id}">
    <p class="moves__text">${t("moves.returned", { role: m.role, from_model: m.from.model_id, from_tool: m.from.provider,
      time: backTime(m.back_at) })}</p>
    <button type="button" class="btn btn--quiet btn--icon btn--sm" data-move-dismiss="${m.id}" aria-label="${t("moves.dismiss")}">×</button>
  </div>` : html`<div class="moves__row" data-move="${m.id}">
    <p class="moves__text">${t("moves.line", { role: m.role, from_model: m.from.model_id, from_tool: m.from.provider,
      to_model: m.to.model_id, to_tool: m.to.provider })} <q lang="en" dir="auto">${m.said}</q> <span class="moves__auto">${t("moves.auto")}</span></p>
    <button type="button" class="btn btn--secondary btn--sm" data-move-back="${m.id}">${t("moves.back")}</button>
    <a class="btn btn--secondary btn--sm" href="#/seats">${t("moves.pick")}</a>
    <button type="button" class="btn btn--quiet btn--icon btn--sm" data-move-dismiss="${m.id}" aria-label="${t("moves.dismiss")}">×</button>
  </div>`));
}

async function refreshMoves() {
  if (state.meta?.setup) { state.moves = []; paintMoves(); return; }
  try {
    state.moves = (await get("moves")).moves || [];
  } catch { /* keep the last */ }
  paintMoves();
}

document.addEventListener("click", async (e) => {
  const back = e.target.closest("[data-move-back]");
  const dis = e.target.closest("[data-move-dismiss]");
  if (!back && !dis) return;
  const id = (back || dis).dataset.moveBack || (back || dis).dataset.moveDismiss;
  const m = (state.moves || []).find((x) => x.id === id);
  try {
    if (dis) {
      await post(`moves/${id}/dismiss`);
    } else {
      back.disabled = true;
      back.textContent = t("moves.checking");
      const r = await post(`moves/${id}/back`);
      const names = { model: m?.from.model_id, role: m?.role };
      toast(r.ok ? t("moves.back_ok", names) : t("moves.back_still", names));
    }
  } catch (err) {
    toast(err.message);
  }
  await refreshMoves();
});

async function refreshQuick() {
  if (state.meta?.setup) { state.quick = null; paintQuick(); return; }
  try {
    const o = await get("overview");
    state.quick = o.quick || null;
  } catch {
    state.quick = null;
  }
  paintQuick();
}

// The live stream and the state re-read, once, when the product is on the state (v2): at boot, and again after the
// start wizard's Create made a v2 company in this same page (refreshMeta), so it is live without a reload.
let wentLive = false;
function goLive() {
  if (wentLive || !isV2()) return;
  wentLive = true;
  live.onStatus(paintFresh);
  live.onChange(() => { refreshQuick(); refreshState(); refreshMoves(); });
  live.start();
  setInterval(() => { if (!document.hidden) refreshState(); }, STATE_EVERY_MS);
}

async function refreshMeta() {
  state.meta = await get("meta");
  if (!wentLive) {
    try { state.st = await get("state"); } catch { /* keep the last */ }
    goLive();
  }
  paintNav();
  paintElsewhere();
  markCurrent(currentId());
}

const currentId = () => (location.hash.match(/^#\/([a-z-]+)/) || [])[1];

// "#/" and unknown screens: the Get started guide until its needed steps are done for this product, then the
// command center (views/start.js keeps the flag current).
function home() {
  if (state.meta?.setup) return "setup";
  try {
    return localStorage.getItem(setupKey(state.meta?.product)) === "done" ? "command?full" : "start";
  } catch {
    return "start";
  }
}

function markCurrent(id) {
  document.querySelectorAll(".nav__item").forEach((a) => {
    if (a.dataset.route === id) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
}

async function route() {
  const id = currentId();
  const r = visibleRoutes().find((x) => x.id === id);
  if (!r) { location.replace(`#/${home()}`); return; }
  const seq = ++state.seq;
  if (state.cleanup) { state.cleanup(); state.cleanup = null; }
  state.offs.forEach((off) => off());
  state.offs = [];
  markCurrent(r.id);
  const title = t(`nav.${r.id}`);
  $("#page-title").textContent = title;
  document.title = `${title} · ${product()}`;
  const rail = $(".rail");
  rail.dataset.open = "false";
  $(".rail__menu").setAttribute("aria-expanded", "false");
  const root = $("#view");
  render(root, skeleton());
  if (state.routed) $("#page-title").focus({ preventScroll: true });
  state.routed = true;
  const isLive = () => seq === state.seq;
  try {
    const mod = await import(`./views/${r.id}.js`);
    if (!isLive()) return;
    const onChange = (fn) => {
      const off = live.onChange((changes) => { if (seq === state.seq) fn(changes); });
      state.offs.push(off);
      return off;
    };
    // autoRefresh(fn): fn() on every change of the recorded state (v2: the live stream) and every few seconds
    // (v1: there is no stream), never while the tab is hidden, a dialog is open or a field in the view has focus:
    // a screen follows the company with no page reload.
    const autoRefresh = (fn) => {
      let running = false;
      const go = async () => {
        if (seq !== state.seq || running || document.hidden || document.querySelector("dialog[open]")) return;
        const a = document.activeElement;
        if (a && root.contains(a) && a.matches("input, textarea, select, [contenteditable]")) return;
        running = true;
        try { await fn(); } catch { /* the next tick tries again */ } finally { running = false; }
      };
      onChange(go);
      const timer = setInterval(go, isV2() ? REFRESH_V2_MS : REFRESH_MS);
      state.offs.push(() => clearInterval(timer));
    };
    const ctx = { t, get, post, put, del, toast, openDialog, meta: state.meta, refreshMeta, refreshQuick, live: isLive,
      v2: isV2(), machine: state.st?.machine || null, onChange, autoRefresh };
    const cleanup = await mod.view(root, ctx);
    if (!isLive()) { if (typeof cleanup === "function") cleanup(); return; }
    state.cleanup = typeof cleanup === "function" ? cleanup : null;
  } catch (e) {
    if (isLive()) render(root, errorState(t(e.status === 0 ? "error.offline" : "error.view", { message: e.message })));
  }
}

function fatal(e, consoles) {
  const key = e.status === 403 ? "error.token" : e.status === 0 ? "error.offline" : "error.boot";
  const others = (consoles?.items || []).filter((it) => it.slug !== consoles.current);
  const nav = others.length ? html`<nav class="fatal__companies" aria-label="${t("shell.other_companies")}"><h2>${t("shell.other_companies")}</h2>
    <ul>${others.map((it) => html`<li><a href="${it.url}">${it.name}</a></li>`)}</ul></nav>` : "";
  render($("#app"), html`<div class="fatal">${errorState(t(key, { message: e.message }),
    html`<button type="button" class="btn btn--primary" id="reload">${icon("refresh")}${t("action.reload")}</button>${nav}`)}</div>`);
  $("#reload").addEventListener("click", () => location.reload());
}

async function boot() {
  try {
    await loadLocale(pickLocale());
  } catch {
    await loadLocale("en");
  }
  try {
    state.meta = await get("meta");
  } catch (e) {
    let cs = null;
    try { cs = await get("consoles"); } catch { /* none */ }
    fatal(e, cs);
    return;
  }
  try {
    state.st = await get("state");
  } catch {
    state.st = null;
  }
  goLive();
  shell();
  refreshConsoles();
  window.addEventListener("hashchange", route);
  route();
  refreshQuick();
  refreshMoves();
  refreshUpdate();
  setInterval(() => {
    if (document.hidden) return;
    refreshQuick();
    refreshMoves();
    // a /p/ tab re-reads meta: shows the notice when its company is handed to another console, clears it after
    if (state.meta?.console?.base || state.meta?.console?.elsewhere) refreshMeta().catch(() => {});
  }, QUICK_EVERY_MS);
  setInterval(refreshUpdate, UPDATE_EVERY_MS);
}

boot();
