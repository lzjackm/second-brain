#!/usr/bin/env python3
"""Cheap preflight before a sync run (Dec 11 review: syncs that found nothing were 25% of a week's spend).

prepare <area> <due ids...>   writes the preflight prompt's thread list: for eligible items, the Slack threads linked
                              (evidence links and send targets) and the time it was last synced
decide <area> <log> <due...>  prints the item ids that need the full sync, one per line, and stamps the rest:
  - an item with any new message in its threads (the preflight's `changed ids:` line) needs the sync;
  - an item with an open step owned by someone else needs it when its last full sync is over BROAD_HOURS old (their
    answer often lands outside the linked thread, so the sync's wider searches must still run on a cadence);
  - an item with no threads to read needs it (nothing to preflight);
  - everything else was quiet: its synced_at is stamped, so the backoff in bin/sync_due.py keeps working.
  If the preflight run failed or printed no `changed ids:` line, every due item goes to the sync (fail open to the
  old behaviour, never skip work silently).

Slack reconciliation, shadow mode (Dec 11 product review): for an owner step that sends into a Slack thread, the
preflight also says whether the owner already posted there since the last check. decide() only logs that as a proposal
("close this step: already handled in Slack") to state/shadow/slack-reconcile.jsonl and changes nothing; `report`
compares the proposals with what the owner later did with each step, to decide whether to turn it on.
"""
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402
import qstore  # noqa: E402

BROAD_HOURS = 2
FULL_HOURS = 6          # every item gets a full sync at least this often: linked PRs, docs and DMs aren't preflighted
LINK = re.compile(r"https://[\w.-]*slack\.com/archives/([A-Z0-9]+)/p(\d{10})(\d{6})(?:\?[^\s\"')]*?thread_ts=(\d+\.\d+))?")
TARGET = re.compile(r"\b([CDG][A-Z0-9]{6,})\s+thread_ts\s+(\d+\.\d+)")
PENDING = ("todo", "queued", "failed")
SEND = ("slack_send", "slack_draft")
SHADOW = ROOT / "state" / "shadow" / "slack-reconcile.jsonl"


def load(iid):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", iid or ""):
        return None
    try:
        return json.loads((ROOT / "queue" / "items" / f"{iid}.json").read_text())
    except (OSError, ValueError):
        return None


def threads(item):
    """(channel, thread_ts) for every Slack thread the item links."""
    blob = json.dumps([item.get("evidence"), [(s.get("evidence"), s.get("execute"), s.get("ask"), s.get("owed"))
                                              for s in item.get("steps") or []]])
    out = set()
    for ch, sec, frac, tts in LINK.findall(blob):
        out.add((ch, tts or f"{sec}.{frac}"))
    out |= set(TARGET.findall(blob))
    return sorted(out)


def reply_steps(item):
    """(step id, channel, thread_ts) for the owner's open steps that post into an existing Slack thread."""
    out = []
    for s in item.get("steps") or []:
        ex = s.get("execute") or {}
        if s.get("status", "todo") in PENDING and identity.is_owner(s.get("owner")) and ex.get("kind") in SEND:
            m = TARGET.search(str(ex.get("target") or ""))
            if m:
                out.append((s.get("id"), m.group(1), m.group(2)))
    return out


def waits_on_others(item):
    return any(s.get("status", "todo") in PENDING and not identity.is_owner(s.get("owner"))
               and (s.get("owner") or "").lower() not in ("agent", "lead") for s in item.get("steps") or [])


def broad_due(it, now):
    last = parse(it.get("full_synced_at"))  # quiet stamps advance only synced_at
    hours = BROAD_HOURS if waits_on_others(it) else FULL_HOURS
    return not last or now - last >= timedelta(hours=hours)


def thread_line(iid, it):
    ts = threads(it)
    if not ts:
        return ""
    since = it.get("synced_at") or it.get("updated") or it.get("created") or ""
    rs = "".join(f"; reply {sid} -> {c} {t}" for sid, c, t in reply_steps(it))
    return f"- {iid} (since {since}): " + "; ".join(f"{c} {t}" for c, t in ts) + rs


def prepare(area, due, now=None):
    now = now or datetime.now(identity.TZ)
    lines = []
    for iid in due:
        it = load(iid)
        # Full sync will read these threads anyway. Keep the shadow reply study intact.
        if not it or (broad_due(it, now) and not reply_steps(it)):
            continue
        if line := thread_line(iid, it):
            lines.append(line)
    return "\n".join(lines)


def parse(ts):
    try:
        t = datetime.fromisoformat(ts)
        return t if t.tzinfo else t.replace(tzinfo=identity.TZ)
    except (TypeError, ValueError):
        return None


def decide(area, log_text, due, now=None, prepared=None):
    now = now or datetime.now(identity.TZ)
    m = re.findall(r"changed ids:\s*([^\n]*)", log_text or "")
    if not m:
        return list(due)            # preflight failed or said nothing usable: full sync on everything due
    raw = m[-1].strip().strip("`").strip()
    changed = {x.strip().strip("`") for x in raw.split(",") if x.strip()}
    if raw.lower() != "none" and (not changed or not changed <= set(due)):
        return list(due)            # a line it can't fully read (other separators, unknown ids): fail open
    if raw.lower() == "none":
        changed = set()
    need, quiet = [], []
    for iid in due:
        it = load(iid)
        if not it:
            continue
        line = thread_line(iid, it)
        if iid in changed or broad_due(it, now) or not line or (prepared is not None and line not in prepared):
            need.append(iid)
        else:
            quiet.append(iid)
    import os
    stamp = os.environ.get("JB_SYNC_START") or now.isoformat(timespec="seconds")   # the preflight's start (Dec 11 split review)
    shadow(log_text, due, stamp)
    for iid in quiet:
        qstore.update(ROOT / "queue" / "items" / f"{iid}.json", lambda it: it.__setitem__("synced_at", stamp))
    return need


def shadow(log_text, due, stamp):
    """Log the preflight's 'owner replied' proposals; never touches an item."""
    m = re.findall(r"owner replied:\s*([^\n]*)", log_text or "")
    if not m:
        return
    rows = []
    for pair in m[-1].split(","):
        iid, _, sid = pair.strip().strip("`").partition("/")
        if iid not in due or not sid:
            continue
        it = load(iid)
        if it and any(s == sid for s, _, _ in reply_steps(it)):
            rows.append({"ts": stamp, "item": iid, "step": sid, "proposal": "close: already handled in Slack"})
    if rows:
        SHADOW.parent.mkdir(parents=True, exist_ok=True)
        with SHADOW.open("a") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)


def report():
    """How the shadow proposals compare with what the owner did with each step afterwards."""
    seen, out = set(), {"agree": 0, "disagree": 0, "pending": 0}
    for line in (SHADOW.read_text().splitlines() if SHADOW.exists() else []):
        r = json.loads(line)
        if (r["item"], r["step"]) in seen:
            continue
        seen.add((r["item"], r["step"]))
        it = load(r["item"]) or {}
        st = next((s for s in it.get("steps") or [] if s.get("id") == r["step"]), None)
        status = (st or {}).get("status", "todo")
        if st is None or status in ("skipped", "done_elsewhere") or it.get("status") in ("done", "dismissed", "stale") and status in PENDING:
            out["agree"] += 1          # the owner dropped the send, or the item closed without it
        elif status == "done" and (st.get("result") or "").startswith(("sent", "saved as a Slack draft")):
            out["disagree"] += 1       # the owner sent it anyway
        elif status == "done":
            out["agree"] += 1
        else:
            out["pending"] += 1
    return out


if __name__ == "__main__":
    cmd, area, rest = sys.argv[1], sys.argv[2], sys.argv[3:]
    if cmd == "prepare":
        print(prepare(area, rest))
    elif cmd == "report":
        print(json.dumps(report()))
    elif cmd == "decide":
        log = Path(rest[0]).read_text() if rest and Path(rest[0]).exists() else ""
        prepared = set(sys.stdin.read().splitlines()) if "--prepared" in rest else None
        print("\n".join(decide(area, log, [x for x in rest[1:] if x != "--prepared"], prepared=prepared)))
