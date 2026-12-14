"""Memory index and query tool (bin/memory_db.py, bin/memq.py, bin/brainapi.py): scoped, read-only, compact."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402
import memory_db  # noqa: E402
import memq  # noqa: E402


def make_brain(tmp):
    (tmp / "queue" / "items").mkdir(parents=True)
    (tmp / "log").mkdir()
    it = {"id": "t-1", "key": "t:1", "area": "zero", "type": "review", "status": "open", "title": "Rebate tiers check",
          "context": "Launch rebate tiers for builders", "history": [{"ts": "2026-12-01T09:00:00-05:00", "by": "lead:zero", "event": "created"}] * 30,
          "chat": [{"ts": "x", "role": "owner", "text": "long chat " * 200}],
          "steps": [{"id": "s1", "owner": identity.OWNER, "status": "todo", "text": "Log it", "draft": "| D1 | rebate |",
                     "execute": {"kind": "ledger_pr"}, "revisions": [{"note": "x" * 3000}], "made_by": {"run": "r"}}]}
    (tmp / "queue" / "items" / "t-1.json").write_text(json.dumps(it))
    (tmp / "log" / "actions.jsonl").write_text(json.dumps({"ts": "2026-12-02T10:00:00-05:00", "item_id": "t-1", "action": "do_step",
                                                           "step_id": "s1", "execute_kind": "ledger_pr", "edited": False}) + "\n")
    led = tmp / "state" / "snapshots" / (identity.LEDGER_AREA or "zero")
    led.mkdir(parents=True)
    (led / "DECISIONS.md").write_text("# Decisions\n\nR901 the secret ledger row about rebates\n")
    (tmp / "state" / "snapshots" / "drive").mkdir()
    (tmp / "state" / "snapshots" / "drive" / "memo.md").write_text("# Memo\n\nrebate memo from drive\n")
    return tmp


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        make_brain(self.tmp)
        self.p = [mock.patch.object(memory_db, "ROOT", self.tmp), mock.patch.object(memory_db, "ITEMS", self.tmp / "queue" / "items"),
                  mock.patch.object(memory_db, "SNAP", self.tmp / "state" / "snapshots"),
                  mock.patch.object(memq, "ROOT", self.tmp),
                  mock.patch.object(identity, "LEDGER_AREA", identity.LEDGER_AREA or "zero"),
                  mock.patch.object(identity, "LEDGER_PATH", identity.LEDGER_PATH or "/x")]
        for p in self.p:
            p.start()
        self.db = self.tmp / "state" / "memory.db"

    def tearDown(self):
        for p in self.p:
            p.stop()

    def build(self, scopes):
        with mock.patch.object(memory_db, "scopes", lambda: set(scopes)):
            memory_db.build(self.db)
            return memq.connect(self.db)

    def test_ledger_rows_hidden_without_access(self):
        con = self.build({"own", "drive"})
        hits = memq.search("rebate", con=con)
        self.assertTrue(hits)
        self.assertFalse([h for h in hits if "DECISIONS" in h["path"]])

    def test_access_removed_after_build_hides_rows(self):
        with mock.patch.object(memory_db, "scopes", lambda: {"own", "drive", "ledger"}):
            memory_db.build(self.db)
        with mock.patch.object(memory_db, "scopes", lambda: {"own", "drive"}):
            con = memq.connect(self.db)
            self.assertFalse([h for h in memq.search("R901", con=con)])
            self.assertEqual(memq.sql("select count(*) n from docs where body like '%R901%'", con)[0]["n"], 0)

    def test_sql_is_select_only_and_views_only(self):
        con = self.build({"own"})
        with self.assertRaises(ValueError):
            memq.sql("delete from items", con)
        with self.assertRaises(Exception):
            memq.sql("select * from main.docs", con)
        with self.assertRaises(Exception):
            memq.sql("select body from docs_fts", con)
        self.assertEqual(memq.sql("select id from items", con)[0]["id"], "t-1")
        self.assertEqual(memq.sql("select event from events where actor = 'owner'", con)[0]["event"], "do_step")

    def test_item_is_compact_and_live(self):
        full = (self.tmp / "queue" / "items" / "t-1.json").stat().st_size
        out = memq.item("t-1")
        self.assertNotIn("history", out)
        self.assertNotIn("chat", out)
        self.assertNotIn("revisions", out["steps"][0])
        self.assertLess(len(json.dumps(out)), full / 4)
        self.assertIn("history", memq.item("t-1", history=True))
        self.assertEqual(memq.item("../etc")["error"], "bad item id")

    def test_output_capped(self):
        con = self.build({"own"})
        rows = memq.emit([{"a": "x" * 1000}] * 500)
        self.assertLessEqual(len(rows), memq.MAX_ROWS + 1)
        self.assertIn("_note", rows[-1])
        self.assertTrue(con)


class MemoryHardeningTest(MemoryTest):
    def test_architect_copy_of_ledger_is_ledger_scope(self):
        sa = self.tmp / "state" / "snapshots" / "sa" / "ledger-copy"
        sa.mkdir(parents=True)
        (sa / "DECISIONS.md").write_text("# Decisions\n\nR901 copy of the ledger row\n")
        cfg = {**identity.CFG, "modules": {**(identity.CFG.get("modules") or {}),
               "architect": {"sources": [{"repo": identity.LEDGER_PATH or "/x", "dest": "ledger-copy"}]}}}
        with mock.patch.object(identity, "CFG", cfg):
            con = self.build({"own", "sa"})
            self.assertFalse(memq.search("R901", con=con))

    def test_unknown_access_fails_closed(self):
        (self.tmp / "state").mkdir(exist_ok=True)
        self.assertFalse(memory_db.ledger_readable())
        (self.tmp / "state" / "ledger-access.json").write_text(json.dumps({"repo": "someone/else", "perms": {"pull": True}}))
        with mock.patch.object(memory_db, "ledger_repo", lambda: "org/ledger"):
            self.assertFalse(memory_db.ledger_readable())
            (self.tmp / "state" / "ledger-access.json").write_text(json.dumps({"repo": "org/ledger", "perms": {"pull": True}}))
            self.assertTrue(memory_db.ledger_readable())

    def test_literals_untouched_and_runaway_stopped(self):
        con = self.build({"own"})
        self.assertEqual(memq.sql("select 'items' as x from items", con)[0]["x"], "items")
        with self.assertRaises(ValueError):
            memq.sql("with recursive c(x) as (select 1 union all select x+1 from c) select count(*) from c", con)


if __name__ == "__main__":
    unittest.main()
