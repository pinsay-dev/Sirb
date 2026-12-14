// Escaped tagged templates (no framework). html`<p>${x}</p>` escapes x unless x is itself an Html (from html`` or
// raw()). Arrays are joined; null, undefined and false render nothing. Always quote attribute values: attr="${x}".
export class Html {
  constructor(s) { this.s = s; }
  toString() { return this.s; }
}

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#96;" };

export function esc(v) {
  return String(v).replace(/[&<>"'`]/g, (c) => ESC[c]);
}

function part(v) {
  if (v === null || v === undefined || v === false) return "";
  if (v instanceof Html) return v.s;
  if (Array.isArray(v)) return v.map(part).join("");
  return esc(v);
}

export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((v, i) => { out += part(v) + strings[i + 1]; });
  return new Html(out);
}

// Trusted markup only (icons from lib/icons.js). Never pass API data or user input.
export const raw = (s) => new Html(String(s));

export function render(el, tpl) {
  el.innerHTML = part(tpl);
  return el;
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

// Delegated listener: fn(event, matchedElement). Returns the function that removes it.
export function on(root, type, selector, fn) {
  const h = (e) => {
    const hit = e.target instanceof Element ? e.target.closest(selector) : null;
    if (hit && root.contains(hit)) fn(e, hit);
  };
  root.addEventListener(type, h);
  return () => root.removeEventListener(type, h);
}
