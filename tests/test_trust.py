"""Earned automatic actions (bin/trust.py): only the owner's switch turns them on, only kinds that stay with the owner,
only after a clean streak, never counting automatic presses, and always through the app's own press path."""
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402
import trust  # noqa: E402

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=identity.TZ)


def row(kind, action="do_step", edited=False, auto=None):
    r = {"ts": "2026-12-01T10:00:00-05:00", "action": action, "execute_kind": kind, "step_owner": identity.OWNER, "edited": edited}
    if auto:
        r["auto"] = auto
    return r


def item(kind="brain_edit", owner=None, updated=NOW - timedelta(hours=1), **extra):
    step = {"id": "s1", "owner": owner or identity.OWNER, "status": "todo", "draft": "rule text", "execute": {"kind": kind}}
    step.update(extra.pop("step", {}))
    return {"id": "i-1", "area": "brain", "type": "brain_rule", "status": "open", "title": "t", "steps": [step],
            "updated": updated.isoformat(), **extra}


class TrustTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ov = self.tmp / "trust.json"
        self.p = [mock.patch.object(trust, "OVERRIDES", self.ov), mock.patch.object(trust.press, "PRIVATE", self.tmp),
                  mock.patch.object(trust, "LOG", self.tmp / "actions.jsonl"), mock.patch.object(trust, "NOTIFY", self.tmp / "notify.jsonl"),
                  mock.patch.object(trust, "notify", lambda *a: None)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def on(self):
        trust.set_override("_all", True)

    def test_off_until_owner_switches_on(self):
        (self.tmp / "actions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [row("brain_edit")] * 20))
        items = self.tmp / "items"
        items.mkdir()
        (items / "i-1.json").write_text(json.dumps(item()))
        calls = []
        act = lambda iid, body: (calls.append(iid), (200, {}))[1]
        self.assertFalse(trust.config()["enabled"])
        self.assertEqual(trust.sweep(act, items, now=NOW), [])
        self.assertEqual(calls, [])
        self.on()
        self.assertEqual(trust.sweep(act, items, now=NOW), ["i-1"])

    def test_kinds_that_reach_people_are_never_automatic(self):
        self.on()
        cfg = {"enabled": True, "eligible": ["slack_send", "pr_merge"], "min_decisions": 1, "min_rate": 0, "recent": 0,
               "hold_minutes": 0, "max_per_day": 99}
        st = trust.status([row("slack_send")] * 50 + [row("pr_merge")] * 50, cfg)
        self.assertEqual(st["slack_send"]["state"], "never")
        self.assertEqual(st["pr_merge"]["state"], "never")
        with mock.patch.object(trust, "CONFIG", self.tmp / "cfg.json"):
            (self.tmp / "cfg.json").write_text(json.dumps({"eligible": ["slack_send", "brain_edit"]}))
            self.assertEqual(trust.config()["eligible"], ["brain_edit"])
        cfg_file = json.loads((ROOT / "config" / "trust.json").read_text())
        self.assertFalse(set(cfg_file["eligible"]) & trust.NEVER)

    def test_one_change_of_mind_breaks_the_streak(self):
        self.on()
        rows = [row("approve_fix")] * 20 + [row("approve_fix", "skip_step")]
        self.assertNotEqual(trust.status(rows)["approve_fix"]["state"], "earned")
        rows += [row("approve_fix")] * 8
        self.assertEqual(trust.status(rows)["approve_fix"]["state"], "earned")
        self.assertNotEqual(trust.status([row("approve_fix")] * 20 + [row("approve_fix", edited=True)])["approve_fix"]["state"], "earned")

    def test_automatic_presses_never_count(self):
        self.on()
        rows = [row("approve_fix")] * 3 + [row("approve_fix", auto="trust")] * 50
        self.assertEqual(trust.status(rows)["approve_fix"]["decisions"], 3)

    def test_owner_can_keep_a_kind_manual(self):
        self.on()
        trust.set_override("brain_edit", False)
        self.assertEqual(trust.status([row("brain_edit")] * 30)["brain_edit"]["state"], "off")

    def test_candidate_only_settled_owner_steps(self):
        k = {"brain_edit"}
        self.assertTrue(trust.candidate(item(), k, NOW, 15))
        self.assertIsNone(trust.candidate(item(owner="someone else"), k, NOW, 15))
        self.assertIsNone(trust.candidate(item(updated=NOW - timedelta(minutes=5)), k, NOW, 15))
        self.assertIsNone(trust.candidate(item(step={"revise_requested": "2026-12-11T11:00:00-05:00"}), k, NOW, 15))
        self.assertIsNone(trust.candidate(item(kind="ledger_pr"), k, NOW, 15))
        self.assertIsNone(trust.candidate(item(status="snoozed"), k, NOW, 15))
        self.assertIsNone(trust.candidate(item(area="meetings"), k, NOW, 15))
        self.assertIsNone(trust.candidate(item(step={"draft": ""}), k, NOW, 15))

    def test_sweep_presses_through_act_and_respects_daily_cap(self):
        self.on()
        (self.tmp / "actions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [row("brain_edit")] * 12))
        items = self.tmp / "items"
        items.mkdir()
        for n in range(5):
            it = item()
            it["id"] = f"i-{n}"
            (items / f"i-{n}.json").write_text(json.dumps(it))
        calls = []
        act = lambda iid, body: (calls.append((iid, body)), (200, {}))[1]
        with mock.patch.object(trust, "config", lambda: {"enabled": True, "eligible": ["brain_edit"], "min_decisions": 10,
                                                          "min_rate": 0.95, "recent": 8, "hold_minutes": 15, "max_per_day": 3}):
            done = trust.sweep(act, items, now=NOW)
        self.assertEqual(len(done), 3)
        self.assertTrue(all(b == {"action": "do_step", "step_id": "s1", "auto": "trust"} for _, b in calls))

    def test_blocked_press_is_left_for_the_owner(self):
        self.on()
        (self.tmp / "actions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [row("brain_edit")] * 12))
        items = self.tmp / "items"
        items.mkdir()
        (items / "i-1.json").write_text(json.dumps(item()))
        self.assertEqual(trust.sweep(lambda i, b: (409, {"error": "check"}), items, now=NOW), [])

    def test_http_cannot_press_automatically(self):
        src = (ROOT / "app" / "server.py").read_text()
        self.assertRegex(src, r'body\.pop\("auto", None\)\s+# only bin/trust\.py')
        route = re.search(r'parts\[3\] == "action":(.*?)return self\.send', src, re.S).group(1)
        self.assertLess(route.index('body.pop("auto"'), route.index("act(parts[2], body)"))


if __name__ == "__main__":
    unittest.main()
