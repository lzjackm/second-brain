#!/usr/bin/env python3
"""Daily-pull health: every failing input of the ledger's daily pull becomes a queue item the same morning, with its
cause named (Nov 30). Plain code; runs in prefetch-ledger.sh after the open-PR snapshot.

Nov 24 to 30: the cloud routine read 1 of 51 tracked repos every day. Each run wrote "GitHub token not reaching this
run" at the top of the digest PR body and finished green; nothing reached the queue, and the 403 was misread as a token
problem for six days. The cause was the sandbox's GitHub proxy, which ignores any token and refuses repos not attached
to the session ("GitHub access to this repository is not enabled for this session").

Reads, from the open digest PR (state/snapshots/<area>/open-prs.json):
- the newest `RUN-HEALTH YYYY-MM-DD:` line the routine writes at the top of the body (tools/ingest.md), one
  `input=state` per input separated by "; ". A state is `ok`, `N/M` (read N of M) or `failed (<cause text>)`;
- older bodies without that line: the known failure lines ("not reaching this run", "connector did not load");
- whether the routine ran today: the newest date in the body is today's ET date once RUN_BY has passed.
Each failing input gets one item (key <area>:run-health:<input>), refreshed daily with the days it has failed, and
closed once the input reads ok. CAUSES maps known error text to its cause and fix, so the item says what is wrong
instead of repeating the symptom; unknown text says "cause not identified: read the run log".
Also: approved fixes waiting more than a day for a Claude Code session show as one item (fix-queue entries are only
picked up by a session in this folder; on Nov 25 a token check sat there unseen).
"""
import json
import re
import sys
from datetime import datetime, date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402
from identity import TZ  # noqa: E402

AREA = identity.LEDGER_AREA
OUT = ROOT / "state" / "snapshots" / AREA
ITEMS = ROOT / "queue" / "items"
CLOSED = {"done", "dismissed", "stale"}
RUN_BY = 9          # ET hour by which today's pull should be in the digest PR (routine fires 7 AM ET)
FIX_WAIT_H = 24
HEALTH = re.compile(r"^\s*\**RUN-HEALTH (\d{4}-\d{2}-\d{2})\**:?\s*(.+)$", re.M)
DATED = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")

# Known error text -> (cause, fix). First match wins. Keep each cause a plain statement of what is wrong.
CAUSES = [
    (r"you don't have access to|github app's repository access|settings/installations",
     "add_repo was refused: the repo is not in the Claude GitHub App's repository access for the org",
     "an org admin adds the repos to the Claude GitHub App at github.com/settings/installations (or All repositories)"),
    (r"sessions are bound to their configured repositories",
     "the cloud sandbox's GitHub proxy refuses org-level API paths (orgs/<org>/repos); only repository-scoped endpoints work",
     "list repos another way (REPOS.md, or code search, which repo_scan already falls back to); don't page orgs/<org>/repos"),
    (r"not enabled for this session|not attached|add_repo",
     "the cloud sandbox's GitHub proxy only allows repos attached to the session; a token in the environment is ignored",
     "the run must call add_repo for every repo in sources/github/REPOS.md before github_window.py (tools/ingest.md); "
     "list each repo add_repo refuses and why"),
    (r"\b401\b|bad credentials",
     "GitHub rejected the credentials (401)", "find which credential the call used and replace it"),
    (r"\b404\b",
     "the repo is missing or hidden from the credential used (404)", "check the repo name in REPOS.md and the credential's repo list"),
    (r"token not reaching|\b403\b",
     "GitHub refused the calls (403); in the cloud sandbox this is the session proxy, not the token",
     "check the 403 message: 'not enabled for this session' means attach the repos with add_repo"),
    (r"channel_not_found",
     "the tracked Slack channel doesn't exist for this account (deleted, renamed, or a Slack Connect channel the owner left)",
     "confirm with slack_search_channels, then remove or re-ID the channel in sources/slack/channels.json"),
    (r"no matching deferred tools|connector (did not|didn't) load|connector not loaded|no claude docs",
     "the routine's connector did not load in the cloud run",
     "the local sync job covers it on weekdays; check that job ran today and fix it if not"),
    (r"did not run|no run today",
     "the cloud routine did not add today's pull", "check the routine's last run (RemoteTrigger list_runs) and its failure"),
]


# Failures only the owner can clear: the item is that one step, not an approve-fix (Dec 2: three items asked him to
# "Approve fix" when one needed his reconnect and two were already fixed in an open PR).
OWNER_ACTIONS = [
    (r"reconnect it from connector settings|requires additional permissions",
     "Reconnect {name} in claude.ai connector settings with full access", "https://claude.ai/customize/connectors",
     "The connector needs permissions only you can grant."),
    (r"you don't have access to|github app's repository access",
     "Ask an org admin to add these repos to the Claude GitHub App (or drop them from tracking)", "",
     "Repo access is granted by an org admin."),
]


def owner_action(text, name):
    for rx, step, url, why in OWNER_ACTIONS:
        if re.search(rx, text or "", re.I):
            return step.replace("{name}", name.capitalize()), url, why
    return None


def open_pr_numbers():
    try:
        return {p.get("number") for p in json.loads((OUT / "open-prs.json").read_text())}
    except (OSError, ValueError):
        return set()


def classify(text):
    for rx, cause, fix in CAUSES:
        if re.search(rx, text or "", re.I):
            return cause, fix
    return None, "cause not identified: read the run log and name it, then add its signature to run_health.CAUSES"


def parse_health(body):
    """{input: state} from the newest RUN-HEALTH line, with its date; ({}, None) when the body has none."""
    m = HEALTH.search(body or "")
    if not m:
        return {}, None
    out = {}
    for part in top_level(m.group(2)):
        km = INPUT.match(part)
        if km:   # Dec 3: "per_page=100" inside a quoted error became an input named after the URL
            out[km.group(1).strip().strip("*` ").lower()] = km.group(2).strip().strip("*` ")
    return out, m.group(1)


INPUT = re.compile(r"\s*([\w*` .-]{1,40}?)\s*=\s*(.*)", re.S)


def top_level(text):
    """Split on ';' outside parentheses and quotes: error text inside an input's state can hold both."""
    parts, cur, depth, quote = [], [], 0, None
    for ch in text:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            parts.append("".join(cur)); cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur))
    return parts


def failing(state):
    s = state.lower()
    if s.startswith("ok"):
        return False
    n = re.match(r"(\d+)\s*/\s*(\d+)", s)
    return not (n and n.group(1) == n.group(2))


def legacy(body):
    """Failures in a body written before the RUN-HEALTH line, from its first (newest) section only."""
    head = (body or "")[:4000]
    out = {}
    m = re.search(r"GitHub token not reaching this run[^:]*:\**\s*([^\n]+)", head)
    if m:
        out["github"] = "failed (" + m.group(1)[:300] + ")"
    m = re.search(r"Claude Docs:[^\n]*connector did not load[^\n]*", head)
    if m:
        out["claude-docs"] = "failed (" + m.group(0)[:300] + ")"
    return out


def digest_pr():
    try:
        prs = json.loads((OUT / "open-prs.json").read_text())
    except (OSError, ValueError):
        return None
    ds = sorted((p for p in prs if str(p.get("headRefName", "")).startswith("digest/")), key=lambda p: p.get("number", 0))
    return ds[-1] if ds else None


def problems(pr, now):
    """{input: state} for every failing input of the newest pull, plus 'routine' when today's pull is missing."""
    body = (pr or {}).get("body") or ""
    health, day = parse_health(body)
    bad = {k: v for k, v in health.items() if failing(v)} if health else legacy(body)
    newest = max(DATED.findall(body[:600]) or [""])
    if now.hour >= RUN_BY and now.weekday() < 7 and (day or newest) < now.date().isoformat():
        bad["routine"] = f"failed (did not run: newest pull in the digest PR is {day or newest or 'none'})"
    return bad


def _items():
    for f in sorted(ITEMS.glob("*.json")):
        try:
            yield f, json.loads(f.read_text())
        except (OSError, ValueError):
            continue


def sweep(now=None, pr=None, items_dir=None):
    global ITEMS
    now = now or datetime.now(TZ)
    if items_dir:
        ITEMS = Path(items_dir)
    pr = pr if pr is not None else digest_pr()
    if pr is None:
        return {}
    bad = problems(pr, now)
    ts = now.isoformat(timespec="seconds")
    # A fix shipped after the report was written: wait for the next run's line instead of reopening (Dec 1: closed
    # items came back three times in a day from the same morning report). The closing session sets `fixed_at`.
    _, day = parse_health((pr or {}).get("body") or "")
    day = day or now.date().isoformat()
    # Handled = a session set `fixed_at`, or the owner marked the item's step done (Dec 2: he reconnected HubSpot at
    # 4:40 PM and the morning report kept raising it, because only session-set fixes counted).
    def handled_at(it):
        done = [st.get("done_at") or "" for st in it.get("steps") or []
                if st.get("status") in ("done", "done_elsewhere") and st.get("done_by") not in (None, "run-health")]
        return max([it.get("fixed_at") or ""] + done)
    fixed = {it["key"].rsplit(":", 1)[1] for _, it in _items()
             if str(it.get("key", "")).startswith(f"{AREA}:run-health:") and handled_at(it)[:10] >= day}
    bad = {k: v for k, v in bad.items() if k not in fixed}
    # A fix waiting in an open PR (`fixed_pr` on the closed item): no item until that PR merges and a run reads it.
    pending = open_pr_numbers()
    waiting = {it["key"].rsplit(":", 1)[1] for _, it in _items()
               if str(it.get("key", "")).startswith(f"{AREA}:run-health:") and it.get("fixed_pr") in pending}
    bad = {k: v for k, v in bad.items() if k not in waiting}
    # Inputs with their own known remedy and alert stay with that owner: Claude Docs never loads in the cloud routine,
    # the local 9:30 sync reads it on weekdays, and ledger_freshness alerts (and kicks the job) only if it stays unread
    # 2+ days (Dec 2: an "Approve fix, cause not identified" item for it reached the owner while the sync had run).
    bad = {k: v for k, v in bad.items() if k not in OWNED_ELSEWHERE}
    current = {it["key"]: (f, it) for f, it in _items()
               if str(it.get("key", "")).startswith(f"{AREA}:run-health:") and it.get("status") not in CLOSED}
    for key, (f, it) in current.items():
        name = key.rsplit(":", 1)[1]
        if name not in bad:
            it["status"] = "done"
            for s in it.get("steps", []):
                if s.get("status", "todo") == "todo":
                    s.update(status="done", done_by="run-health")
            it.setdefault("history", []).append({"ts": ts, "by": "run-health", "event": f"{name} reads ok again"})
            f.write_text(json.dumps(it, indent=2, ensure_ascii=False))
    for name, state in bad.items():
        key = f"{AREA}:run-health:{name}"
        cause, fix = classify(state)
        f, it = current.get(key, (None, None))
        since = (it or {}).get("failing_since") or now.date().isoformat()
        days = (now.date() - date.fromisoformat(since)).days + 1
        spec = (f"The {identity.LEDGER_NAME} daily pull: input `{name}` is `{state}` (digest PR #{pr.get('number')}). "
                + (f"Cause: {cause}. " if cause else "")
                + f"Fix: {fix}. Verify the cause before changing anything: reproduce it in the routine's environment "
                  "(a one-off routine in the same environment), and check a fake credential gets a different answer "
                  "before blaming a credential. Done when the next RUN-HEALTH line shows this input ok.")
        body = {
            "key": key, "area": AREA, "type": "action", "failing_since": since,
            "title": f"Daily pull: {name} failing ({days} day{'s' if days > 1 else ''})",
            "context": (f"Cause: {cause}." if cause else "Cause not identified yet.") + f" Seen as: {state[:200]}",
            "recommendation_short": "Approve: a Claude Code session confirms the cause and fixes it.",
            "why_owner": "You asked (Nov 30) for daily-pull failures to be caught and correctly identified the same day.",
            "evidence": [{"label": f"Digest PR #{pr.get('number')}", "url": pr.get("url", "")}],
            "priority": 75 + min(days, 15), "priority_why": f"broken input 75 + {min(days, 15)} days failing",
            "due": now.date().isoformat(), "updated": ts,
        }
        act = owner_action(state, name)
        if not act:
            # Claude's job (self-fix): straight to the fix queue, nothing for the owner to press. An unpicked entry
            # surfaces through waiting_fixes after a day.
            import fixes
            fixes.queue(f"Daily pull: {name} failing", spec, key=f"{key}:{since}", by="run-health")
            if it:
                it.update(status="done", fixed_at=None)
                for s_ in it.get("steps") or []:
                    if s_.get("status", "todo") == "todo":
                        s_.update(status="done", done_by="run-health", result="moved to the fix queue")
                it.setdefault("history", []).append({"ts": ts, "by": "run-health", "event": "moved to the fix queue (Claude's job)"})
                f.write_text(json.dumps(it, indent=2, ensure_ascii=False))
            continue
        body.update(recommendation_short=act[0] + ".", why_owner=act[2],
                    context=f"Cause: {act[2]} Seen as: {state[:200]}")   # known cause, not "not identified" (Dec 2)
        step = {"text": act[0], "draft": state[:400], "execute": {"kind": "none", **({"url": act[1]} if act[1] else {})}}
        if it:
            it.update(body)
            for s in it.get("steps") or []:
                if s.get("status", "todo") == "todo":
                    s.update(step)
            it.setdefault("history", []).append({"ts": ts, "by": "run-health", "event": f"still failing: {state[:120]}"})
        else:
            iid = f"{AREA}-{now:%Y%m%d-%H%M}-run-health-{re.sub(r'[^a-z0-9]+', '-', name)}"
            f = ITEMS / f"{iid}.json"
            it = {"id": iid, **body, "status": "open", "created": ts,
                  "steps": [{"id": "s1", "owner": identity.OWNER, "status": "todo", **step}],
                  "history": [{"ts": ts, "by": "run-health", "event": f"created: {state[:120]}"}]}
        f.write_text(json.dumps(it, indent=2, ensure_ascii=False))
    return bad


def waiting_fixes(now=None):
    """Approved fixes no session has picked up for FIX_WAIT_H hours. Dec 7: this used to put "N approved fixes waiting
    for a Claude Code session" on the owner's list, an item with nothing for them to decide ("If you don't need me to
    approve, this shouldn't be on my list"). Now it never queues anything: it records the waiting fixes in
    state/fix-queue-waiting.json for the ops view, and closes any reminder item left from before. Sessions in this
    folder pick the fixes up on start (AGENTS.md, Approved fixes)."""
    import fixes
    now = now or datetime.now(TZ)
    old = [e for e in fixes.open_entries(now.isoformat(timespec="seconds"))
           if (now - datetime.fromisoformat(e.get("not_before") or e["ts"])).total_seconds() > FIX_WAIT_H * 3600]
    ts = now.isoformat(timespec="seconds")
    for f, it in _items():
        if it.get("key") == "brain:fix-queue-waiting" and it.get("status") not in CLOSED:
            it["status"] = "done"
            for s in it.get("steps", []):
                if s.get("status", "todo") == "todo":
                    s.update(status="done", done_by="run-health")
            it.setdefault("history", []).append({"ts": ts, "by": "run-health", "event": "retired: approved fixes no longer go on the owner's list"})
            f.write_text(json.dumps(it, indent=2, ensure_ascii=False))
    out = ROOT / "state" / "fix-queue-waiting.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"at": ts, "waiting": [{"ts": e["ts"], "title": e.get("title", "")} for e in old]}, indent=1))
    return len(old)


OWNED_ELSEWHERE = {"claude-docs"}
TG_DAYS = 2


def telegram_stale(now=None):
    """One item while the Telegram copy runs read is TG_DAYS+ old: runs kept saying partner chats were out of reach
    (Dec 1: the only copy was the Oct 29 export). Closed when a newer export is sliced (bin/telegram_slice.py)."""
    now = now or datetime.now(TZ)
    idx = ROOT / "state" / "snapshots" / "telegram" / "INDEX.md"
    if not idx.exists():
        return None
    m = re.search(r"^- (\d{1,2} \w+ \d{4})", idx.read_text(), re.M)
    newest = datetime.strptime(m.group(1), "%d %B %Y").date() if m else None
    key = "main:telegram-stale"
    cur = next(((f, it) for f, it in _items() if it.get("key") == key and it.get("status") not in CLOSED), None)
    ts = now.isoformat(timespec="seconds")
    age = (now.date() - newest).days if newest else None
    if age is None or age < TG_DAYS:
        if cur:
            f, it = cur
            it["status"] = "done"
            for st in it.get("steps", []):
                st["status"] = "done"
            f.write_text(json.dumps(it, indent=2, ensure_ascii=False))
        return age
    body = {"key": key, "area": "main", "type": "action", "updated": ts, "due": now.date().isoformat(),
            "title": f"Telegram copy is {age} days old: export it again",
            "context": f"Runs read partner Telegram chats from an export; the newest message in it is from {newest:%b %d}. "
                       "Anything since is invisible to drafts (missed partner channels).",
            "why_owner": "Only your Telegram app can export your chats.",
            "evidence": [{"label": "state/snapshots/telegram/INDEX.md", "url": ""}],
            "priority": 70, "priority_why": "partner chats unread"}
    step = {"id": "s1", "owner": identity.OWNER, "status": "todo", "text": "Export Telegram chats to Downloads",
            "execute": {"kind": "none"},
            "draft": "Telegram Desktop > Settings > Advanced > Export Telegram data. Tick only Personal chats, Private groups "
                     "and Public groups, format HTML, save to Downloads. The next run picks up the newest export by itself."}
    if cur:
        f, it = cur
        it.update(body)
    else:
        iid = f"main-{now:%Y%m%d-%H%M}-telegram-stale"
        f, it = ITEMS / f"{iid}.json", {"id": iid, **body, "status": "open", "created": ts, "steps": [step],
                                        "history": [{"ts": ts, "by": "run-health", "event": "created"}]}
    f.write_text(json.dumps(it, indent=2, ensure_ascii=False))
    return age


if __name__ == "__main__":
    for fn in (sweep, waiting_fixes):   # telegram_stale off: the owner won't keep exporting Telegram (Dec 1)
        try:
            print(fn.__name__, fn())
        except Exception as e:  # noqa: BLE001  one failed check must not stop the other or the lead
            print(f"run_health {fn.__name__} failed: {e}", file=sys.stderr)
