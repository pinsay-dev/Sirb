"""The local read copy (lib/statedb.py): fold, order independence, ingest from offsets, dedup, replay, doctor."""
import hermetic  # noqa: F401  (first: isolates machine state)
import os
import random
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import events  # noqa: E402
import statedb  # noqa: E402

A, B = "aaaaaaaaaaaa", "bbbbbbbbbbbb"


def ev(type_, item, data, machine=A, ms=0, actor="ceo"):
    ts = events.now_ts(events.parse_ts("2026-11-18T10:00:00.000Z") + __import__("datetime").timedelta(milliseconds=ms))
    return events.make(type_, item, data, actor=actor, machine_id=machine, ts=ts, id_=events.ulid(1763460000000 + ms))


def story():
    """A small history touching every folded table, from two machines."""
    run = events.ulid(1)
    return [
        ev("item.created", "f-2026-11-18-x", {"kind": "feature", "title": "X", "status": "spec", "path": "work/x"}, A, 0),
        ev("item.created", "t-2026-11-18-x-T01", {"kind": "task", "title": "T01", "parent": "f-2026-11-18-x",
                                                  "status": "planned"}, A, 10),
        ev("item.status", "t-2026-11-18-x-T01", {"status": "in_progress"}, B, 20, "builder"),
        ev("item.status", "t-2026-11-18-x-T01", {"status": "review", "note": "proof"}, A, 30, "builder"),
        ev("item.edited", "f-2026-11-18-x", {"title": "X, renamed"}, B, 40),
        ev("item.suggested", "t-2026-11-18-x-T01", {"status": "done", "reason": "branch merged"}, A, 50, "system"),
        ev("item.linked", "i-01", {"to": "f-2026-11-18-x", "rel": "spec"}, B, 60),
        ev("waiting.opened", "d-01", {"question": "Approve?", "about": "f-2026-11-18-x", "kind": "spec",
                                    "from": "pm"}, A, 70),
        ev("waiting.answered", "d-01", {"text": "yes"}, B, 80),
        ev("waiting.kept", "d-01", {}, A, 85),
        ev("run.started", "t-2026-11-18-x-T01", {"run": run, "role": "builder", "seat": {"provider": "claude",
           "model_id": "m", "tier": "low", "family": "claude"}, "work": "2026-11-18-x", "task": "T01",
           "workdir": "/w", "pid": 42}, A, 90),
        ev("run.lost", "t-2026-11-18-x-T01", {"run": run, "reason": "process gone"}, A, 100, "system"),
        ev("run.finished", "t-2026-11-18-x-T01", {"run": run, "exit": 0, "minutes": 1.5,
           "tokens": {"input": 5, "output": 7}}, A, 110),
        ev("review.verdict", "f-2026-11-18-x", {"verdict": "approve", "file": "REVIEW-feature-gemini.md"}, B, 120),
        ev("sync.marker", "m-" + B, {"name": "laptop", "live_runs": [run], "head": "abc"}, B, 130, "system"),
        ev("file.local", "f-2026-11-18-x", {"path": "work/x/shot.png", "size": 2000000}, A, 140, "system"),
        ev("item.created", "h-x-to-qa", {"kind": "handoff", "title": "Check X", "status": "backlog", "owner": "qa",
                                         "from": "lead", "parent": "f-2026-11-18-x"}, B, 150, "lead"),
    ]


class StateDbTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="company-statedb-")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def fold(self, evs):
        cx = statedb.connect(":memory:")
        cx.execute("BEGIN")
        for e in evs:
            statedb.insert(cx, e)
        cx.execute("COMMIT")
        return cx

    def test_fold_gives_the_expected_rows(self):
        cx = self.fold(story())
        t = cx.execute("SELECT * FROM items WHERE id = 't-2026-11-18-x-T01'").fetchone()
        self.assertEqual((t["kind"], t["status"], t["note"], t["parent"]), ("task", "review", "proof", "f-2026-11-18-x"))
        f = cx.execute("SELECT * FROM items WHERE id = 'f-2026-11-18-x'").fetchone()
        self.assertEqual((f["title"], f["status"], f["machine"]), ("X, renamed", "spec", A))
        d = cx.execute("SELECT * FROM decisions").fetchone()
        self.assertEqual((d["state"], d["answer"], d["question"], d["by"]), ("answered", "yes", "Approve?", "ceo"))
        self.assertEqual((d["from_role"], d["to_role"]), ("pm", "ceo"))
        h = cx.execute("SELECT * FROM items WHERE id = 'h-x-to-qa'").fetchone()
        self.assertEqual((h["kind"], h["owner"], h["from_role"], h["status"]), ("handoff", "qa", "lead", "backlog"))
        r = cx.execute("SELECT * FROM runs").fetchone()
        self.assertEqual((r["exit"], r["lost_reason"], r["pid"], r["family"]), (0, "process gone", 42, "claude"))
        self.assertEqual(cx.execute("SELECT count(*) FROM events").fetchone()[0], len(story()))

    def test_any_order_folds_to_the_same_rows(self):
        evs = story()
        want = statedb.dump(self.fold(evs))
        for seed in range(25):
            shuffled = evs[:]
            random.Random(seed).shuffle(shuffled)
            self.assertEqual(statedb.dump(self.fold(shuffled)), want, "seed %d" % seed)

    def test_an_explicit_change_beats_a_later_create(self):
        a = ev("item.status", "i-1", {"status": "dropped"}, A, 0)
        b = ev("item.created", "i-1", {"kind": "idea", "title": "late import", "status": "idea"}, B, 500)
        for order in ([a, b], [b, a]):
            row = self.fold(order).execute("SELECT status, title, kind FROM items").fetchone()
            self.assertEqual(tuple(row), ("dropped", "late import", "idea"))

    def test_a_duplicate_event_is_stored_once(self):
        e = story()[0]
        cx = self.fold([e, e])
        self.assertEqual(cx.execute("SELECT count(*) FROM events").fetchone()[0], 1)

    def test_ingest_reads_only_new_lines(self):
        cx = statedb.connect(os.path.join(self.d, "db", "state.db"))
        evs = story()
        for e in evs[:5]:
            events.append(self.d, e)
        self.assertEqual(statedb.ingest(cx, self.d), {"new": 5, "bad": 0})
        self.assertEqual(statedb.ingest(cx, self.d), {"new": 0, "bad": 0})
        for e in evs[5:]:
            events.append(self.d, e)
        self.assertEqual(statedb.ingest(cx, self.d)["new"], len(evs) - 5)
        self.assertEqual(cx.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_a_replaced_shorter_file_is_read_once(self):
        cx = statedb.connect(os.path.join(self.d, "db", "state.db"))
        evs = story()
        for e in evs[:5]:
            events.append(self.d, e)
        statedb.ingest(cx, self.d)
        rel = events.files(self.d)[0]
        with open(os.path.join(self.d, rel), "rb") as f:   # bytes, so the line ends are the same on every OS
            first = f.readline()
        with open(os.path.join(self.d, rel), "wb") as f:   # replaced by a shorter file (e.g. a restore)
            f.write(first)
        self.assertEqual(statedb.ingest(cx, self.d), {"new": 0, "bad": 0})
        self.assertEqual(cx.execute("SELECT offset FROM files WHERE path = ?", (rel,)).fetchone()[0], len(first))
        self.assertEqual(statedb.ingest(cx, self.d), {"new": 0, "bad": 0})

    def test_doctor_says_ok_then_finds_a_hand_edit(self):
        cx = statedb.connect(os.path.join(self.d, "db", "state.db"))
        for e in story():
            events.append(self.d, e)
        rep = statedb.doctor(cx, self.d)
        self.assertEqual((rep["ok"], rep["events"], rep["diffs"]), (True, len(story()), []))
        cx.execute("UPDATE items SET status = 'done' WHERE id = 'f-2026-11-18-x'")
        rep = statedb.doctor(cx, self.d)
        self.assertFalse(rep["ok"])
        self.assertTrue(any(x.startswith("items: only in the DB") for x in rep["diffs"]))

    def test_replay_file_order_equals_time_order(self):
        evs = story()
        random.Random(3).shuffle(evs)
        for e in evs:
            events.append(self.d, e)
        self.assertEqual(statedb.dump(statedb.replay(self.d, sort=False)), statedb.dump(statedb.replay(self.d)))

    def test_a_db_from_an_older_build_is_remade_from_the_log(self):
        # 2026-11-18: a state.db made before `from_role` existed, same user_version, broke the import
        path = os.path.join(self.d, "db", "state.db")
        os.makedirs(os.path.dirname(path))
        old = statedb.SCHEMA.replace(" from_role TEXT,\n  from_role_rev TEXT,", "", 1)
        self.assertNotEqual(old, statedb.SCHEMA)
        import sqlite3
        raw = sqlite3.connect(path)
        raw.executescript(old)
        raw.execute("PRAGMA user_version = %d" % statedb.SCHEMA_VERSION)
        raw.execute("INSERT INTO files (path, offset) VALUES ('events/x.jsonl', 999)")
        raw.execute("INSERT INTO meta (key, value) VALUES ('kept', ?)", ('"yes"',))
        raw.commit()
        raw.close()
        evs = story()
        for e in evs:
            events.append(self.d, e)
        cx = statedb.connect(path)
        self.assertIn("from_role", [r[1] for r in cx.execute("PRAGMA table_info(items)")])
        self.assertEqual(statedb.meta_get(cx, "kept"), "yes")
        self.assertEqual(statedb.ingest(cx, self.d), {"new": len(evs), "bad": 0})
        self.assertEqual(statedb.dump(cx), statedb.dump(statedb.replay(self.d)))
        self.assertEqual(cx.execute("SELECT from_role FROM items WHERE id = 'h-x-to-qa'").fetchone()[0], "lead")
        cx.close()
        cx = statedb.connect(path)  # a current DB is left alone
        self.assertEqual(cx.execute("SELECT count(*) FROM events").fetchone()[0], len(evs))

    def test_heartbeats_and_meta_are_local_only(self):
        cx = statedb.connect(":memory:")
        statedb.beat(cx, "r1", pid=7, lstart="x", now=100.0)
        statedb.beat(cx, "r1", output=101.0, now=105.0)
        self.assertEqual(tuple(cx.execute("SELECT pid, lstart, beat, output FROM heartbeats").fetchone()),
                         (7, "x", 105.0, 101.0))
        statedb.meta_set(cx, "sync", {"ok": True})
        self.assertEqual(statedb.meta_get(cx, "sync"), {"ok": True})
        self.assertNotIn("heartbeats", statedb.dump(cx))


if __name__ == "__main__":
    unittest.main()
