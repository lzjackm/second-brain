#!/usr/bin/env python3
"""The owner's presses: the only thing that lets the executor act.

When the owner presses a step's action in the app, the server records a fingerprint of exactly what that press
covers (the item, the step, its execute target and its draft). The executor runs a queued step only when the latest
press for it matches the step as it is now: a step queued by anything else (a lead, a meeting debrief, a hand edit),
or changed after the press, is refused.

Records live outside the repo (PRIVATE, default ~/Library/Application Support/<slug>), where no run's tools can
write. Also kept there: recipients the owner has already sent to, so the app can flag a first send to a new one.
"""
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from identity import SLUG, TZ  # noqa: E402

PRIVATE = Path(os.environ.get("BRAIN_PRIVATE") or Path.home() / "Library" / "Application Support" / SLUG)
PRESSES = PRIVATE / "presses.jsonl"
RECIPIENTS = PRIVATE / "recipients.json"
# Fields of `execute` that only describe the step for people; everything else decides what happens.
DESCRIPTIVE = {"target_label", "notes", "medium_why"}
SLACK_TARGET = re.compile(r"^(?:DM\s+)?([CDGU][A-Z0-9]{6,})(?:\s+thread_ts\s+(\d{6,}\.\d{1,9}))?\s*$")


def _private():
    PRIVATE.mkdir(parents=True, exist_ok=True)
    os.chmod(PRIVATE, 0o700)


def fingerprint(item_id, step):
    ex = {k: v for k, v in (step.get("execute") or {}).items() if k not in DESCRIPTIVE}
    blob = json.dumps({"item": item_id, "step": step.get("id"), "execute": ex, "draft": step.get("draft") or "",
                       "text": step.get("text") or "",
                       # an approved fix's technical spec is what a Claude session builds: the press must cover it (Dec 11 review)
                       **({"spec": step.get("spec")} if step.get("spec") else {}),
                       # a ledger proposal publishes its grounds and evidence too: the press covers them (Dec 11 review)
                       **({"grounds": step.get("grounds"), "evidence": step.get("evidence")}
                          if (step.get("execute") or {}).get("kind") == "ledger_pr" else {})},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def record(item_id, step):
    _private()
    import uuid
    rec = {"ts": datetime.now(TZ).isoformat(timespec="seconds"), "item": item_id, "step": step.get("id"),
           "fp": fingerprint(item_id, step), "id": uuid.uuid4().hex[:12]}     # one id per press: claim() makes it single-use
    fd = os.open(PRESSES, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as fh:
        fh.write(json.dumps(rec) + "\n")


def latest(item_id, step_id):
    last = None
    for line in (PRESSES.read_text().splitlines() if PRESSES.exists() else []):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("item") == item_id and r.get("step") == step_id:
            last = r
    return last


def pressed(item_id, step):
    """True when the owner's latest press on this step covers it exactly as it is now."""
    r = latest(item_id, step.get("id"))
    return bool(r) and r.get("fp") == fingerprint(item_id, step)


OPS = PRIVATE / "ops.sqlite"


def _ops():
    import sqlite3
    _private()
    con = sqlite3.connect(OPS, timeout=30, isolation_level=None)
    con.execute("CREATE TABLE IF NOT EXISTS ops(key TEXT PRIMARY KEY, item TEXT, step TEXT, fp TEXT, state TEXT, ts TEXT,"
                " result TEXT, link TEXT)")
    os.chmod(OPS, 0o600)
    return con


def claim(item_id, step):
    """Make the owner's latest press on this step single-use (Dec 11 review: a crash after Slack accepted a message but
    before the queue saved left the step queued with a matching press, and the watchdog could send it again).
    Returns (state, row): "new" (this caller now owns the press: dispatch it), "claimed" (an earlier attempt started
    and never finished: the outcome is unknown), "done" (it finished: recover the saved result), "failed"/"unknown"."""
    r = latest(item_id, step.get("id"))
    if not r:
        return "none", None
    key = f"{item_id}|{step.get('id')}|{r.get('id') or r['ts']}|{r['fp'][:16]}"
    con = _ops()
    try:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT state, result, link FROM ops WHERE key = ?", (key,)).fetchone()
        if row:
            con.execute("COMMIT")
            return row[0], {"key": key, "result": row[1], "link": row[2]}
        con.execute("INSERT INTO ops VALUES (?,?,?,?,?,?,?,?)", (key, item_id, step.get("id"), r["fp"], "claimed",
                    datetime.now(TZ).isoformat(timespec="seconds"), None, None))
        con.execute("COMMIT")
        return "new", {"key": key}
    finally:
        con.close()


def settle(key, state, result="", link=""):
    """Record how a claimed press ended: done (with the remote receipt), failed (nothing happened; a new press may
    retry), unknown (it may have happened: a new press is needed after checking)."""
    con = _ops()
    try:
        con.execute("UPDATE ops SET state = ?, result = ?, link = ? WHERE key = ?", (state, result, link, key))
    finally:
        con.close()


def slack_target(target):
    """(channel, thread_ts) from a slack_send target, or None when it is not a plain ID."""
    m = SLACK_TARGET.match((target or "").strip())
    return (m.group(1), m.group(2)) if m else None


def known_recipients():
    try:
        return set(json.loads(RECIPIENTS.read_text()))
    except (OSError, json.JSONDecodeError):
        return set()


def add_recipient(channel):
    _private()
    known = known_recipients() | {channel}
    RECIPIENTS.write_text(json.dumps(sorted(known)))
    os.chmod(RECIPIENTS, 0o600)


def new_recipient(item, step):
    """A Slack send to a channel or person the owner has never sent to from the app, and that none of the item's
    sources mention: the app asks for a second confirmation before it goes."""
    ex = step.get("execute") or {}
    if ex.get("kind") not in ("slack_send", "slack_draft"):
        return False
    t = slack_target(ex.get("target"))
    if not t:
        return False
    seen = json.dumps([item.get("evidence"), [s.get("evidence") for s in item.get("steps") or []]])
    return t[0] not in known_recipients() and t[0] not in seen
