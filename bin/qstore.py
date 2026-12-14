"""Safe writes to queue items when several writers run at once (Dec 11 review: the app, the executor, the gates and
the runs each read an item and wrote the whole file back, so a note the owner added while the executor waited on Slack
could vanish).

- lock(path): an exclusive per-item lock (a kernel lock on queue/items/.locks/<id>.lock), held only around a
  read-modify-write, never across a slow call.
- load(path) -> (item, token); save(path, item, token) -> bool: compare-and-swap. The write happens only when the file
  still holds what was loaded; otherwise it returns False and the caller re-reads (a sweep simply skips until next time).
- update(path, fn): lock, read fresh, fn(item) mutates it, write. For writers that only add their own fields.

Model runs edit items with Claude Code's Edit tool, which replaces one exact string in the current file, so their
edits don't overwrite other parts of the item.
"""
import contextlib
import fcntl
import hashlib
import json
import os
import tempfile
from pathlib import Path


@contextlib.contextmanager
def lock(path):
    path = Path(path)
    d = path.parent / ".locks"
    d.mkdir(exist_ok=True)
    with open(d / f"{path.stem}.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _write(path, item, indent=1):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.stem + ".", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(item, indent=indent, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load(path):
    raw = Path(path).read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def save(path, item, token, indent=1):
    """Write only if the file is unchanged since load(); True when written."""
    path = Path(path)
    with lock(path):
        try:
            now = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            now = None
        if now != token:
            return False
        _write(path, item, indent)
        return True


def update(path, fn, indent=1):
    """Lock, read the current file, let fn mutate it, write. Returns fn's result."""
    path = Path(path)
    with lock(path):
        item = json.loads(path.read_text())
        out = fn(item)
        _write(path, item, indent)
        return out
