#!/usr/bin/env python3
"""A step that waits on another ("Log the outcome once settled with the partner") is never the current step while a later
pending step is what it waits for (Nov 26: a sync added a reply step after "Log the outcome once settled", the owner
closed the logging step he couldn't do yet, and the item seemed to come back with the reply). Pending steps keep their
order otherwise; done steps never move. Runs in the app's sweep and at the start of every run (prefetch.sh).

Usage: step_order.py [area] [--dry]
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import qstore  # noqa: E402
from identity import TZ  # noqa: E402

ITEMS = ROOT / "queue" / "items"
LIVE = {"open", "waiting", "working", "snoozed"}
PENDING = {"todo", "failed"}
WAITS = re.compile(r"\bonce (?:it'?s |they |he |she |we |you )?(?:settled|agreed|decided|done|set|signed|confirmed|merged|live|back)\b"
                   r"|\bafter (?:the |your |their |his |her )?(?:call|meeting|reply|answer|decision|sign-?off|review)\b"
                   r"|\bwhen (?:it'?s |they |he |she )?(?:settled|agreed|decided|set|signed|confirmed)\b", re.I)


def reorder(steps):
    """The steps with each waiting step moved after the pending steps that follow it. Returns (steps, moved ids)."""
    pend = [n for n, s in enumerate(steps) if s.get("status", "todo") in PENDING]
    if len(pend) < 2:
        return steps, []
    waiting = [n for n in pend if WAITS.search(str(steps[n].get("text") or "")) and any(m > n for m in pend if m not in
               [k for k in pend if WAITS.search(str(steps[k].get("text") or ""))])]
    if not waiting:
        return steps, []
    keep = [s for n, s in enumerate(steps) if n not in waiting]
    last = max(n for n, s in enumerate(keep) if s.get("status", "todo") in PENDING)
    out = keep[:last + 1] + [steps[n] for n in waiting] + keep[last + 1:]
    return out, [steps[n].get("id") for n in waiting]


def sweep(area=None, dry=False):
    ts = datetime.now(TZ).isoformat(timespec="seconds")
    for f in sorted(ITEMS.glob("*.json")):
        try:
            it, _tok = qstore.load(f)   # compare-and-swap below (bin/qstore.py)
        except (OSError, json.JSONDecodeError):
            continue
        if it.get("status") not in LIVE or (area and it.get("area") != area):
            continue
        steps, moved = reorder(it.get("steps") or [])
        if not moved:
            continue
        print(f"{it['id']}: moved {', '.join(map(str, moved))} after the steps they wait on")
        if dry:
            continue
        it["steps"] = steps
        it.setdefault("history", []).append({"ts": ts, "by": "step_order", "event": "moved a step that waits on a later one after it: " + ", ".join(map(str, moved))})
        qstore.save(f, it, _tok, indent=1)   # skipped if the item changed meanwhile; next pass retries


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sweep(args[0] if args else None, "--dry" in sys.argv)
