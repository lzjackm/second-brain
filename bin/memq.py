#!/usr/bin/env python3
"""Ask the brain's memory (state/memory.db, built by bin/memory_db.py) instead of reading whole files.

Read only and scoped: the database opens read-only, every query sees views limited to the scopes the owner can read
now (the shared ledger only with access), base tables can't be read directly, and only SELECT runs. Output is capped.
Runs call it inside the sandbox: `bin/sandbox.sh python3 bin/memq.py <command> ...`

Commands
  search "<words>" [--source item|snapshot|synopsis|knowledge|codex] [--path <prefix>] [--limit N]
      full-text search (porter stemming; quote phrases, OR between words); returns path:line, title and a snippet
  item <id> [--history] [--chat]   one item compactly: fields, steps with drafts; history or chat only when asked
  sql "<SELECT ...>"                any read-only query over items, steps, events, docs (and docs_fts for MATCH)
  schema                            tables and columns
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import memory_db  # noqa: E402

MAX_ROWS = 200
MAX_CHARS = 24_000
VIEWS = ("items", "steps", "events", "docs")
SCOPED = {f"{t}_v" for t in VIEWS}
MAX_STEPS = 20_000_000       # SQLite VM steps per query (about a few seconds): a runaway query is stopped, not waited on
ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


class Conn(sqlite3.Connection):
    allowed = ()


def connect(db=None):
    db = Path(db or memory_db.DB)
    if not db.exists() or time.time() - db.stat().st_mtime > 3 * 3600:
        try:
            memory_db.build(db)
        except Exception:
            if not db.exists():
                raise SystemExit("memory.db is missing and could not be built")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, factory=Conn)
    con.row_factory = sqlite3.Row
    con.allowed = sorted(s for s in memory_db.scopes() if s.isidentifier())   # fixed names from code, never input
    inlist = ",".join(f"'{s}'" for s in con.allowed)
    for t in VIEWS:      # each table, limited to the scopes readable now; temp views live outside the read-only file
        con.execute(f"CREATE TEMP VIEW {t}_v AS SELECT * FROM main.{t} WHERE scope IN ({inlist})")
    return con


def guard(action, a1, a2, dbname, source):
    """Authorizer for owner-written and run-written SQL: SELECT only, and main tables only through the scoped views
    (a read from a main table must come from one of our views; the full-text table is never read directly)."""
    if action not in ALLOWED_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_READ and dbname == "main" and a1 != "sqlite_master" and source not in SCOPED:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def rewrite(sql):
    """Let queries say `items`, `docs`... : point them at the scoped views. Quoted text is left alone (a literal such as
    'items' stays a literal)."""
    import re
    parts = re.split(r"('(?:[^']|'')*'|\"(?:[^\"]|\"\")*\")", sql)
    for i in range(0, len(parts), 2):
        for t in VIEWS:
            parts[i] = re.sub(rf"(?<![\w.]){t}(?![\w])", f"{t}_v", parts[i])
    return "".join(parts)


def emit(rows):
    out, size = [], 0
    for i, r in enumerate(rows):
        if i >= MAX_ROWS:
            out.append({"_note": f"stopped at {MAX_ROWS} rows; add LIMIT or narrow the query"})
            break
        d = {k: r[k] for k in r.keys()}
        s = json.dumps(d, ensure_ascii=False, default=str)
        if size + len(s) > MAX_CHARS:
            out.append({"_note": f"stopped at {MAX_CHARS} characters; select fewer columns or rows"})
            break
        out.append(d)
        size += len(s)
    return out


def sql(query, con=None):
    q = query.strip().rstrip(";")
    if not q.lower().startswith(("select", "with")):
        raise ValueError("only SELECT queries")
    con = con or connect()
    steps = [0]

    def budget():
        steps[0] += 1
        return 1 if steps[0] > MAX_STEPS // 1000 else 0      # called every 1,000 VM steps; non-zero aborts the query
    con.set_authorizer(guard)
    con.set_progress_handler(budget, 1000)
    try:
        return emit(con.execute(rewrite(q)))
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            raise ValueError("query took too long; narrow it or add LIMIT") from e
        raise
    finally:
        con.set_authorizer(None)
        con.set_progress_handler(None, 0)


def search(words, source=None, path=None, limit=12, con=None):
    con = con or connect()
    marks = ",".join("?" * len(con.allowed))
    extra, args = "", []
    if source:
        extra += " AND d.source = ?"; args.append(source)
    if path:
        extra += " AND d.path LIKE ?"; args.append(path.rstrip("%") + "%")
    rows = con.execute(
        "SELECT d.source, d.path, d.line, d.title, d.ts, snippet(docs_fts, 1, '[', ']', ' … ', 24) AS snippet "
        "FROM main.docs_fts JOIN main.docs d ON d.id = docs_fts.rowid "
        f"WHERE docs_fts MATCH ? AND d.scope IN ({marks}){extra} ORDER BY rank LIMIT ?",
        [words, *con.allowed, *args, max(1, min(int(limit), 50))])
    return emit(rows)


DROP_ITEM = {"history", "chat", "made_by", "feedback", "scope"}
DROP_STEP = {"made_by", "revisions", "basis", "overrides"}


def item(item_id, history=False, chat=False, con=None):
    """The live item file, without the parts a run rarely needs (history, chat, run stamps, revision trail): a
    40 KB item comes back as 2 KB. Read the file itself before editing it."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", item_id or ""):
        return {"error": "bad item id"}
    f = ROOT / "queue" / "items" / f"{item_id}.json"
    try:
        it = json.loads(f.read_text())
    except (OSError, ValueError):
        return {"error": f"no item {item_id}"}
    out = {k: v for k, v in it.items() if k not in DROP_ITEM and v not in (None, "", [], {})}
    out["steps"] = [{k: v for k, v in st.items() if k not in DROP_STEP and v not in (None, "", [], {})}
                    for st in it.get("steps") or []]
    if history:
        out["history"] = it.get("history") or []
    if chat:
        out["chat"] = it.get("chat") or []
    out["_omitted"] = [k for k in ("history", "chat") if it.get(k) and k not in out] + \
        sorted({k for st in it.get("steps") or [] for k in st if k in DROP_STEP})
    return out


def schema(con=None):
    con = con or connect()
    return {t: [c[1] for c in con.execute(f"PRAGMA main.table_info({t})")] for t in VIEWS}


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        sys.exit(2)
    opt = lambda name, default=None: a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default
    try:
        if a[0] == "search" and len(a) > 1:
            res = search(a[1], opt("--source"), opt("--path"), int(opt("--limit", 12)))
        elif a[0] == "item" and len(a) > 1:
            res = item(a[1], "--history" in a, "--chat" in a)
        elif a[0] == "sql" and len(a) > 1:
            res = sql(a[1])
        elif a[0] == "schema":
            res = schema()
        else:
            print(__doc__)
            sys.exit(2)
    except (sqlite3.Error, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        sys.exit(1)
    print(json.dumps(res, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
