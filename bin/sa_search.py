#!/usr/bin/env python3
"""The Solution Architect's first round of searches, in code (Nov 20): the question's key terms, searched across every
snapshot source with ripgrep, as a digest the docs lane starts from. A run spent 25 model turns on greps like these;
code does them in about a second.

Nov 27: one digest per numbered client question (`<out>-q<n>.md`), each with the passages around its hits (a few
lines either side, merged and capped), so a research lane gets exactly its own questions' material and opens a file
only when a passage isn't enough. An unnumbered question gets one digest at `<out>`.

Usage: sa_search.py <question id> <out.md>
"""
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "state" / "snapshots" / "sa"
RG = "/opt/homebrew/bin/rg"
MAX_TERMS, MAX_FILES, MAX_LINES, TOO_COMMON, PLAIN_MAX, CAP = 28, 4, 3, 400, 60, 30000
WINDOW, PASSAGE_MAX, PER_FILE, Q_CAP = 4, 900, 2, 12000   # passage lines either side, chars per passage, passages per file, chars per question
STOP = set("""about above after again against because before being below between could does doing during each every
further having here itself just more most other ourselves same should some such than that their theirs them
themselves then there these they this those through under until very what when where which while whom will with
would your yours also like into only over need needs want there's we're they're isn't aren't doesn't don't won't
can't still today right currently testnet mainnet launch""".split())


def terms(text):
    """Distinctive terms first: code spans, identifiers, acronyms and slash terms; then longer plain words."""
    out = []
    add = lambda t: t and t.lower() not in {x.lower() for x in out} and out.append(t)
    for t in re.findall(r"`([^`]{2,60})`", text):
        add(t.strip())
    for t in re.findall(r"\b[A-Za-z]+/[A-Za-z]+\b", text):             # read/write
        add(t)
    for t in re.findall(r"\b[a-z]+[A-Z][A-Za-z0-9]+\b|\b\w+[._]\w+\b", text):   # camelCase, snake_case, dotted.names
        add(t)
    for t in re.findall(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+)+\b", text):    # Order Book
        if not re.match(r"(?:Will|What|How|Does|Can|Our|Your|The|Also|Or|And)\b", t):
            add(t)
    for t in re.findall(r"\b[A-Z][A-Z0-9]{1,9}\b", text):              # API, IOC
        add(t)
    special = len(out)
    words = Counter(w for w in re.findall(r"\b[a-z][a-z-]{5,}\b", text.lower()) if w not in STOP)
    for w, _ in words.most_common():
        add(w)
    return out[:MAX_TERMS * 2], special


def rg(term):
    r = subprocess.run([RG, "-n", "-i", "-F", "--no-heading", "-M", "300", "--max-count", "20", term, str(SNAP)],
                       capture_output=True, text=True, timeout=30)
    return [ln for ln in r.stdout.splitlines() if ln]


def passages(path, line_nos):
    """The text around the hit lines of one file, windows merged, at most PER_FILE passages."""
    try:
        lines = Path(path).read_text(errors="ignore").splitlines()
    except OSError:
        return []
    spans = []
    for n in sorted(set(line_nos)):
        lo, hi = max(0, n - 1 - WINDOW), min(len(lines), n + WINDOW)
        if spans and lo <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], hi)
        else:
            spans.append([lo, hi])
    out = []
    for lo, hi in spans[:PER_FILE]:
        text = "\n".join(lines[lo:hi]).strip()
        out.append(f"  lines {lo + 1}-{hi}:\n```\n{text[:PASSAGE_MAX]}{' ...' if len(text) > PASSAGE_MAX else ''}\n```")
    return out


def split_questions(text):
    """{number: that question's text} for a message numbered "1." / "1)" / "1;" / "1:" at line starts; {} otherwise."""
    marks = list(re.finditer(r"(?m)^\s*(\d{1,2})\s*(?:[.)]|[;:](?=\s*[A-Za-z]))", text or ""))
    out = {}
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
        out[int(m.group(1))] = text[m.start():end].strip()
    return out if len(out) >= 2 else {}


def digest_with_passages(question, cap=Q_CAP):
    """The digest for one question: per distinctive term, the files it hits and the passages around the hits."""
    parts, kept, plain, seen = [], 0, 0, set()
    ts, special = terms(question)
    for n, t in enumerate(ts):
        if kept >= MAX_TERMS:
            break
        hits = rg(t)
        word = n >= special
        if not hits or len(hits) >= (PLAIN_MAX if word else TOO_COMMON) or (word and plain >= 4):
            continue
        kept += 1
        plain += word
        by = {}
        for ln in hits:
            f, no, _ = (ln.split(":", 2) + ["", ""])[:3]
            if no.isdigit():
                by.setdefault(f, []).append(int(no))
        files = sorted(by, key=lambda f: -len(by[f]))[:MAX_FILES]
        block = [f"### `{t}` ({len(hits)} lines in {len(by)} files)"]
        for f in files:
            new = [x for x in by[f] if (f, x) not in seen]
            seen |= {(f, x) for x in by[f]}
            ps = passages(f, new[:MAX_LINES * 2]) if new else []
            block.append(f"- {Path(f).relative_to(SNAP)}" + ("\n" + "\n".join(ps) if ps else " (passages shown under an earlier term)"))
        parts.append("\n".join(block))
        if sum(len(x) for x in parts) > cap:
            break
    body = "\n\n".join(parts)
    return body[:cap] + ("\n\n(cut at the size cap)" if len(body) > cap else "")


def digest(question):
    parts, kept, plain = [], 0, 0
    ts, special = terms(question)
    for n, t in enumerate(ts):
        if kept >= MAX_TERMS:
            break
        hits = rg(t)
        word = n >= special   # a plain word only helps when it is rare in the sources
        if not hits or len(hits) >= (PLAIN_MAX if word else TOO_COMMON) or (word and plain >= 4):
            continue
        kept += 1
        plain += word
        by = {}
        for ln in hits:
            f, n, txt = (ln.split(":", 2) + ["", ""])[:3]
            by.setdefault(f, []).append(f"  {n}: {txt.strip()[:220]}")
        files = sorted(by, key=lambda f: -len(by[f]))[:MAX_FILES]
        parts.append(f"### `{t}` ({len(hits)} lines in {len(by)} files)\n" + "\n".join(
            f"- {Path(f).relative_to(SNAP)}\n" + "\n".join(by[f][:MAX_LINES]) for f in files))
    body = "\n\n".join(parts)
    return body[:CAP] + ("\n\n(cut at the size cap)" if len(body) > CAP else "")


if __name__ == "__main__":
    q = json.loads((ROOT / "architect" / f"{sys.argv[1]}.json").read_text())
    turn = next(t for t in reversed(q["turns"]) if t.get("kind") != "revise")   # the client's message, not a rewrite request
    out = Path(sys.argv[2])
    for old in out.parent.glob(out.stem + "-q*.md"):
        old.unlink()
    split = split_questions(turn["question"])
    if split:
        for n, text in split.items():
            out.with_name(f"{out.stem}-q{n}.md").write_text(digest_with_passages(text))
        out.write_text("")
    else:
        out.write_text(digest_with_passages(turn["question"], cap=CAP))
