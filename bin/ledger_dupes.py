#!/usr/bin/env python3
"""Is a proposed ledger row already in the ledger or in someone's open PR? (Nov 29: several people's brains may see the
same message and propose the same row.) Code, run before anything is submitted; the ledger repo runs the same idea as
a required check on every PR.

A row's identity is its sources first: a Slack message, a doc revision, a PR or a Linear issue, canonicalised so two
agents citing the same message match. Rows that cite no link (private channels cite "Slack private channel, date")
fall back to the wording: normalised text similarity at or above SIMILAR.
"""
import difflib
import hashlib
import re

SIMILAR = 0.82
OVERLAP = 0.75   # word-set overlap that counts as the same wording
REFS = [
    (re.compile(r"slack\.com/archives/([A-Z0-9]+)/p(\d{16})"), lambda m: f"slack:{m.group(1)}:{m.group(2)}"),
    (re.compile(r"github\.com/([\w.-]+/[\w.-]+)/(?:pull|issues)/(\d+)"), lambda m: f"gh:{m.group(1).lower()}#{m.group(2)}"),
    (re.compile(r"linear\.app/[\w-]+/issue/([A-Z]+-\d+)"), lambda m: f"linear:{m.group(1)}"),
    (re.compile(r"docs\.google\.com/(?:document|spreadsheets)/d/([\w-]{20,})"), lambda m: f"gdoc:{m.group(1)}"),
]
STOP = set("the a an and or of to in on for at by is are be with as it its this that from".split())


def refs(text):
    """Canonical source references in a text, e.g. {'slack:<channel>:<ts>'}."""
    out = set()
    for rx, key in REFS:
        out |= {key(m) for m in rx.finditer(text or "")}
    return out


def words(text):
    text = re.sub(r"https?://\S+|\[[^\]]*\]\([^)]*\)", " ", text or "")
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def similar(a, b):
    """Word-order similarity or word-set overlap, whichever is higher: a reworded copy reorders the same words."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    seq = difflib.SequenceMatcher(None, wa, wb, autojunk=False).ratio()
    sa, sb = set(wa), set(wb)
    jac = len(sa & sb) / len(sa | sb) * (SIMILAR / OVERLAP)   # scaled so OVERLAP counts as SIMILAR
    return max(seq, jac)


def fingerprint(text):
    """Stable id for a proposal: its sources when it has any, else its leading words. Two people proposing the same
    message collide on purpose; bin/execute.py gives a second, different decision from one source in the same batch
    its own id (Dec 11 review: it overwrote the first)."""
    r = sorted(refs(text))
    basis = "|".join(r) if r else " ".join(words(text)[:24])
    return hashlib.sha256(basis.encode()).hexdigest()[:12]


def rows(text):
    """Ledger table rows (D/G/A ids) in a Markdown file or a diff's added lines."""
    out = []
    for line in (text or "").splitlines():
        line = line[1:] if line.startswith("+") and not line.startswith("+++") else line
        m = re.match(r"^\|\s*([DGA]\d+)\s*\|(.*)$", line)
        if m:
            out.append((m.group(1), line))
    return out


SAME = 0.95   # wording this close is the same row; between SIMILAR and SAME it is an update to that row


def numbers(text):
    """The numbers and dates a row states: a moved date makes an otherwise identical row an update."""
    return sorted(re.findall(r"\d+(?:[.,:/]\d+)*", re.sub(r"https?://\S+", " ", text or "")))


def cell(line):
    return line.split("|")[2] if line.count("|") >= 3 else line


def find_duplicate(proposal, corpus):
    """corpus: [(where, text)]. The first match as {"where", "row", "why", "kind": "duplicate" | "update"}, else None.
    Same source with related wording, or near-identical wording, is a duplicate. Similar wording with different details
    (a moved date) is an update to that row: earlier and later versions of one decision read alike."""
    mine, body = refs(proposal), cell(proposal)
    for where, text in corpus:
        for rid, line in rows(text) or [("", text)]:
            sim = similar(body, cell(line))
            shared = mine & refs(line)
            if shared and sim >= 0.4:      # same source: a changed number or date makes it an update, not a copy
                same_nums = numbers(body) == numbers(cell(line))
                return {"where": where, "row": rid, "why": "same source" + ("" if same_nums else ", changed numbers") + ": "
                        + ", ".join(sorted(shared)), "kind": "duplicate" if same_nums else "update"}
            if sim >= SAME and numbers(body) == numbers(cell(line)):
                return {"where": where, "row": rid, "why": "same wording", "kind": "duplicate"}
            if sim >= SAME:   # the same sentence with a different date or number: the decision moved
                return {"where": where, "row": rid, "why": "same wording, changed numbers", "kind": "update"}
            if sim >= SIMILAR:
                return {"where": where, "row": rid, "why": "similar wording", "kind": "update"}
    return None
