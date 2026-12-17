#!/usr/bin/env python3
"""Item checks: invariants every queue item must meet, enforced in code rather than trusted to a prompt.

Each check comes from a miss the owner flagged (docs/incidents.md names the incident). The app runs them on every
read (`/api/items` carries `checks`) and refuses to act on a step with a blocking failure unless the owner overrides.
`python3 bin/checks.py` lists failures across the queue; tests/test_checks.py pins each one to its incident.

Checks
- K1 proposal_as_fact (block): a ledger step records a decision as Locked without `grounds` quoting a real source,
  or its grounds are the brain's own unsent draft.
- K2 unread_reply (block): one of the owner's steps follows his work done elsewhere that nobody has read yet.
  (The app also holds the item in In progress; see compute_status.)
- K3 reconciled_blind (block): work done elsewhere marked reconciled with no link to what the owner actually did,
  and a later step builds on it as Locked.
- K4 no_why_owner (warn): an open the owner step on an item that does not say why it is his.
- K5 no_source (warn): no evidence at all.
- K6 assumed (warn): the owner's current step was drafted on assumptions (basis.assumed).
- K7 placeholder (warn): a send-ready draft still has a blank or placeholder ([names], <link>).
- K8 locked_on_target (warn): a Locked ledger row whose own text is a target, proposal or hedge.
- K9 channel_ask (warn): why_owner rests on a channel ask or on owning the area, with no direct ask to the owner.
- K10 docs_only_claim (warn, architect): a shareable claim about the product sourced only from Slack, Drive or the
  ledger, with no published doc, ADR, spec or code (`architect_claims`). A source the checker itself discounted ("only a schema example",
  "adds nothing") doesn't count as primary.
- K15 unconfirmed_as_set (warn): a send or ledger draft states as settled what its basis says is unconfirmed.
- K16 superseded_status (warn): a draft relays a status (live, confirmed, went through) that a later message in the same
  thread, already in its evidence, reverses.
- K18 brief (block): a high-stakes owner send that still fails bin/draft_gate.py after its automatic revision: what it
  read doesn't cover its class or the knowledge file's sources, chats weren't read back 7 days, or points lack the
  owner's sourced position without being left as [your call].
- K19 skipped_snapshot (warn): basis.not_read names a source or attachment that state/snapshots/drive/ already holds, or
  (skipped_local) the repo's process files, a PR's files, or product code/ADRs/specs/docs held in state/snapshots/sa/
- K20 hands_off (warn): an owner send step's draft mainly tags someone else to act (<@U...> can you ...): it may be theirs to answer
  (bin/source_snapshot.py): the run had it on disk and didn't read it.
- K21 echoed_figure (warn): a figure in a send draft that only the asker gave (it's in ask.said, in no brief point the
  owner holds). Dec 1: the draft confirmed the asker's own figure.
- K22 owning_doc_unread (warn): a send draft states a time or date while basis.not_read names the doc that owns it (a
  checklist, calendar, plan, schedule). Dec 2: a partner's launch time "corrected" from an unread checklist.
- K23 telegram_ask (warn): a step asks the owner to export Telegram, or lists Telegram under basis.not_read (P49).
- K24 copied_content (block): a send that forwards or relays content from another channel shows only a link instead of
  the copied text, or puts a private link (staging site, internal doc) in front of an external audience (G15). Dec 1:
  an announcement went into a partner thread unchecked.
- K17 adopts_recommendations (block): a draft giving direction point by point on someone else's list (a redline, legal
  or review comments) that didn't read the document under review, didn't read any chat with the people involved, or
  decides points its basis only assumes without leaving them as "[your call: ...]". Nov 25: a 16-point vendor contract reply took
  Legal's fix on 9 points the owner had already settled with the firm in Slack and on calls.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin")) if str(ROOT / "bin") not in sys.path else None
from identity import is_owner  # noqa: E402
import identity  # noqa: E402
import reply_gate  # noqa: E402
import draft_gate  # noqa: E402
import prose_lint  # noqa: E402  (declauding's linter: AI prose tics, S19)  (config/brain.json)
PENDING = {"todo", "queued", "failed"}
SLANG = re.compile(r"\b(gm|gmgm|gn|pls|plz|lmk|ty|tysm|np|imo|ngl|btw|tbh|lol|ser|wagmi|fyi)\b|!{2,}|\b\d{1,2}(st|nd|rd|th)\b", re.I)


def external_copy(step):
    """Text in a draft that reaches people outside the company: the whole draft when `execute.audience` is external,
    else any quoted block of 60+ characters (copy written for someone to forward)."""
    draft = step.get("draft") or ""
    if (step.get("execute") or {}).get("audience") == "external":
        return [draft]
    return [m for m in re.findall(r'["\u201c]([^"\u201d]{60,})["\u201d]', draft)]


def register_problems(text):
    """S18: sentences that start lowercase, and chat shorthand."""
    out = []
    starts = [m.group(1) for m in re.finditer(r"(?:^|[.!?]\s+|\n\s*)([A-Za-z])", text)]
    if any(c.islower() for c in starts):
        out.append("starts a sentence in lowercase")
    m = SLANG.search(text)
    if m:
        out.append(f"uses \"{m.group(0)}\"")
    return out


ASK_SINCE = "2026-11-16T17:00"  # reply steps record their ask from here on (K12)
ASK_BLOCK_SINCE = "2026-11-22"   # from here, a decide or approve_send reply with no ask blocks (K12)
WHY_OWNER_SINCE = "2026-11-11"  # items created before the why_owner rule existed are not flagged
LOCKED = re.compile(r"\|\s*(Locked|Decided|Final)\s*\|", re.I)
SEND_KINDS = {"slack_send", "slack_draft", "email_draft", "pr_comment", "pr_approve", "pr_request_changes"}
# [text] that is not a markdown link, or <word> that is not a Slack token (<@U..>, <#C..>, <!here>, <https://..|x>)
PLACEHOLDER = re.compile(r"\[[^\]\n]{2,80}\](?!\()|<(?![@#!/]|https?:|mailto:)[A-Za-z][A-Za-z .'\-]{1,40}>")
HEDGE = re.compile(r"\b(target(s|ed)?|aim(s|ing)? to|goal|propos(ed|al|es)|tentative(ly)?|not (a )?confirmed|unconfirmed|expected to|plan(s|ning)? to|TBD|likely|should get)\b", re.I)
CHANNEL_ASK = re.compile(r"\b(asked the (channel|team|group)|in #[\w-]+|channel|product owner|owner of|you own|ledger lists you"
                         r"|(you|" + re.escape(identity.OWNER_FIRST.lower()) + r")( and \w+)? (own|co-own|share)s?|in the ledger|ledger (row|lists|names))\b", re.I)
UNCONFIRMED = re.compile(r"not replied|not confirmed|unconfirmed|no reply|hasn't confirmed|not yet agreed", re.I)
HEDGED_DRAFT = re.compile(r"waiting|pending|floated|to confirm|not confirmed|proposed|tentative|if .* agrees|\?", re.I)
STATUS_MET = re.compile(r"\b(went through|(?:is|are|it's|we're|now) live|confirmed|good for|go ahead|shipped|launched|done)\b", re.I)
REVERSAL = re.compile(r"re-?genesis|redeploy|regroup|roll ?back|revert|\bhold\b|delay|postpone|not yet|blocked|paused|reverted", re.I)
DISCOUNTED = re.compile(r"adds nothing|only an? .{0,40}example|schema example|not evidence|doesn't support|does not support", re.I)
SLACK_TS = re.compile(r"archives/([A-Z0-9]+)/p(\d+)(?:.*?thread_ts=([\d.]+))?")
DIRECT_ASK = re.compile(r"\b(asked you|tagged you|DM(ed)? you|your DM|to you|you said|you told|you agreed|you offered|handed (this|it) to you|named you|mentioned you)\b", re.I)
_SA = (identity.CFG.get("modules") or {}).get("architect") or {}
# Primary sources: decision records, specs, code, and any Solution Architect snapshot marked primary; weak: public
# docs (and snapshots marked derived), chat. modules.architect.primary / derived list snapshot folder names.
_P = "|".join(re.escape(d) + "/(?!docs)" for d in _SA.get("primary") or [])
_D = "|".join(re.escape(d) for d in _SA.get("derived") or [])
PRIMARY = re.compile(r"(adrs?/|\bADR\b|spec|\.(rs|ts|tsx|js|go|py|java|kt|swift|c|cpp|sol|move)\b|/src/" + (f"|{_P}" if _P else "") + ")", re.I)
# Secondary sources only (owner, Nov 20: code, ADRs, specs and the published docs are primary; Slack, Drive and the
# ledger are secondary). The published docs no longer count as weak.
WEAK = re.compile(r"(slack|#[\w-]+|\bthread\b|docs\.google|drive\.google|ledger|DECISIONS\.md|OPEN-ITEMS|ACTIONS\.md|\bD\d{2,4}\b|meeting notes)", re.I)




def words(s):
    return set(re.findall(r"[a-z0-9]{3,}", (s or "").lower()))


def overlap(a, b):
    wa, wb = words(a), words(b)
    return len(wa & wb) / max(1, min(len(wa), len(wb))) if wa and wb else 0.0


def sent_by_app(step):
    """True only when the executor sent this step's draft, so the draft is exactly what was said.
    Steps the owner did themselves (done_by the owner, or done elsewhere) may differ from the draft."""
    return step.get("status") == "done" and step.get("done_by") == "executor"


def unsent_drafts(steps, upto):
    """Drafts of earlier steps that were never sent as written: done elsewhere, skipped, or still pending."""
    return [s.get("draft") or "" for s in steps[:upto]
            if s.get("draft") and not sent_by_app(s)]


def run(item):
    out = []
    steps = item.get("steps") or []
    pend = [s for s in steps if s.get("status", "todo") in PENDING]
    cur = pend[0] if pend else None

    def fail(code, level, msg, step=None):
        out.append({"code": code, "level": level, "msg": msg, **({"step_id": step["id"]} if step else {})})

    for n, s in enumerate(steps):
        if s.get("status", "todo") not in PENDING:
            continue
        before = steps[:n]
        unread = [b for b in before if b.get("status") == "done_elsewhere" and not b.get("reconciled_at")]
        if is_owner(s.get("owner")) and unread:
            fail("K2", "block", f"Waits on reading what you actually did for \"{unread[0].get('text', '')[:60]}\"", s)
        kind = (s.get("execute") or {}).get("kind")
        if kind in ("ledger_pr", "queue_update") and s.get("conflicts_pending"):
            fail("K11", "block", "Still has facts where your notes and the meeting notes disagree; settle them first", s)
        if kind == "ledger_pr" and LOCKED.search(s.get("draft") or ""):
            grounds = [g for g in s.get("grounds") or [] if g.get("url") and g.get("said")]
            if not grounds:
                fail("K1", "block", "Logs a decision as Locked without quoting the message that settled it", s)
            elif any(overlap(g["said"], d) >= 0.8 for g in grounds for d in unsent_drafts(steps, n)):
                fail("K1", "block", "Its source is the brain's own draft, not what was actually said", s)
            blind = [b for b in before if b.get("status") == "done_elsewhere" and b.get("reconciled_at")
                     and not any(e.get("url") for e in b.get("evidence") or [])]
            if blind:
                fail("K3", "block", "Builds on work done elsewhere that was never found in the sources", s)
    if cur and is_owner(cur.get("owner")):
        if not item.get("why_owner") and (item.get("created") or "") >= WHY_OWNER_SINCE:
            fail("K4", "warn", "Doesn't say why this is yours", cur)
        basis = cur.get("basis")
        assumed = (basis.get("assumed") or []) if isinstance(basis, dict) else []
        if assumed:
            fail("K6", "warn", "Drafted on assumptions: " + "; ".join(map(str, assumed))[:160], cur)
    for s in pend:
        if not is_owner(s.get("owner")):
            continue
        kind = (s.get("execute") or {}).get("kind")
        m = PLACEHOLDER.search(s.get("draft") or "") if kind in SEND_KINDS else None
        if m:
            fail("K7", "warn", f"Draft still has a blank to fill: {m.group(0)[:60]}", s)
        if kind == "ledger_pr":
            hedged = [ln for ln in (s.get("draft") or "").splitlines() if LOCKED.search(ln) and HEDGE.search(ln)]
            if hedged:
                fail("K8", "warn", "Logs as Locked something the row itself calls a target or proposal: \"" + HEDGE.search(hedged[0]).group(0) + "\"", s)
    if cur and is_owner(cur.get("owner")):
        why = item.get("why_owner") or ""
        if CHANNEL_ASK.search(why) and not DIRECT_ASK.search(why):
            fail("K9", "warn", "Nobody asked you directly: it rests on a channel ask or on owning the area", cur)
    if cur and is_owner(cur.get("owner")) and (cur.get("execute") or {}).get("kind") in ("slack_send", "slack_draft") \
            and (item.get("created") or "") >= ASK_SINCE:
        ask = cur.get("ask")
        if not isinstance(ask, dict) and "owed" in cur:
            if reply_gate.owed_verdict(cur.get("owed")):
                fail("K12", "block", "Not yours to send: " + reply_gate.owed_verdict(cur.get("owed")), cur)
        elif not isinstance(ask, dict):
            # Nov 18: with no ask recorded, reply_gate could never retire a reply that wasn't the owner's; on decide and
            # approve_send items that now blocks instead of warning.
            strict = item.get("type") in ("decide", "approve_send") and (item.get("created") or "") >= ASK_BLOCK_SINCE
            fail("K12", "block" if strict else "warn", "Doesn't record the ask it answers (who, when, whether you were named, who answered since)", cur)
        elif reply_gate.verdict(ask):
            fail("K12", "block", "Not yours to answer: " + reply_gate.verdict(ask), cur)
    for s in pend:
        held = skipped_snapshot(s)
        if held:
            fail("K19", "warn", "Says it didn't read " + held + ", which was already read ahead (state/snapshots/drive/)", s)
        else:
            held = skipped_local(item, s)
            if held:
                fail("K19", "warn", "Says it didn't read " + held, s)
    if cur and is_owner(cur.get("owner")) and HANDOFF.search(cur.get("draft") or "") and not cur.get("owner_edited"):
        fail("K20", "warn", "The draft mostly asks someone else to act; check this is yours to send", cur)
    if cur and draft_gate.gated(item) is cur and draft_gate.problems(item, cur):
        fail("K18", "block", "Not thought through yet: " + "; ".join(draft_gate.problems(item, cur))[:240], cur)
    if cur and is_owner(cur.get("owner")) and (cur.get("execute") or {}).get("kind") in SEND_KINDS and adopts_recommendations(item, cur):
        fail("K17", "block", "Direction on each point can't be trusted: " + adopts_recommendations(item, cur), cur)
    for s in pend:
        if is_owner(s.get("owner")) and (s.get("execute") or {}).get("kind") in SEND_KINDS and not s.get("owner_edited"):
            probs = [p for t in external_copy(s) for p in register_problems(t)]
            if probs:
                fail("K13", "block", "External copy reads like a chat: " + ", ".join(dict.fromkeys(probs)) + " (S18)", s)
            text = " ".join(external_copy(s)) or (s.get("draft") or "")
            if len(text.split()) >= 40 and prose_lint.tics(text):
                fail("K14", "warn", "Reads like AI: " + prose_lint.summary(text) + " (S19)", s)
    for s in pend:
        if not is_owner(s.get("owner")) or (s.get("execute") or {}).get("kind") not in SEND_KINDS | {"ledger_pr"}:
            continue
        basis = s.get("basis") if isinstance(s.get("basis"), dict) else {}
        doubts = [a for a in basis.get("assumed") or [] if UNCONFIRMED.search(str(a))]
        draft = s.get("draft") or ""
        if doubts and draft and not HEDGED_DRAFT.search(draft):
            fail("K15", "warn", f"States as settled what isn't confirmed: {str(doubts[0])[:100]}", s)
        if draft and STATUS_MET.search(draft) and superseded(s):
            fail("K16", "warn", "Relays a status a later message in the same thread reversed: " + superseded(s)[:100], s)
    for s in pend:
        if not is_owner(s.get("owner")):
            continue
        basis = s.get("basis") if isinstance(s.get("basis"), dict) else {}
        unread = [str(x) for x in basis.get("not_read") or []]
        text = " ".join(str(s.get(k) or "") for k in ("text", "draft"))
        if not str(item.get("id", "")).startswith("distill-") and (TELEGRAM_ASK.search(text) or any("telegram" in u.lower() for u in unread)):
            fail("K23", "warn", "Asks for a Telegram export or lists Telegram as not read; say what to check instead (P49)", s)
        if (s.get("execute") or {}).get("kind") not in SEND_KINDS or s.get("owner_edited"):
            continue
        draft = s.get("draft") or ""
        echoed = echoed_figures(item, s)
        if echoed:
            fail("K21", "warn", "Gives back the asker's own figure as if confirmed: " + ", ".join(echoed[:3]), s)
        owning = [u for u in unread if OWNING_DOC.search(u)]
        if owning and WHEN.search(draft):
            fail("K22", "warn", f"States a time or date but didn't read {owning[0]}, which owns it", s)
        copied = copied_content(s)
        if copied:
            fail("K24", "block", copied + " (G15)", s)
    ev = [e for e in (item.get("evidence") or []) + [e for s in steps for e in s.get("evidence") or []] if e]
    if not ev and item.get("status") in ("open", "waiting"):
        fail("K5", "warn", "No source recorded")
    return out


POINT_LIST = re.compile(r"^\s*\d{1,2}[.)]\s", re.M)
REVIEWED = re.compile(r"redline|contract|agreement|term sheet|comments|mark-?up|review", re.I)
CHAT = re.compile(r"slack|\bdm\b|#\w|telegram|channel|call notes|meeting notes", re.I)
UNDER_REVIEW = re.compile(r"redline|docx|\bdraft\b|agreement|contract|mark-?up", re.I)


def norm_figure(x):
    return re.sub(r"[\s,$]", "", x.lower())


def echoed_figures(item, step):
    """K21: figures in the draft that appear in the ask but in no brief point's owner position."""
    asks = [step.get("ask")] + [s.get("ask") for s in item.get("steps") or []]
    ask = next((a for a in asks if isinstance(a, dict)), {})
    said = {norm_figure(m.group(0)) for m in FIGURE.finditer(str(ask.get("said") or ""))}
    if not said:
        return []
    brief = step.get("brief") if isinstance(step.get("brief"), dict) else {}
    held = " ".join(str(p.get("position") or "") for p in brief.get("points") or [] if isinstance(p, dict))
    held = {norm_figure(m.group(0)) for m in FIGURE.finditer(held)}
    return [m.group(0) for m in FIGURE.finditer(step.get("draft") or "") if norm_figure(m.group(0)) in said - held]


def copied_content(step):
    """K24: a forward that is only a link, or a private link going outside."""
    draft = step.get("draft") or ""
    ex = step.get("execute") or {}
    target = str(ex.get("target") or "")
    links = PERMALINK.findall(draft)
    rest = PERMALINK.sub("", draft)
    if links and any(c not in target for c in links) and len(rest.split()) < 25:
        return "Forwards another channel's message as a link; show the copied text in full in the draft"
    if ex.get("audience") == "external" and PRIVATE_LINK.search(draft):
        return "Puts a private link in front of an outside audience: " + PRIVATE_LINK.search(draft).group(0)
    return ""


def skipped_snapshot(step, names=None):
    """A source in basis.not_read that the read-ahead snapshot holds (K19), or None."""
    basis = step.get("basis") if isinstance(step.get("basis"), dict) else {}   # old items carry a string basis
    missed = " | ".join(map(str, basis.get("not_read") or [])).lower()
    if not missed:
        return None
    if names is None:
        import source_snapshot
        names = source_snapshot.read_names()
    norm = lambda t: re.sub(r"[\s_-]+", " ", t.lower())
    for group in names:
        group = [group] if isinstance(group, str) else group
        if any(len(a) >= 6 and norm(a) in norm(missed) for a in group):
            return group[0]
    return None


FIGURE = re.compile(r"\$?\d[\d,]*(?:\.\d+)?\s*(?:k|m|bn|%|bps)\b|\$\d[\d,]*(?:\.\d+)?|\b\d{1,3}(?:,\d{3})+\b|\b\d{3,}\b", re.I)   # K21
OWNING_DOC = re.compile(r"checklist|calendar|\bplan\b|schedule|timeline|go/no-go|runbook", re.I)   # K22
WHEN = re.compile(r"\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*(?:am|pm)\b|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b|\b(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", re.I)
TELEGRAM_ASK = re.compile(r"export\b.{0,40}\btelegram|telegram\b.{0,40}\bexport", re.I)   # K23
PERMALINK = re.compile(r"https://[\w.-]*slack\.com/archives/([A-Z0-9]+)/p\d+\S*")   # K24
PRIVATE_LINK = re.compile(r"vercel_share|https?://staging\.|docs\.google\.com|drive\.google\.com|notion\.so|\.internal\b", re.I)
HANDOFF = re.compile(r"<@U[A-Z0-9]+>,?\s+(can|could|would) you\b|\b(can|could) <@U[A-Z0-9]+>\b", re.I)   # K20 (Dec 1, Maestro cc)
PRODUCT_SRC = re.compile(r"\b(code|ADR|spec|design doc|docs?)\b", re.I)


def skipped_local(item, step, root=None):
    """basis.not_read names something a local export already holds (K19, Dec 1): the repo's process files, a PR's
    files, or product code, ADRs, specs and docs (state/snapshots/sa/). Returns where it is, or None."""
    basis = step.get("basis") if isinstance(step.get("basis"), dict) else {}
    missed = " | ".join(map(str, basis.get("not_read") or []))
    if not missed:
        return None
    root = Path(root) if root else Path(__file__).resolve().parent.parent
    snaps = root / "state" / "snapshots"
    for name, pat in (("PROCESS.md", "*/PROCESS.md"), ("AGENTS.md", "*/AGENTS.md"), ("ledger_check.py", "*/tools/ledger_check.py")):
        if name.lower() in missed.lower() and any(snaps.glob(pat)):
            return f"{name}, which is in state/snapshots/"
    m = re.match(r"^[^:]+:pr:(\d+)$", str(item.get("key") or ""))
    if m and (root / "state" / "pr" / m.group(1)).is_dir():
        for f in (root / "state" / "pr" / m.group(1)).rglob("*"):
            if f.is_file() and len(f.name) >= 6 and f.name.lower() in missed.lower():
                return f"{f.name}, which is in state/pr/{m.group(1)}/"
    if PRODUCT_SRC.search(missed) and (snaps / "sa" / "MANIFEST.md").exists():
        return "product code, ADRs, specs or docs, which are read ahead in state/snapshots/sa/ (MANIFEST.md)"
    return None


def adopts_recommendations(item, step):
    """Why a point-by-point direction draft can't be trusted yet (K17), or None."""
    draft = step.get("draft") or ""
    if step.get("owner_edited") or step.get("brief") or len(POINT_LIST.findall(draft)) < 3 or not REVIEWED.search(" ".join(str(item.get(k) or "") for k in ("title", "context", "summary"))):
        return None
    basis = step.get("basis") if isinstance(step.get("basis"), dict) else {}
    read, not_read, assumed = (" | ".join(map(str, basis.get(k) or [])) for k in ("read", "not_read", "assumed"))
    if UNDER_REVIEW.search(not_read):
        return "didn't read the document under review"
    if not CHAT.search(read):
        return "didn't read your chats with the people involved, where you may have settled these points"
    if assumed and "[your call" not in draft.lower():
        return "decides points it only assumes (" + assumed[:80] + "); leave them as [your call: ...]"
    return None


def superseded(step):
    """The label of a later evidence entry, in the same Slack thread as an earlier one, that reverses a status (K16)."""
    seen = {}
    for e in step.get("evidence") or []:
        m = SLACK_TS.search(str(e.get("url") or "")) if isinstance(e, dict) else None
        if not m:
            continue
        thread, ts = (m.group(1), (m.group(3) or m.group(2)).replace(".", "")), int(m.group(2))   # p-ts and thread_ts, one format
        if thread in seen and ts > seen[thread] and REVERSAL.search(str(e.get("label") or "")):
            return str(e.get("label"))
        seen.setdefault(thread, ts)
    return ""


def source_ref(source):
    """A section anchor in a spec or published doc is not a Slack channel."""
    ref = str(source.get("ref") or "")
    return re.sub(r"(?<=\S)#.*$", "", ref)


def architect_claims(claims):
    """K10: shareable claims with only secondary evidence. A source the
    review itself discounted (Nov 17: a spec's schema example "adds nothing as evidence") doesn't count as primary."""
    out = []
    for c in claims or []:
        if c.get("shareable") is False:
            continue
        review = str(c.get("review") or "")
        refs = [f"{x.get('label', '')} {source_ref(x)}" for x in c.get("sources") or []
                if isinstance(x, dict) and not (DISCOUNTED.search(review) and any(k and k in review for k in (x.get("label"), str(x.get("ref", "")).split("#")[0].split("/")[-1])))]
        if (c.get("sources") and not refs) or (refs and not any(PRIMARY.search(r) for r in refs) and all(WEAK.search(r) for r in refs)):
            out.append({"code": "K10", "level": "warn", "claim": c.get("id"),
                        "msg": f"{c.get('id')}: sourced only from Slack, Drive or the ledger; confirm against the docs, an ADR, a spec or code before sharing"})
    return out


def blocking(item, step_id):
    return [c for c in run(item) if c["level"] == "block" and c.get("step_id") == step_id]


if __name__ == "__main__":
    bad = 0
    for f in sorted((ROOT / "queue" / "items").glob("*.json")):
        item = json.loads(f.read_text())
        if item.get("status") in ("done", "dismissed", "stale", "delegated"):
            continue
        for c in run(item):
            bad += c["level"] == "block"
            print(f"{c['level']:5} {c['code']} {item['id']} {c.get('step_id', '')}: {c['msg']}")
    sys.exit(1 if bad and "--strict" in sys.argv else 0)
