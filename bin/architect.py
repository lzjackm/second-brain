#!/usr/bin/env python3
"""Solutions Architect: build prompts and merge the answer with its skeptical review.

Usage: architect.py prompt <id> <out.md>            the answer prompt for the latest turn
       architect.py verify-prompt <id> <log> <out.md> the reviewer's prompt, from the answer run's log
       architect.py apply <id> <answer-log> <verify-log>
A question lives in architect/<id>.json; each follow-up is a new turn with its own answer and review.
"""
import collections
import json
import os
import re
import tempfile
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).resolve().parent))
import checks  # noqa: E402
from identity import CFG  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "architect"
ET = ZoneInfo("America/New_York")


def now():
    return datetime.now(ET).isoformat(timespec="seconds")


def load(i):
    return json.loads((DIR / f"{i}.json").read_text())


def save(q):
    q["updated"] = now()
    write_json(DIR / f"{q['id']}.json", q)


def write_json(path, data):
    # Progress polling and the live lane can read while we publish a draft or findings.
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def last_json(text):
    for b in reversed(re.findall(r"```json\s*(\{.*?\})\s*```", text or "", flags=re.S)):
        try:
            return json.loads(b)
        except json.JSONDecodeError:
            continue
    return None


def revision_chain(q, turn):
    """Original client turn through successive edits, including this turn."""
    chain = [turn]
    limit = len(q["turns"])
    while turn.get("kind") == "revise":
        index = turn.get("revises")
        if type(index) is not int or not 0 <= index < limit:
            raise ValueError("invalid revision chain")
        limit = index
        turn = q["turns"][index]
        chain.append(turn)
    return list(reversed(chain))


def client_q(q, turn):
    return revision_chain(q, turn)[0]["question"]



def live_read_note():
    """How runs look up live state (bin/live_read.py), from the private config: networks and read methods, never the key."""
    import live_read
    cfg = live_read.config()
    if not cfg:
        return ""
    nets = ", ".join(cfg.get("endpoints") or {})
    methods = ", ".join(m for ms in (cfg.get("routes") or {}).values() for m in ms)
    return (f"- **Live state ({cfg.get('name') or 'the API'}).** When the message names an address, ID, order or transaction, look "
            f"it up instead of telling the client how to: `bin/live_read.sh <network> <method> name=value` (networks: {nets}; "
            f"default {cfg.get('default') or 'the first'}; use the network the client names). Read methods: {methods}. A live "
            "result is primary evidence of that account's state now: quote it with the network and time. Check the network "
            "before concluding anything: a record missing on testnet says nothing about mainnet.")


LENGTH_MEDIAN = [None]
OVER = 1.5   # alone, length sends an answer back only this far over target: the owner writes long when content needs it
# (Dec 2: at 1.15, 5 of his 8 sent answers would have tripped). Any send-back also carries the target (length_note).


def prose_words(text):
    """Words a reader reads: code blocks, inline code and command lines don't count (a curl line isn't verbosity)."""
    t = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    t = re.sub(r"`[^`]*`", " ", t)
    t = "\n".join(ln for ln in t.splitlines() if not re.match(r"\s*(curl|\$|\{|\[|wget|npm|pip)\b", ln))
    return len(t.split())


def length_note(q, turn, text):
    """The cut-to target, added to any send-back while the answer is over target at all."""
    if LENGTH_MEDIAN[0] is None:
        length_budget()
    m = LENGTH_MEDIAN[0]
    if not m:
        return None
    n = max(1, len(numbers(client_q(q, turn))))
    target, words = m * n, prose_words(text)
    return None if words <= target else (f"Cut to about {target} words (now {words}). Keep every answer, number and needed step; "
                                         "drop explanation the client didn't ask for, the confirmation step, and alternatives.")


def too_long(q, turn, text):
    """'Cut to about N words' when the answer runs OVER past the owner's sent median per client question, else None."""
    if LENGTH_MEDIAN[0] is None:
        length_budget()
    m = LENGTH_MEDIAN[0]
    if not m:
        return None
    n = max(1, len(numbers(client_q(q, turn))))
    target, words = m * n, prose_words(text)
    if words <= target * OVER:
        return None
    return (f"Cut to about {target} words (now {words}; the answers the owner sends run about {m} per question). "
            "Keep every answer, number and needed step; drop explanation the client didn't ask for, the confirmation step, and alternatives.")


def length_budget():
    """Words per client question in the answers the owner actually sent (What I sent), as a target for the writer and
    the reviewer (Nov 29: drafts ran about twice the length of what was sent). Empty until there are 3 sent answers."""
    import statistics
    per = []
    for f in DIR.glob("*.json"):
        try:
            q = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for t in q.get("turns") or []:
            if (t.get("sent") or {}).get("text"):
                n = max(1, len(numbers(client_q(q, t))))
                per.append(len(t["sent"]["text"].split()) / n)
    if len(per) < 3:
        return ""
    m = int(statistics.median(per))
    LENGTH_MEDIAN[0] = m
    return (f"**Length:** the answers the owner actually sent run about {m} words per client question (median of {len(per)}); "
            f"a single-fact question is often one line. Aim at or under that; a draft well over it is carrying what wasn't asked (V16).")


def sa_fill(tpl):
    """The Solutions Architect's sources come from modules.architect in config/brain.json."""
    m = (CFG.get("modules") or {}).get("architect") or {}
    auth = m.get("authority") or [f"`{s['dest']}/`" for s in m.get("sources") or []]
    n = len(auth)
    gh = m.get("github") or []
    cf = m.get("conflicts_file")
    if "{{LIVE_READ}}" in tpl:
        tpl = tpl.replace("{{LIVE_READ}}", live_read_note())
    if "{{LENGTH_BUDGET}}" in tpl:
        tpl = tpl.replace("{{LENGTH_BUDGET}}", length_budget())
    return (tpl.replace("{{SA_SOURCES}}", "\n".join(f"{i}. {a}" for i, a in enumerate(auth, 1)))
            .replace("{{SA_NEXT}}", str(n + 1)).replace("{{SA_NEXT1}}", str(n + 2)).replace("{{SA_NEXT2}}", str(n + 3))
            .replace("{{SA_GITHUB}}", (" (" + ", ".join(f"`gh pr list -R {r} --search \"<terms>\" --state all`" for r in gh) + ", `gh issue list`)") if gh else "")
            .replace("{{SA_NOTES}}", "\n".join(f"- {x}" for x in m.get("notes") or []))
            .replace("{{SA_CONFLICTS}}", f"   - Is the topic listed in `{cf}` as a conflict?\n" if cf else ""))


STOP = set("the a an and or of to in on for with from at by is are be been was were it its this that these those as not no "
           "yes we you your our their they them can will would should could may might has have had do does did than then "
           "there here when what which who how all any each per via into over under about".split())


def _words(t):
    ws = (w.strip(".,;:'") for w in re.findall(r"[a-z0-9][a-z0-9.$%,'-]*", (t or "").lower()))
    return {w for w in ws if w and w not in STOP and (len(w) > 3 or re.search(r"\d", w))}


UNSURE = re.compile(r"\b(isn't|is not|aren't|not) (?:yet )?(?:decided|set|published|confirmed|known|in the (?:docs|specs?))|"
                    r"\bno (?:set|fixed|published|confirmed)\b|\bundecided\b|\bnot yet\b|\bunknown\b|\bunclear\b|\bTBD\b", re.I)


SECONDARY = re.compile(r"slack\.com|docs\.google\.com|drive\.google|#[\w-]+|\bslack\b|\bthread\b|\bDM\b|ledger|"
                       r"DECISIONS\.md|OPEN-ITEMS|ACTIONS\.md|\bD\d{2,4}\b|\bG\d{2,3}\b|meeting notes|gemini", re.I)


def secondary_only(c):
    """Every source is Slack, Drive or a ledger: secondary under the owner's source order (code, ADRs, specs and the
    published docs are primary)."""
    srcs = c.get("sources") or []
    return bool(srcs) and all(isinstance(x, dict) and SECONDARY.search(f"{x.get('label', '')} {checks.source_ref(x)}") for x in srcs)


def sourced(c):
    sources = c.get("sources") or []
    return bool(sources) and all(isinstance(s, dict) and isinstance(s.get("ref"), str) and s["ref"].strip()
                                 for s in sources) and not c.get("missing_findings")


def claim_level(c):
    """high: confirmed against code, an ADR, a spec or the published docs. medium: confirmed, but only in Slack, Drive
    or a ledger. low: refuted, unsupported, or never checked."""
    o = c.get("outcome")
    if o not in ("confirmed", "revised") or not sourced(c):
        return "low"
    return "medium" if secondary_only(c) else "high"


FIGURE = re.compile(r"(?<!\w)[+-]?\d+(?:[.,]\d+)*%?(?!\w)")


def segments(final):
    """The shareable answer split into sentences, each with the confidence of the claims it rests on (Nov 24: the owner
    couldn't tell which parts of an answer were solid and which to check). Uses the writer's `spans` when given (exact
    sentence -> claim ids); otherwise matches each claim to the sentence sharing the most numbers and distinctive words.
    A sentence no claim backs stays unmarked unless it states a number or date, which then needs a check."""
    ans = final.get("shareable_answer") or ""
    claims = [c for c in final.get("claims") or [] if c.get("shareable") is not False]
    cuts = sorted({0, len(ans), *(m.end() for m in re.finditer(r"[.!?](?=\s)|\n", ans))})
    parts = []
    for piece in (ans[a:b] for a, b in zip(cuts, cuts[1:]) if ans[a:b]):
        if parts and re.fullmatch(r"\s*(?:[A-Za-z]?\d+(?:\s*(?:/|-|and)\s*[A-Za-z]?\d+)*[.)]|[•*-])", parts[-1]):
            parts[-1] += piece             # "1.", "A4." or "3/4." starts the sentence after it, not a sentence of its own
        else:
            parts.append(piece)
    if "".join(parts) != ans:            # never let the split change the text the owner copies
        return [{"text": ans}]
    rank = {"low": 0, "medium": 1, "high": 2}
    hits = {i: [] for i in range(len(parts))}
    for sp in final.get("spans") or []:
        t = (sp.get("text") or "").strip()
        for i, p in enumerate(parts):
            if t and (t == p.strip() or t == LABEL.sub("", p).strip() or (p.strip() and p.strip() in t)):
                hits[i] += [c for c in claims if c.get("id") in (sp.get("claims") or [])]
    if not final.get("spans") and not final.get("review_gaps"):
        for c in claims:
            cw = _words(c.get("text"))
            nums = set(re.findall(r"\d[\d.,]*", c.get("text") or ""))
            best, score = None, 0.0
            for i, p in enumerate(parts):
                pw = _words(p)
                if not pw or not cw:
                    continue
                sc = len(cw & pw) / len(cw) + 0.5 * len(nums & set(re.findall(r"\d[\d.,]*", p)))
                if sc > score:
                    best, score = i, sc
            if best is not None and score >= 0.34:
                hits[best].append(c)
    partly = partly_marks(final, parts)
    out = []
    for i, p in enumerate(parts):
        if i in partly:
            out.append({"text": p, "level": "low", "q": partly[i]["where"], "why": partly[i]["why"]})
            continue
        cs = hits[i]
        if not p.strip():
            out.append({"text": p}); continue
        if cs:
            worst = min(cs, key=lambda c: rank[claim_level(c)])
            lv = claim_level(worst)
            src = next((s for s in worst.get("sources") or [] if isinstance(s, dict)), {})
            why = {"low": worst.get("review") or ("Not checked against a source" if worst.get("outcome") is None else "No source backs this"),
                   "medium": "Only in " + (src.get("label") or "Slack or Drive"),
                   "high": "Confirmed in " + (src.get("label") or "a primary source")}[lv]
            # A rewrite can change a number while still pointing to the original claim.
            figures = set(FIGURE.findall(LABEL.sub("", p)))
            evidence = " ".join(str(c.get("text") or "") for c in cs)
            if figures and evidence.strip() and figures - set(FIGURE.findall(evidence)):
                out.append({"text": p, "level": "low", "why": "Number missing from linked claims", "gap": True})
                continue
            out.append({"text": p, "level": lv, "why": why[:220], "ref": src.get("ref"), "claims": [c.get("id") for c in cs]})
        elif (final.get("spans") or final.get("review_gaps")) and not verdict(p) and re.search(r"\d|\b(will|is|are|has|planned|live|supports?)\b", LABEL.sub("", p), re.I):
            out.append({"text": p, "level": "low", "why": "The writer cited no source for this", "gap": True})
        else:
            out.append({"text": p})
    return out


def verdict(p):
    """A short lead-in ("1. Main account: Yes." / "Yes, that's right.") answers with the sourced sentences after it; it
    needs no source of its own (Dec 1: these were flagged "The writer cited no source" on an all-confirmed answer)."""
    t = re.sub(r"^\s*[A-Za-z]?\d+[.:)]\s*", "", p).strip()
    t = re.sub(r"^[^.:]{1,40}:\s*", "", t)   # "Main account: "
    return bool(re.match(r"^(yes|no|not yet|correct|right|that's right|it depends)\b[^.]{0,30}\.?$", t, re.I))


LABEL = re.compile(r"^\s*([A-Za-z]?\d+(?:\s*(?:/|-|and)\s*[A-Za-z]?\d+)*)\s*[.:)]")


def partly_marks(final, parts):
    """For each client question answered only partly (or not at all): the sentence of its block that addresses it,
    with what is missing (Nov 24: "where's the piece it's unsure about? I want that highlighted in the text"). Uses
    the writer's `span` and `missing` when given; otherwise finds the question's block by its label (A1, B2, 3) and the
    sentence there that shares the most words with the matching gap and the question."""
    gaps = final.get("gaps") or []
    labels = {}
    for i, p in enumerate(parts):
        m = LABEL.match(p)
        if m:
            for lab in re.split(r"\s*(?:/|-|and)\s*", m.group(1)):
                labels.setdefault(lab.lower(), i)
    starts = sorted(set(labels.values()))
    marks = {}
    for q in final.get("questions") or []:
        if q.get("answered") not in ("partly", "no"):
            continue
        where = str(q.get("where") or "").strip().rstrip(".:)")
        qw = _words(q.get("q"))
        gap = q.get("missing") or max(gaps, key=lambda g: len(_words(g) & qw), default="")
        if gap and not q.get("missing") and len(_words(gap) & qw) < 2:
            gap = ""
        i0 = labels.get(where.lower())
        block = range(i0, next((s for s in starts if s > i0), len(parts))) if i0 is not None else range(len(parts))
        target = None
        if q.get("span"):
            target = next((i for i in block if q["span"].strip() and q["span"].strip() in parts[i]), None)
        if target is None:
            gw = _words(gap)   # the gap's words count double; a sentence that states the uncertainty is the likely one
            scored = [(2 * len(_words(parts[i]) & gw) + len(_words(parts[i]) & qw) + (3 if UNSURE.search(parts[i]) else 0), i)
                      for i in block if parts[i].strip()]
            unsure = [(sc, i) for sc, i in scored if UNSURE.search(parts[i]) and _words(parts[i]) & (gw | qw)]
            pick = max(unsure or scored, default=(0, None))   # a sentence saying what isn't settled beats word overlap
            target = pick[1] if pick[0] else (i0 if i0 is not None else None)
        if target is None or target in marks:
            continue
        what = gap or "the sources don't settle all of this question"
        marks[target] = {"where": where, "why": f"{where + ': ' if where else ''}{'not answered' if q.get('answered') == 'no' else 'partly answered'}. "
                                                  f"Missing: {what[0].lower() + what[1:] if what else what}"[:240]}
    return marks


def counts(final):
    """What the header shows, from the same rules as the badge: claims to check (low), claims resting only on Slack,
    Drive or the ledger (medium), and client questions only partly answered. Counted from claims, not just marked
    sentences, so a weak claim no sentence matched is never hidden."""
    claims = [c for c in final.get("claims") or [] if c.get("shareable") is not False]
    lv = collections.Counter(claim_level(c) for c in claims)
    # One entry per client question number: the reviewer sometimes splits one numbered question into its sub-points
    # (Dec 1: "Q2 partly answered" three times for a single question 2).
    partly, seen = [], {}
    for q in final.get("questions") or []:
        if q.get("answered") not in ("partly", "no"):
            continue
        where = str(q.get("where") or "").strip()[:12]
        if where and where in seen:
            seen[where].setdefault("parts", []).append(q.get("q", ""))
            if q.get("answered") == "no":
                seen[where]["answered"] = "no"
            continue
        e = {"where": where, "q": q.get("q", ""), "answered": q.get("answered")}
        partly.append(e)
        if where:
            seen[where] = e
    return {"low": lv["low"], "medium": lv["medium"], "partly": len(partly), "partly_list": partly[:8]}


# ---------- which check changed what (Nov 27) ----------
# The reviewer returns `edits` tagged with the check behind each one. Code splits the draft and the final answer into
# sentences, pairs what changed, and attributes each change to a tag (or to a revised claim, a leak, a missing question).
# When the owner pastes what they sent, each verify edit is marked kept or changed by them. check_stats() rolls it up
# for Performance: which checks change answers, and which of their changes the owner keeps.
CHECKS = ("claim", "completeness", "brevity", "voice", "leak", "authority")


def sentences(text):
    out = []
    for line in (text or "").splitlines():
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"(])", line.strip()):
            if part.strip():
                out.append(part.strip())
    return out


def _sim(a, b):
    import difflib
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 0.9 if min(len(a), len(b)) >= 12 else 0.5
    return difflib.SequenceMatcher(None, a, b).ratio()


def hunks(a_text, b_text):
    """[(before sentences, after sentences)] for each changed run between two texts."""
    import difflib
    a, b = sentences(a_text), sentences(b_text)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [(a[i1:i2], b[j1:j2]) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"]


def edit_log(draft, final_text, ver, claims):
    """Each change from the draft to the final answer, with the check that made it."""
    ver = ver or {}
    tags = [e for e in ver.get("edits") or [] if isinstance(e, dict)]
    tags += [{"check": "claim", "ref": c.get("id"), "before": c.get("original_text"), "after": c.get("text")}
             for c in claims or [] if c.get("outcome") == "revised" and c.get("original_text")]
    tags += [{"check": "leak", "ref": l, "before": l, "after": ""} for l in ver.get("leaks") or [] if isinstance(l, str)]
    out = []
    for before, after in hunks(draft, final_text):
        b, a = " ".join(before), " ".join(after)
        # One changed run can hold several edits (a claim fix next to a leak cut): credit every tag that matches a
        # sentence in it, each with its own words.
        hit = []
        for t in tags:
            sc = max([_sim(t.get("before"), x) for x in before] + [_sim(t.get("after"), x) for x in after] + [0])
            if sc >= 0.5 and t not in hit:
                hit.append(t)
        if hit:
            for t in hit:
                check = t.get("check") if t.get("check") in CHECKS else "other"
                out.append({"check": check, "ref": str(t.get("ref") or "")[:80], "before": (t.get("before") or "")[:400] if t.get("before") else "",
                            "after": (t.get("after") or "")[:400] if t.get("after") else ""})
            continue
        if not b and a and ver.get("missing_questions"):
            out.append({"check": "completeness", "ref": "", "before": b, "after": a})
        else:
            out.append({"check": "untagged", "ref": "", "before": b, "after": a})
    return out


def owner_marks(log, final_text, sent_text):
    """Per verify edit: did the owner's sent version keep it? Plus how many of the owner's own changes touched no edit."""
    sent = sentences(sent_text)
    marks = []
    for e in log:
        if e["after"]:
            kept = max((_sim(e["after"], s) for s in sent), default=0) >= 0.8
        else:   # a cut: kept unless the owner put it back
            kept = max((_sim(e["before"], s) for s in sent), default=0) < 0.6
        marks.append("kept" if kept else "changed")
    touched = " ".join(e["after"] for e in log).lower()
    own = [h for h in hunks(final_text, sent_text) if not any(_sim(x, touched) >= 0.5 for x in h[0])]
    return marks, len(own)


def check_stats():
    """Per check, across every verified answer: answers it changed, edits, and (where the owner pasted what they sent)
    how many of its edits they kept."""
    import collections
    rows = collections.defaultdict(lambda: {"answers": 0, "edits": 0, "kept": 0, "changed": 0})
    total = {"answers": 0, "with_sent": 0, "owner_only": 0, "tagged_by_reviewer": 0}
    for f in sorted(DIR.glob("*.json")):
        try:
            q = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        for t in q.get("turns") or []:
            fin, ans = t.get("final") or {}, t.get("answer") or {}
            if not t.get("verify") or not fin:
                continue
            total["answers"] += 1
            total["tagged_by_reviewer"] += bool(t["verify"].get("edits"))
            log = fin.get("edit_log") or edit_log(ans.get("shareable_answer"), fin.get("shareable_answer"), t["verify"], fin.get("claims"))
            marks = [None] * len(log)
            if (t.get("sent") or {}).get("text"):
                total["with_sent"] += 1
                marks, own = owner_marks(log, fin.get("shareable_answer"), t["sent"]["text"])
                total["owner_only"] += own
            for check in {e["check"] for e in log}:
                rows[check]["answers"] += 1
            for e, m in zip(log, marks):
                r = rows[e["check"]]
                r["edits"] += 1
                if m:
                    r[m] += 1
    order = list(CHECKS) + ["other", "untagged"]
    return {"total": total, "checks": [{"check": k, **rows[k]} for k in order if k in rows]}



def confidence(final):
    """Confidence from the checker's results, not the model's self-rating (Nov 18: 10 of 14 answers said "medium" with no
    rule behind it). Returns (level, reasons): what keeps it from high, in a few words each.
    high: every claim the answer rests on confirmed against its source and backed by an ADR, spec or code; nothing
          refuted; sources agree; every client question answered.
    low:  a claim it rests on refuted or unsupported, or a client question unanswered.
    medium: the rest (a claim only in Slack, a partial answer, a claim left unchecked). A claim the checker corrected
            counts as confirmed (the answer now carries the corrected text), and logged source disagreements stay in the
            checks section: the answer already follows the higher-authority source."""
    claims = [c for c in final.get("claims") or [] if c.get("shareable") is not False]
    oc = collections.Counter(c.get("outcome") for c in claims)
    qs = final.get("questions") or []
    low, mid = [], []
    if oc["refuted"] or oc["unsupported"]:
        low.append(f"{oc['refuted'] + oc['unsupported']} claim{'s' if oc['refuted'] + oc['unsupported'] > 1 else ''} not backed by a source")
    if any(c.get("outcome") in ("confirmed", "revised") and not sourced(c) for c in claims):
        low.append("missing source references")
    if any(c.get("outcome") not in ("confirmed", "revised", "unsupported", "refuted", None, "unchecked") for c in claims):
        low.append("invalid review verdict")
    if final.get("review_gaps"):
        low.extend(final["review_gaps"])
    if final.get("incomplete_lanes"):
        mid.append("incomplete research: " + ", ".join(final["incomplete_lanes"]))
    if not qs or any(q.get("answered") not in ("yes", "partly", "no") for q in qs):
        mid.append("answer coverage not checked")
    unans = sum(1 for q in qs if q.get("answered") == "no")
    if unans:
        low.append(f"{unans} question{'s' if unans > 1 else ''} unanswered")
    if not final.get("verified"):
        mid.append("source check didn't finish: " + final["verify_failed"] if final.get("verify_failed") else "not checked by the reviewer")
    unchecked = oc[None] + oc["unchecked"]
    if unchecked and final.get("verified"):
        mid.append(f"{unchecked} claim{'s' if unchecked > 1 else ''} unchecked")
    if not final.get("unconfirmed") and any(secondary_only(c) for c in claims):
        mid.append("only secondary evidence for some facts")
    if final.get("unconfirmed"):
        n = len(final["unconfirmed"])
        mid.append(f"{n} claim{'s' if n > 1 else ''} only in Slack, Drive or the ledger")
    part = sum(1 for q in qs if q.get("answered") == "partly")
    if part:
        mid.append(f"{part} question{'s' if part > 1 else ''} partly answered")
    if not claims:
        mid.append("no sourced claims")
    return ("low", low + mid) if low else ("medium", mid) if mid else ("high", [])


def words(t):
    return len(re.findall(r"\S+", t or ""))


def numbers(text):
    """The question numbers a message uses: "1." or "1)" at the start of a line, and in an answer also "1 and 2.",
    "1/2." or "1-2." (one block answering several). "1;" and "1:" count when words follow (Nov 27: a client wrote "1;" and
    the answer's correct 1 to 6 looked misnumbered, costing an extra rewrite and review); "10:30" does not."""
    out = set()
    for m in re.finditer(r"(?m)^\s*(\d{1,2})(?:\s*(?:and|/|-|,|&)\s*(\d{1,2}))*\s*(?:[.)]|[;:](?=\s*[A-Za-z]))", text or ""):
        out |= {int(x) for x in re.findall(r"\d{1,2}", m.group(0))}
    return out


NEG = re.compile(r"\b(no date|has no date|with no date|no timeline|not (?:yet )?(?:published|announced|decided|set|confirmed)|"
                 r"(?:aren't|isn't|is not|are not) (?:yet )?(?:published|announced|decided|set|confirmed)|unconfirmed|not yet on)\b", re.I)


def slack_searched(q, turn):
    """Whether this answer's run (or the run it revises) searched Slack."""
    base = q["turns"][turn["revises"]] if turn.get("kind") == "revise" else turn
    logs = ((base.get("final") or base.get("answer") or {}).get("searched") or []) + ((turn.get("answer") or {}).get("searched") or [])
    return any("slack" in str(x).lower() and "not searched" not in str(x).lower() for x in logs)


ROUTE_SKIP = set("the a an to of via from into and or with on for at by testnet mainnet planned live route flow".split())


def missing_routes(q, ans):
    """Live or planned routes the research lanes found that the answer never names (Nov 20: the lanes found two solver
    routes and an API route; the answer said "no direct route")."""
    low, out = (ans or "").lower(), []
    turn = (q.get("turns") or [{}])[-1]
    asked = (turn.get("question") or "").lower()
    for result in lane_data(q["id"], turn).values():
        routes = result.get("routes") or []
        for r in routes:
            if str(r.get("status", "")).startswith("not") or r.get("q") in (None, "", "0", 0):
                continue
            if not re.search(r"(?i)bridg|solver|\bapi\b|transfer|route|flow|token|withdraw|deposit|testnet|network", r.get("route", "")):
                continue   # a tip or how-to the lane listed as a route; only ways to move funds or connect are required
            names = [w for w in re.findall(r"\b(?:[A-Z][A-Za-z0-9]+|[A-Z]{2,})\b", r.get("route", ""))
                     if w.lower() not in ROUTE_SKIP and not re.search(rf"\b{re.escape(w.lower())}\b", asked)]
            if names and not any(re.search(rf"\b{re.escape(n.lower())}\b", low) for n in names):
                out.append(f"question {r.get('q')}: {r.get('route')} ({r.get('status')})")
    return out[:6]


def problems(q, turn, final):
    """What code checks before the owner reads an answer, as instructions for the one automatic pass."""
    ans, out = final.get("shareable_answer") or "", []
    want, got = numbers(client_q(q, turn)), numbers(ans)
    if want and (want - got or got - want):
        out.append(f"Number the answer with the client's own question numbers ({', '.join(map(str, sorted(want)))}), one block "
                   "per question, or \"1/2.\" when one block answers both; never renumber by topic.")
    neg = sorted({m.group(0) for m in NEG.finditer(ans)})
    if neg and not slack_searched(q, turn):
        out.append(f"The answer says {', '.join(repr(x) for x in neg)} but Slack was not searched. Search Slack (several "
                   "phrasings, the last 30 days) and the ledger for each before keeping it: dates and plans usually live there. "
                   "Add what you find, with its source, and log the searches in `searched`.")
    return out


def with_images(tpl, q, turn):
    return tpl + images_block(q, turn)


def images_block(q, turn):
    """Images pasted with the client's message (and with a change request): part of the question, opened with Read."""
    imgs = list(dict.fromkeys(n for t in revision_chain(q, turn) for n in t.get("images") or []))
    imgs = [n for n in imgs if re.fullmatch(r"[a-f0-9]{16}\.(png|jpg|gif|webp)", n) and (ROOT / "architect" / "images" / n).is_file()]
    if not imgs:
        return ""
    return ("\n\n## Images sent with the question\n\nOpen each with Read before answering; they are part of what was asked "
            "(screenshots of errors, UI, docs or data). Quote what they show when an answer depends on it.\n"
            + "\n".join(f"- `architect/images/{n}`" for n in imgs) + "\n")


def earlier_answers(q):
    """Keep unsent drafts distinct from the text the client has seen, in every lane."""
    return [f"Q: {client_q(q, t)}\n" + (f"What the owner sent the client: {t['sent']['text']}" if (t.get("sent") or {}).get("text")
            else f"Unsent draft (never refer back to it): {(t.get('final') or {}).get('shareable_answer', '')}")
            for t in q["turns"][:-1] if t.get("sent") or not t.get("auto_tighten")]


def prompt(i, out):
    q = load(i)
    turn = q["turns"][-1]
    if turn.get("kind") == "revise":
        base = q["turns"][turn["revises"]].get("final") or {}
        tpl = (ROOT / "prompts" / "architect-revise.md").read_text()
        sys.path.insert(0, str(ROOT / "bin"))
        import knowledge  # noqa: E402
        know = "".join(f"\n\n## The owner's positions: {f.relative_to(ROOT)}\n" + re.sub(r"^---.*?---\n", "", f.read_text(), flags=re.S).strip()
                       for f, _ in knowledge.match(client_q(q, turn) + " " + turn["question"]))
        Path(out).write_text(with_images(tpl, q, turn).replace("{{NOW}}", now()).replace("{{DATE}}", now()[:10]).replace("{{QUESTION}}", client_q(q, turn))
                             .replace("{{ANSWER}}", json.dumps({k: base.get(k) for k in ("shareable_answer", "internal_notes", "claims", "questions", "conflicts", "gaps")}, indent=1, ensure_ascii=False))
                             .replace("{{FEEDBACK}}", turn["question"]) + know)
        return
    earlier = earlier_answers(q)
    ctx = (f"Client or context: {q['context']}\n" if q.get("context") else "")
    if earlier:
        ctx += "\nEarlier in this thread (this is a follow-up):\n" + "\n\n".join(earlier) + "\n"
    sys.path.insert(0, str(ROOT / "bin"))
    import knowledge  # noqa: E402
    know = "".join(f"\n\n## The owner's positions: {f.relative_to(ROOT)}\n" + re.sub(r"^---.*?---\n", "", f.read_text(), flags=re.S).strip()
                   for f, _ in knowledge.match(turn["question"] + " " + q.get("context", "")))
    if know:
        ctx += "\nThe owner's positions on this topic (internal; never quote them to the client, but never contradict them):" + know + "\n"
    raw = (ROOT / "prompts" / "architect.md").read_text()
    exhaustive = turn.get("depth") == "exhaustive"
    if exhaustive:
        # Only the lanes can search. The writer has Read for voice, images and rules.
        raw = re.sub(r"(?s)## How hard to search.*?(?=## Rules)", "Use the supplied research. Mark missing evidence in gaps.\n\n", raw)
    tpl = sa_fill(raw)
    ctx += sent_examples(i)
    Path(out).write_text(with_images(tpl, q, turn).replace("{{NOW}}", now()).replace("{{DEPTH}}", turn["depth"])
                         .replace("{{QUESTION}}", turn["question"]).replace("{{CONTEXT}}", ctx) + (lanes_block(i, turn) if exhaustive else ""))


PREFIX = {"docs": "d", "docs1": "d", "docs2": "e", "live": "s", "live1": "s", "live2": "t"}


def lane_file(i, lane):
    return ROOT / "state" / f"sa-lane-{lane}-{i}.json"


def lanes_for(i):
    return lane_plan(load(i)["turns"][-1]["question"])


def lane_plan(msg):
    """Split three or more numbered questions across pairs of parallel docs and live lanes."""
    import sa_search
    # Every question the client numbered must be in a lane (Nov 27: "1;" went unparsed and question 1 was never
    # researched). The splitter and the number reader must agree; when they don't, both lanes take everything.
    nums = sorted(numbers(msg))
    if len(nums) < 3 or set(sa_search.split_questions(msg)) != set(nums):
        return [("docs", ""), ("live", "")]
    half = (len(nums) + 1) // 2
    a, b = ",".join(map(str, nums[:half])), ",".join(map(str, nums[half:]))
    return [("docs1", a), ("docs2", b), ("live1", a), ("live2", b)]


def lane_prompt(i, lane, out, digest=None, qs=""):
    """A research lane's brief (Nov 20): only the question, its own sources and the findings format. No voice, length or
    answer rules: the writer gets those. The docs lane starts from code's search digest; the live lane reads the docs
    lane's findings near the end, so what one learns reaches the other."""
    q = load(i)
    turn = q["turns"][-1]
    m = (CFG.get("modules") or {}).get("architect") or {}
    gh = m.get("github") or []
    if lane.startswith("docs"):
        auth = m.get("authority") or [f"`{x['dest']}/`" for x in m.get("sources") or []]
        src = ("Snapshots under `state/snapshots/sa/` (read `state/snapshots/sa/MANIFEST.md` first), by authority:\n"
               + "\n".join(f"{n}. {a}" for n, a in enumerate(auth, 1))
               + "\n- Other local repos in the search folders you were given."
               + "\n- Secondary: the Drive sheets and docs read ahead into `state/snapshots/drive/` (see its `MANIFEST.md`): the "
                 "partner tracker and the API key sheet's partner columns name live partners, solvers and routes (Nov 27: a "
                 "route question missed a solver listed there)."
               + ("\n- GitHub PRs and issues: " + ", ".join(f"`gh pr list -R {r} --search \"<terms>\" --state all`, `gh issue list -R {r} --search \"<terms>\"`" for r in gh) if gh else ""))
        dig = lane_digest(digest, qs)
        live = live_read_note()
        extra = ((f"- Your questions: {qs}. Another run searches the docs for the others; cover yours thoroughly and skip theirs.\n" if qs else "")
                 + (live + " Mark a live result `authority: primary`, `status: live`.\n" if live else "")
                 + "- Do not search Slack, Drive or other connected apps: the other run covers them.\n"
                 "- Code already searched every snapshot for your questions' terms, and the passages around each hit are below. "
                 "Work from them first: open a file only when a passage is cut short or you need what surrounds it, then search "
                 "only for what they miss (other phrasings, related terms).\n\n## Code's search results for your questions\n" + (dig or "(no hits)"))
    else:
        src = ("The connected apps: Slack (several phrasings per question, the last 60 days, the relevant channels, threads read in full; "
               "set `include_bots: true` on searches, because partner broadcasts such as launch-timeline updates are posted by a bot and "
               "Slack search leaves bot posts out by default), "
               "Drive meeting notes, and the issue tracker. Search Slack on every client question, even when you expect the docs to cover it.")
        focus = (f"- Your questions: {qs}. Another run searches Slack for the others; cover yours thoroughly and skip theirs.\n" if qs else "")
        twin = f"state/sa-lane-docs{lane[4:]}-{i}.json"   # live1 reads docs1: only the findings for its own questions
        extra = (focus + f"- Do not search the local snapshots or repos: the other run covers them.\n"
                 f"- After your first round, read `{twin}` if it exists (the docs run's findings so far for your questions). "
                 "Search Slack for the newest status of anything it marks undecided, undated or missing, and for any route it doesn't list.")
    ctx = f"Client or context: {q['context']}\n" if q.get("context") else ""
    earlier = earlier_answers(q)
    if earlier:   # a follow-up only makes sense with the thread it follows (Nov 20: lanes saw just the one-line follow-up)
        ctx += ("\nThis is a follow-up. The question above is the newest message; research it in light of the thread so far:\n\n"
                + "\n\n".join(earlier) + "\n")
    tpl = sa_fill((ROOT / "prompts" / "architect-lane.md").read_text())
    if lane.startswith("docs") and turn.get("images"):
        tpl += images_block(q, turn) + "\nUse exact error codes and field names locally. Keep private screenshot content out of external searches.\n"
    Path(out).write_text(tpl.replace("{{LANE_SOURCES}}", src).replace("{{LANE_EXTRA}}", extra).replace("{{NOW}}", now())
                         .replace("{{QUESTION}}", lane_question(turn["question"], qs)).replace("{{CONTEXT}}", ctx))


def lane_question(text, qs):
    """Only the lane's own numbered questions (Nov 27): the rest of the client's message isn't its work."""
    import sa_search
    want = [int(x) for x in str(qs or "").split(",") if x.strip().isdigit()]
    parts = sa_search.split_questions(text)
    if not want or not parts:
        return text
    if not set(want) <= parts.keys():
        return text
    preamble = text.partition(next(iter(parts.values())))[0].strip()
    mine = ([preamble] if preamble else []) + [parts[n] for n in want]
    others = sorted(set(parts) - set(want))
    return "\n\n".join(mine) + (f"\n\n(The client asked {len(parts)} questions; another run covers {', '.join(map(str, others))}.)" if others else "")


def lane_digest(base, qs):
    """The code search results for the lane's questions only: the per-question digests sa_search.py wrote."""
    if not base:
        return ""
    b = Path(base)
    want = [int(x) for x in str(qs or "").split(",") if x.strip().isdigit()]
    files = [b.with_name(f"{b.stem}-q{n}.md") for n in want] if want else sorted(b.parent.glob(b.stem + "-q*.md"))
    parts = [f"#### Question {f.stem.rsplit('-q', 1)[-1]}\n{body}" for f in files if f.exists() and (body := f.read_text()).strip()]
    if parts:
        return "\n\n".join(parts)
    return b.read_text() if b.exists() else ""


def draft(i, log):
    """The writer's answer, shown while verify checks it (Nov 20: you can read at about 5 minutes instead of 9)."""
    q = load(i)
    ans = last_json(Path(log).read_text() if log and Path(log).exists() else "")
    if ans and ans.get("shareable_answer"):
        q["turns"][-1]["draft"] = ans["shareable_answer"]
        save(q)


def norm(t):
    return re.sub(r"[\s`*_\\|]+", " ", (t or "").lower()).strip()


def source_text(ref):
    """The local file a citation points to (snapshot or repo path), or None for links and missing files."""
    path = re.split(r"[#:]", (ref or "").strip(), maxsplit=1)[0].strip()
    if not path or re.match(r"https?:|www\.", path):
        return None
    for base in (ROOT / "state" / "snapshots" / "sa", ROOT, Path.home()):
        f = (base / path.lstrip("~/")) if not path.startswith("/") else Path(path)
        if f.is_file():
            try:
                return f.read_text(errors="ignore")
            except OSError:
                return None
    return None


def quoted(quote, text):
    """Every piece of the quote (split at "..." where words were skipped) appears in the text."""
    parts = [norm(x) for x in re.split(r"\.\.\.|…", quote) if norm(x)]
    if not parts or max(map(len, parts)) < 12:
        return False
    start = 0
    for part in parts:
        at = text.find(part, start)
        if at < 0:
            return False
        start = at + len(part)
    return True


def code_confirmed(claims):
    """Match local quotes in order. The reviewer still checks what they mean."""
    out = []
    for c in claims or []:
        if not isinstance(c, dict) or not sourced(c) or not isinstance(c.get("id"), str):
            continue
        srcs = c["sources"]
        if all(isinstance(s.get("quote"), str) and s["quote"] and (t := source_text(s["ref"])) and quoted(s["quote"], norm(t)) for s in srcs):
            out.append(c.get("id"))
    return [x for x in out if x]


def lane_save(i, lane, log):
    """Keep a lane's findings for the other lane and the writer."""
    ans = last_json(Path(log).read_text() if log and Path(log).exists() else "")
    if not ans or not isinstance(ans.get("findings"), list) or not isinstance(ans.get("searched", []), list):
        ans = {"findings": [], "incomplete": True, "not_found": [f"the {lane} run returned nothing"]}
    for n, f in enumerate(ans.get("findings") or [], 1):   # the writer cites findings by id; code fills in the sources
        if isinstance(f, dict):
            f["id"] = f"{PREFIX.get(lane, 'x')}{n}"
    write_json(lane_file(i, lane), ans)


def lane_data(i, turn):
    """Use the same files for writing, verifying and applying one turn. Never borrow older research."""
    if turn and (turn.get("depth") != "exhaustive" or turn.get("kind") == "revise"):
        return {}
    start = turn.get("pending") or turn.get("ts")
    since = datetime.fromisoformat(start).timestamp() if start else 0
    data = {}
    for lane, _ in lane_plan(turn.get("question", "")):
        path = lane_file(i, lane)
        try:
            if path.stat().st_mtime >= since:
                data[lane] = json.loads(path.read_text())
                continue
        except (OSError, ValueError):
            pass
        data[lane] = {"incomplete": True, "not_found": ["No current research result"]}
    return data


def expand(i, ans, turn=None):
    """Claims the writer cited by finding id get those findings' sources and quotes, copied in code (Nov 20: the writer
    spent most of its 2.5 minutes copying quotes)."""
    if not ans:
        return ans
    data = lane_data(i, turn or {})
    if not data:
        return ans
    by = {x["id"]: x for result in data.values() for x in result.get("findings") or []
          if isinstance(x, dict) and isinstance(x.get("id"), str)}
    ans["incomplete_lanes"] = [lane for lane, result in data.items() if result.get("incomplete")]
    for c in ans.get("claims") or []:
        if not isinstance(c, dict):
            continue
        ids = c.get("findings") or []
        if ids:
            if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
                c["missing_findings"] = ["invalid finding ID"]
                continue
            sources = [by.get(x, {}).get("source") for x in ids]
            c["sources"] = [src for src in sources if isinstance(src, dict)]
            if len(c["sources"]) != len(ids):
                c["missing_findings"] = [x for x, src in zip(ids, sources) if not isinstance(src, dict)]
    ans["searched"] = [s for result in data.values() for s in result.get("searched") or []]
    return ans


def lanes_block(i, turn):
    """Give the writer compact findings and preserve every quote and source."""
    out = [f"### {lane} run\n```json\n{json.dumps(result, ensure_ascii=False, separators=(',', ':'))}\n```"
           for lane, result in lane_data(i, turn).items()]
    return ("\n\n## Research already done\nResearch ran in parallel: docs (snapshots, repos, GitHub) and live "
            "(Slack, Drive, the issue tracker). Write the answer from their findings. You have no search tools: if a client question "
            "can't be answered from the findings, say what is missing in `gaps`. Code, ADRs, specs and published docs are the source of "
            "truth: when a primary finding and a secondary one (Slack, Drive, ledgers) disagree about how something works today, answer with the primary one and put the "
            "other in `internal_notes` as a possible docs gap. Use secondary findings for plans, dates and what the docs don't cover. A doc describing today (testnet, private mainnet) doesn't overrule a newer team statement about a state the docs don't describe yet (public launch, the next upgrade): answer with that statement as a plan (\"not needed once public launches\"), never \"we'll confirm\".\n\n**Cite findings by id, don't copy them.** Each "
            "claim is `{\"id\": \"C1\", \"text\": \"...\", \"shareable\": true, \"findings\": [\"d3\", \"s2\"]}` with no `sources`: code copies "
            "each finding's source and quote in. Leave `searched` empty; code fills it.\n\n" + "\n\n".join(out))


def sent_examples(i, n=3):
    """The owner's most recent real replies (pasted with "What I sent"), next to the question they answered: the closest
    guide to how answers should read, used the next time before any rule is approved (Nov 20)."""
    got = []
    for f in sorted((ROOT / "architect").glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        if f.stem == i:
            continue
        try:
            q = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        for t in reversed(q.get("turns") or []):
            if t.get("sent"):   # a rewrite turn answers the same client message (client_q); Nov 29: these were skipped
                got.append((client_q(q, t)[:1500], t["sent"]["text"][:2500]))
                break
        if len(got) >= n:
            break
    if not got:
        return ""
    return ("\nAnswers the owner actually sent recently, after editing drafts like yours: match their length, structure and "
            "voice (never their facts, which may be out of date):\n\n" + "\n\n".join(f"Client asked:\n{a}\n\nOwner sent:\n{b}" for a, b in got) + "\n")


def verify_prompt(i, log, out):
    q = load(i)
    ans = expand(i, last_json(Path(log).read_text() if Path(log).exists() else ""), q["turns"][-1])
    if not ans:
        Path(out).write_text("")
        return
    tpl = sa_fill((ROOT / "prompts" / "architect-verify.md").read_text())
    turn = q["turns"][-1]
    if turn.get("kind") == "revise":
        tpl = tpl.replace("## Do this", "## The owner's instructions for this rewrite (authoritative)\n" + turn["question"] +
                          "\n\nHonor them in your final answer and never undo them, including length and format limits. If one conflicts with answering every client question, fit the answers inside his limit (combine points) rather than breaking it.\n\n## Do this", 1)
    done = code_confirmed(ans.get("claims"))
    if done:   # the quote is real; whether it supports the claim is still the skeptic's call (Dec 11 review)
        tpl = tpl.replace("## Do this", "## Quotes found by code\nThese claims' quotes appear word for word in the cited local files: "
                          f"{', '.join(done)}. You don't need to look the quotes up, but still check that each quote supports the "
                          "claim as stated: read the sentences around it for a qualifier, an exception or a newer source that "
                          "limits it. A real quote can back a wrong conclusion.\n\n## Do this", 1)
    import prose_lint  # noqa: E402  (declauding's linter)
    tics = prose_lint.summary(ans.get("shareable_answer") or "", 6)
    fixes = problems(q, {**turn, "answer": ans}, ans)
    if fixes:
        tpl = tpl.replace("## Do this", "## Address during review\n" + "\n".join(fixes) +
                          "\nRecord new searches in `searched`.\n\n## Do this", 1)
    if tics:   # fixed here, in the verify run, instead of in an extra pass afterwards (Nov 20: that pass added 4 minutes)
        tpl = tpl.replace("## Do this", f"## Also fix\nRewrite these AI-prose tics in the shareable answer as plain statements (S19): {tics}.\n\n## Do this", 1)
    Path(out).write_text(with_images(tpl, q, q["turns"][-1]).replace("{{NOW}}", now()).replace("{{QUESTION}}", client_q(q, q["turns"][-1]))
                         .replace("{{ANSWER}}", json.dumps(ans, separators=(",", ":"), ensure_ascii=False)))


def run_of(log):
    m = re.search(r"/([^/]+)\.log$", log or "")
    return m.group(1) if m else None


def review_claims(final, ver):
    """Only this review can confer a verdict. Never inherit the writer's outcome or silently pick a duplicate."""
    claims = final["claims"]
    claims.extend(dict(c) for c in ver.get("added_claims") or [] if isinstance(c, dict))
    ids = collections.Counter(c.get("id") for c in claims if isinstance(c.get("id"), str))
    by = collections.defaultdict(list)
    for v in ver.get("verdicts") or []:
        if isinstance(v, dict) and isinstance(v.get("id"), str):
            by[v["id"]].append(v)
    for c in claims:
        cid = c.get("id")
        c["outcome"], c["review"] = "unchecked", "Missing or ambiguous review verdict"
        if not isinstance(cid, str) or not cid.strip() or ids[cid] != 1 or len(by[cid]) != 1:
            continue
        v = by[cid][0]
        outcome = v.get("outcome")
        if outcome not in ("confirmed", "revised", "refuted", "unsupported"):
            continue
        if outcome == "revised":
            if not isinstance(v.get("revised_text"), str) or not v["revised_text"].strip():
                continue
            c["original_text"], c["text"] = c.get("text"), v["revised_text"]
        if v.get("sources") or outcome == "revised":
            replacement = v.get("sources") or []
            if not isinstance(replacement, list) or not all(isinstance(x, dict) for x in replacement):
                continue
            c["sources"] = replacement
            c.pop("missing_findings", None)
        if outcome in ("confirmed", "revised") and (not sourced(c) or not str(c.get("text") or "").strip() or
                any(s["ref"] != "feedback" and not str(s.get("quote") or "").strip() for s in c["sources"])):
            c["review"] = "Missing claim, source, quote or finding"
            continue
        c["outcome"], c["review"] = outcome, v.get("reason")
    unchecked = [c.get("id") or "?" for c in claims if c["outcome"] == "unchecked"]
    if unchecked:
        final["unverified_claims"] = unchecked
    final["verified"] = bool(claims) and not unchecked
    if set(by) - set(ids):
        final["verified"] = False
        final.setdefault("review_gaps", []).append("review refers to unknown evidence")


def check_spans(final, question=""):
    """A rewrite must cover the original questions and map its own facts to reviewed claims."""
    ids = {c["id"] for c in final["claims"] if c.get("shareable") is not False and isinstance(c.get("id"), str)}
    answer = final.get("shareable_answer") or ""
    expected = numbers(question)
    if expected and expected != numbers(answer):
        final.setdefault("review_gaps", []).append("numbered answers do not match the original request")
    valid = []
    for span in final.get("spans") or []:
        if not isinstance(span, dict) or not isinstance(span.get("text"), str):
            continue
        text = span["text"].strip()
        refs = span.get("claims")
        if text and text in answer and isinstance(refs, list) and refs and all(isinstance(x, str) and x in ids for x in refs):
            valid.append(span)
    if not valid or len(valid) != len(final.get("spans") or []):
        final.setdefault("review_gaps", []).append("missing or invalid source links in the final text")
    final["spans"] = valid
    if any(s.get("gap") for s in segments(final)):
        final.setdefault("review_gaps", []).append("some statements lack matching evidence")
    if final.get("review_gaps"):
        final["verified"] = False


def apply(i, alog, vlog):
    q = load(i)
    turn = q["turns"][-1]
    ans = expand(i, last_json(Path(alog).read_text() if alog and Path(alog).exists() else ""), turn)
    ver = last_json(Path(vlog).read_text() if vlog and Path(vlog).exists() else "")
    turn.pop("pending", None)
    if not ans:
        turn["error"] = (Path(alog).read_text()[-600:] if alog and Path(alog).exists() else "") or "The answer run returned nothing."
        save(q)
        return
    turn["answer"] = ans
    turn["made_by"] = {"run": run_of(alog), "job": "architect"}
    final = {"shareable_answer": ans.get("shareable_answer", ""), "confidence": ans.get("confidence"),
             "internal_notes": ans.get("internal_notes", ""), "conflicts": ans.get("conflicts") or [],
             "gaps": ans.get("gaps") or [], "client_questions": ans.get("client_questions") or [],
             "searched": ans.get("searched") or [], "claims": ans.get("claims") or [], "questions": ans.get("questions") or [], "verified": False,
             "changes": ans.get("changes") or [], "lesson": ans.get("lesson"), "spans": ans.get("spans") or []}
    final["incomplete_lanes"] = ans.get("incomplete_lanes") or []
    # Keep the original answer for edit attribution. A writer cannot verify its own claims.
    final["claims"] = [{k: v for k, v in c.items() if k not in ("outcome", "review", "quote_found")}
                       for c in final["claims"] if isinstance(c, dict)]
    if ver:
        turn["verify"] = ver
        turn["verified_by"] = {"run": run_of(vlog), "job": "architect-verify"}
        review_claims(final, ver)
        if isinstance(ver.get("searched"), list):
            final["searched"] = final["searched"] + ver["searched"]
        if ver.get("spans") or (ver.get("shareable_answer") and ver["shareable_answer"] != final["shareable_answer"]):
            final["spans"] = ver.get("spans") or []   # the reviewer rewrote it: the writer's spans no longer line up
        final["shareable_answer"] = ver.get("shareable_answer") or final["shareable_answer"]
        final["confidence"] = ver.get("confidence") or final["confidence"]
        final["conflicts"] += ver.get("new_conflicts") or []
        final["leaks"] = ver.get("leaks") or []
        final["missing_questions"] = ver.get("missing_questions") or []
        final["questions"] = ver.get("questions") or []  # only the reviewer assesses the final text
        final["voice_fixes"] = ver.get("voice_fixes") or []
        check_spans(final, client_q(q, turn))
        final["edit_log"] = edit_log(ans.get("shareable_answer", ""), final["shareable_answer"], ver, final["claims"])
    if not ver:   # say why nothing was checked, so it reads as a failed check and not as an unsourced answer
        err = Path(f"{vlog}.err").read_text().strip()[-160:] if vlog and Path(f"{vlog}.err").exists() else ""
        final["verify_failed"] = err or "the source check returned nothing"
    back = refers_back(q, final["shareable_answer"])
    if back:
        final["conflicts"] = final["conflicts"] + [back]
    final["unconfirmed"] = checks.architect_claims(final["claims"])  # K10
    final["model_confidence"] = final.get("confidence")
    final["confidence"], final["confidence_why"] = confidence(final)
    final["segments"] = segments(final)
    final["counts"] = counts(final)
    turn["final"] = final
    q["status"] = "done"
    import prose_lint  # noqa: E402  (declauding's linter)
    # Lint after verify too: its voice edits can add tics (Dec 2: it wrote "Or skip the code:").
    tics = prose_lint.summary(final.get("shareable_answer") or "", 6)
    fixes = problems(q, {**turn, "answer": final}, final)
    long = too_long(q, turn, final.get("shareable_answer") or "")
    if long:
        fixes = fixes + [long]
    elif (tics or fixes) and length_note(q, turn, final.get("shareable_answer") or ""):
        fixes = fixes + [length_note(q, turn, final.get("shareable_answer") or "")]
    final["code_flags"] = fixes
    # Routes the research found that the answer doesn't name: a note for the owner, not a rewrite (Nov 20: forcing them in
    # doubled the length and added a 4-minute pass). Shown under "Reasoning and checks".
    final["routes_not_named"] = missing_routes(q, final.get("shareable_answer"))
    # No word cap (Nov 20): length follows the question, and brevity is a writing rule (V10). Code sends an answer back
    # once only for what is wrong in it: numbering, an unchecked "no date", a route left out, AI-prose tics.
    if (tics or fixes) and not turn.get("auto_tighten"):
        q["turns"].append({"question": " ".join(fixes)
                           + (f" Also rewrite these AI-prose tics as plain statements (S19): {tics}." if tics else ""),
                           "kind": "revise", "revises": len(q["turns"]) - 1, "depth": turn.get("depth", "quick"), "ts": now(),
                           "pending": now(), "auto_tighten": True})
        q["status"] = "working"
        save(q)
        print("TIGHTEN")
        return
    save(q)



# ---------- message mode (Nov 27) ----------
# "Draft a message": a broadcast or update the owner sends (Pylon, Slack). One run, every search in one parallel round
# (the owner's DMs with the people named, the reference person's past messages, the ledger, docs and Slack for the
# facts), then the draft with each of the owner's notes accounted for. No lanes and no verify pass: code checks the
# links and the prose instead. Built from a hand-run that took about 3 minutes (a partner broadcast).
URL = re.compile(r"https?://[^\s<>|)\]\"'`*]+")


def message_prompt(i, out):
    q = load(i)
    turn = q["turns"][-1]
    ctx = f"Context: {q['context']}\n" if q.get("context") else ""
    earlier = [f"Ask: {t['question']}\nDraft: {(t.get('final') or {}).get('shareable_answer', '')}" for t in q["turns"][:-1]]
    if turn.get("kind") == "revise":
        ctx += "\nThis revises the draft below. Change what the owner asked; keep the rest:\n\n" + "\n\n".join(earlier[-1:]) + "\n"
    elif earlier:
        ctx += "\nEarlier in this thread:\n\n" + "\n\n".join(earlier) + "\n"
    tpl = (ROOT / "prompts" / "architect-message.md").read_text().replace("{{LIVE_READ}}", live_read_note())
    Path(out).write_text(tpl.replace("{{QUESTION}}", turn["question"]).replace("{{CONTEXT}}", ctx).replace("{{NOW}}", now()))


def message_checks(ans):
    """Code checks on a message draft: every link traced to where the run found it, no AI-prose tics or em dashes."""
    import prose_lint  # noqa: E402
    draft = ans.get("draft") or ""
    found = " ".join(json.dumps(x) for x in (ans.get("links") or []) + (ans.get("facts") or []))
    flags = []
    for u in sorted(set(URL.findall(draft))):
        if u.rstrip(".,") not in found:
            flags.append(f"Link not traced to a source the run read: {u}")
    if "\u2014" in draft:
        flags.append("Has an em dash")
    tics = prose_lint.summary(draft, 6)
    if tics:
        flags.append("Reads like AI: " + tics)
    return flags


def message_apply(i, alog):
    q = load(i)
    turn = q["turns"][-1]
    turn.pop("pending", None)
    ans = last_json(Path(alog).read_text() if alog and Path(alog).exists() else "")
    if not ans or not ans.get("draft"):
        turn["error"] = (Path(alog).read_text()[-600:] if alog and Path(alog).exists() else "") or "The draft run returned nothing."
        save(q)
        return
    turn["answer"] = ans
    turn["made_by"] = {"run": run_of(alog), "job": "architect"}
    turn["final"] = {"kind": "message", "shareable_answer": ans["draft"], "notes_applied": ans.get("notes_applied") or [],
                     "facts": ans.get("facts") or [], "links": ans.get("links") or [],
                     "check_before_sending": ans.get("check_before_sending") or [], "excluded": ans.get("excluded") or [],
                     "searched": ans.get("searched") or [], "code_flags": message_checks(ans), "claims": [], "verified": False}
    q["status"] = "done"
    save(q)

BACKREF = re.compile(r"[^.\n]*\b(I (posted|sent|said|shared|mentioned) (earlier|before|above)|as I mentioned|disregard|correction to|"
                     r"ignore (my|the) (earlier|previous))\b[^.\n]*[.\n]?", re.I)


def refers_back(q, text):
    """A sentence that refers back to an earlier reply when nothing in this thread was marked sent: the client never saw
    it (G12, Dec 1). Returns a note for the owner, or None."""
    m = BACKREF.search(text or "")
    if not m or any((t.get("sent") or {}).get("text") for t in q.get("turns") or []):
        return None
    return ("Refers back to an earlier reply (\"" + m.group(0).strip()[:120] + "\"), but nothing in this thread was marked as "
            "sent. If the client never saw it, cut that sentence.")


def has_result(log):
    """Exit 0 when a run log holds a JSON result (architect.sh retries a source check that returned nothing)."""
    sys.exit(0 if log and Path(log).exists() and last_json(Path(log).read_text()) else 1)


if __name__ == "__main__":
    cmd = sys.argv[1]
    {"prompt": lambda: prompt(*sys.argv[2:4]), "verify-prompt": lambda: verify_prompt(*sys.argv[2:5]),
     "message-prompt": lambda: message_prompt(*sys.argv[2:4]), "message-apply": lambda: message_apply(*sys.argv[2:4]),
     "apply": lambda: apply(*sys.argv[2:5]), "lane-prompt": lambda: lane_prompt(*sys.argv[2:7]),
     "lanes": lambda: print("\n".join(f"{n} {qs}" for n, qs in lanes_for(sys.argv[2]))),
     "lane-save": lambda: lane_save(*sys.argv[2:5]), "draft": lambda: draft(*sys.argv[2:4]),
     "has-result": lambda: has_result(sys.argv[2] if len(sys.argv) > 2 else "")}[cmd]()
