// One onboarding question as a field, shared by the hire wizard (views/team.js) and "Start a company"
// (views/setup.js). The API marks every pre-filled answer (lib/detect.py prefill_marked): source "files" (read from
// the repo; `files` names them), "suggestion" (a guess the CEO confirms or changes) or "" (empty; note "scaffold":
// the lead sets it when the project is scaffolded). The mark under the field says which, so a guess never reads as a
// fact; once the CEO changes a pre-filled answer it says "Your answer".
import { html } from "./html.js";
import { t, getLocale } from "./i18n.js";
import { icon } from "./icons.js";
import { pill, mono } from "./components.js";
import { inlineMd } from "./text.js";

// "a, b": the repo files an answer was read from, ids left-to-right also in Arabic text.
export const fileList = (files) => html`<span>${(files || []).map((f, i) => html`${i ? t("list.sep") : ""}${mono(f)}`)}</span>`;

function markOf(q, value) {
  if (q.default && value !== q.default) return html`${pill(t("onboard.mark.yours"), "neutral")}`;
  if (q.default && q.source === "files") {
    return html`${pill(t("onboard.mark.files"), "info")}<span class="qmark__what">${(q.files || []).length
      ? html`${t("onboard.mark.files_from")} ${fileList(q.files)}`
      : t("onboard.mark.files_hint")}</span>`;
  }
  if (q.default && q.source === "suggestion") {
    return html`${pill(t("onboard.mark.suggestion"), "warn")}<span class="qmark__what">${(q.files || []).length
      ? html`${t("onboard.mark.suggestion_from")} ${fileList(q.files)}` : t("onboard.mark.suggestion_hint")}</span>`;
  }
  if (q.note === "scaffold" && !value) {
    return html`<span class="qmark__what">${icon("info")}${t("onboard.mark.scaffold")}</span>`;
  }
  if (!value) return html`<span class="qmark__what">${t("onboard.mark.empty")}</span>`;
  return html`${pill(t("onboard.mark.yours"), "neutral")}`;
}

// The field: label (the question), textarea (the answer so far, else the default), the mark (aria-describedby).
// `id` must be unique on the page; `value` is the answer kept from an earlier step (undefined: the default).
// The question in the console's language: the Arabic text when the kit has it, else the English one, both without
// the agents' "(offer what you detect)" instruction (the mark says where an answer came from instead).
export function questionText(q) {
  const ar = getLocale() === "ar" && q.label_ar;
  return html`<span lang="${ar ? "ar" : "en"}" dir="auto">${inlineMd(ar ? q.label_ar : q.label || q.text)}</span>`;
}

// A role's description in the console's language (the API sends description_ar when the kit has it).
export const roleDescription = (en, ar) => (getLocale() === "ar" && ar
  ? html`<span lang="ar">${ar}</span>` : html`<span lang="en" dir="auto">${en}</span>`);

export function questionField(q, id, value) {
  const v = value === undefined ? q.default || "" : value;
  return html`<li class="field qfield">
    <label class="field__label" for="${id}">${questionText(q)}</label>
    <textarea class="input" id="${id}" data-n="${q.n}" rows="2" maxlength="2000" dir="auto" aria-describedby="${id}-mark">${v}</textarea>
    <p class="qmark" id="${id}-mark" data-source="${q.default ? q.source : ""}">${markOf(q, v)}</p>
  </li>`;
}

// Keep each mark in step while the CEO types (call once per container; returns the function that removes it).
export function liveMarks(container, questionsByN) {
  const h = (e) => {
    const el = e.target;
    if (!(el instanceof HTMLTextAreaElement) || !el.dataset.n) return;
    const q = questionsByN(el.dataset.n);
    const mark = el.parentElement && el.parentElement.querySelector(".qmark");
    if (q && mark) mark.innerHTML = String(markOf(q, el.value));
  };
  container.addEventListener("input", h);
  return () => container.removeEventListener("input", h);
}
