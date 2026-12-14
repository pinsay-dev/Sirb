// T14: a new version is out. One place that reads GET update, draws the notice (the banner under the header and the
// row in Settings > About share it), asks before it starts the update job and follows that job until the console
// has restarted on the new kit. mountUpdate(el, "banner" | "settings") paints into el; refreshUpdate(fresh) re-reads.
import { html, render } from "./html.js";
import { t, getLocale, fmtAgo } from "./i18n.js";
import { get, post } from "./api.js";
import { openDialog } from "./dialog.js";

const HIDE_KEY = "company.update.hidden";
const POLL_MS = 3000;
const CLAMP_CHARS = 240;
const S = { data: null, open: false, running: false, failed: null, checking: false, from: null, polling: false };
const targets = new Map();

function hiddenFor() {
  try { return localStorage.getItem(HIDE_KEY); } catch { return null; }
}

function hide(version) {
  try { localStorage.setItem(HIDE_KEY, version); } catch { /* the notice just comes back on reload */ }
}

// The notes in the page's language; else English (marked as such); else the text of unknown language.
function notesFor(u) {
  const w = u.whats_new || {};
  const loc = getLocale();
  if (w[loc]) return { text: w[loc], lang: loc, english: false };
  if (w.en) return { text: w.en, lang: "en", english: true };
  if (w[""]) return { text: w[""], lang: "", english: false };
  return null;
}

function notesBlock(u) {
  const n = notesFor(u);
  if (!n) return "";
  const long = n.text.split("\n").length > 3 || n.text.length > CLAMP_CHARS;
  return html`<div class="update-banner__what">
    <p class="update-banner__label">${t("update.what")}${n.english ? html` <span class="muted">${t("update.in_english")}</span>` : ""}</p>
    <div class="update-banner__notes${long && !S.open ? " update-banner__notes--clamp" : ""}" id="update-notes" dir="auto"${n.lang ? html` lang="${n.lang}"` : ""}>${n.text}</div>
    ${long ? html`<button type="button" class="btn btn--quiet btn--sm" data-update-more aria-expanded="${S.open}" aria-controls="update-notes">${t(S.open ? "update.less" : "update.more")}</button>` : ""}
  </div>`;
}

function buttons(u, mode) {
  return html`<div class="update-banner__actions">
    ${u.has_update && u.kind === "link" ? html`<button type="button" class="btn btn--primary btn--sm" data-update>${t("update.update")}</button>` : ""}
    ${u.previous && u.kind === "link" ? html`<button type="button" class="btn btn--secondary btn--sm" data-update-back>${t("update.back")}</button>` : ""}
    ${mode === "banner" ? html`<button type="button" class="btn btn--quiet btn--icon btn--sm" data-update-hide aria-label="${t("update.hide")}" title="${t("update.hide")}">×</button>` : ""}
  </div>`;
}

function failure() {
  if (!S.failed) return "";
  return html`<div class="update-banner__failed" role="alert"><p>${t("update.failed")}</p>
    <pre class="mono" dir="ltr">${(S.failed.tail || []).join("\n")}</pre></div>`;
}

function checkRow(u) {
  const ms = Date.parse(u.checked || "");
  const ago = Number.isFinite(ms) ? t("update.checked", { ago: fmtAgo(Math.max(0, (Date.now() - ms) / 1000)) }) : "";
  const err = u.error === "connection" ? "offline" : u.error;
  const known = err === "offline";
  return html`<div class="update-banner__check">
    ${known ? html`<p class="muted">${t(`update.error.${err}`)}</p>` : ""}
    <button type="button" class="btn btn--secondary btn--sm" data-update-check${S.checking ? html` disabled` : ""}>${t("update.check")}</button>
    ${ago ? html`<span class="muted">${ago}</span>` : ""}
  </div>`;
}

function paint(el, mode) {
  const u = S.data;
  const active = S.running || (u?.job?.running ?? false);
  if (mode === "banner") {
    const shown = u && ((u.has_update && hiddenFor() !== u.latest) || active || S.failed);
    if (!shown) { render(el, ""); return; }
  } else if (!u) {
    render(el, "");
    return;
  }
  if (active) {
    render(el, html`<div class="update-banner__row"><p class="update-banner__line">${t("update.running")}</p></div>`);
    return;
  }
  if (!u.has_update) {
    const back = mode === "settings" && u.previous && u.kind === "link";
    render(el, html`<div class="update-banner__row"><p class="update-banner__line">${t("update.state_none")}</p>${back ? buttons(u, mode) : ""}</div>
      ${failure()}${mode === "settings" ? checkRow(u) : ""}`);
    return;
  }
  render(el, html`<div class="update-banner__row">
      <p class="update-banner__line">${t("update.ready", { v: u.latest })}</p>${buttons(u, mode)}</div>
    ${notesBlock(u)}${failure()}${mode === "settings" ? checkRow(u) : ""}`);
}

function paintAll() {
  for (const [mode, el] of targets) {
    if (!el.isConnected) { targets.delete(mode); continue; }
    paint(el, mode);
  }
}

export function mountUpdate(el, mode) {
  if (!el) return;
  targets.set(mode, el);
  paint(el, mode);
}

export function unmountUpdate(mode) {
  targets.delete(mode);
}

export async function refreshUpdate(fresh = false) {
  try {
    S.data = await get(fresh ? "update?fresh=1" : "update");
  } catch (e) {
    if (fresh) throw e;
    return;
  }
  if (S.data.job?.running && !S.polling) { S.running = true; poll(); }
  paintAll();
}

async function poll() {
  if (S.polling) return;
  S.polling = true;
  for (;;) {
    await new Promise((r) => setTimeout(r, POLL_MS));
    let u;
    try {
      u = await get("update");
    } catch {
      continue; // the console is restarting: keep asking
    }
    S.data = u;
    const j = u.job;
    if ((j && j.exit === 0) || (S.from && u.current && u.current !== S.from)) { location.reload(); return; }
    if (j && !j.running && j.exit !== null && j.exit !== undefined) {
      S.running = false;
      S.polling = false;
      S.failed = j;
      paintAll();
      return;
    }
    paintAll();
  }
}

function begin(back) {
  const v = back ? S.data.previous : S.data.latest;
  openDialog({
    title: t(back ? "update.back" : "update.update"),
    body: html`<p>${t(back ? "update.back_confirm" : "update.confirm", { v })}</p>`,
    actions: [
      { label: t("action.cancel") },
      { label: t(back ? "update.back" : "update.update"), kind: "primary", run: async () => {
        await post(back ? "update/back" : "update");
        S.from = S.data.current;
        S.running = true;
        S.failed = null;
        paintAll();
        poll();
      } },
    ],
  });
}

document.addEventListener("click", async (e) => {
  const hit = (sel) => e.target.closest(sel);
  if (!S.data) return;
  if (hit("[data-update]")) { begin(false); return; }
  if (hit("[data-update-back]")) { begin(true); return; }
  if (hit("[data-update-hide]")) { hide(S.data.latest); paintAll(); return; }
  if (hit("[data-update-more]")) { S.open = !S.open; paintAll(); return; }
  if (hit("[data-update-check]")) {
    S.checking = true;
    paintAll();
    try { await refreshUpdate(true); } catch { /* the last answer stays */ }
    S.checking = false;
    paintAll();
  }
});
