"""The event log (lib/events.py): ULIDs, timestamps, machine id, validation, append under lock, complete-line reads."""
import hermetic  # noqa: F401  (first: isolates machine state)
import json
import multiprocessing
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
import events  # noqa: E402

M = "0123456789ab"


def _writer(data_dir, n, tag):
    for i in range(n):
        events.append(data_dir, events.make("item.edited", "i-x", {"text": "%s-%d" % (tag, i) * 20}, machine_id=M))


class EventsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="company-events-")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_ulid_is_26_chars_and_sorts_by_time(self):
        a, b = events.ulid(1000), events.ulid(2000)
        self.assertEqual(len(a), 26)
        self.assertLess(a, b)
        self.assertNotEqual(events.ulid(5), events.ulid(5))

    def test_ts_is_fixed_width_utc_and_parses_back(self):
        ts = events.now_ts()
        self.assertRegex(ts, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
        self.assertEqual(events.now_ts(events.parse_ts(ts)), ts)

    def test_machine_is_made_once(self):
        a = events.machine()
        self.assertRegex(a["id"], r"^[0-9a-f]{12}$")
        self.assertEqual(events.machine(), a)
        self.assertTrue(os.path.isfile(os.path.join(os.environ["COMPANY_STATE_DIR"], "machine.yml")))

    def test_validate_refuses_bad_shapes(self):
        good = events.make("item.created", "i-abc", {"kind": "idea", "title": "x"}, machine_id=M)
        for k, v in (("id", "short"), ("ts", "2026-11-18"), ("machine", "XYZ"), ("actor", "CEO!"),
                     ("type", "nodot"), ("item", "no id"), ("data", [])):
            bad = dict(good, **{k: v})
            with self.assertRaises(events.EventError, msg=k):
                events.validate(bad)
        with self.assertRaises(events.EventError):
            events.make("item.edited", "i-a", {"text": "x" * (events.DATA_MAX + 1)}, machine_id=M)

    def test_append_then_read_from_offsets(self):
        e1 = events.make("item.created", "i-a", {"kind": "idea", "title": "one"}, machine_id=M)
        path = events.append(self.d, e1)
        self.assertEqual(path, os.path.join(self.d, "events", M, e1["ts"][:7] + ".jsonl"))
        evs, bad, off = events.read_from(path)
        self.assertEqual((evs, bad), ([e1], []))
        e2 = events.make("item.status", "i-a", {"status": "backlog"}, machine_id=M)
        events.append(self.d, e2)
        evs, bad, off2 = events.read_from(path, off)
        self.assertEqual(evs, [e2])
        self.assertEqual(off2, os.path.getsize(path))
        self.assertEqual(events.files(self.d), ["events/%s/%s.jsonl" % (M, e1["ts"][:7])])

    def test_a_torn_line_is_left_then_closed_and_skipped(self):
        e1 = events.make("item.created", "i-a", {"kind": "idea", "title": "one"}, machine_id=M)
        path = events.append(self.d, e1)
        with open(path, "ab") as f:
            f.write(b'{"id": "torn')          # a writer crashed mid-line
        evs, bad, off = events.read_from(path)
        self.assertEqual((len(evs), bad), (1, []))  # the torn tail waits (no newline yet)
        e2 = events.make("item.status", "i-a", {"status": "backlog"}, machine_id=M)
        events.append(self.d, e2)                   # closes the torn line first, never glues onto it
        evs, bad, _ = events.read_from(path, off)
        self.assertEqual(evs, [e2])
        self.assertEqual(len(bad), 1)

    def test_concurrent_writers_never_interleave(self):
        procs = [multiprocessing.Process(target=_writer, args=(self.d, 200, t)) for t in "abcd"]
        for p in procs:
            p.start()
        for p in procs:
            p.join(60)
        evs, bad, _ = [], [], 0
        for rel in events.files(self.d):
            e, b, _ = events.read_from(os.path.join(self.d, rel))
            evs += e
            bad += b
        self.assertEqual(bad, [])
        self.assertEqual(len(evs), 800)
        self.assertEqual(len({e["id"] for e in evs}), 800)

    def test_encode_is_one_sorted_compact_line(self):
        e = events.make("item.created", "i-a", {"b": 1, "a": "ü"}, machine_id=M)
        line = events.encode(e)
        self.assertTrue(line.endswith(b"\n"))
        self.assertEqual(line.count(b"\n"), 1)
        self.assertEqual(json.loads(line), e)
        self.assertIn("ü".encode(), line)


if __name__ == "__main__":
    unittest.main()
