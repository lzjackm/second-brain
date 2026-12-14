#!/usr/bin/env python3
"""Two measures from Tempo's Pyramid write-up (Dec 11): how much of the work automations start, and which features get
used, so unused ones can go (they made about 300 feature flags in two months and deleted about half).

automation(weeks): per week (Monday start, ET)
  - items: created by automations (leads, sync, distill, gates, alerts) vs by the owner (New to-do, Slack saved, his
    own sessions)
  - runs: started by a schedule vs by the owner's click (usage.jsonl `trigger`; older runs inferred from the job)
  - presses: the owner's vs automatic (bin/trust.py)
features(days): every control (data-* attribute) and view in app/index.html, with its use count over the last `days`
  days from log/ui.jsonl; unused ones are deletion candidates for the weekly UX review.

Usage: automation_stats.py [automation|features] [n]
"""
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402

OWNER_JOBS = {"chat", "agent", "architect", "architect-verify", "architect-write", "architect-docs", "architect-live", "architect-research", "revise", "learn", "edit", "execute", "execcall",
              "execedit", "execledger", "calendar", "source-snapshot"}
OWNER_ITEM_BY = {"app", "claude-session", "owner", "chat", identity.OWNER}
NOT_FEATURES = {"id", "open", "n", "theme", "tip", "type", "step", "card", "mode", "on"}   # ids, state and styling attributes


def jsonl(p):
    out = []
    for line in (p.read_text().splitlines() if p.exists() else []):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def parse(ts):
    try:
        t = datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=identity.TZ)
    except ValueError:
        return None


def week(t):
    d = t.astimezone(identity.TZ).date()
    return (d - timedelta(days=d.weekday())).isoformat()


def item_by_owner(it):
    key = it.get("key") or ""
    if key.startswith(("own:", "slack-saved:")):
        return True
    first = ((it.get("history") or [{}])[0].get("by") or "").split(":")[0].lower()
    return first in OWNER_ITEM_BY


def automation(weeks=8, root=ROOT):
    since = datetime.now(identity.TZ) - timedelta(weeks=weeks)
    out = defaultdict(lambda: {"items_auto": 0, "items_owner": 0, "runs_schedule": 0, "runs_owner": 0,
                               "presses_owner": 0, "presses_auto": 0})
    for f in (root / "queue" / "items").glob("*.json"):
        try:
            it = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        t = parse(it.get("created"))
        if t and t >= since:
            out[week(t)]["items_owner" if item_by_owner(it) else "items_auto"] += 1
    for u in jsonl(root / "log" / "usage.jsonl"):
        t = parse(u.get("ts"))
        if t and t >= since:
            trig = u.get("trigger") or ("owner" if u.get("job") in OWNER_JOBS or (u.get("job") or "").startswith("architect") else "schedule")
            out[week(t)]["runs_owner" if trig == "owner" else "runs_schedule"] += 1   # "auto" (app sweeps) counts as automation
    for a in jsonl(root / "log" / "actions.jsonl"):
        t = parse(a.get("ts"))
        if t and t >= since and a.get("action") == "do_step":
            out[week(t)]["presses_auto" if a.get("auto") else "presses_owner"] += 1
    rows = []
    for w in sorted(out):
        r = {"week": w, **out[w]}
        items = r["items_auto"] + r["items_owner"]
        runs = r["runs_schedule"] + r["runs_owner"]
        r["items_auto_share"] = round(r["items_auto"] / items, 3) if items else None
        r["runs_schedule_share"] = round(r["runs_schedule"] / runs, 3) if runs else None
        rows.append(r)
    return rows


# Controls grouped into the features a person would name (Dec 11: a list of raw data-* attributes is not a feature
# list, and dynamically built navigation hid every view). Unknown prefixes fall back to their own name.
FAMILY = {"cs": "connector settings", "conn": "connectors", "mtg": "meetings", "agenda": "meetings", "arch": "architect",
          "img": "architect", "syn": "synopsis", "fbx": "feedback", "trust": "automatic actions", "talk": "agent talk",
          "ag": "agent", "chat": "ask", "ask": "ask", "snz": "snooze", "later": "snooze", "date": "snooze", "bulk": "bulk select",
          "pick": "bulk select", "pal": "command palette", "palette": "command palette", "keys": "shortcuts sheet",
          "menu": "step menu", "mact": "step menu", "step": "step actions", "copy": "copy draft", "compose": "new to-do",
          "todo": "new to-do", "mastery": "learn", "teach": "learn", "ref": "learn", "more": "sidebar more", "show": "done list",
          "report": "reports", "close": "reports", "card": "reports", "seg": "reports", "vote": "feedback", "why": "item details",
          "ract": "row actions", "notes": "item details", "cmd": "command palette", "theme": "theme", "view": "navigation"}
LEARN = {"lact", "lask", "lback", "lcmd", "lquiz", "lsend", "lside", "ltopic", "menu-learn"}


def family(attr):
    if attr in LEARN:
        return "learn"
    head = attr.split("-")[0]
    return FAMILY.get(attr, FAMILY.get(head, head))


def registry(html=None):
    """Controls and views the app offers, from its own source."""
    html = html if html is not None else (ROOT / "app" / "index.html").read_text()
    attrs = {a for a in re.findall(r"data-([a-z][a-z-]*)", html) if a not in NOT_FEATURES}
    views = set(re.findall(r'state\.view === "([a-z-]+)"', html)) | set(re.findall(r'setView\("([a-z-]+)"\)', html)) | {"progress"}
    return attrs, views


def added_after(controls, since, root=ROOT):
    """True when every control of a feature first appeared in app/index.html after `since`: it hasn't had a fair chance."""
    import subprocess
    for c in controls:
        r = subprocess.run(["git", "-C", str(root), "log", "--reverse", "--format=%ct", "-S", f"data-{c}", "--", "app/index.html"],
                           capture_output=True, text=True, timeout=20)
        first = (r.stdout.split() or [""])[0]
        if not first or datetime.fromtimestamp(int(first), identity.TZ) < since:
            return False
    return True


def features(days=30, root=ROOT, html=None):
    since = (datetime.now(identity.TZ) - timedelta(days=days)).astimezone(identity.TZ)
    ui = [e for e in jsonl(root / "log" / "ui.jsonl") if (parse(e.get("ts")) or since) > since]
    first = min((parse(e.get("ts")) for e in jsonl(root / "log" / "ui.jsonl") if parse(e.get("ts"))), default=None)
    used = Counter()
    for e in ui:
        if e.get("e") == "click" and e.get("target"):
            used["control:" + e["target"].split(":", 1)[0]] += 1
            if e["target"].startswith("view:"):
                used["view:" + e["target"].split(":", 1)[1]] += 1
        elif e.get("e") == "view" and e.get("to"):
            used["view:" + e["to"]] += 1
    attrs, views = registry(html)
    fams = defaultdict(lambda: {"uses": 0, "controls": []})
    for a in sorted(attrs):
        f = fams[family(a)]
        f["uses"] += used.get(f"control:{a}", 0)
        f["controls"].append(a)
    rows = [{"feature": name, "uses": v["uses"], "controls": v["controls"]} for name, v in sorted(fams.items())] + \
           [{"feature": f"view: {v}", "uses": used.get(f"view:{v}", 0)} for v in sorted(views)]
    unused = [r for r in rows if r["uses"] == 0]
    new = {r["feature"] for r in unused if r.get("controls") and added_after(r["controls"], since, root)}
    return {"days": days, "logging_since": first.isoformat() if first else None,
            "unused": [r["feature"] for r in unused if r["feature"] not in new],
            "too_new": sorted(new),
            "rarely": [{"feature": r["feature"], "uses": r["uses"]} for r in rows if 0 < r["uses"] <= 2],
            "top": [{"feature": r["feature"], "uses": r["uses"]} for r in sorted(rows, key=lambda r: -r["uses"])[:10]]}


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "automation"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else (8 if what == "automation" else 30)
    print(json.dumps(automation(n) if what == "automation" else features(n), indent=1))
