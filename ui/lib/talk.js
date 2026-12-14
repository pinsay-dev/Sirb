// The live floor's talk state (work folder 2026-11-23-company-floor-talk): which agents glow because they are talking,
// and the life of the talk toasts. Pure data and time: no DOM here, so node can test it; views/floor.js draws from it.
// Times are milliseconds on one clock (the floor uses performance.now()).

export const ARC = { draw: 1100, move: 1800, hold: 1400, fade: 800 }; // an arc draws on while its ring travels, holds, fades
export const TOAST_MS = 6000;  // a toast stays 6 s of unpaused time…
export const TOAST_MAX = 3;    // …at most 3 at once (the oldest goes)…
export const TOAST_OUT_MS = 300; // …and fades out in 0.3 s

// An arc's stage `e` ms after it started: fly (draw + travel), hold, fade, done. Both ends glow while it flies and
// holds; they fade with it (the class goes when the fade starts, the CSS transition does the rest).
export function arcStage(e) {
  if (e < ARC.move) return "fly";
  if (e < ARC.move + ARC.hold) return "hold";
  if (e < ARC.move + ARC.hold + ARC.fade) return "fade";
  return "done";
}
export const arcLit = (stage) => stage === "fly" || stage === "hold";

// The open questions that keep both ends lit until answered: an open decision (in the asker's → the asked's desk
// items) that is about work running now (the same rule as desks.waiting_now: old asks stay in the Waiting list and
// light nothing). Returns [from, to] pairs of roles. `desks` is /api/desks (v2); anything else gives [].
export function openAsks(desks) {
  if (!desks || desks.mode !== "v2") return [];
  const live = new Set();
  Object.values(desks.roles || {}).forEach((d) => (d.runs || []).forEach((r) => {
    if (r.item) live.add(r.item);
    if (r.work) live.add(`f-${r.work}`);
  }));
  const out = [];
  Object.entries(desks.roles || {}).forEach(([to, d]) => (d.items || []).forEach((it) => {
    if (it.kind === "decision" && !it.imported && it.from && it.from !== to && it.about && live.has(it.about)) out.push([it.from, to]);
  }));
  return out;
}

// The agents that glow for talking: both ends of the arc in flight (while lit) and of every open ask. `agentOf` maps a
// role to its agent id on the floor (null when it is not drawn).
export function talking(arc, asks, agentOf) {
  const s = new Set();
  const add = (r) => { const a = r && agentOf(r); if (a) s.add(a); };
  if (arc && arcLit(arc.stage)) { add(arc.from); add(arc.to); }
  (asks || []).forEach(([a, b]) => { add(a); add(b); });
  return s;
}

// The toasts: a list of {id, job, left, at, holds, out}. `left` is the unpaused time still to show; `at` when it was
// last counted (null while held); `holds` the reasons it is paused (hover, focus); `out` when its fade-out started.
export function toasts({ max = TOAST_MAX, ms = TOAST_MS, outMs = TOAST_OUT_MS } = {}) {
  let list = [];
  let n = 0;
  const find = (id) => list.find((x) => x.id === id);
  return {
    list: () => list.slice(),
    // a new toast; returns {toast, dropped: [ids removed at once to keep at most `max` shown]}
    add(job, now) {
      const toast = { id: `t${++n}`, job, left: ms, at: now, holds: new Set(), out: null };
      list.push(toast);
      const live = list.filter((x) => x.out === null);
      const dropped = live.length > max ? live.slice(0, live.length - max).map((x) => x.id) : [];
      list = list.filter((x) => !dropped.includes(x.id));
      return { toast, dropped };
    },
    // pause (on = true) or resume one toast for a reason ("hover", "focus"); time runs only with no reason left
    hold(id, why, on, now) {
      const x = find(id);
      if (!x || x.out !== null) return;
      if (on) {
        if (!x.holds.size) { x.left = Math.max(0, x.left - (now - x.at)); x.at = null; }
        x.holds.add(why);
      } else if (x.holds.delete(why) && !x.holds.size) x.at = now;
    },
    // the user closed it: it goes at once
    dismiss(id) { const had = Boolean(find(id)); list = list.filter((x) => x.id !== id); return had; },
    // one tick: {fade: ids whose time is up (start their fade-out now), gone: ids whose fade-out has ended}
    tick(now) {
      const fade = [], gone = [];
      list.forEach((x) => {
        if (x.out !== null) { if (now - x.out >= outMs) gone.push(x.id); return; }
        if (x.at !== null && now - x.at >= x.left) { x.out = now; fade.push(x.id); }
      });
      list = list.filter((x) => !gone.includes(x.id));
      return { fade, gone };
    },
    clear() { const ids = list.map((x) => x.id); list = []; return ids; },
  };
}

// The language of an item's title, for the toast's `lang` (a title written in Arabic is read with Arabic rules,
// whatever the console's language).
const ARABIC = /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]/;
export const titleLang = (s) => (ARABIC.test(String(s || "")) ? "ar" : "en");

// Room for the talk toasts (QA-BUG-01): the viewBox that keeps the floor's drawing out of the toasts' corner, so a
// toast never covers a role (its pad, rings, symbol or name) nor takes its clicks. Fixed while the floor's size stays
// the same: the drawing never moves when a toast comes or goes.
// box: the drawing's viewBox {x, y, w, h}; rects: what must stay clear, in the same units; view: the svg's size in px
// {w, h, fit}: fit "meet" (full view: w × h fixed, the drawing centred), "width" (inline: the height follows the
// viewBox up to `h`, its max-height; Infinity for none); room: the toasts' corner {w, h} in px from the svg's
// start-side edge and its `edge` ("top" | "bottom"), `rtl` for the start side. Returns {x, y, w, h}: the box grown on
// the start side or on `edge` by the least that clears the corner, whichever keeps the drawing larger (the box
// itself when nothing is under the corner, or when neither clears it).
export function toastRoom(box, rects, view, room) {
  const place = (v) => {
    const sh = view.fit === "width" ? Math.min(view.w * v.h / v.w, view.h) : view.h;
    const s = Math.min(view.w / v.w, sh / v.h);
    return { s, ox: (view.w - v.w * s) / 2, oy: view.fit === "width" && sh < view.h ? 0 : (sh - v.h * s) / 2, sh };
  };
  const clear = (v) => {
    const { s, ox, oy, sh } = place(v);
    const x0 = room.rtl ? view.w - room.w : 0, x1 = room.rtl ? view.w : room.w;
    const y0 = room.edge === "top" ? 0 : sh - room.h, y1 = room.edge === "top" ? room.h : sh;
    return rects.every((r) => {
      const l = (r.x - v.x) * s + ox, t = (r.y - v.y) * s + oy;
      return l + r.w * s <= x0 || l >= x1 || t + r.h * s <= y0 || t >= y1;
    });
  };
  if (!(view.w > 0) || !(view.h > 0) || clear(box)) return { ...box };
  const grow = {
    side: (d) => ({ x: room.rtl ? box.x : box.x - d, y: box.y, w: box.w + d, h: box.h }),
    edge: (d) => ({ x: box.x, y: room.edge === "top" ? box.y - d : box.y, w: box.w, h: box.h + d }),
  };
  const best = [];
  Object.entries(grow).forEach(([k, g]) => {
    const max = k === "side" ? box.w : box.h;
    let lo = 0, hi = 0;
    for (let i = 1; i <= 40; i++) { const d = (max * i) / 40; if (clear(g(d))) { hi = d; break; } lo = d; }
    if (!hi) return;
    for (let i = 0; i < 12; i++) { const m = (lo + hi) / 2; if (clear(g(m))) hi = m; else lo = m; }
    const v = g(hi);
    best.push({ v, s: place(v).s });
  });
  best.sort((a, b) => b.s - a.s);
  return best.length ? best[0].v : { ...box };
}
