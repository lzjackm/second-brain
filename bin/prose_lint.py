#!/usr/bin/env python3
"""AI-prose tics in text people will read (S19), using the declauding skill's linter (bin/vendor/declaude_lint.py).

The linter finds candidates, it doesn't decide; so this keeps the categories that hold up on short business text.
Rhythm and density checks (fragment cadence, short-sentence share) misfire on chat-length messages, so they apply
only from 80 words up.
"""
import importlib.util
import re
from pathlib import Path

_spec = importlib.util.spec_from_file_location("declaude_lint", Path(__file__).resolve().parent / "vendor" / "declaude_lint.py")
_lint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_lint)
LONG_ONLY = {"cadence", "density", "reuse", "typography", "participle"}


# Topic labels ("Fee discount: ...", "Bridge: ...") are the owner's own style and pass; only labels that open with a
# connector or a count stage the point. Label-then-colon openers and dash lead-ins the vendored linter misses (Dec 2, a Solution Architect answer to a partner:
# "No - a plain curl...", "Two fixes before you sign: ...", "Or skip the code: ...").
LEAD_INS = [
    (re.compile(r"(?m)^\s*(?:Yes|No|Short answer|In short|TL;?DR)\s+[-\u2013\u2014]\s", re.I), "dash lead-in"),
    (re.compile(r"(?m)(?:^|(?<=[.!?]\s))(?:Or|And|But|One|Two|Three|Four|A few|Quick|Here'?s|The (?:short|quick) (?:answer|version)|Bottom line)\b[\w ,'-]{0,40}:\s+(?=[a-zA-Z{`])"),
     "label-colon opener"),
]
SAFE_LABEL = re.compile(r"^\s*(?:\d+[.)]|[A-Za-z]?\d+[.:)]|https?|Note|Edit|Re|cc|CC|Q\d*|A\d*)\b", re.I)


def lead_ins(text):
    out = []
    for rx, cat in LEAD_INS:
        for m in rx.finditer(text or ""):
            frag = m.group(0).strip()
            if cat == "label-colon opener" and (SAFE_LABEL.match(frag) or "`" in frag or "{" in frag or len(frag.split()) > 7):
                continue
            out.append((cat, frag, "state it plainly; drop the staged label"))
    return out


def tics(text):
    """[(category, matched words, note)] for prose tics in text; quoted passages someone else wrote are skipped."""
    if not (text or "").strip():
        return []
    long = len(re.findall(r"\S+", text)) >= 80
    hits = _lint.scan_lines(text) + (_lint.scan_density(text) if long else [])
    return [(h["category"], h.get("match", ""), h.get("note", "")) for h in hits if long or h["category"] not in LONG_ONLY] + lead_ins(text)


def summary(text, limit=3):
    found = tics(text)
    return "; ".join(f"\"{m[:40]}\" ({c})" for c, m, _ in found[:limit]) + (f" and {len(found) - limit} more" if len(found) > limit else "")
