// The live floor: "Your company" as hologram projectors (work folder 2026-11-18-company-live-floor, PLAN
// decisions 2–13). Every role is a round pad; a working one raises a light cone with its symbol swaying in it and one
// ring per running task stacked under the symbol. Lines join working agents only (to their nearest working manager);
// hand-offs, asks and answers on the live stream (v2) fly as arcs of light from sender to receiver and fade; both ends
// glow while an arc lives (and while an open ask about running work waits), and its words come as a toast at the
// stage's bottom start (lib/talk.js holds that state and time; work folder 2026-11-23-company-floor-talk).
// mountFloor(host, ctx, {full}) draws once into `host` and returns {update(overview, waiting), destroy()}:
//   inline (the command center): the floor with Live | How it works (ui/lib/flows.js), Full view, an info card;
//   full (#/command?full): a fixed layer over the console: top bar (Wall | Inspect, Follow a task…, Tasks · N, full
//   screen, leave), the floor, the tasks panel (closed at start) and the bottom bar. Nothing scrolls in it.
// A poll or a stream change only changes classes, attributes and texts: the svg is rebuilt when the drawn agents (or
// the language) change, the links layer when the set of working agents changes. One frame loop (iso.ticker, only
// while visible) times the arcs, the Wall spotlight, How it works and the clocks. The drawing never mirrors in RTL.
import { html, render, raw, esc } from "../lib/html.js";
import { has, fmtNumber, getLocale } from "../lib/i18n.js";
import { liveStatus, onStatus } from "../lib/live.js";
import { icon } from "../lib/icons.js";
import { pill, mono, section, roleName } from "../lib/components.js";
import { glowDefs, reducedMotion, ticker } from "../lib/iso.js";
import { FLOWS, FLOW_ORDER } from "../lib/flows.js";
import { layoutFloor, symbolOf, managerOf, stackTop, ringY, RING, PAD, SYMBOL } from "../lib/holo.js";
import { ARC, arcStage, openAsks, talking, titleLang, toastRoom, toasts } from "../lib/talk.js";
import { subtasksHtml } from "../lib/subtasks.js";
import { agentFor, crewFields, viaMedia, holds, mediaUp } from "../lib/crew.js";

const MODE_KEY = "company.star.mode";
const STEP_MS = 3200;       // How it works: one step
const WALL_MS = 5000;       // Wall: the spotlight moves on
const ARC_MAX = 5;          // at most 5 arcs waiting; older ones are dropped (an arc's times: ARC in lib/talk.js)
const TRAIL_MIN_MS = 2000;  // a followed run's trail is re-read at most every 2 s
const GONE_MS = 6000;       // "the task you followed has ended" stays 6 s
const DESKS_MS = 15000;     // v2: re-read /api/desks this often while on screen (a run going quiet is not an event)
const NS = "http://www.w3.org/2000/svg";

const store = {
  get: () => { try { return localStorage.getItem(MODE_KEY); } catch { return null; } },
  set: (v) => { try { localStorage.setItem(MODE_KEY, v); } catch { /* private window: the pick is not kept */ } },
};
const f1 = (n) => Math.round(n * 10) / 10;

export function mountFloor(host, ctx, { full = false } = {}) {
  const { t } = ctx;
  const reduced = reducedMotion();
  const params = new URLSearchParams((location.hash.split("?")[1] || ""));
  const st = {
    overview: null, waiting: [], desks: null, sig: "", linkSig: "",
    mode: full ? "wall" : (["live", "how"].includes(store.get()) ? store.get() : null),
    flow: "feature", i: 0, playing: !reduced, lastStep: 0,
    sel: null, focus: null, spot: null, wallI: -1, lastWall: 0, open: false,
    follow: params.get("follow") || "", gone: 0, trail: null, trailRun: "", trailAt: 0,
    queue: [], arc: null, lit: new Set(), litSig: "", polite: false, tasks: [], roving: "ceo",
    live: null, dock: full && window.innerWidth >= 1100, sub: new Map(),
  };
  let fig = null; // {nodes: Map id → {id, x, y, k, kind, g, cone, rings[], more, sym, count, name}, order, box}

  // ---- the section (built once) ----
  const product = ctx.meta?.product || "";
  const keysText = full ? t("floor.keys") : t("floor.keys_inline");
  const toastRegion = html`<div class="floor__toasts" data-floor-toasts aria-live="polite" aria-label="${t("floor.toast.region")}"></div>`;
  if (full) {
    document.documentElement.classList.add("is-floor-full");
    render(host, html`<div class="floor floor--full" data-floor>
      <header class="floor__top">
        <h1 class="floor__title">${t("star.title")} <span class="floor__product">${product}</span></h1>
        ${ctx.v2 ? html`<span class="floor__live" data-floor-live><span class="floor__dot"></span><span data-floor-live-text></span></span>` : ""}
        <div class="floor__tools">
          <div class="seg" role="group" aria-label="${t("floor.mode")}">
            <button type="button" class="seg__btn" data-floor-mode="wall" aria-pressed="true">${t("floor.mode.wall")}</button>
            <button type="button" class="seg__btn" data-floor-mode="inspect" aria-pressed="false">${t("floor.mode.inspect")}</button>
          </div>
          <select class="select floor__pick" data-floor-pick aria-label="${t("floor.follow_label")}"></select>
          <button type="button" class="btn btn--secondary" data-floor-tasks aria-pressed="false" aria-controls="floor-panel">${raw(icon("list"))}<span data-floor-tasks-n></span></button>
          ${ctx.v2 ? html`<div class="floor__disp" data-floor-disp></div>` : ""}
          <button type="button" class="btn btn--secondary" data-floor-dock-toggle aria-controls="floor-dock" aria-pressed="true" aria-label="${t("floor.dock.toggle")}" title="${t("floor.dock.toggle")}">${raw(icon("alert"))}<span data-floor-dock-n></span></button>
          <button type="button" class="btn btn--secondary btn--icon" data-floor-fs aria-label="${t("floor.fullscreen")}" title="${t("floor.fullscreen")}">${raw(icon("expand"))}</button>
          <a class="btn btn--quiet btn--icon" href="#/command" aria-label="${t("floor.full_exit")}" title="${t("floor.full_exit")}">${raw(icon("close"))}</a>
        </div>
      </header>
      <p class="floor__strip" data-floor-strip aria-live="polite"></p>
      <div class="floor__main" data-floor-main>
        <div class="floor__stage" data-floor-stage role="group" aria-label="${t("floor.label")}" aria-describedby="floor-keys">
          <svg class="iso floor__svg" data-floor-svg preserveAspectRatio="xMidYMid meet" xmlns="http://www.w3.org/2000/svg"></svg>
          ${toastRegion}
        </div>
        <aside class="floor__panel" id="floor-panel" data-floor-panel aria-labelledby="floor-panel-h" hidden>
          <h2 class="floor__panel-h" id="floor-panel-h" data-floor-panel-h></h2>
          <p class="floor__note" data-floor-note hidden></p>
          <div class="floor__cards" data-floor-cards></div>
          <p class="floor__more" data-floor-more hidden></p>
        </aside>
        <aside class="floor__dock" id="floor-dock" data-floor-dock aria-labelledby="floor-dock-h"><h2 class="floor__dock-h sr-only" id="floor-dock-h" data-floor-dock-h></h2><div data-floor-dock-body></div></aside>
      </div>
      <footer class="floor__bottom">
        <p class="floor__caption" data-floor-caption aria-live="off"></p>
        <p class="floor__keys" id="floor-keys">${keysText}</p>
      </footer>
      <div class="sr-only"><h2>${t("floor.list")}</h2><ul data-floor-list></ul></div>
    </div>`);
  } else {
    render(host, section(t("star.title"), html`<div class="floor floor--inline" data-floor>
        <div class="floor__bar">
          <div class="seg" role="group" aria-label="${t("star.mode")}">
            <button type="button" class="seg__btn" data-star-mode="live" aria-pressed="false">${t("star.mode.live")}</button>
            <button type="button" class="seg__btn" data-star-mode="how" aria-pressed="false">${t("star.mode.how")}</button>
          </div>
          <div class="floor__how" data-floor-how hidden>
            <label class="floor__flow"><span class="floor__flow-label">${t("star.flow")}</span>
              <select class="select" data-floor-flow></select></label>
            <div class="floor__steps">
              <button type="button" class="btn btn--secondary btn--icon floor__prev" data-floor-step="-1" aria-label="${t("star.prev")}" title="${t("star.prev")}">${raw(icon("chevron"))}</button>
              <button type="button" class="btn btn--secondary floor__play" data-floor-play aria-pressed="false"></button>
              <button type="button" class="btn btn--secondary btn--icon floor__next" data-floor-step="1" aria-label="${t("star.next")}" title="${t("star.next")}">${raw(icon("chevron"))}</button>
              <span class="floor__count num" data-floor-count></span>
            </div>
          </div>
          <a class="btn btn--secondary floor__open" href="#/command?full">${raw(icon("expand"))}${t("floor.full")}</a>
        </div>
        <div class="floor__stage" data-floor-stage tabindex="0" role="group" aria-label="${t("floor.label")}" aria-describedby="floor-keys">
          <svg class="iso floor__svg" data-floor-svg preserveAspectRatio="xMidYMid meet" xmlns="http://www.w3.org/2000/svg"></svg>
          ${toastRegion}
        </div>
        <div class="floor__foot">
          <div class="floor__lines">
            <p class="floor__caption" data-floor-caption aria-live="off"></p>
          </div>
          <div class="floor__info" data-floor-info hidden></div>
        </div>
        <div class="floor__meta">
          <p class="floor__keys" id="floor-keys">${keysText}</p>
          <a class="floor__credit" href="https://iso-glow.vercel.app" target="_blank" rel="noopener noreferrer">${t("star.credit")}</a>
        </div>
        <div class="sr-only"><h3>${t("floor.list")}</h3><ul data-floor-list></ul></div>
      </div>`, "", "sec-floor"));
  }
  const q = (sel) => host.querySelector(sel);
  const el = {
    root: q("[data-floor]"), svg: q("[data-floor-svg]"), stage: q("[data-floor-stage]"), caption: q("[data-floor-caption]"),
    toasts: q("[data-floor-toasts]"), list: q("[data-floor-list]"), info: q("[data-floor-info]"), how: q("[data-floor-how]"),
    flow: q("[data-floor-flow]"), play: q("[data-floor-play]"), count: q("[data-floor-count]"), main: q("[data-floor-main]"),
    panel: q("[data-floor-panel]"), panelH: q("[data-floor-panel-h]"), note: q("[data-floor-note]"), cards: q("[data-floor-cards]"),
    more: q("[data-floor-more]"), pick: q("[data-floor-pick]"), tasksBtn: q("[data-floor-tasks]"), tasksN: q("[data-floor-tasks-n]"),
    fs: q("[data-floor-fs]"), strip: q("[data-floor-strip]"), dock: q("[data-floor-dock]"), dockH: q("[data-floor-dock-h]"),
    dockBody: q("[data-floor-dock-body]"), dockBtn: q("[data-floor-dock-toggle]"), dockN: q("[data-floor-dock-n]"), liveText: q("[data-floor-live-text]"), live: q("[data-floor-live]"),
  };

  // ---- data: one list of running tasks ----
  const agencyOn = () => Boolean(ctx.meta?.modules?.agency);
  const hired = () => new Set(Object.keys(st.overview?.seats?.roles || {}));
  const v2 = () => Boolean(ctx.v2 && st.desks && st.desks.mode === "v2");
  const nameOf = (id) => (id === "ceo" ? t("floor.you") : id.startsWith("crew:") ? t(`crew.${id.slice(5)}`) : roleName(id));
  const agentOf = (role) => (!fig ? null : agentFor(role, (id) => fig.nodes.has(id)));
  const modelOf = (seat) => String(seat || "").split(" · ").pop() || "";
  const shortWork = (w) => String(w || "").replace(/^\d{4}-\d{2}-\d{2}-/, "");

  function readTasks() {
    const out = [];
    if (v2()) {
      Object.entries(st.desks.roles || {}).forEach(([role, d]) => {
        [...(d.runs || []), ...(d.lost || [])].forEach((r) => {
          const status = r.state === "lost" ? "lost" : r.state === "stalled" || r.state === "unknown" ? "quiet" : "working";
          out.push({
            id: r.run, role, agent: agentOf(role), status, task: r.task || "", work: r.work || "",
            title: (r.title && r.title !== r.task ? r.title : [shortWork(r.work), r.task].filter(Boolean).join(" · ")) || t("floor.card.untitled"),
            model: modelOf(r.seat), family: r.family || "", machine: r.state === "remote" ? r.machine_name || "" : "",
            quietMin: Math.max(1, Math.round((r.last_seen_s || 0) / 60)), started: Date.parse(r.started) || Date.now(),
            phase: r.phase && r.phase.of ? r.phase : null, prepare: Boolean(r.prepare), dispatch: r.dispatch || null,
            ...crewFields(r),
          });
        });
      });
    } else {
      const now = Date.now();
      (st.overview?.running || []).forEach((r) => {
        out.push({
          id: `${r.slug}|${r.role}|${r.task || ""}|${r.since}`, role: r.role, agent: agentOf(r.role), status: "working",
          task: r.task || "", work: r.slug || "", title: [shortWork(r.slug), r.task].filter(Boolean).join(" · ") || t("floor.card.untitled"),
          model: modelOf(r.seat), family: r.family || "", machine: "", quietMin: 0,
          started: now - (r.minutes || 0) * 60000, phase: null, prepare: Boolean(r.prepare), dispatch: null, crew: false, brief: "", requester: "",
        });
      });
    }
    const rank = { working: 0, quiet: 1, lost: 2 };
    return out.sort((a, b) => rank[a.status] - rank[b.status] || a.started - b.started);
  }
  const tasksOf = (id) => st.tasks.filter((x) => holds(x, id)); // media holds its crew's runs too
  // v2: only the CEO's questions about work running now (desks.waiting_now); the full list is the Waiting section.
  const ceoNow = () => (v2() ? (st.desks?.waiting_now || []) : st.waiting);
  const ceoWaiting = () => ceoNow().length;
  const isLive = () => full || st.mode === "live";
  // An agent is on when it runs something that is not lost (the CEO always is), media also while its crew works;
  // How it works lights a step's two.
  function onSet() {
    const s = new Set(["ceo"]);
    if (!isLive()) { const [a, b] = steps()[st.i] || []; if (a) s.add(a); if (b) s.add(b); return s; }
    st.tasks.forEach((x) => {
      if (x.status === "lost") return;
      if (x.agent) s.add(x.agent);
      if (x.crew && fig && fig.nodes.has("media")) s.add("media"); // the agency's work is media's work
    });
    return s;
  }
  const busyIds = () => fig ? fig.order.filter((id) => id !== "ceo" && tasksOf(id).some((x) => x.status !== "lost")) : [];
  const followed = () => (st.follow ? st.tasks.find((x) => x.id === st.follow) || null : null);

  // ---- drawing ----
  function agentSvg(n) {
    const rings = Array.from({ length: RING.max }, (_, i) => `<ellipse class="holo-ring" cy="${ringY(i)}" rx="${RING.rx}" ry="${RING.ry}" hidden><title></title></ellipse>`).join("");
    return `<g class="holo-agent holo-agent--${n.kind}" data-agent="${esc(n.id)}" role="button" tabindex="-1" transform="translate(${f1(n.x)} ${f1(n.y)}) scale(${n.k})">`
      + (full ? `<title class="holo-need"></title>` : "")
      + `<ellipse class="holo-halo" cy="-34" rx="62" ry="48" filter="url(#iso-bloom)"/>`
      + `<path class="holo-pad-side" d="M${-PAD.rx} 0V${PAD.side}A${PAD.rx} ${PAD.ry} 0 0 0 ${PAD.rx} ${PAD.side}V0Z"/>`
      + `<ellipse class="holo-pad" rx="${PAD.rx}" ry="${PAD.ry}"/>`
      + `<ellipse class="holo-core" rx="${PAD.core}" ry="${f1(PAD.core * PAD.ry / PAD.rx)}"/>`
      + `<path class="holo-cone" d="M0 0"/>`
      + `<g class="holo-rings">${rings}<text class="holo-more" x="${RING.rx + 6}" y="${ringY(RING.max - 1) + 4}"></text></g>`
      + `<g class="holo-sym" transform="translate(0 ${-stackTop(0) - 16})"><g class="holo-turn">${symbolOf(n.id)}</g></g>`
      + `<text class="holo-name" y="${PAD.ry + PAD.side + 3}" dominant-baseline="hanging" text-anchor="middle">${esc(nameOf(n.id))}<tspan class="holo-count"></tspan></text>`
      + `</g>`;
  }

  function build() {
    const h = hired();
    const extra = [...h].filter((id) => !(id in SYMBOL));
    const lay = layoutFloor({ hired: h, agency: agencyOn(), extra });
    const nodes = new Map(lay.nodes.map((n) => [n.id, { ...n }]));
    let s = glowDefs() + `<defs><linearGradient id="floor-cone" x1="0" y1="1" x2="0" y2="0"><stop class="holo-stop" offset="0"/><stop class="holo-stop holo-stop--end" offset="1"/></linearGradient></defs>`;
    if (lay.zone) {
      const z = lay.zone;
      s += `<rect class="holo-zone" x="${f1(z.x)}" y="${f1(z.y)}" width="${f1(z.w)}" height="${f1(z.h)}" rx="18"/>`
        + `<text class="holo-zone-tag" x="${f1(z.x + z.w / 2)}" y="${f1(z.y + z.h + 20)}" text-anchor="middle">${esc(t("floor.agency"))}</text>`;
    }
    s += `<g class="holo-links" data-links></g>`;
    lay.nodes.slice().sort((a, b) => a.y - b.y).forEach((n) => { s += agentSvg(n); });
    s += `<g class="holo-talk" data-talk></g>`;
    el.svg.setAttribute("viewBox", `${f1(lay.box.x)} ${f1(lay.box.y)} ${f1(lay.box.w)} ${f1(lay.box.h)}`);
    el.svg.innerHTML = s;
    el.svg.querySelectorAll("[data-agent]").forEach((g) => {
      const n = nodes.get(g.dataset.agent);
      Object.assign(n, {
        g, cone: g.querySelector(".holo-cone"), rings: [...g.querySelectorAll(".holo-ring")], more: g.querySelector(".holo-more"),
        sym: g.querySelector(".holo-sym"), count: g.querySelector(".holo-count"), symT: "", coneD: "",
      });
    });
    // Reading order for the arrows: back to front, then across (start to end in the reader's direction).
    const order = lay.nodes.slice().sort((a, b) => a.y - b.y || a.x - b.x).map((n) => n.id);
    fig = { nodes, order, box: lay.box, links: el.svg.querySelector("[data-links]"), talk: el.svg.querySelector("[data-talk]") };
    st.linkSig = "";
    st.arc = null; // its drawing went with the old svg
    st.lit = new Set();
    st.litSig = "";
    setRoving(order.includes(st.roving) ? st.roving : "ceo");
    fitRoom();
  }

  // ---- room for the talk toasts (QA-BUG-01): the drawing keeps out of their corner, sized for the most they show
  // (3, two-line titles: the region's max-height), so a toast never covers a role nor takes its clicks. The viewBox
  // changes only with the floor's size or a name's width, never when a toast comes or goes. ----
  function roomRects() {
    const top = -(stackTop(RING.max) + 40), bot = PAD.ry + PAD.side; // the tallest stack, its lit symbol included
    return [...fig.nodes.values()].map((n) => {
      let b = null;
      try { const nb = n.g.querySelector(".holo-name")?.getBBox(); if (nb && nb.width) b = nb; } catch { /* not drawn yet */ }
      const x0 = Math.min(-PAD.rx, b ? b.x : 0), x1 = Math.max(RING.rx + 22, b ? b.x + b.width : 0);
      const y1 = b ? Math.max(bot, b.y + b.height) : bot + 24;
      return { x: n.x + n.k * x0, y: n.y + n.k * top, w: n.k * (x1 - x0), h: n.k * (y1 - top) };
    });
  }
  function fitRoom() {
    if (!fig) return;
    let v = fig.box;
    const sv = el.svg.getBoundingClientRect();
    if (ctx.v2 && el.toasts && sv.width > 0 && sv.height > 0) {
      const rtl = getComputedStyle(el.stage).direction === "rtl";
      const rr = el.toasts.getBoundingClientRect();
      const most = parseFloat(getComputedStyle(el.toasts).maxHeight) || 0;
      const gap = 8;
      const room = full
        ? { edge: "bottom", h: sv.bottom - (rr.bottom - most - gap) }
        : { edge: "top", h: rr.top + most + gap - sv.top };
      room.rtl = rtl;
      room.w = rtl ? sv.right - (rr.left - gap) : rr.right + gap - sv.left;
      const cap = parseFloat(getComputedStyle(el.svg).maxHeight);
      const view = full ? { w: sv.width, h: sv.height, fit: "meet" } : { w: sv.width, h: Number.isFinite(cap) ? cap : Infinity, fit: "width" };
      v = toastRoom(fig.box, roomRects(), view, room);
    }
    const vb = [v.x, v.y, v.w, v.h].map(f1).join(" ");
    if (el.svg.getAttribute("viewBox") !== vb) el.svg.setAttribute("viewBox", vb);
  }

  // The stack top of an agent (screen units): where arcs start and land.
  function topOf(id) {
    const n = fig.nodes.get(id);
    return [n.x, n.y - n.k * (stackTop(Math.min(tasksOf(id).length, RING.max)) + 10)];
  }

  function paintLinks(on) {
    const pairs = [];
    if (isLive()) {
      [...on].forEach((id) => {
        if (id === "ceo" || !fig.nodes.has(id)) return;
        const isOn = (x) => on.has(x) && fig.nodes.has(x);
        if (id === "media") { // to whoever asked for its work; the org chart only when nobody known
          mediaUp(st.tasks, (x) => fig.nodes.has(x), () => managerOf(id, isOn)).forEach((m) => pairs.push([m, id]));
          return;
        }
        const m = managerOf(id, isOn);
        if (m && fig.nodes.has(m)) pairs.push([m, id]);
      });
    } else {
      const [a, b] = steps()[st.i] || [];
      if (a && b && a !== b && fig.nodes.has(a) && fig.nodes.has(b)) pairs.push([a, b]);
    }
    const sig = pairs.map((p) => p.join(">")).join(",");
    if (sig !== st.linkSig) {
      st.linkSig = sig;
      fig.links.innerHTML = pairs.map(([a, b]) => {
        const A = fig.nodes.get(a), B = fig.nodes.get(b);
        const d = `M${f1(A.x)} ${f1(A.y)}L${f1(B.x)} ${f1(B.y)}`;
        return `<g data-link="${esc(a)}|${esc(b)}"><path class="holo-link" d="${d}"/><path class="holo-flow" d="${d}"/></g>`;
      }).join("");
    }
    const ft = followed();
    fig.links.querySelectorAll("[data-link]").forEach((g) => {
      const [a, b] = g.dataset.link.split("|");
      const dim = ft ? !holds(ft, a) && !holds(ft, b) : Boolean(full && st.focus && st.mode === "inspect" && st.focus !== a && st.focus !== b);
      g.classList.toggle("is-dim", dim);
    });
  }

  function setText(node, text) { if (node && node.textContent !== text) node.textContent = text; }
  function setAttr(node, name, value) { if (node && node.getAttribute(name) !== value) node.setAttribute(name, value); }

  // works (live rows `f-<slug>`) with an open CEO question: their projectors "need you"
  const needWorks = () => new Set([...(st.live?.running || []), ...(st.live?.waiting || [])].filter((r) => r.waiting > 0).map((r) => r.id));
  function paintAgents(on) {
    const ft = followed();
    const live = isLive();
    const needs = full ? needWorks() : new Set();
    fig.nodes.forEach((n, id) => {
      const ts = live ? tasksOf(id) : [];
      const isOn = on.has(id);
      const lit = isOn || st.lit.has(id); // working, or talking (an arc in flight, an open ask): glows the same
      const vacant = !live ? false : id !== "ceo" && id !== "orchestrator" && !id.startsWith("crew:") && !hired().has(id) && !(id === "media" && agencyOn());
      const dim = ft ? !holds(ft, id) : Boolean(full && st.mode === "inspect" && st.focus && st.focus !== id);
      n.g.classList.toggle("is-on", lit);
      n.g.classList.toggle("is-talk", st.lit.has(id));
      n.g.classList.toggle("is-vacant", vacant && !lit);
      n.g.classList.toggle("is-dim", dim);
      const needsYou = full && live && (id === "ceo" ? st.waiting.length > 0 : ts.some((x) => x.work && needs.has(`f-${x.work}`)) || st.waiting.some((w) => w.role === id));
      n.g.classList.toggle("is-needs", needsYou);
      setText(n.g.querySelector(":scope > title.holo-need"), needsYou ? t("floor.needs_you") : "");
      n.g.classList.toggle("is-spot", st.spot === id || (full && st.mode === "inspect" && st.focus === id) || (!full && st.sel === id));
      const shown = ts.slice(0, RING.max);
      n.rings.forEach((r, i) => {
        const x = shown[i];
        r.toggleAttribute("hidden", !x);
        if (!x) return;
        setAttr(r, "data-run", x.id);
        r.classList.toggle("is-quiet", x.status === "quiet");
        r.classList.toggle("is-lost", x.status === "lost");
        r.classList.toggle("is-followed", x.id === st.follow);
        setText(r.firstChild, x.title);
      });
      setText(n.more, ts.length > RING.max ? t("floor.more_rings", { n: fmtNumber(ts.length - RING.max) }) : "");
      const top = stackTop(shown.length);
      setAttr(n.sym, "transform", `translate(0 ${-top - 16}) scale(${lit && id !== "ceo" ? 1.3 : 1})`);
      // the cone keeps its shape when the agent goes dark: CSS fades it out (floor.css, .holo-agent:not(.is-on))
      if (lit || n.cone.getAttribute("d") === "M0 0") setAttr(n.cone, "d", `M-22 0L-30 ${-top - 46}L30 ${-top - 46}L22 0Z`);
      const count = id === "ceo" ? (live && ceoWaiting() ? ` · ${t("floor.ceo_waiting", { n: fmtNumber(ceoWaiting()) })}` : "")
        : ts.length ? ` · ${fmtNumber(ts.length)}` : "";
      setText(n.count, count);
      const state = id === "ceo" ? (ceoWaiting() ? t("floor.state.waiting", { n: fmtNumber(ceoWaiting()) }) : t("floor.state.idle"))
        : vacant ? t("floor.state.vacant") : ts.length ? t("floor.state.working", { n: fmtNumber(ts.length) }) : t("floor.state.idle");
      setAttr(n.g, "aria-label", `${nameOf(id)}, ${state}${needsYou ? `, ${t("floor.needs_you")}` : ""}`);
      if (full) setAttr(n.g, "aria-pressed", String(st.mode === "inspect" && st.focus === id));
    });
  }

  function paintList() {
    render(el.list, fig.order.map((id) => {
      const ts = tasksOf(id);
      const titles = ts.map((x) => x.title).join(" · ");
      return html`<li>${nameOf(id)}: ${ts.length === 1 ? t("floor.list.tasks_one", { titles })
        : ts.length ? t("floor.list.tasks", { n: fmtNumber(ts.length), titles })
        : id === "ceo" && ceoWaiting() ? t("floor.state.waiting", { n: fmtNumber(ceoWaiting()) }) : t("floor.state.idle")}</li>`;
    }));
  }

  // ---- durations, cards, trail ----
  // File mode knows a start only to the minute (overview `minutes`): no seconds there.
  function dur(ms) {
    const s = Math.max(0, Math.floor(ms / 1000)), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    if (h) return t("floor.dur.h", { h: fmtNumber(h), m: fmtNumber(m) });
    if (!v2()) return t("floor.dur.min", { m: fmtNumber(m) });
    if (m) return t("floor.dur.m", { m: fmtNumber(m), s: fmtNumber(s % 60) });
    return t("floor.dur.s", { s: fmtNumber(s) });
  }
  const statusText = (x) => (x.status === "lost" ? t("floor.card.lost") : x.status === "quiet"
    ? t("floor.card.quiet", { n: fmtNumber(x.quietMin) }) : x.machine ? t("floor.card.remote", { machine: x.machine }) : t("floor.card.working"));
  const nextName = (r) => (r === "done" ? t("floor.trail.done") : nameOf(r));
  const whoOf = (x) => nameOf(x.crew ? x.role : x.agent || x.role);
  // a crew run's agency brief, and who asked for it
  const briefOf = (x) => (x.brief || x.requester ? html`<span class="fcard__brief">${x.brief ? html`<span lang="en" dir="auto">${x.brief}</span>` : ""}${x.brief && x.requester ? " · " : ""}${x.requester ? t("floor.card.for", { who: nameOf(x.requester) }) : ""}</span>` : "");

  function stepText(s) {
    const to = s.to ? nameOf(s.to) : "";
    let w;
    if (s.kind === "created") w = t("floor.step.created");
    else if (s.kind === "run") w = s.task ? t("floor.step.run", { task: s.task }) : t("floor.step.run_plain");
    else if (s.kind === "prepare") w = t("floor.step.prepare");
    else if (s.kind === "ask") w = t("floor.step.ask", { to });
    else if (s.kind === "answer") w = t("floor.step.answer", { to });
    else if (s.kind === "handoff") w = t("floor.step.handoff", { to });
    else w = has(`item.status.${s.status}`) ? t(`item.status.${s.status}`) : String(s.status || s.kind);
    return `${nameOf(s.role)} · ${w}${s.n > 1 ? ` · ${t("floor.step.times", { n: fmtNumber(s.n) })}` : ""}`;
  }

  // "started: <rule>" on a card or a trail step, the dispatcher's English why as its title (PLAN D15)
  const ruleText = (rule) => (has(`dispatch.rule.${rule}`) ? t(`dispatch.rule.${rule}`) : rule);
  const disp = (d) => (d ? html`<span title="${d.why || ""}">· ${t("floor.card.dispatched", { why: ruleText(d.rule) })}</span>` : "");

  function trailHtml(x) {
    const tr = st.trail && st.trailRun === x.id ? st.trail : null;
    if (!v2() || x.crew) return "";
    if (!tr) return html`<p class="fcard__loading">${t("floor.trail.loading")}</p>`;
    const chips = [];
    if (tr.more) chips.push(html`<li class="fstep fstep--more">${t("floor.trail.more", { n: fmtNumber(tr.more) })}</li>`);
    (tr.steps || []).forEach((s) => chips.push(html`<li class="fstep">${stepText(s)}</li>`));
    if (tr.now) chips.push(html`<li class="fstep fstep--now" aria-current="step">${nameOf(tr.now.role)}${tr.now.task ? html` · ${mono(tr.now.task)}` : ""}${tr.now.kind === "prepare" ? ` · ${t("floor.card.prepare")}` : ""} · ${t("floor.trail.now")} ${disp(tr.now.dispatch)}</li>`);
    (tr.next || []).forEach((r) => chips.push(html`<li class="fstep fstep--next">${nextName(r)}</li>`));
    return html`<div class="fcard__trail"><h3 class="fcard__trail-h">${t("floor.trail")}</h3><ol class="ftrail">${chips}</ol></div>`;
  }

  function card(x) {
    const ft = st.follow;
    const hot = ft ? ft === x.id : st.focus ? st.focus === x.agent : false;
    const dim = ft ? ft !== x.id : false;
    const pct = x.phase ? Math.round((100 * x.phase.n) / x.phase.of) : 0;
    const sub = x.work ? html`<button type="button" class="btn btn--quiet btn--sm" data-floor-sub="f-${x.work}" aria-expanded="${String(st.sub.get(`f-${x.work}`)?.open === true)}" aria-controls="fsub-${x.work}">${t("work.tasks")}</button>
      <div id="fsub-${x.work}"${st.sub.get(`f-${x.work}`)?.open ? "" : html` hidden`}>${st.sub.get(`f-${x.work}`)?.open && st.sub.get(`f-${x.work}`).rows ? subtasksHtml(st.sub.get(`f-${x.work}`).rows) : ""}</div>` : "";
    return html`<div class="fgroup"><article class="fcard${hot ? " is-hot" : ""}${dim ? " is-dim" : ""}${ft === x.id ? " is-follow" : ""}" data-run="${x.id}" tabindex="0" role="button" aria-pressed="${String(ft === x.id)}">
      <div class="fcard__row"><span class="fcard__who">${whoOf(x)}${x.model ? html` · ${mono(x.model)}` : ""}</span>
        <span class="fcard__st fcard__st--${x.status}"><span class="fcard__dot"></span>${statusText(x)}</span></div>
      <p class="fcard__title" lang="en" dir="auto">${x.title}</p>
      ${briefOf(x)}
      <div class="fcard__row fcard__meta"><span class="num" data-elapsed="${x.started}">${dur(Date.now() - x.started)}</span>${x.phase
        ? html`<span>· ${t("floor.card.phase", { n: fmtNumber(x.phase.n), of: fmtNumber(x.phase.of) })}</span>` : ""}${x.prepare
        ? html`<span>· ${t("floor.card.prepare")}</span>` : ""}${disp(x.dispatch)}</div>
      ${x.phase ? html`<span class="fcard__bar"><span class="fcard__fill" style="inline-size:${pct}%"></span></span>` : ""}
      ${ft === x.id ? trailHtml(x) : ""}
    </article>${sub}</div>`;
  }

  // Full view: the panel lists the tasks that fit (no scroll) and says how many more the picker holds.
  function paintPanel() {
    if (!full) return;
    el.panel.hidden = !st.open;
    el.main.classList.toggle("is-open", st.open);
    el.tasksBtn.setAttribute("aria-pressed", String(st.open));
    setText(el.tasksN, t("floor.tasks", { n: fmtNumber(st.tasks.length) }));
    const ft = followed();
    let list = st.tasks;
    if (ft) list = [ft, ...st.tasks.filter((x) => x !== ft)];
    else if (st.mode === "inspect" && st.focus) list = tasksOf(st.focus);
    setText(el.panelH, ft ? t("floor.panel.follow")
      : st.mode === "inspect" && st.focus ? t("floor.panel.agent", { role: nameOf(st.focus), n: fmtNumber(list.length) })
        : t("floor.panel.running", { n: fmtNumber(st.tasks.length) }));
    el.note.hidden = v2();
    setText(el.note, v2() ? "" : t("floor.panel.file_mode"));
    if (!st.open) return;
    if (!ft && st.mode === "inspect" && st.focus === "ceo") {
      setText(el.panelH, t("floor.you"));
      render(el.cards, html`<div class="floor__asks-panel">${ceoAsks()}</div>`);
      return;
    }
    const empty = st.mode === "inspect" && st.focus && !ft ? t("floor.panel.agent_none", { role: nameOf(st.focus) }) : t("floor.panel.none");
    render(el.cards, list.length ? list.map(card) : html`<p class="floor__empty">${empty}</p>`);
    fitCards();
  }
  // Cards that do not fit are hidden behind "n more", except the followed card and a card whose sub-tasks the owner
  // opened: those always stay, and while one is open the list scrolls instead of clipping it.
  function fitCards() {
    const cards = [...el.cards.querySelectorAll(".fgroup")];
    cards.forEach((c) => { c.hidden = false; });
    el.more.hidden = true;
    const kept = (c) => !!c.querySelector('.is-follow,[data-floor-sub][aria-expanded="true"]');
    const scroll = cards.some((c) => c.querySelector('[data-floor-sub][aria-expanded="true"]'));
    el.cards.classList.toggle("is-scroll", scroll);
    const room = el.cards.clientHeight;
    let hidden = 0;
    cards.forEach((c) => { if (c.offsetTop + c.offsetHeight > room + 1 && !kept(c)) { c.hidden = true; hidden++; } });
    if (hidden) {
      el.more.hidden = false;
      setText(el.more, t("floor.panel.more", { n: fmtNumber(hidden) }));
      // the line takes room too: hide one more card if the list now overflows (a scrolling list never needs it)
      const last = cards.filter((c) => !c.hidden).pop();
      if (!scroll && last && el.cards.scrollHeight > el.cards.clientHeight + 1 && !kept(last)) {
        last.hidden = true; setText(el.more, t("floor.panel.more", { n: fmtNumber(hidden + 1) }));
      }
    }
  }

  function paintPick() {
    if (!full) return;
    const opts = [html`<option value="">${t("floor.follow")}</option>`, ...st.tasks.map((x) =>
      html`<option value="${x.id}"${x.id === st.follow ? raw(" selected") : ""}>${whoOf(x)} · ${x.title}</option>`)];
    const sig = `${st.follow}|${st.tasks.map((x) => `${x.id}:${x.title}`).join(",")}|${getLocale()}`;
    if (el.pick.dataset.sig !== sig) { el.pick.dataset.sig = sig; render(el.pick, opts); el.pick.value = st.follow; }
  }

  // The CEO's card (inline card and the full view's panel): the questions the running work asks, each with the Waiting
  // card's own buttons (data-answer / data-approve, handled by views/command.js: the same dialog), and the way to
  // the full Waiting list (in the full view it leaves the full view first).
  function ceoAsks() {
    const ask = (w) => {
      const it = st.waiting.find((x) => x.id === w.id);
      return html`<li><span class="floor__ask-from">${w.from ? roleName(w.from) : ""}</span>
        <span lang="en" dir="auto">${String(w.title || w.question || w.id).slice(0, 160)}</span>
        ${it ? html`<span class="floor__ask-act">${it.kind === "spec" ? html`<button type="button" class="btn btn--primary" data-approve="${it.id}">${raw(icon("check"))}${t("waiting.approve")}</button>` : ""}
          <button type="button" class="btn ${it.kind === "spec" ? "btn--secondary" : "btn--primary"}" data-answer="${it.id}">${t("waiting.answer")}</button></span>` : ""}</li>`;
    };
    return html`<p class="floor__asks-lead">${!ceoWaiting() ? t("star.info.ceo_none") : ceoWaiting() === 1 ? t("star.info.ceo_one")
        : t("star.info.ceo", { n: fmtNumber(ceoWaiting()) })}</p>
      ${ceoWaiting() ? html`<ul class="floor__asks">${ceoNow().map(ask)}</ul>` : ""}
      ${v2() && st.waiting.length ? html`<button type="button" class="btn btn--quiet floor__all" data-floor-waiting>${t("floor.waiting_all", { n: fmtNumber(st.waiting.length) })}</button>` : ""}`;
  }

  // ---- the info card (inline) ----
  function paintInfo() {
    if (full) return;
    const id = st.sel;
    if (!id || !fig.nodes.has(id)) { el.info.hidden = true; render(el.info, ""); return; }
    const ts = tasksOf(id);
    const body = id === "ceo" ? ceoAsks()
      : ts.length ? html`<div class="floor__info-cards">${ts.map((x) => html`<a class="fcard fcard--link" href="#/command?full&follow=${encodeURIComponent(x.id)}">
          <span class="fcard__row"><span class="fcard__who">${x.crew && (x.agent !== x.role || id === "media") ? html`${whoOf(x)} · ` : ""}${x.model ? mono(x.model) : ""}</span><span class="fcard__st fcard__st--${x.status}"><span class="fcard__dot"></span>${statusText(x)}</span></span>
          <span class="fcard__title" lang="en" dir="auto">${x.title}</span>
          ${briefOf(x)}
          <span class="fcard__row fcard__meta"><span class="num" data-elapsed="${x.started}">${dur(Date.now() - x.started)}</span>${x.phase
            ? html`<span>· ${t("floor.card.phase", { n: fmtNumber(x.phase.n), of: fmtNumber(x.phase.of) })}</span>` : ""}${x.prepare
            ? html`<span>· ${t("floor.card.prepare")}</span>` : ""}${disp(x.dispatch)}</span></a>`)}</div>`
        : html`<p>${id.startsWith("crew:") ? t("star.info.crew") : fig.nodes.get(id).g.classList.contains("is-vacant") ? t("star.info.vacant") : t("star.info.idle")}</p>`;
    render(el.info, html`<div class="floor__info-head"><strong>${nameOf(id)}</strong><button type="button" class="btn btn--quiet btn--icon" data-floor-close aria-label="${t("action.close")}">${raw(icon("close"))}</button></div>
      ${body}${!v2() && ts.length ? html`<p class="floor__note">${t("floor.panel.file_mode")}</p>` : ""}`);
    el.info.hidden = false;
  }

  // ---- captions ----
  function caption() {
    const ft = followed();
    if (full && st.follow && !ft) { setText(el.caption, t("floor.caption.follow_gone")); return; }
    if (ft) {
      const tr = st.trail && st.trailRun === ft.id ? st.trail : null;
      const next = tr && (tr.next || [])[0];
      const where = whoOf(ft);
      setText(el.caption, next ? t("floor.caption.follow", { title: ft.title, role: where, next: nextName(next), elapsed: dur(Date.now() - ft.started) })
        : t("floor.caption.follow_last", { title: ft.title, role: where, elapsed: dur(Date.now() - ft.started) }));
      return;
    }
    const who = full && st.mode === "inspect" && st.focus ? st.focus : st.spot;
    if (who === "ceo") {
      setText(el.caption, ceoWaiting() ? t("floor.state.waiting", { n: fmtNumber(ceoWaiting()) }) : t("star.info.ceo_none"));
      return;
    }
    if (who) {
      const ts = tasksOf(who);
      setText(el.caption, ts.length ? t("floor.caption.agent", { role: nameOf(who), titles: [...new Set(ts.map((x) => x.title))].join(" · ") })
        : t("floor.caption.agent_idle", { role: nameOf(who) }));
      return;
    }
    if (!isLive()) return;
    const agents = busyIds().length;
    const n = st.tasks.length;
    const nWaiting = full ? st.waiting.length : ceoWaiting(); // the full view's strip counts st.waiting: say the same number
    const text = agents ? t("floor.caption.summary", {
      agents: agents === 1 ? t("floor.caption.agents_one") : t("floor.caption.agents", { n: fmtNumber(agents) }),
      tasks: n === 1 ? t("floor.caption.tasks_one") : t("floor.caption.tasks", { n: fmtNumber(n) }),
      waiting: fmtNumber(nWaiting) })
      : t("floor.caption.quiet", { waiting: fmtNumber(nWaiting) });
    setText(el.caption, !full && v2() ? `${text} · ${liveStatus() === "live" ? t("floor.live") : t("floor.not_live")}` : text);
  }

  function paintHow() {
    if (full) return;
    el.how.hidden = isLive();
    host.querySelectorAll("[data-star-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.starMode === st.mode)));
    if (isLive()) return;
    const all = steps();
    const [, , file, gate] = all[st.i];
    const key = `flows.${stepsKey()}.${st.i + 1}`;
    render(el.caption, html`${gate ? pill(t("star.gate"), "warn") : ""} <strong class="floor__caption-title">${t(`${key}.title`)}</strong> <span>${t(`${key}.text`)}</span>${file ? html` ${mono(file)}` : ""}`);
    el.count.textContent = t("star.step", { n: fmtNumber(st.i + 1), total: fmtNumber(all.length) });
    el.play.textContent = st.playing ? t("star.pause") : t("star.play");
    el.play.setAttribute("aria-pressed", String(st.playing));
  }

  function paintTop() {
    if (!full) return;
    host.querySelectorAll("[data-floor-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.floorMode === st.mode)));
    if (el.liveText) {
      const s = liveStatus();
      el.live.classList.toggle("is-live", s === "live");
      setText(el.liveText, s === "live" ? t("floor.live") : t("floor.not_live"));
    }
    const fs = Boolean(document.fullscreenElement);
    setAttr(el.fs, "aria-label", fs ? t("floor.fullscreen_exit") : t("floor.fullscreen"));
    setAttr(el.fs, "title", fs ? t("floor.fullscreen_exit") : t("floor.fullscreen"));
    const w = st.waiting.length;
    const rows = [...(st.live?.running || []), ...(st.live?.waiting || [])];
    const running = v2() ? (st.live?.running || []).length : (st.overview?.running || []).length; // v1 has no live rows: the overview's
    const stopped = v2() ? rows.filter((r) => r.waiting > 0).length : 0;
    setText(el.strip, t("floor.strip", { running: fmtNumber(running), waiting: fmtNumber(w), stopped: fmtNumber(stopped) }));
    setText(el.dockH, t("floor.dock.title", { n: fmtNumber(w) }));
    setText(el.dockN, fmtNumber(w));
    el.dock.hidden = !st.dock;
    el.main.classList.toggle("has-dock", st.dock);
    setAttr(el.dockBtn, "aria-pressed", String(st.dock));
  }

  function paint() {
    if (!fig) return;
    st.tasks = isLive() ? readTasks() : [];
    if (full && st.follow && !followed() && !st.gone && (st.desks || !ctx.v2)) st.gone = Date.now() + GONE_MS;
    const on = onSet();
    st.lit = talkSet();
    st.litSig = [...st.lit].sort().join(",");
    paintLinks(on);
    paintAgents(on);
    paintPanel();
    paintPick();
    paintInfo();
    paintTop();
    if (!full) paintHow();
    if (isLive()) caption();
    paintList();
    fitRoom(); // a name that grew (the CEO's waiting count) may reach the toasts' corner
  }

  // ---- the trail of the followed run (v2) ----
  async function loadTrail(force = false) {
    const id = st.follow;
    if (!id || !ctx.v2 || !followed() || followed().crew) return; // a crew run has no trail in this product
    const now = Date.now();
    if (!force && st.trailRun === id && now - st.trailAt < TRAIL_MIN_MS) return;
    st.trailAt = now;
    try {
      const tr = await ctx.get(`trail/${encodeURIComponent(id)}`);
      if (!fig || st.follow !== id) return;
      st.trail = tr && tr.mode === "v2" ? tr : null;
      st.trailRun = id;
      paint();
    } catch { /* keep the last trail; the next change tries again */ }
  }

  async function loadDesks() {
    try {
      const d = await ctx.get("desks");
      if (!fig) return;
      st.desks = d;
      paint();
      fillToasts();
      loadTrail();
    } catch { /* keep the last desks; the next change or poll tries again */ }
  }

  // ---- communications: one arc at a time ----
  function queueTalk(changes) {
    changes.forEach((c) => {
      if (!c.from || !c.to || !fig) return;
      const kind = c.type === "waiting.opened" ? "ask" : c.type === "waiting.answered" ? "answer" : "handoff";
      const [from, to] = viaMedia(c.from, c.to, agentOf); // the crew never talks to you directly: through media
      st.queue.push({ from, to, kind, item: c.item });
      if (st.queue.length > ARC_MAX) st.queue.splice(0, st.queue.length - ARC_MAX);
    });
  }
  function itemTitle(id) {
    if (!id || !st.desks) return "";
    for (const d of Object.values(st.desks.roles || {})) {
      const hit = [...(d.items || []), ...(d.runs || [])].find((x) => x.id === id || x.item === id);
      if (hit && hit.title) return hit.title;
    }
    return "";
  }
  // The agents that glow for talking (lib/talk.js): both ends of the arc in flight and, live, of every open ask about
  // running work (v2 desks). relight() repaints the agents only when that set changes (an arc starts, fades, ends).
  const talkSet = () => talking(st.arc, isLive() && v2() ? openAsks(st.desks).map(([a, b]) => viaMedia(a, b, agentOf)) : [], agentOf);
  function relight() {
    if (!fig) return;
    const s = talkSet(), sig = [...s].sort().join(",");
    if (sig === st.litSig) return;
    st.lit = s;
    st.litSig = sig;
    paintAgents(onSet());
  }
  function startArc(job, now) {
    if (job.words !== false) addToast(job, now);
    const a = agentOf(job.from), b = agentOf(job.to);
    // under reduced motion (or with an end not drawn) nothing travels, but both ends still glow for the arc's life
    st.arc = { from: job.from, to: job.to, t0: now, stage: "fly", g: null };
    if (!reduced && a && b && a !== b) {
      const [fx, fy] = topOf(a), [tx, ty] = topOf(b);
      const mx = (fx + tx) / 2, my = Math.min(fy, ty) - 90 - Math.abs(fx - tx) * 0.15;
      const g = document.createElementNS(NS, "g");
      g.setAttribute("class", "holo-arc");
      const d = `M${f1(fx)} ${f1(fy)}Q${f1(mx)} ${f1(my)} ${f1(tx)} ${f1(ty)}`;
      const ring = job.kind === "handoff";
      g.innerHTML = `<path class="holo-arc__under" d="${d}" filter="url(#iso-bloom)"/><path class="holo-arc__line" d="${d}" pathLength="1000" stroke-dasharray="1000" stroke-dashoffset="1000"/>`
        + (ring ? `<ellipse class="holo-ring is-followed holo-arc__dot" rx="${RING.rx}" ry="${RING.ry}"/>` : `<circle class="holo-spark holo-arc__dot" r="4"/>`);
      fig.talk.appendChild(g);
      const line = g.querySelector(".holo-arc__line");
      Object.assign(st.arc, { g, line, dot: g.querySelector(".holo-arc__dot"), len: line.getTotalLength(), ring });
    }
    relight();
  }
  function endArc() {
    if (!st.arc) return;
    st.arc.g?.remove();
    st.arc = null;
    relight();
  }
  function stepArc(now) {
    const arc = st.arc;
    if (!arc) {
      const job = st.queue.shift();
      if (job) startArc(job, now);
      return;
    }
    const e = now - arc.t0;
    const stage = arcStage(e);
    if (arc.g && arc.stage === "fly") { // one last frame at k = 1 when it leaves "fly"
      arc.line.setAttribute("stroke-dashoffset", String(f1(1000 * (1 - Math.min(1, e / ARC.draw)))));
      const k = Math.min(1, e / ARC.move), ease = k < 0.5 ? 2 * k * k : 1 - ((-2 * k + 2) ** 2) / 2;
      const p = arc.line.getPointAtLength(arc.len * ease);
      arc.dot.setAttribute("cx", f1(p.x));
      arc.dot.setAttribute("cy", f1(arc.ring ? p.y + 10 : p.y));
    }
    if (stage === arc.stage) return;
    arc.stage = stage;
    if (stage === "fade") arc.g?.classList.add("is-fading");
    if (stage === "done") { arc.g?.remove(); st.arc = null; }
    relight(); // the ends go dark as the arc starts to fade (their CSS transition fades them with it)
  }

  // ---- the talk toasts (lib/talk.js times them): who → who, the item's title, at the stage's bottom start ----
  const tq = toasts();
  const glyph = (id) => `<svg class="ftoast__sym" viewBox="-16 -16 32 32" aria-hidden="true" focusable="false">${symbolOf(id)}</svg>`;
  const toastNode = (id) => el.toasts?.querySelector(`[data-toast="${id}"]`) || null;
  function fillToasts() {
    tq.list().forEach((x) => {
      const msg = toastNode(x.id)?.querySelector("[data-toast-msg]");
      if (!msg) return;
      setText(msg, itemTitle(x.job.item));
      setAttr(msg, "lang", titleLang(msg.textContent));
    });
  }
  function addToast(job, now) {
    if (!el.toasts) return;
    const { toast, dropped } = tq.add(job, now);
    dropped.forEach(removeToast);
    const from = agentOf(job.from) || job.from, to = agentOf(job.to) || job.to;
    const node = document.createElement("div");
    node.className = "ftoast";
    node.dataset.toast = toast.id;
    render(node, html`<p class="ftoast__who">${raw(glyph(from))}<strong>${nameOf(from)}</strong><span class="ftoast__arrow" aria-hidden="true">${t("floor.toast.arrow")}</span><span class="sr-only">${t("floor.toast.to")}</span>${raw(glyph(to))}<strong>${nameOf(to)}</strong><span class="ftoast__kind">${t(`floor.talk.${job.kind}`)}</span></p>
      <p class="ftoast__msg" lang="${titleLang(itemTitle(job.item))}" dir="auto" data-toast-msg>${itemTitle(job.item)}</p>
      <button type="button" class="btn btn--quiet btn--icon ftoast__close" data-toast-close aria-label="${t("floor.toast.dismiss")}" title="${t("floor.toast.dismiss")}">${raw(icon("close"))}</button>`);
    const hold = (why, on) => tq.hold(toast.id, why, on, performance.now());
    node.addEventListener("pointerenter", () => hold("hover", true));
    node.addEventListener("pointerleave", () => hold("hover", false));
    node.addEventListener("focusin", () => hold("focus", true));
    node.addEventListener("focusout", (e) => { if (!node.contains(e.relatedTarget)) hold("focus", false); });
    el.toasts.appendChild(node);
  }
  function removeToast(id) {
    const node = toastNode(id);
    if (!node) return;
    if (node.contains(document.activeElement)) { // focus goes to the next toast's close, or back to the floor
      const near = node.nextElementSibling || node.previousElementSibling;
      (near?.querySelector("[data-toast-close]") || fig?.nodes.get(st.roving)?.g || el.stage).focus?.();
    }
    node.remove();
  }
  function dismissToast(id) { removeToast(id); tq.dismiss(id); }
  function tickToasts(now) {
    if (!tq.list().length) return;
    const { fade, gone } = tq.tick(now);
    fade.forEach((id) => toastNode(id)?.classList.add("is-out"));
    gone.forEach(removeToast);
  }

  // ---- How it works (inline) ----
  const flowsShown = () => FLOW_ORDER.filter((f) => f !== "media" || hired().has("media") || agencyOn());
  const stepsKey = () => (st.flow === "media" ? (agencyOn() ? "media" : "mediaShort") : st.flow);
  const steps = () => FLOWS[stepsKey()];
  function fillFlows() {
    if (full) return;
    const shown = flowsShown();
    if (!shown.includes(st.flow)) { st.flow = shown[0]; st.i = 0; }
    render(el.flow, shown.map((f) => html`<option value="${f}"${f === st.flow ? raw(" selected") : ""}>${t(`flows.${f}.name`)}</option>`));
  }
  function stepHow(dlt, manual = true) {
    const n = steps().length;
    st.i = (st.i + dlt + n) % n;
    st.lastStep = performance.now();
    el.caption.setAttribute("aria-live", manual ? "polite" : "off");
    paint();
    const [a, b] = steps()[st.i];
    if (a !== b) { endArc(); st.queue = [{ from: a, to: b, kind: "ask", words: false }]; }
  }

  // ---- actions (pointer and keyboard call the same functions) ----
  const polite = () => { el.caption.setAttribute("aria-live", "polite"); };
  function setMode(m) {
    if (full) {
      st.mode = m;
      st.spot = null;
      st.wallI = -1;
      st.lastWall = performance.now();
      if (m === "wall") { st.focus = null; st.follow = ""; st.trail = null; st.open = false; el.caption.setAttribute("aria-live", "off"); } else polite();
    } else {
      st.mode = m;
      store.set(m);
      st.queue = [];
      endArc();
      st.linkSig = "";
    }
    paint();
  }
  function inspect(id) {
    if (!full) { st.sel = st.sel === id ? null : id; paint(); return; }
    st.follow = ""; st.trail = null; st.gone = 0;
    if (st.mode !== "inspect") { st.mode = "inspect"; st.spot = null; }
    st.focus = st.focus === id ? null : id;
    if (st.focus) st.open = true;
    polite();
    paint();
  }
  function follow(id) {
    if (!full) { location.hash = `#/command?full&follow=${encodeURIComponent(id)}`; return; }
    st.follow = id || "";
    st.gone = 0;
    st.trail = null;
    st.focus = null;
    st.spot = null;
    if (id) { st.mode = "inspect"; st.open = true; }
    polite();
    paint();
    loadTrail(true);
  }
  function openPanel(v) { st.open = v; paint(); }
  // a projector that needs the owner: open the dock and put focus on its first waiting card
  function showDock(role) {
    st.dock = true;
    paintTop();
    const mine = role ? st.waiting.find((w) => w.role === role) : null;
    const c = (mine && [...el.dockBody.querySelectorAll(".wait-card")].find((x) => x.dataset.id === mine.id)) || el.dockBody.querySelector(".wait-card");
    if (c) { c.tabIndex = -1; c.focus(); }
  }
  // a task card's sub-tasks: read once per work (items/<id>), then shown or hidden in place
  async function toggleSub(b) {
    const id = b.dataset.floorSub;
    const cur = st.sub.get(id) || { open: false, rows: null };
    cur.open = !cur.open;
    st.sub.set(id, cur);
    if (cur.open) {
      try { cur.rows = (await ctx.get(`items/${id}`)).children || []; } catch { cur.open = false; }
    }
    if (!fig) return;
    paintPanel();
    const btn = el.cards.querySelector(`[data-floor-sub="${id}"]`);
    btn?.focus();
    if (cur.open) btn?.closest(".fgroup")?.scrollIntoView?.({ block: "nearest" });
  }
  // a refresh: the children are stale: re-read the ones shown now (they stay open); closed ones re-read on reopening
  function refreshSub() {
    const open = [...st.sub].filter(([, c]) => c.open).map(([id]) => id);
    st.sub.forEach((c, id) => { if (!c.open) st.sub.delete(id); });
    open.forEach(async (id) => {
      try { const cur = st.sub.get(id); if (cur) cur.rows = (await ctx.get(`items/${id}`)).children || []; } catch { /* keep the card; the next refresh retries */ }
      if (fig) paintPanel();
    });
  }
  function toggleFullscreen() {
    if (document.fullscreenElement) document.exitFullscreen?.();
    else document.documentElement.requestFullscreen?.().catch(() => { /* refused: the full view still fills the window */ });
  }
  function leave() { location.hash = "#/command"; }

  function setRoving(id) {
    st.roving = id;
    fig.nodes.forEach((n, k) => n.g.setAttribute("tabindex", k === id ? "0" : "-1"));
  }
  const rtl = () => document.documentElement.dir === "rtl";
  function moveFocus(dlt) {
    const pool = busyIds().length ? busyIds() : fig.order;
    const cur = pool.indexOf(st.roving);
    const i = cur < 0 ? (dlt > 0 ? 0 : pool.length - 1) : (cur + dlt + pool.length) % pool.length;
    const id = pool[i];
    setRoving(id);
    fig.nodes.get(id).g.focus();
    if (full) { st.focus = null; inspect(id); }
  }

  const listeners = [];
  const listen = (target, type, fn) => { target.addEventListener(type, fn); listeners.push(() => target.removeEventListener(type, fn)); };

  listen(host, "click", (e) => {
    const close = e.target.closest?.("[data-toast-close]");
    if (close) { dismissToast(close.closest("[data-toast]").dataset.toast); return; }
    const b = e.target.closest?.("[data-star-mode],[data-floor-step],[data-floor-play],[data-floor-close],[data-floor-waiting],[data-floor-mode],[data-floor-tasks],[data-floor-fs],[data-floor-dock-toggle],[data-floor-sub],.holo-ring[data-run],[data-agent],.fcard[data-run]");
    if (!b) return;
    if (b.hasAttribute("data-floor-sub")) { e.stopPropagation(); toggleSub(b); return; }
    if (b.dataset.starMode) setMode(b.dataset.starMode);
    else if (b.dataset.floorStep) stepHow(Number(b.dataset.floorStep));
    else if (b.hasAttribute("data-floor-play")) { st.playing = !st.playing; st.lastStep = performance.now(); paint(); }
    else if (b.hasAttribute("data-floor-close")) { st.sel = null; paint(); el.stage.focus(); }
    else if (b.hasAttribute("data-floor-waiting")) {
      const go = () => document.getElementById("sec-waiting")?.scrollIntoView({ block: "start" });
      if (full) { location.hash = "#/command"; setTimeout(go, 400); } else go();
    }
    else if (b.dataset.floorMode) setMode(b.dataset.floorMode);
    else if (b.hasAttribute("data-floor-tasks")) openPanel(!st.open);
    else if (b.hasAttribute("data-floor-fs")) toggleFullscreen();
    else if (b.hasAttribute("data-floor-dock-toggle")) { st.dock = !st.dock; paintTop(); }
    else if (b.classList.contains("holo-ring")) { e.stopPropagation(); follow(b.dataset.run === st.follow ? "" : b.dataset.run); }
    else if (b.dataset.agent) {
      setRoving(b.dataset.agent); inspect(b.dataset.agent);
      if (full && b.classList.contains("is-needs")) showDock(b.dataset.agent);
    }
    else if (b.dataset.run) follow(b.dataset.run === st.follow ? "" : b.dataset.run);
  });
  if (el.pick) listen(el.pick, "change", () => follow(el.pick.value));
  if (el.flow) listen(el.flow, "change", () => { st.flow = el.flow.value; st.i = 0; stepHow(0); });
  listen(el.stage, "focusin", (e) => { const a = e.target.closest?.("[data-agent]"); if (a) setRoving(a.dataset.agent); });

  const typing = (e) => /^(INPUT|SELECT|TEXTAREA)$/.test(e.target?.tagName || "");
  const arrow = (key) => ({ ArrowDown: 1, ArrowUp: -1, ArrowRight: rtl() ? -1 : 1, ArrowLeft: rtl() ? 1 : -1 })[key];
  function onKey(e) {
    if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || typing(e) || document.querySelector("dialog[open]")) return;
    const tst = e.target.closest?.("[data-toast]"); // a toast's keys are its own: Escape closes it, nothing else moves the floor
    if (tst) { if (e.key === "Escape") { e.preventDefault(); dismissToast(tst.dataset.toast); } return; }
    const agent = e.target.closest?.("[data-agent]");
    const crd = e.target.closest?.(".fcard[data-run]");
    const k = e.key;
    if (full) {
      if (crd && (k === "Enter" || k === " ")) { e.preventDefault(); follow(crd.dataset.run === st.follow ? "" : crd.dataset.run); return; }
      if (k === "f" || k === "F") { e.preventDefault(); toggleFullscreen(); return; }
      if (k === "Escape") { if (!document.fullscreenElement) { e.preventDefault(); leave(); } return; }
      if (k === "w" || k === "W") { e.preventDefault(); setMode("wall"); return; }
      if (k === "i" || k === "I") { e.preventDefault(); setMode("inspect"); return; }
      if (arrow(k) !== undefined) { e.preventDefault(); moveFocus(arrow(k)); return; }
      if (k === "Enter" && agent) {
        e.preventDefault();
        const x = tasksOf(agent.dataset.agent)[0];
        if (x) follow(x.id); else inspect(agent.dataset.agent);
      }
      return;
    }
    // inline: the stage has focus (or one of its agents)
    if (k === "f" || k === "F") { e.preventDefault(); location.hash = "#/command?full"; return; }
    if (agent && (k === "Enter" || k === " ")) { e.preventDefault(); inspect(agent.dataset.agent); return; }
    if (agent && arrow(k) !== undefined) { e.preventDefault(); moveFocus(arrow(k)); return; }
    if (k === "Escape") { if (st.sel) { e.preventDefault(); st.sel = null; paint(); } return; }
    if (k === " ") { e.preventDefault(); if (st.mode !== "how") setMode("how"); else { st.playing = !st.playing; st.lastStep = performance.now(); paint(); } return; }
    if (k === "ArrowRight" || k === "ArrowLeft") {
      e.preventDefault();
      if (st.mode !== "how") setMode("how");
      stepHow((k === "ArrowRight") !== rtl() ? 1 : -1);
      return;
    }
    if (k === "l" || k === "L") { e.preventDefault(); setMode(st.mode === "live" ? "how" : "live"); }
  }
  listen(full ? document : el.stage, "keydown", onKey);
  if (full) listen(document, "fullscreenchange", paintTop);
  let resizeT = 0;
  if (full) listen(window, "resize", () => { clearTimeout(resizeT); resizeT = setTimeout(() => { if (fig && st.open) fitCards(); }, 120); });
  // The panel opens by animating .floor__main's columns (0.35 s): paintPanel() measures the cards while it is still
  // narrow, so re-fit whenever the panel's own box changes size (each step of the opening, a window resize) and once
  // more when the transition ends. The panel's size never depends on its cards, so a re-fit cannot loop.
  let panelSize = "", panelT = 0;
  const refit = () => { clearTimeout(panelT); panelT = setTimeout(() => { if (fig && st.open && !el.panel.hidden) fitCards(); }, 0); };
  const panelObs = full && typeof ResizeObserver === "function" ? new ResizeObserver(() => {
    const r = el.panel.getBoundingClientRect();
    const size = `${Math.round(r.width)}x${Math.round(r.height)}`;
    if (size !== panelSize) { panelSize = size; refit(); }
  }) : null;
  panelObs?.observe(el.panel);
  if (full) listen(el.main, "transitionend", (e) => { if (e.target === el.main) refit(); });
  // the toasts' room follows the stage's size (window, the tasks panel); inline only its width counts (the height
  // follows the viewBox)
  let roomSize = "";
  const roomObs = typeof ResizeObserver === "function" ? new ResizeObserver(() => {
    const r = el.stage.getBoundingClientRect();
    const size = full ? `${Math.round(r.width)}x${Math.round(r.height)}` : `${Math.round(r.width)}`;
    if (size !== roomSize) { roomSize = size; fitRoom(); }
  }) : null;
  roomObs?.observe(el.stage);
  document.fonts?.ready?.then(() => fitRoom());
  const offStatus = ctx.v2 ? onStatus(() => { if (fig) { paintTop(); if (!full) caption(); } }) : null;

  // ---- one frame loop: arcs, the Wall spotlight, How it works, the clocks ----
  let lastSec = 0, lastDesks = performance.now();
  const stopTicker = ticker(el.stage, (now) => {
    if (!fig || !st.overview) return;
    if (!full && st.mode === "how" && st.playing && now - st.lastStep > STEP_MS) stepHow(1, false);
    if (full && st.mode === "wall" && !reduced && now - st.lastWall > WALL_MS) {
      st.lastWall = now;
      const b = busyIds();
      st.wallI = b.length ? (st.wallI + 1) % (b.length + 1) : -1;
      st.spot = st.wallI >= 0 && st.wallI < b.length ? b[st.wallI] : null;
      paint();
    }
    if (isLive() || st.arc || st.queue.length) stepArc(now);
    tickToasts(now);
    if (st.gone && Date.now() > st.gone) { st.gone = 0; st.follow = ""; st.trail = null; paint(); }
    if (ctx.v2 && isLive() && now - lastDesks > DESKS_MS) { lastDesks = now; loadDesks(); }
    if (now - lastSec >= 1000) {
      lastSec = now;
      const t0 = Date.now();
      host.querySelectorAll("[data-elapsed]").forEach((x) => setText(x, dur(t0 - Number(x.dataset.elapsed))));
      if (isLive() && followed()) caption();
    }
  });

  const offChange = ctx.v2 ? ctx.onChange((changes) => { if (isLive()) queueTalk(changes); loadDesks(); }) : null;

  return {
    dockBody: el.dockBody,
    setLive(live) { st.live = live || null; if (fig) { paintAgents(onSet()); paintTop(); } },
    update(overview, waiting) {
      refreshSub();
      st.overview = overview;
      st.waiting = waiting || [];
      if (!st.mode) st.mode = (overview.running || []).length ? "live" : "how";
      const sig = `${[...hired()].sort().join(",")}|${agencyOn()}|${getLocale()}`;
      if (sig !== st.sig) {
        st.sig = sig;
        build();
        fillFlows();
        if (st.sel && !fig.nodes.has(st.sel)) st.sel = null;
      }
      paint();
      if (ctx.v2) loadDesks();
    },
    destroy() {
      stopTicker();
      tq.clear();
      offChange?.();
      offStatus?.();
      listeners.forEach((f) => f());
      clearTimeout(resizeT);
      roomObs?.disconnect();
      panelObs?.disconnect();
      clearTimeout(panelT);
      if (full) {
        document.documentElement.classList.remove("is-floor-full");
        if (document.fullscreenElement) document.exitFullscreen?.();
      }
      fig = null;
    },
  };
}
