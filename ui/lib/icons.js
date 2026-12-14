// The console's icon set: authored 24px line icons, one stroke weight. icon(name) is decorative (aria-hidden);
// icon(name, {label}) is announced. Direction-bearing icons (chevron) get class "flip" and mirror in RTL.
import { raw } from "./html.js";

const P = {
  start: '<path d="M6 21V4M6 4.5h11l-2.5 4 2.5 4H6"/>',
  setup: '<path d="M4 20h16M6 20V9l6-4 6 4v11M10 20v-5h4v5"/>',
  work: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M9 5V3.5h6V5M4 11h16M10 11v2h4v-2"/>',
  command: '<circle cx="12" cy="12" r="8"/><path d="M12 4v4M12 16v4M4 12h4M16 12h4"/>',
  team: '<circle cx="9" cy="8" r="3"/><path d="M3.5 19a5.5 5.5 0 0 1 11 0M16 5.3a3 3 0 0 1 0 5.4M17.5 14.2a5.5 5.5 0 0 1 3 4.8"/>',
  providers: '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/>',
  seats: '<rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/>',
  runs: '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4 5v2M4 11v2M4 17v2"/>',
  usage: '<path d="M4 6h10M4 12h16M4 18h7"/>',
  settings: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  agency: '<path d="M4 10v4h3l7 4V6l-7 4zM18 9a4 4 0 0 1 0 6"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  chevron: '<path d="M9 6l6 6-6 6"/>',
  alert: '<path d="M12 4l9 16H3zM12 10v4M12 17h.01"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8h.01"/>',
  file: '<path d="M7 3h7l4 4v14H7zM14 3v4h4"/>',
  external: '<path d="M14 5h5v5M19 5l-8 8M17 14v5H5V7h5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  trash: '<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l8-8M16 7l2 2"/>',
  wand: '<path d="M5 19L15 9M14 4v3M19 9h-3M17.5 5.5l-2 2M9 5v2M5 9h2"/>',
  up: '<path d="M12 19V5M6 11l6-6 6 6"/>',
  down: '<path d="M12 5v14M6 13l6 6 6-6"/>',
  search: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
  refresh: '<path d="M19 8a7.5 7.5 0 1 0 .9 6M19 3.5V8h-4.5"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  expand: '<path d="M14 4h6v6M10 20H4v-6M20 4l-6.5 6.5M4 20l6.5-6.5"/>',
};
const FLIP = new Set(["chevron", "external"]);

export function icon(name, { label, cls = "" } = {}) {
  const flip = FLIP.has(name) ? " flip" : "";
  const a11y = label ? `role="img" aria-label="${String(label).replace(/["<>&]/g, "")}"` : 'aria-hidden="true"';
  return raw(`<svg class="icon${flip}${cls ? " " + cls : ""}" viewBox="0 0 24 24" ${a11y} focusable="false">${P[name] || ""}</svg>`);
}
