// The media agency's crew on the live floor (work folder 2026-11-25-company-floor-crew). /api/desks puts the agency's
// own live runs for this product's client on `crew:<agency role>` desks (`crew: true` rows). The floor draws ten crew
// pads (CREW in flows.js); an agency role without a pad of its own lights the drawn role nearest its work, and its
// card still names the role that runs. Pure: no DOM, node-testable.

// agency role without a pad → the drawn crew role it shows on
export const CREW_HOST = {
  "static-designer": "motion-builder", designer: "creative-director", "brand-designer": "creative-director",
  social: "publisher",
};

// The floor node for a desk's role: the role's own node, `crew:<role>` (a talk names the agency role bare), or the
// crew host's pad; null when nothing on the floor shows it.
export function agentFor(role, hasNode) {
  if (!role) return null;
  if (hasNode(role)) return role;
  const bare = role.startsWith("crew:") ? role.slice(5) : role;
  if (hasNode(`crew:${bare}`)) return `crew:${bare}`;
  const host = CREW_HOST[bare];
  if (role.startsWith("crew:") && host && hasNode(`crew:${host}`)) return `crew:${host}`;
  return null;
}

// A crew run row's own fields for a floor task: {crew, brief}. brief: the agency brief's heading, else the work
// folder without its date; "" for a company run.
// requester: who asked for that brief (desks `requester`: "ceo" or a company role), "" when unknown.
export function crewFields(r) {
  if (!r || !r.crew) return { crew: false, brief: "", requester: "" };
  return { crew: true, brief: r.brief || String(r.work || "").replace(/^\d{4}-\d{2}-\d{2}-/, ""), requester: r.requester || "" };
}

// The agency's work is media's work (the CEO, 2026-11-25): media, the contracted seat, holds every crew run too, so it
// is lit while its crew works and lists their tasks in its side panel.
export const holds = (x, id) => Boolean(x) && (x.agent === id || (id === "media" && Boolean(x.crew)));

// Where media's line goes (the CEO: "who asked for it, or whom it returns it to"): the requesters of the crew work
// it holds that the floor draws; its org-chart manager (orgManager()) only when a crew run's requester is unknown or
// not drawn, or media runs work of its own. Lost runs count for nothing; [] when media holds nothing.
export function mediaUp(tasks, hasNode, orgManager) {
  const up = [];
  let org = false;
  (tasks || []).forEach((x) => {
    if (x.status === "lost" || !holds(x, "media")) return;
    const r = x.crew ? x.requester || "" : "";
    if (r && r !== "media" && !r.startsWith("crew:") && hasNode(r)) { if (!up.includes(r)) up.push(r); }
    else org = true;
  });
  const m = org ? orgManager() : null;
  if (m && !up.includes(m)) up.push(m);
  return up;
}


// The agency is a separate company: the CEO talks to its contracted media seat, never to the crew. A talk between a
// crew role and the CEO (an arc, an open ask) is drawn between that crew role and media instead; [from, to].
export function viaMedia(from, to, agentOf) {
  const crew = (r) => String((r && agentOf(r)) || "").startsWith("crew:");
  if (from === "ceo" && crew(to)) return ["media", to];
  if (to === "ceo" && crew(from)) return [from, "media"];
  return [from, to];
}
