#!/usr/bin/env python3
"""A due time the owner set stays put (Dec 17, comms feedback: "Due dates I set stay put, so lead runs suggest a change
rather than overwrite it").

Reschedule in the app writes the time to both `due` and `due_by_owner`. When a run later changes `due` on such an item,
this puts the owner's time back and keeps the run's date as `due_suggestion` ({due, at, by}), which the item page shows
with Accept and Keep mine. Items without `due_by_owner` are untouched: runs still set and move their own dates.
Runs in the app's sweep (every minute) and at the start of every run (prefetch.sh).

Usage: due_gate.py [area] [--dry]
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


def changed_by(it):
    """Who last wrote the item, from its history: the run that moved the date."""
    for h in reversed(it.get("history") or []):
        by = str(h.get("by") or "")
        if by and not is_owner(by):
            return by
    return "a run"


def restore(it, ts):
    """Mutates the item when a run moved the owner's due time. Returns True if it did."""
    mine = it.get("due_by_owner")
    if not mine or it.get("due") == mine:
        return False
    theirs = it.get("due")
    if theirs:
        it["due_suggestion"] = {"due": theirs, "at": ts, "by": changed_by(it)}
    it["due"] = mine
    it.setdefault("history", []).append({"ts": ts, "by": "due_gate", "event": "due_kept",
                                         "detail": f"kept the owner's due time; {theirs or 'no date'} saved as a suggestion"})
    return True


def sweep(area=None, dry=False):
    ts = datetime.now(TZ).isoformat(timespec="seconds")
    out = []
    for f in sorted(ITEMS.glob("*.json")):
        try:
            it = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if (area and it.get("area") != area) or not it.get("due_by_owner") or it.get("due") == it.get("due_by_owner"):
            continue
        out.append(it.get("id"))
        if not dry:
            qstore.update(f, lambda x: restore(x, ts))
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    print("\n".join(sweep(args[0] if args else None, "--dry" in sys.argv)))
