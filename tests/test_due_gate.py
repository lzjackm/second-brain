"""Reschedule and owner-set due times (Dec 17, comms feedback): reschedule keeps the item in Needs me, a run's change to
an owner-set due time becomes a suggestion, and the owner can accept or dismiss it."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
sys.path.insert(0, str(ROOT / "app"))
import identity  # noqa: E402
import due_gate  # noqa: E402
import server  # noqa: E402

MINE = "2026-12-18T14:00:00-05:00"


def item(**kw):
    return {"id": "main-d", "title": "D", "status": "open", "created": "2026-12-17T09:00:00-05:00", "updated": "2026-12-17T09:00:00-05:00",
            "steps": [{"id": "s1", "owner": identity.OWNER, "status": "todo", "text": "x"}], **kw}


class DueGate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = [mock.patch.object(due_gate, "ITEMS", self.tmp), mock.patch.object(server, "ITEMS", self.tmp),
                  mock.patch.object(server, "LOG", self.tmp / "actions.jsonl")]   # never the real action log
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def put(self, it):
        (self.tmp / f"{it['id']}.json").write_text(json.dumps(it))

    def get(self):
        return json.loads((self.tmp / "main-d.json").read_text())

    def test_run_change_becomes_a_suggestion(self):
        self.put(item(due="2026-12-21", due_by_owner=MINE, history=[{"ts": "t", "by": "sync:main", "event": "due moved"}]))
        self.assertEqual(due_gate.sweep(), ["main-d"])
        it = self.get()
        self.assertEqual(it["due"], MINE)
        self.assertEqual((it["due_suggestion"]["due"], it["due_suggestion"]["by"]), ("2026-12-21", "sync:main"))

    def test_items_without_an_owner_date_are_untouched(self):
        self.put(item(due="2026-12-21"))
        self.assertEqual(due_gate.sweep(), [])
        self.assertNotIn("due_suggestion", self.get())

    def test_reschedule_keeps_it_in_needs_me_and_protects_the_time(self):
        self.put(item(due="2026-12-17"))
        code, res = server.act("main-d", {"action": "reschedule", "due": "2026-12-18T14:00:00"})
        self.assertEqual(code, 200, res)
        it = self.get()
        self.assertEqual(it["status"], "open")
        self.assertTrue(it["due"].startswith("2026-12-18T14:00:00"))
        self.assertEqual(it["due"], it["due_by_owner"])

    def test_accept_and_dismiss_suggestion(self):
        self.put(item(due=MINE, due_by_owner=MINE, due_suggestion={"due": "2026-12-21", "at": "t", "by": "sync:main"}))
        self.assertEqual(server.act("main-d", {"action": "accept_due"})[0], 200)
        it = self.get()
        self.assertEqual((it["due"], it["due_by_owner"]), ("2026-12-21", "2026-12-21"))
        self.assertNotIn("due_suggestion", it)
        self.put(item(due=MINE, due_by_owner=MINE, due_suggestion={"due": "2026-12-21", "at": "t", "by": "x"}))
        self.assertEqual(server.act("main-d", {"action": "dismiss_due"})[0], 200)
        it = self.get()
        self.assertEqual(it["due"], MINE)
        self.assertNotIn("due_suggestion", it)

    def test_reschedule_needs_a_time(self):
        self.put(item())
        self.assertEqual(server.act("main-d", {"action": "reschedule", "due": "soon"})[0], 400)


if __name__ == "__main__":
    unittest.main()
