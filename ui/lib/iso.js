// The glow kit for the console's isometric figures (the live floor, views/floor.js; its geometry is ui/lib/holo.js).
// Ported from the iso-glow skill (~/.claude/skills/iso-glow). Colours come only from ui/styles/iso.css (tokens),
// never from here.

// The glow filters, once per figure. userSpaceOnUse: a perfectly straight path has a zero-height box and would vanish
// under the default filter region. The light theme switches them off in CSS (iso.css), not here.
export function glowDefs() {
  const reg = 'filterUnits="userSpaceOnUse" x="-4000" y="-4000" width="12000" height="12000"';
  return `<defs>
<filter id="iso-glow" ${reg}><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="iso-soft" ${reg}><feGaussianBlur stdDeviation="2.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="iso-bloom" ${reg}><feGaussianBlur stdDeviation="9"/></filter>
</defs>`;
}

export const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// A frame loop that runs only while `target` is on screen and the tab is visible: fn(timestampMs) every animation
// frame. Returns stop(), which also removes its observers. Animate from the timestamp, never by counting frames.
export function ticker(target, fn) {
  let seen = false, raf = 0, dead = false;
  const tick = (ts) => { raf = 0; if (dead) return; fn(ts); want(); };
  const want = () => { if (!dead && !raf && seen && !document.hidden) raf = requestAnimationFrame(tick); };
  const halt = () => { if (raf) cancelAnimationFrame(raf); raf = 0; };
  const io = new IntersectionObserver((es) => { seen = es.some((e) => e.isIntersecting); if (seen) want(); else halt(); });
  io.observe(target);
  const vis = () => (document.hidden ? halt() : want());
  document.addEventListener("visibilitychange", vis);
  return () => { dead = true; halt(); io.disconnect(); document.removeEventListener("visibilitychange", vis); };
}
