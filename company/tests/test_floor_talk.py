"""The live floor's talk (work folder 2026-11-23-company-floor-talk): while two roles talk (a hand-off, an ask, an
answer: the arc from sender to receiver) BOTH ends glow like a working role for the arc's life and go dark as it fades;
an open ask about running work keeps both lit until answered; the words come as a toast (6 s of unpaused time, hover
and focus hold it, at most 3, dismissible, then a 0.3 s fade) instead of the bottom bar's line. Runs the real
ui/lib/talk.js in node (skipped when node is not installed) and pins floor.js / floor.css to it."""
import json
import os
import shutil
import subprocess
import unittest

UI = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "ui"))


def read(*p):
    with open(os.path.join(UI, *p), encoding="utf-8") as f:
        return f.read()


SCRIPT = r"""
const m = await import(`file://${process.argv[1]}/lib/talk.js`);
const out = {};
const ids = (r) => r.map((x) => x.id);
// arcs: stages and who glows
out.stages = [0, 1799, 1800, 3199, 3200, 3999, 4000, 9000].map(m.arcStage);
const agentOf = (r) => (["lead", "qa", "ceo", "devops"].includes(r) ? r : r === "writer" ? "crew:writer" : null);
const arc = (stage) => ({ from: "lead", to: "qa", stage });
out.lit = Object.fromEntries(["fly", "hold", "fade", "done"].map((s) => [s, [...m.talking(arc(s), [], agentOf)].sort()]));
out.lit_none = [...m.talking(null, [], agentOf)];
out.lit_crew = [...m.talking({ from: "writer", to: "nobody", stage: "fly" }, [], agentOf)];
// open asks: only open decisions about work running now, not imported, from someone else
const desks = { mode: "v2", roles: {
  lead: { runs: [{ run: "r1", item: "f-2026-11-23-x", work: "2026-11-23-x" }], items: [] },
  qa: { runs: [], items: [
    { id: "d1", kind: "decision", from: "lead", about: "f-2026-11-23-x" },
    { id: "d2", kind: "decision", from: "devops", about: "f-old" },
    { id: "d3", kind: "decision", from: "lead", about: "f-2026-11-23-x", imported: true },
    { id: "h1", kind: "handoff", from: "lead", about: "f-2026-11-23-x" } ] },
  ceo: { runs: [], items: [ { id: "d4", kind: "decision", from: "devops", about: "2026-11-23-x" },
    { id: "d5", kind: "decision", from: "lead", about: "f-2026-11-23-x" } ] },
} };
out.asks = m.openAsks(desks);
out.asks_file_mode = m.openAsks({ mode: "files" });
out.asks_null = m.openAsks(null);
out.lit_asks = [...m.talking(null, out.asks, agentOf)].sort();
// toasts
const q = m.toasts();
const a = q.add({ n: 1 }, 0).toast, b = q.add({ n: 2 }, 100).toast, c = q.add({ n: 3 }, 200).toast;
const d = q.add({ n: 4 }, 300);
out.cap = { dropped: d.dropped, shown: ids(q.list()), first: a.id };
out.t_5999 = q.tick(100 + 5999);                // b not yet
q.hold(c.id, "hover", true, 1200);              // c held after 1 s of its 6
q.hold(c.id, "focus", true, 1500);
out.t_6100 = q.tick(6100);                      // b's time is up: it starts to fade
out.t_6399 = q.tick(6399);
out.t_6400 = q.tick(6400);                      // …and goes 0.3 s later
q.hold(c.id, "hover", false, 20000);            // still focused: still held
out.t_held = q.tick(30000);                     // c held; d (added at 300) faded at 6300? (ticked above) and went
q.hold(c.id, "focus", false, 40000);            // released at 40000 with 5000 left
out.t_44999 = q.tick(44999);
out.t_45000 = q.tick(45000);
out.t_45300 = q.tick(45300);
out.after = ids(q.list());
const r = m.toasts();
const x = r.add({}, 0).toast;
out.dismiss = [r.dismiss(x.id), r.dismiss(x.id), ids(r.list())];
r.add({}, 0); r.add({}, 0);
out.clear = r.clear().length;
out.consts = { ms: m.TOAST_MS, max: m.TOAST_MAX, out: m.TOAST_OUT_MS, arc: m.ARC };
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TalkStateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, UI], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        cls.o = json.loads(r.stdout)

    def test_constants(self):
        self.assertEqual(self.o["consts"], {"ms": 6000, "max": 3, "out": 300,
                                            "arc": {"draw": 1100, "move": 1800, "hold": 1400, "fade": 800}})

    def test_arc_stages(self):
        self.assertEqual(self.o["stages"], ["fly", "fly", "hold", "hold", "fade", "fade", "done", "done"])

    def test_both_ends_glow_while_the_arc_flies_and_holds(self):
        self.assertEqual(self.o["lit"], {"fly": ["lead", "qa"], "hold": ["lead", "qa"], "fade": [], "done": []})
        self.assertEqual(self.o["lit_none"], [])
        # an end that is not drawn on the floor lights nothing; a crew member maps to its agent id
        self.assertEqual(self.o["lit_crew"], ["crew:writer"])

    def test_open_asks_about_running_work_keep_both_lit(self):
        self.assertEqual(self.o["asks"], [["lead", "qa"], ["lead", "ceo"]])
        self.assertEqual(self.o["lit_asks"], ["ceo", "lead", "qa"])
        self.assertEqual(self.o["asks_file_mode"], [])
        self.assertEqual(self.o["asks_null"], [])

    def test_at_most_three_toasts_the_oldest_goes(self):
        self.assertEqual(self.o["cap"]["dropped"], [self.o["cap"]["first"]])
        self.assertEqual(self.o["cap"]["shown"], ["t2", "t3", "t4"])

    def test_six_seconds_then_a_short_fade(self):
        self.assertEqual(self.o["t_5999"], {"fade": [], "gone": []})
        self.assertEqual(self.o["t_6100"], {"fade": ["t2"], "gone": []})
        self.assertEqual(self.o["t_6399"], {"fade": ["t4"], "gone": []})
        self.assertEqual(self.o["t_6400"], {"fade": [], "gone": ["t2"]})

    def test_hover_and_focus_hold_it(self):
        self.assertEqual(self.o["t_held"], {"fade": [], "gone": ["t4"]})
        self.assertEqual(self.o["t_44999"], {"fade": [], "gone": []})
        self.assertEqual(self.o["t_45000"], {"fade": ["t3"], "gone": []})
        self.assertEqual(self.o["t_45300"], {"fade": [], "gone": ["t3"]})
        self.assertEqual(self.o["after"], [])

    def test_dismiss_and_clear(self):
        self.assertEqual(self.o["dismiss"], [True, False, []])
        self.assertEqual(self.o["clear"], 2)


ROOM = r"""
const m = await import(`file://${process.argv[1]}/lib/talk.js`);
const out = {};
out.lang = ["Fix the toast", "إصلاح الإشعار", "T01: عرض", "", null, "Привет"].map(m.titleLang);
// a 1000 x 500 drawing; a pad at the bottom start corner, one in the middle
const box = { x: 0, y: 0, w: 1000, h: 500 };
const corner = { x: 20, y: 420, w: 80, h: 60 }, mid = { x: 450, y: 200, w: 100, h: 80 };
const full = { w: 1000, h: 500, fit: "meet" };
const bottom = { w: 300, h: 200, edge: "bottom", rtl: false };
out.clear = m.toastRoom(box, [mid], full, bottom);                       // nothing under the corner: the box itself
out.full = m.toastRoom(box, [corner, mid], full, bottom);
out.rtl_far = m.toastRoom(box, [corner, mid], full, { ...bottom, rtl: true }); // RTL: the corner is the other side
const rtlPad = { x: 900, y: 420, w: 80, h: 60 };
out.rtl = m.toastRoom(box, [rtlPad, mid], full, { ...bottom, rtl: true });
// inline: the height follows the viewBox; the toasts at the top start
const inline = { w: 1000, h: Infinity, fit: "width" };
out.inline = m.toastRoom(box, [{ x: 20, y: 10, w: 80, h: 60 }, mid], inline, { w: 300, h: 150, edge: "top", rtl: false });
out.tiny = m.toastRoom(box, [corner], { w: 0, h: 0, fit: "meet" }, bottom);
// checks done here: with the returned box the corner is clear (meet: scale and centring like the browser's)
const place = (v, view) => { const sh = view.fit === "width" ? Math.min(view.w * v.h / v.w, view.h) : view.h;
  const s = Math.min(view.w / v.w, sh / v.h); return { s, ox: (view.w - v.w * s) / 2, oy: view.fit === "width" ? 0 : (sh - v.h * s) / 2, sh }; };
const px = (r, v, view) => { const p = place(v, view); return { l: (r.x - v.x) * p.s + p.ox, t: (r.y - v.y) * p.s + p.oy, r: (r.x + r.w - v.x) * p.s + p.ox, b: (r.y + r.h - v.y) * p.s + p.oy, sh: p.sh }; };
const c = px(corner, out.full, full);
out.full_px = { right: c.r, bottom: c.b, top: c.t, left: c.l };
const ir = px({ x: 20, y: 10, w: 80, h: 60 }, out.inline, inline);
out.inline_px = { top: ir.t, left: ir.l, sh: ir.sh };
const rr = px(rtlPad, out.rtl, full);
out.rtl_px = { left: rr.l, top: rr.t };
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ToastRoomTest(unittest.TestCase):
    """QA-BUG-01: the drawing keeps out of the toasts' corner (talk.js toastRoom), and the title's lang follows its
    script (titleLang)."""

    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "--input-type=module", "-e", ROOM, UI], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        cls.o = json.loads(r.stdout)

    def test_title_lang(self):
        self.assertEqual(self.o["lang"], ["en", "ar", "ar", "en", "en", "en"])

    def test_nothing_under_the_corner_keeps_the_box(self):
        self.assertEqual(self.o["clear"], {"x": 0, "y": 0, "w": 1000, "h": 500})
        self.assertEqual(self.o["rtl_far"], {"x": 0, "y": 0, "w": 1000, "h": 500})
        self.assertEqual(self.o["tiny"], {"x": 0, "y": 0, "w": 1000, "h": 500})

    def test_full_view_grows_the_box_until_the_corner_is_clear(self):
        v = self.o["full"]
        self.assertTrue(v["w"] > 1000 or v["h"] > 500, v)
        p = self.o["full_px"]   # the corner is x < 300 and y > 300 (500 - 200)
        self.assertTrue(p["left"] >= 300 - 0.5 or p["bottom"] <= 300 + 0.5, p)
        # the least growth, and the larger drawing of the two ways: 400 on the start side (scale 0.71) beats 300 at
        # the bottom (scale 0.63)
        self.assertAlmostEqual(v["w"], 1400, delta=2)
        self.assertEqual((v["x"] + v["w"], v["h"]), (1000, 500))

    def test_rtl_grows_on_the_right(self):
        v = self.o["rtl"]
        self.assertEqual(v["x"], 0)
        p = self.o["rtl_px"]    # the corner is x > 700 and y > 300
        self.assertTrue(p["left"] < 700 or p["top"] < 300 + 0.5, p)

    def test_inline_grows_at_the_top_and_keeps_its_scale(self):
        v = self.o["inline"]
        self.assertEqual((v["x"], v["w"]), (0, 1000))   # the width stays: the drawing keeps its size
        self.assertLess(v["y"], 0)
        self.assertGreaterEqual(self.o["inline_px"]["top"], 150 - 0.5)


class TalkFloorContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = read("views", "floor.js")
        cls.css = read("styles", "floor.css")

    def test_the_bottom_line_is_gone(self):
        for s in ("floor__talk", "data-floor-talk", "TALK_MS", "say(", "talkUntil"):
            self.assertNotIn(s, self.src)
        self.assertNotIn("floor__talk", self.css)

    def test_one_polite_toast_region_in_the_stage_of_both_views(self):
        self.assertIn('<div class="floor__toasts" data-floor-toasts aria-live="polite"', self.src)
        self.assertEqual(self.src.count("${toastRegion}"), 2)
        self.assertIn("inset-inline-start: var(--s3)", self.css)

    def test_glow_comes_from_talk_js(self):
        self.assertIn('import { ARC, arcStage, openAsks, talking, titleLang, toastRoom, toasts } from "../lib/talk.js";', self.src)
        self.assertIn("const lit = isOn || st.lit.has(id);", self.src)
        self.assertIn('n.g.classList.toggle("is-on", lit);', self.src)
        self.assertIn("isLive() && v2() ? openAsks(st.desks).map(([a, b]) => viaMedia(a, b, agentOf)) : []", self.src)
        # the links still join working agents only: onSet() knows nothing of talk
        on = self.src[self.src.index("function onSet()"):self.src.index("const busyIds")]
        self.assertNotIn("lit", on)

    def test_toast_keys_and_dismiss(self):
        self.assertIn("data-toast-close", self.src)
        self.assertIn('if (e.key === "Escape") { e.preventDefault(); dismissToast(tst.dataset.toast); }', self.src)
        for lang in ("en", "ar"):
            keys = json.loads(read("i18n", lang + ".json"))
            for k in ("floor.toast.region", "floor.toast.arrow", "floor.toast.to", "floor.toast.dismiss",
                      "floor.talk.handoff", "floor.talk.ask", "floor.talk.answer"):
                self.assertIn(k, keys)
            self.assertNotIn("floor.talk", keys)
        self.assertEqual(json.loads(read("i18n", "ar.json"))["floor.toast.arrow"], "←")

    def test_toasts_room_and_title_lang(self):
        self.assertIn("fitRoom();\n  }", self.src)                       # after every build
        self.assertIn("v = toastRoom(fig.box, roomRects(), view, room);", self.src)
        self.assertIn("new ResizeObserver(", self.src)
        self.assertIn("roomObs?.disconnect();", self.src)
        self.assertNotIn('lang="en" dir="auto" data-toast-msg', self.src)
        self.assertIn('lang="${titleLang(itemTitle(job.item))}"', self.src)
        self.assertIn("max-block-size: calc(3 * var(--ftoast-h) + 2 * var(--s2))", self.css)
        self.assertNotIn(".floor__toasts:empty", self.css)

    def test_reduced_motion_no_slide_and_light_no_glow(self):
        rm = self.css[self.css.index("@media (prefers-reduced-motion: reduce)"):]
        self.assertIn(".ftoast { animation-name: ftoast-appear; }", rm)
        self.assertIn("@keyframes ftoast-appear { from { opacity: 0; } }", self.css)
        self.assertIn(':root[data-theme="light"] .ftoast { box-shadow: var(--shadow-pop); }', self.css)


if __name__ == "__main__":
    unittest.main()
