"""Offline regression cases for queue refresh, research and review."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "bin")]
import architect
import sa_search
import server
import sync_check


class Queue(unittest.TestCase):
    def test_quiet_cursor_keeps_tag_but_changed_draft_does_not(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "ITEMS", Path(tmp)), \
                patch.object(server, "_ITEMS_CACHE", {"sig": None}):
            step = {"id": "s1", "owner": "me", "text": "Reply", "draft": "First", "status": "todo"}
            item = {"id": "a", "area": "main", "title": "Test", "status": "open", "steps": [step]}
            path = Path(tmp) / "a.json"
            path.write_text(json.dumps(item))
            (Path(tmp) / "b.json").write_text(json.dumps(dict(item, id="b", type="meeting")))
            body, tag = server.items_body()
            self.assertEqual([i["id"] for i in json.loads(body)], ["a"])
            item.update(synced_at=server.now(), full_synced_at=server.now())
            path.write_text(json.dumps(item))
            self.assertEqual(server.items_body(), (body, tag))
            step["draft"] = "Changed text"
            path.write_text(json.dumps(item))
            self.assertNotEqual(server.items_body()[1], tag)

    def test_preflight_only_reads_eligible_threads(self):
        now = datetime.now(sync_check.identity.TZ)
        step = {"owner": "me", "execute": {"target": "C1234567 thread_ts 1234567890.123456"}}
        items = {"new": {"steps": [step]}, "recent": {"steps": [step], "full_synced_at": now.isoformat()},
                 "waiting": {"steps": [dict(step, owner="Sam")], "full_synced_at": (now - timedelta(hours=3)).isoformat()}}
        with patch.object(sync_check, "load", items.get), patch.object(sync_check.qstore, "update") as update:
            lines = sync_check.prepare("work", items, now).splitlines()
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("- recent "))
            self.assertEqual(sync_check.decide("work", "changed ids: none", items, now, lines), ["new", "waiting"])
            update.assert_called_once()
            items["recent"]["synced_at"] = now.isoformat()
            self.assertEqual(sync_check.decide("work", "changed ids: none", items, now, lines), list(items))
            self.assertEqual(sync_check.decide("work", "bad", items, now, lines), list(items))
            update.assert_called_once()


class Progress(unittest.TestCase):
    def test_repeated_questions_get_distinct_runnable_ids(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "ARCH", Path(tmp)), \
                patch.object(server, "spawn"), patch.object(server, "arch_log"):
            ids = [server.arch_post(None, {"question": "¿Qué versión?"})[1]["id"] for _ in range(2)]
            self.assertNotEqual(*ids)
            for qid in ids:
                self.assertRegex(qid, r"^[a-z0-9-]+$")
                self.assertTrue((Path(tmp) / f"{qid}.json").is_file())

    def test_only_complete_lines_count_once_even_when_trace_restarts(self):
        def record(i):
            tool = {"type": "tool_use", "name": "Read", "input": {"file_path": str(i)}}
            return json.dumps({"type": "assistant", "message": {"content": [tool]}}) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run"
            path.write_text("".join(record(i) for i in range(10)) + record(10)[:12])
            self.assertEqual(server.arch_trace(path), (10, [f"Read: {i}" for i in range(2, 10)]))
            with path.open("a") as f:
                f.write(record(10)[12:])
            self.assertEqual(server.arch_trace(path)[0], 11)
            self.assertEqual(server.arch_trace(path)[0], 11)
            path.write_text(record(20))
            self.assertEqual(server.arch_trace(path), (1, ["Read: 20"]))

    def test_only_completed_summaries_are_reused_and_writes_invalidate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "ARCH", Path(tmp)), \
                patch.object(server, "_ARCH_SUMMARIES", {}), patch.object(server, "arch_load", wraps=server.arch_load) as load:
            path = Path(tmp) / "q.json"
            q = {"id": "q", "created": server.now(), "turns": [{"question": "Why?"}]}
            server.write_json(path, q)
            self.assertEqual(server.arch_list()[0]["question"], "Why?")
            server.arch_list()
            load.assert_called_once()
            server.write_json(path, dict(q, archived=True))
            self.assertEqual(server.arch_list(), [])
            self.assertEqual(load.call_count, 2)

    def test_poll_stays_small_until_transition_and_list_never_loads_traces(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "ARCH", Path(tmp)), \
                patch.object(server, "arch_progress", return_value={"phase": "Writing"}) as progress:
            path = Path(tmp) / "q.json"
            q = {"id": "q", "created": server.now(), "turns": [{"question": "Why?", "pending": server.now(), "draft": "Hello"}]}
            path.write_text(json.dumps(q))
            self.assertTrue(server.arch_list()[0]["busy"])
            with patch.object(server, "arch_busy", return_value=True) as busy:
                server.arch_list()
                busy.assert_called_once()
            progress.assert_not_called()
            self.assertEqual(server.arch_get("q", 1), {"id": "q", "progress": {"phase": "Writing"}, "draft": "Hello", "busy": True})
            self.assertIn("turns", server.arch_get("q", 2))
            q["turns"][0].pop("pending")
            path.write_text(json.dumps(q))
            self.assertIn("turns", server.arch_get("q", 1))


class Research(unittest.TestCase):
    def test_lanes_keep_shared_context_and_fall_back_on_ambiguous_labels(self):
        msg = "Testnet only.\n1. Orders?\n2. Fees?\n3. Keys?"
        self.assertIn("Testnet only.", architect.lane_question(msg, "3"))
        self.assertNotIn("Orders?", architect.lane_question(msg, "3"))
        for text in ("1/2. Orders?\n3. Fees?\n4. Keys?", "1. Orders?\n1. Fees?\n2. Keys?\n3. Retry?"):
            with patch.object(architect, "load", return_value={"turns": [{"question": text}]}):
                self.assertEqual(architect.lanes_for("q"), [("docs", ""), ("live", "")])

    def test_revision_chain_preserves_original_question_and_images(self):
        img = "0123456789abcdef.png"
        q = {"turns": [{"question": "Which network?", "images": [img]},
                       {"kind": "revise", "revises": 0, "question": "Shorter"},
                       {"kind": "revise", "revises": 1, "question": "Use bullets"}]}
        t = q["turns"][-1]
        self.assertEqual(architect.client_q(q, t), "Which network?")
        with patch.object(Path, "is_file", return_value=True):
            self.assertIn(img, architect.images_block(q, t))
        t["revises"] = 2
        with self.assertRaises(ValueError):
            architect.client_q(q, t)

    def test_quick_and_revision_cannot_inherit_searches_or_citations(self):
        for turn in ({"depth": "quick"}, {"depth": "exhaustive", "kind": "revise"}):
            with patch.object(architect, "lane_file", side_effect=AssertionError("old evidence")):
                answer = {"claims": [{"id": "C1", "findings": ["d1"]}]}
                self.assertNotIn("searched", architect.expand("q", answer, turn))
                self.assertEqual(architect.missing_routes({"id": "q", "turns": [turn]}, "No route"), [])

    def test_docs_lane_reads_image_without_scanning_sent_answers(self):
        image = "0123456789abcdef.png"
        q = {"turns": [{"question": "What failed?", "images": [image]}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(architect, "load", return_value=q), \
                patch.object(architect, "length_budget", side_effect=AssertionError("archive scan")), \
                patch.object(architect, "live_read_note", return_value=""), patch.object(Path, "is_file", return_value=True):
            target = Path(tmp) / "prompt"
            architect.lane_prompt("q", "docs", target)
            self.assertIn(image, target.read_text())
            architect.lane_prompt("q", "live", target)
            self.assertNotIn(image, target.read_text())

    def test_old_lane_files_are_gaps_not_evidence(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(architect, "ROOT", Path(tmp)):
            (Path(tmp) / "state").mkdir()
            architect.lane_file("q", "docs").write_text(json.dumps({"searched": ["Slack: stale"]}))
            turn = {"depth": "exhaustive", "question": "Why?", "pending": "2099-01-01T00:00:00+00:00"}
            ans = architect.expand("q", {"claims": []}, turn)
            self.assertEqual(ans["incomplete_lanes"], ["docs", "live"])
            self.assertEqual(ans["searched"], [])
            self.assertNotIn("stale", architect.lanes_block("q", turn))

    def test_search_stops_after_four_accepted_plain_terms(self):
        path = sa_search.SNAP / "spec.md"
        with patch.object(sa_search, "rg", return_value=[f"{path}:1:hit"]) as search, \
                patch.object(sa_search, "passages", return_value=["hit"]):
            sa_search.digest_with_passages("orders deposits symbols withdrawals payments trading")
            self.assertEqual(search.call_count, 4)

    def test_ellipsis_requires_order_and_full_tail(self):
        text = "first passage followed by second passage and more words"
        self.assertTrue(architect.quoted("first passage ... second passage", text))
        self.assertFalse(architect.quoted("second passage ... first passage", text))
        self.assertFalse(architect.quoted("first passage ... USD", text))
        self.assertFalse(architect.quoted("a" * 120 + "incorrect", "a" * 120))


class Review(unittest.TestCase):
    def test_untrusted_verdicts_never_pass(self):
        good = {"id": "C1", "outcome": "confirmed"}
        claim = dict(good, text="Orders expire.", sources=[{"ref": "orders.md", "quote": "Orders expire."}])
        for claims, verdicts in [([claim], []), ([claim], [good, good]), ([claim, claim], [good]),
                                 ([claim], [dict(good, outcome="probably")]), ([dict(claim, sources=[])], [good]),
                                 ([dict(claim, sources=[{"ref": "orders.md"}])], [good]),
                                 ([claim], [dict(good, outcome="revised", revised_text="Different")]),
                                 ([dict(claim, missing_findings=["d8"])], [good])]:
            final = {"claims": [dict(c) for c in claims], "questions": [{"answered": "yes"}]}
            architect.review_claims(final, {"verdicts": verdicts})
            self.assertFalse(final["verified"])
            self.assertNotEqual(architect.confidence(final)[0], "high")
            self.assertEqual(architect.claim_level(final["claims"][0]), "low")

    def test_correction_uses_replacement_evidence_and_keeps_original(self):
        original = {"id": "C1", "text": "Limit is 10.", "sources": [{"ref": "draft.md", "quote": "10"}]}
        source = {"ref": "spec.md:20", "quote": "The limit is 20."}
        result = {"claims": [dict(original)]}
        architect.review_claims(result, {"verdicts": [{"id": "C1", "outcome": "revised", "revised_text": "Limit is 20.",
                                                      "sources": [source]}]})
        self.assertTrue(result["verified"])
        self.assertEqual(result["claims"][0]["sources"], [source])
        self.assertEqual(result["claims"][0]["original_text"], original["text"])

    def test_reviewer_cannot_mark_a_missing_numbered_answer_complete(self):
        final = {"shareable_answer": "1. Orders expire.", "verified": True,
                 "claims": [{"id": "C1", "text": "Orders expire.", "outcome": "confirmed", "sources": [{"ref": "spec"}]}],
                 "spans": [{"text": "Orders expire.", "claims": ["C1"]}], "questions": [{"answered": "yes"}]}
        architect.check_spans(final, "1. Do orders expire?\n2. Can they be renewed?")
        self.assertFalse(final["verified"])
        self.assertEqual(architect.confidence(final)[0], "low")

    def test_numeric_rewrite_and_source_anchors(self):
        claim = {"id": "C1", "text": "Limit is 15%.", "outcome": "confirmed",
                 "sources": [{"ref": "docs/orders.mdx#limits", "quote": "Limit is 15%."}]}
        self.assertEqual(architect.checks.architect_claims([claim]), [])
        for amount in ("15%", "50%"):
            sentence = f"1. Limit is {amount}."
            result = {"shareable_answer": sentence, "claims": [claim], "verified": True,
                      "spans": [{"text": sentence, "claims": ["C1"]}]}
            architect.check_spans(result)
            self.assertEqual(result["verified"], amount == "15%")

    def test_reviewer_addition_must_have_its_own_evidence(self):
        first, added = "Orders expire.", "The limit is 30 seconds."
        final = {"shareable_answer": first + " " + added, "questions": [{"answered": "yes"}],
                 "spans": [{"text": first, "claims": ["C1"]}],
                 "claims": [{"id": "C1", "text": first, "sources": [{"ref": "orders.md#expiry", "quote": first}]}]}
        verdict = {"id": "C1", "outcome": "confirmed"}
        architect.review_claims(final, {"verdicts": [verdict]})
        architect.check_spans(final)
        self.assertFalse(final["verified"])
        self.assertEqual(architect.confidence(final)[0], "low")
        final.pop("review_gaps")
        final["spans"].append({"text": added, "claims": ["R1"]})
        architect.review_claims(final, {"verdicts": [verdict, dict(verdict, id="R1")],
                                      "added_claims": [{"id": "R1", "text": added, "sources": [{"ref": "orders.md:30", "quote": added}]}]})
        architect.check_spans(final)
        self.assertTrue(final["verified"])
        self.assertEqual(architect.confidence(final)[0], "high")
