"""Read-only helpers for a run's lookup script (Dec 11, after Tempo's Pyramid: models write short scripts that chain and
batch tool calls instead of one call per turn).

Every turn of a run re-sends its whole context, so ten separate lookups cost ten turns. A run that needs several facts
writes one script to state/batch/<name>.py and runs it once:  bin/sandbox.sh python3 state/batch/<name>.py
The sandbox has no network and reads only this folder and ~/Projects; this module adds nothing it can't already reach.

    from brainapi import *
    out(item("<item id>"))
    out(search("<words>", source="snapshot", limit=5))
    out(q("select id, title, current_owner from items where status = 'open' and area = '<area>'"))
    out(read("state/snapshots/<area>/DECISIONS.md", grep="<row id>"))

`out` prints with a size cap; print only what the answer needs. Git isn't reachable here (the sandbox blocks git
config files, which can hold credentials): use bin/gitread.sh as its own command.
"""
import json
import re
from pathlib import Path

import memq

ROOT = Path(__file__).resolve().parent.parent
CAP = 30_000
__all__ = ["q", "search", "item", "read", "out"]
_con = None


def _c():
    global _con
    _con = _con or memq.connect()
    return _con


def q(sql):
    """Rows from a read-only SELECT over items, steps, events and docs (scoped like bin/memq.py sql)."""
    return memq.sql(sql, _c())


def search(words, source=None, path=None, limit=12):
    """Full-text search over items, snapshots, synopses, knowledge and codex: path, line, title, snippet."""
    return memq.search(words, source, path, limit, _c())


def item(item_id, history=False, chat=False):
    """One queue item, compact (live file; history and chat only when asked)."""
    return memq.item(item_id, history, chat)


def read(path, start=1, lines=200, grep=None, context=2):
    """Lines of a file (relative to this brain or absolute under ~/Projects). With grep, only matching lines and
    `context` lines around each, numbered."""
    p = Path(path).expanduser()
    p = p if p.is_absolute() else ROOT / p
    text = p.read_text(errors="replace").splitlines()
    if grep:
        rx = re.compile(grep, re.I)
        keep = sorted({j for i, line in enumerate(text) if rx.search(line)
                       for j in range(max(0, i - context), min(len(text), i + context + 1))})
        return "\n".join(f"{i + 1}: {text[i]}" for i in keep[:400])
    return "\n".join(f"{i}: {line}" for i, line in enumerate(text[start - 1:start - 1 + lines], start))


def out(x, cap=CAP):
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, indent=1, default=str)
    print(s if len(s) <= cap else s[:cap] + f"\n… cut at {cap} characters; narrow the lookup")
