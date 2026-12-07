#!/usr/bin/env python3
"""Who may read and write the shared decision ledger (Nov 29: several people may run a brain; only members who can
reach the ledger repo may read it or propose to it, and a generic user never learns it exists).

The check is GitHub's own permission for the user's own login (`gh api repos/<ledger>`), cached for an hour in
state/ledger-access.json. "No access" (404 or 403) switches the ledger module off: prefetch stops, the executor refuses
ledger steps, and the local ledger snapshots are deleted. A network or gh failure keeps the last answer and deletes
nothing, so a flaky connection never wipes a member's copy.

Usage: ledger_access.py check pull|push   exit 0 when allowed
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402

CACHE = ROOT / "state" / "ledger-access.json"
TTL = 3600


def ask_github(repo, runner=subprocess.run):
    """{'pull': bool, 'push': bool}, {} when GitHub says no access, None when it couldn't be asked."""
    r = runner(["gh", "api", f"repos/{repo}", "--jq", ".permissions"], capture_output=True, text=True, timeout=20)
    if r.returncode == 0:
        try:
            p = json.loads(r.stdout or "{}") or {}
            return {"pull": bool(p.get("pull")), "push": bool(p.get("push"))}
        except ValueError:
            return None
    if "404" in r.stderr or "Not Found" in r.stderr or "403" in r.stderr:
        return {}
    return None


def snapshot_dirs():
    """Local copies of the ledger: the lead's snapshot and the architect's source copy."""
    dirs = [ROOT / "state" / "snapshots" / identity.LEDGER_AREA] if identity.LEDGER_AREA else []
    for s in ((identity.CFG.get("modules") or {}).get("architect") or {}).get("sources") or []:
        if identity.LEDGER_PATH and Path(s.get("repo", "")).expanduser() == Path(identity.LEDGER_PATH).expanduser():
            dirs.append(ROOT / "state" / "snapshots" / "sa" / s["dest"])
    return dirs


def access(now=None, runner=subprocess.run):
    now = now or time.time()
    repo = identity.LEDGER_REPO
    if not repo:
        return {}
    try:
        c = json.loads(CACHE.read_text())
        if c.get("repo") == repo and now - c.get("at", 0) < TTL:
            return c["perms"]
    except (OSError, ValueError, KeyError):
        c = None
    got = ask_github(repo, runner)
    if got is None:   # couldn't ask: keep the last answer, delete nothing
        return (c or {}).get("perms", {}) if c and c.get("repo") == repo else {}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps({"repo": repo, "at": now, "perms": got}))
    if not got.get("pull"):
        for d in snapshot_dirs():
            shutil.rmtree(d, ignore_errors=True)
    return got


def allowed(need="pull", **kw):
    return bool(access(**kw).get(need))


if __name__ == "__main__":
    need = sys.argv[2] if len(sys.argv) > 2 else "pull"
    ok = allowed(need)
    print(f"ledger {need}: {'yes' if ok else 'no'}")
    sys.exit(0 if ok else 1)
