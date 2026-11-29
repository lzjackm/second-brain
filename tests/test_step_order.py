"""A step that waits on another never comes first (Nov 26: "Log the outcome once settled with Sam" sat before "Reply
to Sam", so the owner closed a step he couldn't do yet). Run: bin/test.sh
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import step_order  # noqa: E402


def st(i, text, status="todo"):
    return {"id": i, "text": text, "status": status}


class StepOrder(unittest.TestCase):
    def test_waiting_step_moves_after_what_it_waits_on(self):
        steps = [st("s1", "Log the surface", "done"), st("s2", "Pat agrees the limits", "done"),
                 st("s3", "Log the outcome once settled with Sam"), st("s4", "Reply to Sam: set a time to meet")]
        out, moved = step_order.reorder(steps)
        self.assertEqual([s["id"] for s in out], ["s1", "s2", "s4", "s3"])
        self.assertEqual(moved, ["s3"])
        self.assertEqual(step_order.reorder(out), (out, []))   # stable once ordered

    def test_leaves_ordinary_and_lone_steps(self):
        steps = [st("s1", "Reply to Sam"), st("s2", "Send the deck")]
        self.assertEqual(step_order.reorder(steps)[1], [])
        self.assertEqual(step_order.reorder([st("s1", "Log it once settled")])[1], [])
        both = [st("s1", "Log it once agreed"), st("s2", "Update the sheet once signed")]
        self.assertEqual(step_order.reorder(both)[1], [])          # nothing to wait on ahead of them


if __name__ == "__main__":
    unittest.main()
