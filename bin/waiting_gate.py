#!/usr/bin/env python3
"""Waiting holds only what the owner is waiting on (Nov 29: six items sat in Waiting for up to 19 days with no step
left for the owner: someone else's runbook, a sync between two colleagues, terms another team owned; the owner: "It
doesn't need to be owned by anyone... it shouldn't be on my waiting").

An item stays in Waiting only while it still holds a step for the owner (they act on the result) or the owner chose to
track it (their own to-do, a saved Slack item, or `track: true`). Otherwise it closes as "not yours to wait on": its
owner tracks it, and an open project question belongs in the decision ledger, whose daily pull follows it. Reopen
brings one back. Runs in the app's sweep and at the start of every run (prefetch.sh).

Usage: waiting_gate.py [area] [--dry]
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import qstore  # noqa: E402
from identity import TZ, is_owner  # noqa: E402

ITEMS = ROOT / "queue" / "items"
PENDING = {"todo", "failed", "queued"}
OWNER_CHOSE = ("own:", "slack-saved:")


def not_mine(it):
    """True when the item waits only on other people and the owner didn't choose to track it."""
    if it.get("status") != "waiting" or it.get("track") or (it.get("key") or "").startswith(OWNER_CHOSE):
        return False
    pend = [s for s in it.get("steps") or [] if s.get("status", "todo") in PENDING]
    return bool(pend) and not any(is_owner(s.get("owner")) for s in pend)


def sweep(area=None, dry=False, why="not yours to wait on: no step left for you; its owner tracks it"):
    ts = datetime.now(TZ).isoformat(timespec="seconds")
    out = []
    for f in sorted(ITEMS.glob("*.json")):
        try:
            it, _tok = qstore.load(f)   # compare-and-swap below (bin/qstore.py)
        except (OSError, json.JSONDecodeError):
            continue
        if (area and it.get("area") != area) or not not_mine(it):
            continue
        out.append(it["id"])
        print(f"{it['id']}: closed ({why})")
        if dry:
            continue
        # The app recomputes status from steps (server.compute_status): leaving other people's steps open flips the item
        # straight back to Waiting. They close as skipped, with the reason; Reopen brings the item back.
        for st in it.get("steps") or []:
            if st.get("status", "todo") in PENDING:
                st.update(status="skipped", closed_by="waiting_gate", skip_note=why)
        it["status"] = "done"
        it["updated"] = ts
        it.setdefault("history", []).append({"ts": ts, "by": "waiting_gate", "event": f"closed: {why}"})
        qstore.save(f, it, _tok, indent=1)   # skipped if the item changed meanwhile; next pass retries
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sweep(args[0] if args else None, "--dry" in sys.argv)
