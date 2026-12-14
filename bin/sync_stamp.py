#!/usr/bin/env python3
"""After a sync run: set synced_at (now) on the items the run reports under `checked ids:`, limited to the items that
run was given. The model no longer edits quiet items just to stamp them (Dec 11 review).
Usage: sync_stamp.py <run log> <due item id>..."""
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402
import qstore  # noqa: E402


def checked(log_text):
    m = re.findall(r"checked ids:\s*([^\n]*)", log_text or "")
    return {x.strip().strip("`") for x in (m[-1] if m else "").split(",") if x.strip()}


def main(log, due):
    # The run's start, not its end: a message posted while it ran is still after the cursor next time (Dec 11 split review).
    import os
    now = os.environ.get("JB_SYNC_START") or datetime.now(identity.TZ).isoformat(timespec="seconds")
    try:
        ids = checked(Path(log).read_text())
    except OSError:
        return []
    done = []
    for iid in sorted(ids & set(due)):
        f = ROOT / "queue" / "items" / f"{iid}.json"
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", iid) and f.exists():
            qstore.update(f, lambda it: it.update(synced_at=now, full_synced_at=now))   # full: the wide searches ran
            done.append(iid)
    return done


if __name__ == "__main__":
    print("stamped", len(main(sys.argv[1], sys.argv[2:])))
