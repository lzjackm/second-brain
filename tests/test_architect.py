"""Solution Architect checks in code: numbering, unchecked negatives, routes left out, no word cap.

Run: bin/test.sh
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import architect  # noqa: E402


class NoWordCap(unittest.TestCase):
    # Nov 20: a word cap cut routes and dates to fit and added a 4-minute rewrite pass; brevity is a writing rule only.
    def test_prompts_have_no_cap(self):
        root = Path(__file__).resolve().parent.parent
        for f in ["prompts/architect.md", "prompts/architect-verify.md", "prompts/architect-revise.md", "bin/architect.py"]:
            text = (root / f).read_text()
            self.assertNotIn("SA_LIMIT", text, f)
            self.assertNotRegex(text, r"at most \{?\{?\w*\}?\}? words", f)


if __name__ == "__main__":
    unittest.main()


class Confidence(unittest.TestCase):
    """Confidence from the checker's results (Nov 18), not the model's self-rating."""

    def final(self, outcomes, unconfirmed=0, answered=("yes",), verified=True):
        return {"verified": verified, "claims": [{"outcome": o, "shareable": True, "sources": [{"ref": "spec.md"}]} for o in outcomes],
                "unconfirmed": [{}] * unconfirmed, "questions": [{"answered": a} for a in answered]}

    def test_high_when_everything_holds(self):
        self.assertEqual(architect.confidence(self.final(["confirmed", "revised"]))[0], "high")

    def test_medium_reasons(self):
        lvl, why = architect.confidence(self.final(["confirmed"], unconfirmed=2))
        self.assertEqual((lvl, why), ("medium", ["2 claims only in Slack, Drive or the ledger"]))
        self.assertEqual(architect.confidence(self.final(["confirmed"], answered=("partly",)))[0], "medium")

    def test_low(self):
        self.assertEqual(architect.confidence(self.final(["confirmed", "refuted"]))[0], "low")
        self.assertEqual(architect.confidence(self.final(["confirmed"], answered=("no",)))[0], "low")


class Busy(unittest.TestCase):
    def test_run_lock_covers_gap_between_answer_and_verify(self):
        # Nov 19: past the 90s grace, with neither the answer nor the verify lock held, a finished turn was marked failed.
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
        import os
        import server
        qid = "test-busy-gap"
        lock = server.STATE / f"architect-run-{qid}.lock"
        q = {"id": qid, "turns": [{"pending": "2026-01-01T00:00:00-05:00"}]}
        self.assertFalse(server.arch_busy(q))
        lock.mkdir(parents=True)
        try:
            (lock / "pid").write_text(str(os.getpid()))
            self.assertTrue(server.arch_busy(q))
        finally:
            (lock / "pid").unlink()
            lock.rmdir()


class Checks(unittest.TestCase):
    # Nov 19, a client's five numbered questions, answered as "1. 2. 3." by topic, with
    # "no date" and "aren't published" written without a Slack search.
    Q = {"id": "x", "turns": [{"question": "1. Why did exits expire?\n\n2. Will child orders carry a parent id?\n\nDeposits\n\n"
                                            "3. What do we need to bridge in?\n\n4. How does a withdrawal leave the hub?\n\nMarkets\n\n"
                                            "5. Will the symbols endpoint list the real ladder? " + "word " * 300,
                               "answer": {"searched": ["ADRs: grep exits", "Slack/Drive: not searched (quick depth)"]}}]}

    def flags(self, ans):
        return architect.problems(self.Q, self.Q["turns"][0], {"shareable_answer": ans})

    def test_renumbered_by_topic_is_sent_back(self):
        f = self.flags("1. Exits: capped.\n\n2. Deposits: soon.\n\n3. Markets: Yes.")
        self.assertTrue(any("client's own question numbers (1, 2, 3, 4, 5)" in x for x in f))

    def test_combined_blocks_keep_numbers(self):
        self.assertEqual(self.flags("1/2. Exits: capped.\n\n3 and 4. Deposits: by Monday.\n\n5. Markets: Yes."), [])

    def test_no_date_needs_a_slack_search(self):
        f = self.flags("1/2. Not on testnet yet, with no date.\n\n3-4. Addresses aren't published yet.\n\n5. Yes.")
        self.assertTrue(any("Slack was not searched" in x for x in f))
        self.Q["turns"][0]["answer"]["searched"].append("Slack: 'parent id next upgrade' in #dev")
        try:
            self.assertEqual(self.flags("1/2. Not on testnet yet, with no date.\n\n3-4. Not published yet.\n\n5. Yes."), [])
        finally:
            self.Q["turns"][0]["answer"]["searched"].pop()



class Routes(unittest.TestCase):
    # Nov 20: the research found three solver and API routes; the answer said there was no direct route.
    def test_routes_found_must_be_named(self):
        import json
        q = {"id": "test-routes-x"}
        f = architect.lane_file(q["id"], "live")
        f.write_text(json.dumps({"routes": [{"q": "4", "route": "Acme solver payout from the hub", "status": "planned (Nov 25)"},
                                            {"q": "4", "route": "Old Bridge", "status": "not planned"}]}))
        try:
            self.assertTrue(architect.missing_routes(q, "4. Withdrawals: no direct route at launch."))
            self.assertEqual(architect.missing_routes(q, "4. Withdrawals: through the hub, then an Acme solver from Nov 25."), [])
        finally:
            f.unlink()


class CodeConfirmed(unittest.TestCase):
    # Nov 20: code checks quotes from local files so verify only checks the rest; a made-up quote must not pass.
    def test_real_quote_passes_fake_fails(self):
        import tempfile
        f = Path(tempfile.mkdtemp()) / "spec.md"
        f.write_text("A `MARKET` order is turned into a limit at the aggressive edge of that band.\nNo retry.")
        real = {"id": "C1", "sources": [{"ref": f"{f}#collar", "quote": "a MARKET order is turned into a limit ... aggressive edge of that band"}]}
        fake = {"id": "C2", "sources": [{"ref": f"{f}#collar", "quote": "every fired exit is retried three times"}]}
        link = {"id": "C3", "sources": [{"ref": "https://example.com/x", "quote": "No retry."}]}
        self.assertEqual(architect.code_confirmed([real, fake, link]), ["C1"])


class FindingIds(unittest.TestCase):
    # Nov 20: the writer cites findings by id and code copies their sources in, instead of the writer copying quotes.
    def test_claims_get_sources_from_findings(self):
        import json
        i = "test-findings-x"
        f = architect.lane_file(i, "docs")
        f.write_text(json.dumps({"findings": [{"id": "d1", "fact": "x", "source": {"ref": "a.md:3", "quote": "No retry."}}],
                                 "searched": ["ADRs: grep retry"]}))
        try:
            ans = architect.expand(i, {"claims": [{"id": "C1", "text": "No retry", "findings": ["d1", "zz"]}]})
            self.assertEqual(ans["claims"][0]["sources"], [{"ref": "a.md:3", "quote": "No retry."}])
            self.assertEqual(ans["searched"], ["ADRs: grep retry"])
        finally:
            f.unlink()


class SourceOrder(unittest.TestCase):
    # Nov 20: code, ADRs, specs and published docs are the source of truth; Slack, Drive and ledgers are secondary.
    def test_every_step_ranks_code_and_docs_first(self):
        root = Path(__file__).resolve().parent.parent
        for f in ["prompts/architect.md", "prompts/architect-lane.md", "prompts/architect-verify.md"]:
            self.assertRegex((root / f).read_text(), r"(?i)secondary", f)
        self.assertIn("primary finding", (root / "bin/architect.py").read_text())


class Sent(unittest.TestCase):
    # Nov 20: "What I sent" stores the owner's real reply; it is logged as an edit and shown to the writer as an example.
    def test_sent_is_logged_and_becomes_an_example(self):
        import json
        import tempfile
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
        import server
        saved = server.ARCH, server.LOG
        server.ARCH, server.LOG = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()) / "actions.jsonl"
        try:
            q = {"id": "t1", "created": "x", "status": "done", "feedback": [],
                 "turns": [{"question": "1. Is there a retry?", "final": {"shareable_answer": "1. No retry. Long explanation."}}]}
            (server.ARCH / "t1.json").write_text(json.dumps(q))
            self.assertEqual(server.arch_post("t1", {"action": "sent", "text": "1. No retry."})[0], 200)
            log = json.loads(server.LOG.read_text().splitlines()[-1])
            self.assertEqual((log["action"], log["original_draft"], log["final_draft"], log["edited"]),
                             ("sent", "1. No retry. Long explanation.", "1. No retry.", True))
            self.assertEqual(server.arch_post("t1", {"action": "sent", "text": " "})[0], 400)
        finally:
            server.ARCH, server.LOG = saved
        architect_root = architect.ROOT
        try:
            architect.ROOT = Path(tempfile.mkdtemp())
            (architect.ROOT / "architect").mkdir()
            (architect.ROOT / "architect" / "t1.json").write_text(json.dumps({"id": "t1", "turns": [
                {"question": "1. Is there a retry?", "sent": {"text": "1. No retry."}}]}))
            ex = architect.sent_examples("other")
            self.assertIn("Owner sent:\n1. No retry.", ex)
        finally:
            architect.ROOT = architect_root


class Segments(unittest.TestCase):
    # Nov 24: each sentence of an answer carries the confidence of the claims it rests on, and the text is never changed.
    def test_levels_follow_claims_and_sources(self):
        f = {"shareable_answer": "1. Exits: capped at the collar. Mainnet ships Nov 25.\n\n2. No retry on mainnet.",
             "spans": [{"text": "Exits: capped at the collar.", "claims": ["C1"]}, {"text": "Mainnet ships Nov 25.", "claims": ["C2"]},
                       {"text": "No retry on mainnet.", "claims": ["C3"]}],
             "claims": [{"id": "C1", "outcome": "confirmed", "sources": [{"label": "Orders ADR", "ref": "adrs/trading.orders.md"}]},
                        {"id": "C2", "outcome": "confirmed", "sources": [{"label": "Slack thread", "ref": "chat thread, Nov 20"}]},
                        {"id": "C3", "outcome": "unsupported", "review": "No source says this", "sources": []}]}
        seg = architect.segments(f)
        self.assertEqual("".join(x["text"] for x in seg), f["shareable_answer"])
        lv = {x["text"].strip(): x.get("level") for x in seg if x["text"].strip()}
        self.assertEqual(lv["1. Exits: capped at the collar."], "high")      # list number stays with its sentence
        self.assertEqual(lv["Mainnet ships Nov 25."], "medium")              # Slack only
        self.assertEqual(lv["2. No retry on mainnet."], "low")

    def test_published_docs_are_primary(self):
        c = {"outcome": "confirmed", "sources": [{"label": "Product docs: orders", "ref": "docs-site/content/docs/orders.mdx"}]}
        self.assertEqual(architect.claim_level(c), "high")


class PartlyMarks(unittest.TestCase):
    # Nov 24: a partly answered question highlights the sentence that leaves it open, with what is missing.
    def test_sentence_stating_the_gap_is_marked(self):
        f = {"shareable_answer": "A1. Fees: Amounts are in USD and count only fills on markets quoted in USD. A per-wallet read for "
                                 "other markets isn't decided yet.\n\nA2. Timing: Paid weekly.",
             "questions": [{"q": "How do we see a wallet's builder fee on markets quoted in other assets?", "answered": "partly", "where": "A1"},
                           {"q": "When is it paid?", "answered": "yes", "where": "A2"}],
             "gaps": ["A per-wallet read of builder fees on markets not quoted in USD"], "claims": []}
        marked = [x for x in architect.segments(f) if x.get("q") is not None]
        self.assertEqual(len(marked), 1)
        self.assertIn("isn't decided yet", marked[0]["text"])
        self.assertIn("Missing: a per-wallet read", marked[0]["why"])


class EditLog(unittest.TestCase):
    """Nov 27: record which review check changed which part of the answer, and whether the owner kept it."""

    def test_edits_attributed_and_owner_marked(self):
        draft = "1. Fees: Builder fees are 5 bps. Contact the team lead for details.\n2. Limits: Rate limits apply."
        final = "1. Fees: Builder fees are 3 bps.\n2. Limits: Rate limits apply.\n3. Withdrawals: Under 10 minutes."
        ver = {"edits": [{"check": "claim", "ref": "C1", "before": "Builder fees are 5 bps.", "after": "Builder fees are 3 bps."},
                         {"check": "leak", "ref": "team lead", "before": "Contact the team lead for details.", "after": ""},
                         {"check": "completeness", "ref": "Q3", "before": "", "after": "3. Withdrawals: Under 10 minutes."}]}
        log = architect.edit_log(draft, final, ver, [])
        self.assertEqual(sorted(e["check"] for e in log), ["claim", "completeness", "leak"])
        checks = {e["check"] for e in log}
        self.assertIn("claim", checks)
        self.assertIn("completeness", checks)
        self.assertNotIn("untagged", checks)
        sent = "1. Fees: Builder fees are 3 bps.\n2. Limits: Rate limits apply.\n3. Withdrawals: About 5 to 10 minutes from the venue."
        marks, own = architect.owner_marks(log, final, sent)
        by = dict(zip([e["check"] for e in log], marks))
        self.assertEqual(by["claim"], "kept")
        self.assertEqual(by["completeness"], "changed")

    def test_unmatched_change_is_untagged(self):
        log = architect.edit_log("A sentence here.", "A different sentence entirely.", {}, [])
        self.assertEqual([e["check"] for e in log], ["untagged"])


class Numbers(unittest.TestCase):
    def test_semicolon_and_colon_numbering(self):
        # Nov 27: "1; How long..." was missed, so a correct 1-6 answer was sent back for renumbering.
        msg = "1; How long does an order take?\n2. On mainnet, how often?\n3: Will history be there?\n10:30 call works for me"
        self.assertEqual(sorted(architect.numbers(msg)), [1, 2, 3])


class LaneScope(unittest.TestCase):
    """Nov 27: each research lane gets only its own questions and their search passages."""

    def test_split_and_scope(self):
        import sa_search
        msg = "1; How long does an order take?\n2. How often is the book pushed?\n3. Will history be available?"
        parts = sa_search.split_questions(msg)
        self.assertEqual(sorted(parts), [1, 2, 3])
        q = architect.lane_question(msg, "2,3")
        self.assertNotIn("How long does an order", q)
        self.assertIn("How often is the book pushed", q)
        self.assertIn("another run covers 1", q)
        self.assertEqual(architect.lane_question("One plain question?", "1,2"), "One plain question?")

    def test_digest_files_per_question(self):
        import tempfile
        d = Path(tempfile.mkdtemp())
        base = d / "dig.md"
        base.write_text("")
        for n, t in ((1, "alpha passages"), (2, "beta passages"), (3, "")):
            (d / f"dig-q{n}.md").write_text(t)
        got = architect.lane_digest(str(base), "2,3")
        self.assertIn("beta passages", got)
        self.assertNotIn("alpha", got)

    def test_passages_merge_windows(self):
        import sa_search
        import tempfile
        f = Path(tempfile.mkdtemp()) / "doc.md"
        f.write_text("\n".join(f"line {n}" for n in range(1, 41)))
        ps = sa_search.passages(f, [10, 12, 30])
        self.assertEqual(len(ps), 2)              # 10 and 12 share one window
        self.assertIn("line 6", ps[0])
        self.assertIn("line 16", ps[0])


class LaneCoverage(unittest.TestCase):
    def test_every_numbered_question_gets_a_lane(self):
        # Nov 27: "1; ..." went unparsed, the lanes took 2-4 and 5-6, and question 1 was never researched.
        import tempfile
        d = Path(tempfile.mkdtemp())
        saved = architect.DIR
        try:
            architect.DIR = d
            msg = "1; How long does an order take?\n2. Book updates?\n3. History?\n4. Backstop?\n5. Routes?\n6. API keys?"
            (d / "x.json").write_text(json.dumps({"id": "x", "turns": [{"question": msg}]}))
            covered = sorted(int(n) for _, qs in architect.lanes_for("x") for n in (qs.split(",") if qs else []))
            self.assertEqual(sorted(set(covered)), [1, 2, 3, 4, 5, 6])
        finally:
            architect.DIR = saved


class MessageMode(unittest.TestCase):
    """Nov 27: 'Draft a message' mode. Code checks the draft's links trace to what the run read, and its prose."""

    def test_links_traced_and_prose_checked(self):
        ok = {"draft": "Hey team, bridging is live. Use https://staging.example.com/?s=abc to test.",
              "links": [{"url": "https://staging.example.com/?s=abc", "found_in": "DM with Sam, Nov 27"}]}
        self.assertEqual(architect.message_checks(ok), [])
        made_up = dict(ok, draft=ok["draft"] + " Docs: https://docs.example.com/made-up")
        self.assertTrue(any("not traced" in f for f in architect.message_checks(made_up)))
        dash = dict(ok, draft="Bridging is live — test it now.")
        self.assertTrue(any("em dash" in f for f in architect.message_checks(dash)))


class SentExamples(unittest.TestCase):
    def test_sent_on_a_rewrite_turn_still_guides_the_next_answer(self):
        # Nov 29: a reply pasted on an answer that had an automatic rewrite was skipped.
        import tempfile
        d = Path(tempfile.mkdtemp())
        saved = architect.ROOT
        try:
            architect.ROOT = d
            (d / "architect").mkdir()
            (d / "architect" / "a.json").write_text(json.dumps({"id": "a", "turns": [
                {"question": "1; How long does an order take?"},
                {"question": "Number the answer", "kind": "revise", "revises": 0, "sent": {"text": "Very fast, FIFO."}}]}))
            got = architect.sent_examples("other")
            self.assertIn("Very fast, FIFO.", got)
            self.assertIn("How long does an order take?", got)
        finally:
            architect.ROOT = saved
