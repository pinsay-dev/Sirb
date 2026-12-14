// A work item's tasks, each with its status and who did it (Work view rows and the Command center's Live work).
import { html } from "./html.js";
import { t } from "./i18n.js";
import { roleBadge, pill, mono } from "./components.js";

const KIND = { done: "ok", running: "accent", stopped: "danger", not_started: "neutral" };

export function subtasksHtml(children) {
  const rows = children || [];
  if (!rows.length) return html`<p class="muted">${t("subtask.none")}</p>`;
  return html`<ol class="subtasks">${rows.map((c) => html`<li class="subtasks__row">
    ${mono(c.id)}
    <span class="subtasks__title" lang="en" dir="auto">${c.title}</span>
    ${pill(t(`subtask.${c.task_state}`), KIND[c.task_state] || "neutral")}
    ${c.by ? roleBadge({ role: c.by.role, seat: c.by.model, compact: true }) : html`<span class="muted">${t("subtask.nobody")}</span>`}
  </li>`)}</ol>`;
}
