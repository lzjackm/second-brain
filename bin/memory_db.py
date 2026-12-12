#!/usr/bin/env python3
"""The brain's memory as one queryable index (Dec 11, after Tempo's Pyramid write-up: a wiki-style memory didn't work for
them; agents running SQL over one event log, scoped per person, did).

Runs used to Read whole files to find one fact: a sync run re-read the same 40 KB queue item a dozen times (5.6M
characters of Read across 40 runs). This builds state/memory.db from what is already on disk, and bin/memq.py answers
questions from it, so a run pulls the rows it needs instead of whole files.

Tables
- items: one row per queue item (open and closed), with its current step.
- steps: every step of every item: owner, status, kind, text, draft, result.
- events: item history, the owner's actions (presses, edits, skips, notes) and run usage, one timeline.
- docs + docs_fts: text chunks (full-text search) from queue items, snapshots (ledger, docs and code, Drive,
  Telegram), synopses, knowledge files and codex pages.

Every row carries a `scope`. Only scopes the owner can read are indexed (the shared ledger only while
bin/ledger_access.py's cached answer says the owner can pull it), and bin/memq.py filters on scope again at query time,
so access removed between builds hides the rows at once.

Usage: memory_db.py build [--if-older MINUTES]
"""
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import identity  # noqa: E402

DB = ROOT / "state" / "memory.db"
ITEMS = ROOT / "queue" / "items"
SNAP = ROOT / "state" / "snapshots"
CHUNK = 1800
TEXT_EXT = {".md", ".txt", ".csv", ".yaml", ".yml", ".sql", ".rs", ".ts", ".py", ".sol", ".go", ".json"}
MAX_FILE = 400_000           # bigger files are generated data, not something to search in prose


def ledger_readable():
    """The cached GitHub answer only: no network here (runs call memq inside the sandbox)."""
    if not identity.LEDGER_PATH:
        return False
    try:
        c = json.loads((ROOT / "state" / "ledger-access.json").read_text())
    except (OSError, ValueError):
        return True              # no answer cached yet: the snapshot exists only if prefetch could read the ledger
    perms = c.get("perms") if isinstance(c, dict) else None
    if isinstance(perms, dict):
        return bool(perms.get("pull"))
    return bool(c.get("pull", True)) if isinstance(c, dict) else True


def scopes():
    """Scopes the owner may read now. Shared ledger only with access; everything else is the owner's own."""
    out = {"own", "drive", "telegram", "sa"}
    if ledger_readable():
        out.add("ledger")
    return out


def snapshot_scope(rel):
    top = rel.parts[0] if rel.parts else ""
    if top == (identity.LEDGER_AREA or "") and identity.LEDGER_PATH:
        return "ledger"
    return {"sa": "sa", "drive": "drive", "telegram": "telegram"}.get(top, "own")


def chunks(text):
    """Paragraph-aligned chunks under CHUNK characters, with the line each starts on."""
    out, buf, start, line = [], [], 1, 1
    size = 0
    for para in re.split(r"(\n\s*\n)", text):
        if size + len(para) > CHUNK and buf:
            out.append((start, "".join(buf)))
            buf, size, start = [], 0, line
        while len(para) > CHUNK:                       # one huge paragraph (a table, minified file)
            out.append((line, para[:CHUNK]))
            line += para[:CHUNK].count("\n")
            para = para[CHUNK:]
            start = line
        buf.append(para)
        size += len(para)
        line += para.count("\n")
    if "".join(buf).strip():
        out.append((start, "".join(buf)))
    return out


def heading(text):
    m = re.search(r"^#{1,4}\s+(.+)$", text, re.M)
    return (m.group(1) if m else text.strip().split("\n", 1)[0])[:120]


SCHEMA = """
CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE items(id TEXT PRIMARY KEY, key TEXT, area TEXT, type TEXT, status TEXT, title TEXT, context TEXT,
  why_owner TEXT, priority INTEGER, due TEXT, created TEXT, updated TEXT, current_step TEXT, current_owner TEXT,
  current_kind TEXT, scope TEXT);
CREATE TABLE steps(item_id TEXT, step_id TEXT, ord INTEGER, owner TEXT, status TEXT, kind TEXT, target TEXT,
  text TEXT, draft TEXT, done_at TEXT, result TEXT, scope TEXT);
CREATE TABLE events(ts TEXT, item_id TEXT, actor TEXT, event TEXT, step_id TEXT, detail TEXT, scope TEXT);
CREATE TABLE docs(id INTEGER PRIMARY KEY, source TEXT, path TEXT, line INTEGER, title TEXT, ts TEXT, scope TEXT, body TEXT);
CREATE VIRTUAL TABLE docs_fts USING fts5(title, body, content='docs', content_rowid='id', tokenize='porter unicode61');
CREATE INDEX steps_item ON steps(item_id);
CREATE INDEX events_item ON events(item_id);
CREATE INDEX events_ts ON events(ts);
"""


def add_doc(cur, source, path, text, ts, scope):
    for line, body in chunks(text):
        if body.strip():
            cur.execute("INSERT INTO docs(source, path, line, title, ts, scope, body) VALUES (?,?,?,?,?,?,?)",
                        (source, path, line, heading(body), ts, scope, body))


def index_items(cur):
    for f in sorted(ITEMS.glob("*.json")):
        try:
            it = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        steps = it.get("steps") or []
        cur_step = next((s for s in steps if s.get("status", "todo") in ("todo", "queued", "failed")), None) or {}
        cur.execute("INSERT OR REPLACE INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            it.get("id"), it.get("key"), it.get("area"), it.get("type"), it.get("status"), it.get("title"),
            it.get("context"), it.get("why_owner"), it.get("priority"), it.get("due"), it.get("created"),
            it.get("updated"), cur_step.get("id"), cur_step.get("owner"), (cur_step.get("execute") or {}).get("kind"), "own"))
        for n, s in enumerate(steps):
            ex = s.get("execute") or {}
            cur.execute("INSERT INTO steps VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
                it.get("id"), s.get("id"), n, s.get("owner"), s.get("status", "todo"), ex.get("kind"), ex.get("target"),
                s.get("text"), s.get("draft"), s.get("done_at"), s.get("result"), "own"))
        for h in it.get("history") or []:
            detail = {k: v for k, v in h.items() if k not in ("ts", "by", "event", "step")}
            cur.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)", (
                h.get("ts"), it.get("id"), h.get("by"), h.get("event"), h.get("step"),
                json.dumps(detail, ensure_ascii=False) if detail else None, "own"))
        text = "\n\n".join(filter(None, [
            f"# {it.get('title') or it.get('id')}", it.get("context"), it.get("summary"), it.get("recommendation"),
            it.get("why_owner"),
            *[f"Step {s.get('id')} ({s.get('owner')}, {s.get('status', 'todo')}): {s.get('text') or ''}\n{s.get('draft') or ''}\n{s.get('result') or ''}" for s in steps],
            *[f"Note {n.get('ts')}: {n.get('text')}" for n in it.get("notes") or [] if n.get("text")],
            *[f"Chat {c.get('ts')} {c.get('role')}: {c.get('text')}" for c in it.get("chat") or [] if c.get("text")]]))
        add_doc(cur, "item", f"queue/items/{f.name}", text, it.get("updated"), "own")


def index_logs(cur):
    log = ROOT / "log" / "actions.jsonl"
    for line in (log.read_text().splitlines() if log.exists() else []):
        try:
            a = json.loads(line)
        except ValueError:
            continue
        detail = {k: a.get(k) for k in ("execute_kind", "edited", "note", "learned", "rating") if a.get(k) not in (None, "", False)}
        cur.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)", (
            a.get("ts"), a.get("item_id"), "owner" if not a.get("auto") else f"auto:{a.get('auto')}", a.get("action"),
            a.get("step_id"), json.dumps(detail, ensure_ascii=False) if detail else None, "own"))


def index_files(cur, base, source, scope_of, rel_to=None):
    if not base.exists():
        return
    for f in sorted(base.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in TEXT_EXT or f.stat().st_size > MAX_FILE:
            continue
        rel = f.relative_to(rel_to or base)
        scope = scope_of(f.relative_to(base))
        if scope not in scopes():
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        add_doc(cur, source, str(rel), text, time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(f.stat().st_mtime)), scope)


def build(path=DB):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    cur = con.cursor()
    index_items(cur)
    index_logs(cur)
    index_files(cur, SNAP, "snapshot", snapshot_scope, ROOT)
    index_files(cur, ROOT / "synopsis", "synopsis", lambda r: "own", ROOT)
    index_files(cur, ROOT / "brain" / "knowledge", "knowledge", lambda r: "own", ROOT)
    index_files(cur, ROOT / "learn" / "codex", "codex", lambda r: "own", ROOT)
    cur.execute("INSERT INTO docs_fts(docs_fts) VALUES ('rebuild')")
    cur.execute("INSERT INTO meta VALUES ('built', ?)", (time.strftime("%Y-%m-%dT%H:%M:%S"),))
    cur.execute("INSERT INTO meta VALUES ('scopes', ?)", (",".join(sorted(scopes())),))
    con.commit()
    con.close()
    tmp.replace(path)
    return path


def main():
    args = sys.argv[1:]
    if not args or args[0] != "build":
        print(__doc__.strip().splitlines()[-1])
        sys.exit(2)
    if "--if-older" in args:
        mins = float(args[args.index("--if-older") + 1])
        if DB.exists() and time.time() - DB.stat().st_mtime < mins * 60:
            return
    p = build()
    con = sqlite3.connect(p)
    n = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("items", "steps", "events", "docs")}
    print("memory.db", n)


if __name__ == "__main__":
    main()
