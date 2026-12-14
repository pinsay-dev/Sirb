// Native <dialog> with showModal(): focus is trapped and returned to the opener. Each action:
// {label, kind: "primary"|"secondary"|"danger", run?: async (el) => false | void}. While run() works the buttons
// are disabled and Escape does nothing; if it throws, its message shows in the dialog and the dialog stays open;
// returning false keeps it open too. An action without run() just closes.
import { html, render } from "./html.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";
import { busy } from "./components.js";

let seq = 0;

export function openDialog({ title, body, actions = [], wide = false, onClose } = {}) {
  const opener = document.activeElement;
  const id = `dlg-${++seq}`;
  const d = document.createElement("dialog");
  d.className = `dialog${wide ? " dialog--wide" : ""}`;
  d.setAttribute("aria-labelledby", `${id}-title`);
  let working = false;
  render(d, html`<div class="dialog__head">
      <h2 class="dialog__title" id="${id}-title">${title}</h2>
      <button type="button" class="btn btn--quiet btn--icon" data-x aria-label="${t("action.close")}">${icon("close")}</button>
    </div>
    <div class="dialog__body">${body}</div>
    <p class="dialog__error" role="alert" hidden></p>
    <div class="dialog__actions">
      ${actions.map((a, i) => html`<button type="button" class="btn btn--${a.kind || "secondary"}" data-i="${i}">${a.label}</button>`)}
    </div>`);
  const errEl = d.querySelector(".dialog__error");
  const close = () => { if (d.open) d.close(); };
  const setError = (msg) => { errEl.textContent = msg || ""; errEl.hidden = !msg; };
  d.addEventListener("cancel", (e) => { if (working) e.preventDefault(); });
  d.addEventListener("close", () => {
    d.remove();
    if (opener && opener.isConnected) opener.focus();
    if (onClose) onClose();
  });
  d.querySelector("[data-x]").addEventListener("click", () => { if (!working) close(); });
  d.querySelectorAll("[data-i]").forEach((btn) => btn.addEventListener("click", async () => {
    const a = actions[Number(btn.dataset.i)];
    if (!a.run) { close(); return; }
    working = true;
    setError("");
    const all = [...d.querySelectorAll(".dialog__actions .btn, [data-x]")];
    all.forEach((b) => { b.disabled = true; });
    busy(btn, true);
    try {
      const keep = await a.run(d);
      if (keep !== false) close();
    } catch (e) {
      setError(e.message || String(e));
    } finally {
      working = false;
      busy(btn, false);
      all.forEach((b) => { b.disabled = false; });
    }
  }));
  document.body.append(d);
  d.showModal();
  const first = d.querySelector(".dialog__body [autofocus], .dialog__body input, .dialog__body select, .dialog__body textarea")
    || d.querySelector(".dialog__actions .btn:last-child");
  if (first) first.focus();
  return { el: d, close, setError };
}
