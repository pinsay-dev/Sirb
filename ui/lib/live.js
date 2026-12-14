// The live stream (PLAN decision 13): one EventSource on /api/stream for the whole console, opened only when the
// product runs on the state (v2). The stream authenticates with the HttpOnly cookie the server set with index.html
// (EventSource cannot send headers). Views subscribe with onChange(fn): fn(changes) gets every `change` event since
// its last call, at most once per DEBOUNCE_MS, so a burst of writes costs one re-read. onStatus(fn) hears the
// freshness: "live" (open) · "reconnecting" (the browser retries on its own) · "off" (legacy, closed for good).
import { BASE } from "./api.js";

const DEBOUNCE_MS = 150;

const subs = new Set();       // {fn, pending: [], timer}
const statusSubs = new Set();
let es = null;
let status = "off";

function setStatus(s) {
  if (s === status) return;
  status = s;
  statusSubs.forEach((fn) => fn(s));
}

function deliver(change) {
  subs.forEach((s) => {
    s.pending.push(change);
    if (s.timer) return;
    s.timer = setTimeout(() => {
      const batch = s.pending;
      s.pending = [];
      s.timer = null;
      if (subs.has(s)) s.fn(batch);
    }, DEBOUNCE_MS);
  });
}

export function start() {
  if (es || typeof EventSource === "undefined") return;
  es = new EventSource(`${BASE}/api/stream`);
  setStatus("reconnecting");
  es.addEventListener("open", () => setStatus("live"));
  es.addEventListener("error", () => {
    // CLOSED: the server said 204 (legacy) or refused; the browser will not retry. CONNECTING: it retries itself.
    if (es && es.readyState === EventSource.CLOSED) { es = null; setStatus("off"); } else setStatus("reconnecting");
  });
  es.addEventListener("change", (e) => {
    let d;
    try { d = JSON.parse(e.data); } catch { return; }
    deliver(d);
  });
}

export function stop() {
  if (es) es.close();
  es = null;
  setStatus("off");
}

export const liveStatus = () => status;

export function onChange(fn) {
  const s = { fn, pending: [], timer: null };
  subs.add(s);
  return () => { clearTimeout(s.timer); subs.delete(s); };
}

export function onStatus(fn) {
  statusSubs.add(fn);
  return () => statusSubs.delete(fn);
}
