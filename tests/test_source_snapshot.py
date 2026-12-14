"""Sources read ahead of time (Nov 25 fixes): Drive sheets and docs drafts skipped, and attachments open items
couldn't read. Code builds the fetch list, withholds secret-bearing files and flags drafts that skipped a source on disk.

Run: bin/test.sh
"""
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))
import checks  # noqa: E402
import source_snapshot as ss  # noqa: E402
from identity import TZ  # noqa: E402

NOW = datetime(2026, 11, 25, 17, 0, tzinfo=TZ)


class SourceSnapshot(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.saved = (ss.ITEMS, ss.OUT, ss.CONFIG)
        ss.ITEMS, ss.OUT, ss.CONFIG = self.tmp / "items", self.tmp / "drive", self.tmp / "drive_sources.json"
        ss.ITEMS.mkdir()
        ss.OUT.mkdir()
        ss.CONFIG.write_text(json.dumps({"sources": [{"name": "Vendor sizing sheet", "kind": "sheet", "id": "x", "aliases": ["Sizing_Construction"]}]}))

    def tearDown(self):
        ss.ITEMS, ss.OUT, ss.CONFIG = self.saved

    def item(self, iid, not_read, created="2026-11-25T10:00:00-05:00", status="open"):
        (ss.ITEMS / f"{iid}.json").write_text(json.dumps({"id": iid, "status": status, "created": created,
            "evidence": [{"url": "https://mail.example/thread/1"}], "steps": [{"id": "s1", "basis": {"not_read": not_read}}]}))

    def test_wanted_files_from_not_read(self):
        self.item("a", ["Vendor A redline (Vendor_A_MMA_edits.docx)", "Pat's KPI image posted in the DM"])
        self.item("old", ["old.pdf"], created="2026-10-01T10:00:00-05:00")
        self.item("done", ["done.pdf"], status="done")
        got = ss.wanted_files(NOW)

        names = " | ".join(w["name"] for w in got)
        self.assertIn("Vendor_A_MMA_edits.docx", names)
        self.assertIn("KPI image", names)
        self.assertNotIn("old.pdf", names)
        self.assertNotIn("done.pdf", names)
        self.assertEqual(got[0]["links"], ["https://mail.example/thread/1"])

    def test_post_withholds_secrets_and_writes_manifest(self):
        (ss.OUT / "vendor-sizing-sheet.md").write_text("# Vendor sizing sheet\nfee\t5\n")
        (ss.OUT / "keys.md").write_text("partner\t" + "sk-" + "ant-abcdefghijklmnopqrstuv\n")
        (ss.OUT / "report.json").write_text(json.dumps({"sources": [
            {"key": "vendor-sizing-sheet", "name": "Vendor sizing sheet", "file": "vendor-sizing-sheet.md", "status": "read"},
            {"key": "keys", "name": "Keys", "file": "keys.md", "status": "read"}], "files": []}))
        self.assertEqual(ss.post(NOW), ["keys.md"])
        self.assertNotIn("sk-ant", (ss.OUT / "keys.md").read_text())
        m = json.loads((ss.OUT / "MANIFEST.json").read_text())
        self.assertEqual(m["sources"]["keys"]["status"], "withheld")
        self.assertIn("vendor-sizing-sheet.md", (ss.OUT / "MANIFEST.md").read_text())
        self.assertFalse(ss.due(NOW))                         # just read, nothing waiting
        self.assertEqual(ss.read_names(), [["Vendor sizing sheet", "Sizing_Construction"]])

    def test_k19_flags_a_skipped_source_on_disk(self):
        step = {"id": "s1", "basis": {"not_read": ["Sizing Construction sheet (not reopened this run)"]}}
        self.assertEqual(checks.skipped_snapshot(step, [["Vendor sizing sheet", "Sizing_Construction"]]), "Vendor sizing sheet")
        self.assertIsNone(checks.skipped_snapshot({"basis": {"not_read": ["the board deck"]}}, [["Vendor sizing sheet", "Sizing_Construction"]]))


class Attachments(unittest.TestCase):
    def test_docx_redline_text_extracted_in_sandbox(self):
        import subprocess
        import zipfile
        d = ROOT / "state" / "scratch" / "test-extract"   # sandboxed code writes only to scratch folders
        d.mkdir(parents=True, exist_ok=True)
        f = d / "r.docx"
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        body = (f'<w:document {w}><w:body><w:p><w:r><w:t>Uptime is </w:t></w:r><w:del><w:r><w:delText>95%</w:delText></w:r></w:del>'
                '<w:ins><w:r><w:t>90%</w:t></w:r></w:ins></w:p></w:body></w:document>')
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("word/document.xml", body)
        out = d / "r.txt"
        try:
            r = subprocess.run([str(ROOT / "bin" / "sandbox.sh"), "python3", str(ROOT / "bin" / "extract_text.py"), str(f), str(out)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(out.read_text(), "Uptime is [-95%-]90%")
        finally:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    def test_guard_keeps_a_download_from_the_session_folder(self):
        import os
        import shutil
        import tool_guard
        sess = Path(tool_guard.RESULTS) / "00000000-0000-0000-0000-000000000000" / "tool-results"
        sess.mkdir(parents=True, exist_ok=True)
        blob = sess / "mcp-claude_ai_Gmail-blob-test.docx"
        blob.write_bytes(b"PK test")
        keep = ROOT / "state" / "test-kept"
        try:
            os.environ["JB_KEEP_DOWNLOADS"] = str(keep)
            for path in (blob, "/etc/passwd.docx"):
                tool_guard.keep_download({"tool_name": "mcp__claude_ai_Gmail__download_gmail_attachment",
                                          "tool_response": f"Saved the file to {path}"})
            self.assertEqual(sorted(p.name for p in keep.iterdir()), [blob.name])
        finally:
            os.environ.pop("JB_KEEP_DOWNLOADS", None)
            shutil.rmtree(keep, ignore_errors=True)
            shutil.rmtree(sess.parent, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
