#!/usr/bin/env python3
"""Earned automatic actions (Dec 11, after Tempo's Pyramid: approval only for external or irreversible calls).

The owner presses every action today, including kinds he has never once changed (brain edits 63 of 63 as written,
approved fixes 21 of 21). A kind of action earns "do, then tell me" from his own record, and loses it the same way:
- eligible: only kinds that stay with the owner (config/trust.json "eligible"). Anything another person reads, receives
  or sees (Slack sends, PR approvals and merges, shared docs, calendar invites) is never eligible.
- earned: at least `min_decisions` decisions on that kind, at least `min_rate` of them pressed exactly as drafted, and
  the last `recent` decisions all pressed as drafted. A skip, revise or edited press counts against it, so one change
  of mind drops a kind back to manual until the streak rebuilds. Automatic presses never count toward it.
- switched off by the owner: the Performance page toggle writes PRIVATE/trust.json (outside the repo, where runs can't
  write), which always wins.

The sweep (from the app's minute loop) presses through the app's own press path, so every gate still applies: blocking
checks, pending revisions, the draft gate, the new-recipient confirm. It waits `hold_minutes` after the item last
changed (so gates and redrafts settle), presses at most `max_per_day`, and tells the owner each time.
"""
import json
import os
import subprocess
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402
import press  # noqa: E402

CONFIG = ROOT / "config" / "trust.json"
LOG = ROOT / "log" / "actions.jsonl"
NOTIFY = ROOT / "log" / "notify.jsonl"
OVERRIDES = press.PRIVATE / "trust.json"
NEVER = {"slack_send", "pr_merge", "pr_approve", "pr_request_changes", "pr_comment", "gdoc_update", "gsheet_write",
         "calendar_event", "architect_answer", "none", "queue_update"}
NEVER_WHY = {"none": "you do these yourself", "queue_update": "applied in code already", "architect_answer": "goes to a client"}
DECISIONS = {"do_step", "skip_step", "revise_step", "apply_draft", "step_done_elsewhere", "edit_step"}
# Positive list, in code (Dec 11 review): only operations whose effect stays private to the owner and can be undone.
# A config can narrow it, never widen it. Not here, on purpose: approve_fix (an automatic press would mint an
# "authorized" fix for a coding session), brain_edit (changes how every later run behaves), gdoc_create (new docs
# inherit their folder's sharing), ledger_pr (writes to the shared ledger repo; the inbox path auto-merges).
ALLOWED = {"slack_draft", "email_draft"}
PENDING = ("todo", "queued", "failed")


def config():
    try:
        c = json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        c = {}
    c["enabled"] = overrides().get("_all") is True       # only the owner's switch turns automatic actions on
    c["eligible"] = [k for k in c.get("eligible") or [] if k in ALLOWED and k not in NEVER]   # code wins over config
    for k, v in {"min_decisions": 10, "min_rate": 0.95, "recent": 8, "hold_minutes": 15, "max_per_day": 12}.items():
        c.setdefault(k, v)
    return c


def overrides():
    try:
        return json.loads(OVERRIDES.read_text())
    except (OSError, ValueError):
        return {}


def set_override(kind, on):
    """The owner's switches: kind "_all" turns automatic actions on or off; a kind name allows it (once earned) or keeps
    it manual. Called only by the app server on the owner's click."""
    press._private()
    o = overrides()
    o[kind] = bool(on)
    OVERRIDES.write_text(json.dumps(o, indent=1))
    os.chmod(OVERRIDES, 0o600)


def log_rows(path=None):
    path = path or LOG
    rows = []
    for line in (path.read_text().splitlines() if path.exists() else []):
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def stats(rows=None, items_dir=None):
    """Per kind: one outcome per proposal (item, step, original draft), oldest first, True when the owner pressed it as
    drafted and it executed. Repeat presses of the same draft count once; a separate draft edit, a skip or a revise
    counts against it; automatic presses and presses that failed to execute don't count (Dec 11 review)."""
    final = {}
    for r in rows if rows is not None else log_rows():
        k = r.get("execute_kind")
        if not k or r.get("auto") or r.get("action") not in DECISIONS or not identity.is_owner(r.get("step_owner") or identity.OWNER):
            continue
        key = (r.get("item_id"), r.get("step_id"), r.get("original_draft"))
        clean = r["action"] == "do_step" and not r.get("edited") and not failed_step(r, items_dir or ROOT / "queue" / "items")
        final[key] = (k, clean and final.get(key, (k, True))[1])      # any change of mind on a proposal sticks
    out = {}
    for (k, clean) in final.values():
        out.setdefault(k, []).append(clean)
    return out


def failed_step(r, items_dir):
    """True when the pressed step is now `failed` (the press didn't execute)."""
    try:
        it = json.loads((items_dir / f"{r.get('item_id')}.json").read_text())
    except (OSError, ValueError, TypeError):
        return False
    st = next((x for x in it.get("steps") or [] if x.get("id") == r.get("step_id")), None)
    return bool(st) and st.get("status") == "failed"


def status(rows=None, cfg=None):
    """{kind: {"decisions", "as_written", "rate", "streak", "state": never|off|learning|earned, "why"}}. "earned" acts only
    while the owner's master switch is on (sweep checks it)."""
    cfg = cfg or config()
    ov = overrides()
    res = {}
    for k, seq in sorted(stats(rows).items()):
        n, clean = len(seq), sum(seq)
        streak = next((i for i, x in enumerate(reversed(seq)) if not x), n)
        rate = clean / n if n else 0
        row = {"decisions": n, "as_written": clean, "rate": round(rate, 3), "streak": streak}
        if k in NEVER or k not in cfg["eligible"]:
            row.update(state="never", why=NEVER_WHY.get(k, "reaches other people") if k in NEVER else "not on the eligible list")
        elif ov.get(k) is False:
            row.update(state="off", why="you keep this one manual")
        elif n >= cfg["min_decisions"] and rate >= cfg["min_rate"] and streak >= cfg["recent"]:
            row.update(state="earned", why=f"{clean} of {n} as drafted, last {streak} in a row")
        else:
            need = []
            if n < cfg["min_decisions"]:
                need.append(f"{cfg['min_decisions'] - n} more decisions")
            if rate < cfg["min_rate"]:
                need.append(f"{round(cfg['min_rate'] * 100)}% as drafted (now {round(rate * 100)}%)")
            if streak < cfg["recent"]:
                need.append(f"{cfg['recent'] - streak} more in a row as drafted")
            row.update(state="learning", why="needs " + ", ".join(need))
        res[k] = row
    for k in cfg["eligible"]:
        res.setdefault(k, {"decisions": 0, "as_written": 0, "rate": 0, "streak": 0, "state": "off" if ov.get(k) is False else "learning",
                           "why": "no decisions yet"})
    return res


def earned_kinds(rows=None):
    return {k for k, v in status(rows).items() if v["state"] == "earned"}


def parse(ts):
    """Aware datetime, or None. A stamp without an offset is read as the owner's time zone (comparing naive with aware
    raises, which stopped the sweep: Dec 11 review)."""
    try:
        t = datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=identity.TZ)


def candidate(item, kinds, now, hold):
    """The step to press automatically, or None. Only the current step, only the owner's, only an earned kind, only a
    settled item: no pending revision or redraft, not a meeting, not snoozed or dismissed, unchanged for `hold`."""
    if item.get("status") != "open" or item.get("area") == "meetings" or item.get("type") == "meeting":
        return None
    if (item.get("redraft_requested") or "") > (item.get("redrafted_at") or ""):
        return None
    step = next((s for s in item.get("steps") or [] if s.get("status", "todo") in PENDING), None)
    if not step or step.get("status", "todo") != "todo" or not identity.is_owner(step.get("owner")):
        return None
    kind = (step.get("execute") or {}).get("kind")
    if kind not in kinds or not (step.get("draft") or step.get("spec")):
        return None
    if (step.get("revise_requested") or "") > (step.get("revised_at") or "") or step.get("conflicts_pending"):
        return None
    last = parse(item.get("updated")) or parse(item.get("created"))
    if not last or now - last < timedelta(minutes=hold):
        return None
    if press.new_recipient(item, step):
        return None
    return step


def notify(title, body, url):
    tn = shutil.which("terminal-notifier") or ("/opt/homebrew/bin/terminal-notifier" if Path("/opt/homebrew/bin/terminal-notifier").exists() else None)
    if tn:
        subprocess.run([tn, "-title", title, "-message", body, "-open", url, "-group", f"{identity.SLUG}-auto"], check=False)


def done_today(rows, now):
    day = now.date().isoformat()
    return sum(1 for r in rows if r.get("auto") and (r.get("ts") or "").startswith(day))


def sweep(act, items_dir=ROOT / "queue" / "items", app_url="http://127.0.0.1:7878", now=None):
    """Press earned steps through `act` (the app's act(item_id, body)). Returns the item ids pressed."""
    cfg = config()
    if not cfg["enabled"]:
        return []
    now = now or datetime.now(identity.TZ)
    rows = log_rows()
    kinds = earned_kinds(rows)
    if not kinds:
        return []
    left = cfg["max_per_day"] - done_today(rows, now)
    pressed = []
    for f in sorted(items_dir.glob("*.json")):
        if left <= 0:
            break
        try:
            it = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        step = candidate(it, kinds, now, cfg["hold_minutes"])
        if not step:
            continue
        # `seen`: the step exactly as this sweep judged it; the app refuses the press if it changed since (Dec 11 review)
        code, res = act(it["id"], {"action": "do_step", "step_id": step["id"], "auto": "trust",
                                   "seen": press.fingerprint(it["id"], step)})
        if code != 200:
            continue          # a check blocked it: it stays the owner's to press
        pressed.append(it["id"])
        left -= 1
        kind = (step.get("execute") or {}).get("kind")
        notify("Pressed automatically", f"{kind.replace('_', ' ')}: {it.get('title', '')[:80]}", f"{app_url}/#item={it['id']}")
        with NOTIFY.open("a") as fh:
            fh.write(json.dumps({"ts": now.isoformat(timespec="seconds"), "kind": "auto", "item": it["id"], "step": step["id"],
                                 "execute_kind": kind}) + "\n")
    return pressed


if __name__ == "__main__":
    print(json.dumps(status(), indent=1))
