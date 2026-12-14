// Toasts at the bottom inline-end. Notes go away after 4 s; errors stay until closed (role="alert").
import { html, render } from "./html.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";

export function toast(message, { kind = "ok" } = {}) {
  const region = document.getElementById("toasts");
  const sticky = kind === "error";
  const el = document.createElement("div");
  el.className = `toast toast--${kind}`;
  if (sticky) el.setAttribute("role", "alert");
  render(el, html`${icon(sticky ? "alert" : kind === "info" ? "info" : "check")}<span class="toast__msg">${message}</span>${sticky
    ? html`<button type="button" class="btn btn--quiet btn--icon" data-close aria-label="${t("action.close")}">${icon("close")}</button>`
    : ""}`);
  region.append(el);
  const remove = () => el.remove();
  if (sticky) el.querySelector("[data-close]").addEventListener("click", remove);
  else setTimeout(remove, 4000);
  return remove;
}
