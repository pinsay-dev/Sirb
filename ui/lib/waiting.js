// The Waiting for you list as data (no DOM), so its counts can be tested in node: what still waits for the CEO,
// and what the CEO answered on this screen. An item the CEO answered leaves the waiting list and its counts at once,
// even while a re-read still returns it (v1 re-reads every 15 s); it shows in the quieter Answered strip instead.
// waitingModel(waiting, answered: Map id → {state, it}, filter) →
//   {open: [items still waiting, in order], counts: {all, spec, blocked, other}, list: [open items of the filter],
//    done: [{state, it}, … answered on this screen, newest first]}
export const KINDS = ["spec", "blocked", "other"];

export function waitingModel(waiting, answered, filter = "all") {
  const ans = answered || new Map();
  const open = (waiting || []).filter((w) => !ans.has(w.id));
  const counts = { all: open.length, spec: 0, blocked: 0, other: 0 };
  open.forEach((w) => { const k = KINDS.includes(w.kind) ? w.kind : "other"; counts[k] += 1; });
  const list = open.filter((w) => filter === "all" || (KINDS.includes(w.kind) ? w.kind : "other") === filter);
  const done = [...ans.values()].reverse();
  return { open, counts, list, done };
}
