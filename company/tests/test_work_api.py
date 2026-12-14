"""The Work view's API (T15): a watcher suggestion shows until it is confirmed (the item reaches that status) or
dismissed (POST /api/items/<id>/dismiss writes an `item.suggested` with no status); unknown items 404/422."""
import hermetic  # noqa: F401  (first: isolates machine state)
import unittest

from test_api_state import Base


class SuggestionTest(Base):
    def suggested(self, item, status):
        self.p.write("item.suggested", item, {"status": status, "reason": "branch task/x merged into main",
                                             "auto": True}, actor="system")

    def row(self, view, item):
        return next(r for r in self.ok("GET", "/api/items", query={"view": view})["items"] if r["id"] == item)

    def test_dismiss_and_confirm(self):
        a = self.ok("POST", "/api/ideas", {"text": "Dismiss me"})["id"]
        b = self.ok("POST", "/api/ideas", {"text": "Confirm me"})["id"]
        self.suggested(a, "dropped")
        self.suggested(b, "backlog")
        self.assertEqual(self.row("backlog", a)["suggestion"],
                         {"status": "dropped", "reason": "branch task/x merged into main"})
        out = self.ok("POST", "/api/items/%s/dismiss" % a)
        self.assertIsNone(out["suggestion"])
        self.assertEqual(out["status"], "idea")
        self.assertIsNone(self.row("backlog", a)["suggestion"])
        self.assertEqual(self.ok("GET", "/api/items/" + a)["events"][-1]["data"],
                         {"status": None, "reason": None, "dismissed": True})
        self.assertIsNotNone(self.row("backlog", b)["suggestion"])
        self.ok("POST", "/api/items/%s/status" % b, {"status": "backlog"})       # Confirm = take the suggested status
        self.assertIsNone(self.row("backlog", b)["suggestion"])

    def test_unknown(self):
        st, obj = self.call("POST", "/api/items/i-nothing/dismiss")
        self.assertIn(st, (404, 422), obj)


if __name__ == "__main__":
    unittest.main()
