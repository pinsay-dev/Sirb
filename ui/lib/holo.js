// The live floor's pieces that are pure data and geometry (work folder 2026-11-18-company-live-floor, PLAN
// decisions 2–4): every role's hologram symbol (hairline glyphs in a 28-unit box around 0,0; `.fillme` parts take the
// accent fill when the agent works), the reporting lines (PARENT) and the org-chart layout of the floor. No DOM here:
// views/floor.js draws from it, and node can test it. Coordinates: `sx` across, `sy` depth (back to front), projected
// to screen units by at() (an isometric floor seen from the front: depth is foreshortened by sin 30°).
import { CREW } from "./flows.js";

const C = Math.cos(Math.PI / 6);
const S = Math.sin(Math.PI / 6);
export const U = 82;
export const at = (sx, sy) => [sx * C * U, sy * S * U];

// The stack: pad (an isometric circle), one ring per running task, the symbol on top.
export const PAD = { rx: 32, ry: 18.5, core: 17, side: 6 };
export const RING = { rx: 21, ry: 12, step: 11, base: 16, max: 5 };
export const stackTop = (n) => 24 + Math.min(n, RING.max) * RING.step;      // above the pad centre, before the symbol
export const ringY = (i) => -RING.base - i * RING.step;                     // ring i's centre, relative to the pad

export const GLYPHS = {
  crown: '<path d="M-12 6L-12-6L-6 0L0-10L6 0L12-6L12 6Z" class="fillme"/><path d="M-12 10H12"/>',
  hub: '<circle r="4" class="fillme"/><circle cy="-12" r="2.5"/><circle cx="11" cy="6" r="2.5"/><circle cx="-11" cy="6" r="2.5"/><path d="M0-4V-9.5M3.5 2L9 5M-3.5 2L-9 5"/>',
  list: '<rect x="-10" y="-12" width="20" height="24" rx="2"/><path d="M-6-6H6M-6 0H6M-6 6H2"/>',
  compass: '<circle r="13"/><path d="M0-12L4 0L0 12L-4 0Z" class="fillme"/>',
  lens: '<circle cx="-2" cy="-2" r="8"/><path d="M4 4L11 11"/>',
  gear: '<circle r="6" class="fillme"/><circle r="11" stroke-dasharray="3.2 2.6"/>',
  eye: '<path d="M-14 0Q0-12 14 0Q0 12-14 0Z"/><circle r="4" class="fillme"/>',
  shield: '<path d="M0-13L11-8V0Q11 9 0 13Q-11 9-11 0V-8Z"/><path d="M-5 0L-1 4L6-4"/>',
  play: '<circle r="13"/><path d="M-4-7L8 0L-4 7Z" class="fillme"/>',
  cloud: '<path d="M-10 6Q-15 6-15 1Q-15-4-9-4Q-8-11 0-11Q8-11 9-4Q15-4 15 1Q15 6 10 6Z"/><path d="M-5 10H5"/>',
  lock: '<rect x="-9" y="-2" width="18" height="14" rx="2" class="fillme"/><path d="M-5-2V-7Q-5-12 0-12Q5-12 5-7V-2"/>',
  db: '<ellipse cy="-8" rx="10" ry="4"/><path d="M-10-8V8M10-8V8"/><path d="M-10 0A10 4 0 0 0 10 0M-10 8A10 4 0 0 0 10 8"/>',
  film: '<rect x="-12" y="-9" width="24" height="18" rx="2"/><path d="M-3-4L5 0L-3 4Z" class="fillme"/>',
  nib: '<path d="M0-13L9 1L0 13L-9 1Z"/><path d="M0-2V13"/><circle cy="-2" r="2.5" class="fillme"/>',
  book: '<path d="M0-8Q-6-12-13-10V10Q-6 8 0 12Q6 8 13 10V-10Q6-12 0-8Z"/><path d="M0-8V12"/>',
  rise: '<path d="M-13 11H13"/><path d="M-11 6L-3-2L2 3L11-8" /><path d="M5-8H11V-2" class="fillme"/>',
  stack: '<rect x="-12" y="-12" width="24" height="7" rx="1.5"/><rect x="-12" y="-3.5" width="24" height="7" rx="1.5" class="fillme"/><rect x="-12" y="5" width="24" height="7" rx="1.5"/>',
  window: '<rect x="-13" y="-11" width="26" height="22" rx="2"/><path d="M-13-5H13"/><circle cx="-9" cy="-8" r="1" class="fillme"/><path d="M-7 1H7M-7 6H3"/>',
  clapper: '<rect x="-12" y="-3" width="24" height="14" rx="1.5"/><path d="M-12-3L-10-11L12-8L12-3"/><path d="M-5-10L-3-3M2-9L4-3" class="fillme"/>',
  spark: '<path d="M0-13L3-3L13 0L3 3L0 13L-3 3L-13 0L-3-3Z" class="fillme"/>',
  quill: '<path d="M10-13Q-6-8-8 9L-11 13"/><path d="M10-13Q4 2-8 9"/><path d="M-11 13H11"/>',
  globe: '<circle r="12"/><ellipse rx="5" ry="12"/><path d="M-12 0H12M-10-6H10M-10 6H10"/>',
  verify: '<rect x="-10" y="-13" width="20" height="26" rx="2"/><path d="M-5 1L-1 5L6-3" class="fillme"/><path d="M-5-8H5"/>',
  mic: '<rect x="-5" y="-13" width="10" height="16" rx="5" class="fillme"/><path d="M-9-1Q-9 8 0 8Q9 8 9-1M0 8V13M-5 13H5"/>',
  wave: '<path d="M-13 0H-10M-7-6V6M-3-11V11M1-4V4M5-9V9M9-3V3M12 0H13"/>',
  keys: '<path d="M-7-7L0-14L7-7L0 0Z" class="fillme"/><path d="M-13 7H13M-7 3V11M7 3V11"/>',
  target: '<circle r="12"/><circle r="6"/><circle r="2" class="fillme"/><path d="M0-15V-9M0 9V15M-15 0H-9M9 0H15"/>',
  send: '<path d="M-13-2L13-11L5 12L1 2Z"/><path d="M1 2L13-11" /><path d="M-13-2L1 2L5 12" class="fillme"/>',
  role: '<circle r="12"/><circle cy="-3" r="4" class="fillme"/><path d="M-7 8Q0 0 7 8"/>',
};

// role → glyph; a role not listed (a product's own specialist) gets `role`.
export const SYMBOL = {
  ceo: "crown", orchestrator: "hub", pm: "list", lead: "compass", scout: "lens", builder: "gear", reviewer: "eye",
  qa: "shield", runner: "play", devops: "cloud", security: "lock", "db-architect": "db", media: "film",
  designer: "nib", docs: "book", growth: "rise", "backend-lead": "stack", "frontend-lead": "window",
  "crew:producer": "clapper", "crew:creative-director": "spark", "crew:writer": "quill", "crew:localizer": "globe",
  "crew:fact-checker": "verify", "crew:recorder": "mic", "crew:audio": "wave", "crew:motion-builder": "keys",
  "crew:qc": "target", "crew:publisher": "send",
};
export const symbolOf = (id) => GLYPHS[SYMBOL[id]] || GLYPHS.role;

// Who reports to whom (the floor's lines). A working agent links to its nearest working manager: managerOf() walks
// up past idle ones. The CEO is always "on" (it is you).
export const PARENT = {
  orchestrator: "ceo", pm: "ceo", lead: "pm", scout: "lead", builder: "lead", reviewer: "lead", qa: "lead",
  runner: "lead", devops: "lead", security: "lead", "db-architect": "lead", designer: "lead", docs: "lead",
  growth: "pm", media: "lead", "backend-lead": "lead", "frontend-lead": "lead",
};
export const parentOf = (id) => (id.startsWith("crew:") ? "media" : PARENT[id] || (id === "ceo" ? null : "lead"));
export function managerOf(id, isOn) {
  // the agency is a separate company: its crew reports to the contracted media seat only, never past it (work folder
  // 2026-11-25-company-floor-crew), so a crew line ends at media even while media itself is idle
  if (id.startsWith("crew:")) return "media";
  let p = parentOf(id);
  const seen = new Set();
  while (p && !isOn(p) && !seen.has(p)) { seen.add(p); p = parentOf(p); }
  return p && isOn(p) ? p : null;
}

// The org chart. CORE roles are always drawn (vacant when not hired); the others only when hired; media also when
// the agency module is on, and then the agency crew below it in its own zone (two rows of five).
export const CORE = ["pm", "lead", "builder", "reviewer", "qa", "devops"];
const CREW_ROW = ["scout", "builder", "reviewer", "qa", "runner", "devops"];
const SPECIALISTS = ["security", "db-architect", "designer", "docs", "growth", "media", "backend-lead", "frontend-lead"];
export const SCALE = { agent: 1, small: 0.78, crew: 0.66 };
const ROW_Y = { ceo: 0, top: 2.3, lead: 4.4, crew: 7.2, spec: 9.6, agency: [12.2, 14.0] };
const STEP = 1.8;

const row = (ids, sy, k, kind, step = STEP) => ids.map((id, i) => {
  const [x, y] = at((i - (ids.length - 1) / 2) * step, sy);
  return { id, x, y, k, kind };
});

// layoutFloor({hired: Set of role ids, agency: bool, extra: [role ids]}) → {nodes, zone, box}.
// nodes: [{id, x, y, k, kind: "agent" | "small" | "crew"}] (pad centres in screen units, back to front);
// zone: the agency zone {x, y, w, h} or null; box: the drawing's bounds {x, y, w, h} with room for the tallest
// stacks (the viewBox; never measured from the DOM). `extra`: hired roles the floor does not know (drawn as
// specialists with the `role` symbol).
export function layoutFloor({ hired = new Set(), agency = false, extra = [] } = {}) {
  const want = (id) => CORE.includes(id) || hired.has(id) || (id === "media" && agency);
  const nodes = [
    ...row(["ceo"], ROW_Y.ceo, SCALE.agent, "agent"),
    ...[["orchestrator", -2.6], ["pm", 2.6]].map(([id, sx]) => { const [x, y] = at(sx, ROW_Y.top); return { id, x, y, k: SCALE.agent, kind: "agent" }; }),
    ...row(["lead"], ROW_Y.lead, SCALE.agent, "agent"),
    ...row(CREW_ROW.filter(want), ROW_Y.crew, SCALE.agent, "agent"),
  ];
  const spec = [...SPECIALISTS.filter(want), ...extra.filter((id) => !SPECIALISTS.includes(id) && !CREW_ROW.includes(id)
    && !["ceo", "orchestrator", "pm", "lead"].includes(id))];
  nodes.push(...row(spec, ROW_Y.spec, SCALE.small, "small", spec.length > 6 ? 1.5 : STEP));
  let zone = null;
  if (agency) {
    const ids = CREW.map((c) => `crew:${c}`);
    nodes.push(...row(ids.slice(0, 5), ROW_Y.agency[0], SCALE.crew, "crew"), ...row(ids.slice(5), ROW_Y.agency[1], SCALE.crew, "crew"));
    const [x0, y0] = at(-2 * STEP - 1.1, ROW_Y.agency[0] - 1.6);
    const [x1, y1] = at(2 * STEP + 1.1, ROW_Y.agency[1] + 1.3);
    zone = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  }
  const tall = stackTop(RING.max) + 16 + 20;               // the tallest stack above a pad, symbol included
  const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
  const x0 = Math.min(...xs, zone ? zone.x : Infinity) - 70, x1 = Math.max(...xs, zone ? zone.x + zone.w : -Infinity) + 70;
  const y0 = Math.min(...ys) - tall - 12, y1 = Math.max(...ys, zone ? zone.y + zone.h : -Infinity) + 44;
  return { nodes, zone, box: { x: x0, y: y0, w: x1 - x0, h: y1 - y0 } };
}
