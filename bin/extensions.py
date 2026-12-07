#!/usr/bin/env python3
"""Org extensions (Nov 29): what a company shares with its members' brains (a shared decision ledger, its area rules)
lives in a private repo, `<org>/second-brain-extension`, never in this template. A user's brain looks for that repo in
each GitHub org the user belongs to, with the user's own login; a non-member gets "not found" and learns nothing.

The extension repo holds `extension.json`:
  {"name": "...", "modules": {...config modules to add...}, "clone": [{"url": "...", "path": "~/Projects/x"}],
   "brain": ["areas/x.md", "knowledge/y.md"]}
Install adds modules the user's config/brain.json doesn't have (never overwrites), clones the listed repos the user can
read, and copies the listed brain files into brain/ (brain/ is personal and never exported). The ledger module still
checks access on every run (bin/ledger_access.py).

Usage: extensions.py [--dry]
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import press  # noqa: E402

NAME = "second-brain-extension"


def gh(*args, runner=subprocess.run):
    r = runner(["gh", *args], capture_output=True, text=True, timeout=60)
    return r.stdout if r.returncode == 0 else None


def find(runner=subprocess.run):
    """[org] whose extension repo this user can read."""
    orgs = (gh("api", "user/orgs", "--paginate", "--jq", ".[].login", runner=runner) or "").split()
    return [o for o in orgs if gh("api", f"repos/{o}/{NAME}", "--jq", ".full_name", runner=runner)]


def install(org, dry=False, runner=subprocess.run):
    dest = press.PRIVATE / "extensions" / org
    if not dry:
        press._private()
        if (dest / ".git").exists():
            runner(["git", "-C", str(dest), "pull", "-q", "--ff-only"], capture_output=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            runner(["gh", "repo", "clone", f"{org}/{NAME}", str(dest), "--", "-q"], capture_output=True)
    spec_file = dest / "extension.json"
    if not spec_file.exists():
        return [f"{org}: cloned, but it has no extension.json"]
    spec = json.loads(spec_file.read_text())
    done = []
    cfg_path = ROOT / "config" / "brain.json"
    cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
    mods = cfg.setdefault("modules", {})
    for k, v in (spec.get("modules") or {}).items():
        if k not in mods:
            mods[k] = v
            done.append(f"module {k}")
    for c in spec.get("clone") or []:
        path = Path(c["path"]).expanduser()
        if not path.exists() and not dry:
            r = runner(["gh", "repo", "clone", c["url"].split("github.com/")[-1], str(path), "--", "-q"], capture_output=True)
            done.append(f"cloned {c['url']}" if r.returncode == 0 else f"couldn't clone {c['url']} (no access?)")
    for rel in spec.get("brain") or []:
        src, out = dest / "brain" / rel, ROOT / "brain" / rel
        if src.exists() and not out.exists():
            if not dry:
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, out)
            done.append(f"brain/{rel}")
    if done and not dry:
        cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    return [f"{org}: {', '.join(done) or 'already installed'}"]


if __name__ == "__main__":
    dry = "--dry" in sys.argv
    orgs = find()
    print("\n".join(x for o in orgs for x in install(o, dry)) or "no org extensions found")
