"""Root integration tests for the unified agent-toolforge CLI (stdlib only)."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from agent_toolforge import __version__, cli  # noqa: E402


class TestUnifiedCLI(unittest.TestCase):
    def _run(self, argv, stdin_text=None):
        buf = io.StringIO()
        if stdin_text is not None:
            with patch.object(sys, "stdin", io.StringIO(stdin_text)), redirect_stdout(buf):
                rc = cli.main(argv)
        else:
            with redirect_stdout(buf):
                rc = cli.main(argv)
        return rc, buf.getvalue()

    def test_list_returns_all_ten_tools(self):
        rc, out = self._run(["list", "--json"])
        self.assertEqual(rc, 0)
        tools = json.loads(out)
        self.assertEqual(len(tools), 10)
        self.assertEqual(sum(1 for t in tools if t["kind"] == "mcp"), 5)
        self.assertEqual(sum(1 for t in tools if t["kind"] == "skill"), 5)

    def test_doctor_verifies_all_ten_cores_and_no_broken_symlinks(self):
        rc, out = self._run(["doctor", "--json"])
        self.assertEqual(rc, 0)
        report = json.loads(out)
        self.assertEqual(report["version"], __version__)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["tools"]), 10)
        self.assertTrue(all(t["status"] == "ok" for t in report["tools"]))
        self.assertEqual(report["broken_symlinks"], [])

    def test_slim_subcommand(self):
        payload = json.dumps({"keep": 1, "drop": "x" * 100, "empty": None})
        rc, out = self._run(["slim", "--fields", "keep,empty", "--drop-nulls"], stdin_text=payload)
        self.assertEqual(rc, 0)
        res = json.loads(out)
        self.assertEqual(res["data"], {"keep": 1})
        self.assertGreater(res["meta"]["reduction_pct"], 0)

    def test_guard_repair_and_validate_subcommands(self):
        rc, out = self._run(["guard", "repair"], stdin_text="```json\n{'a': True,}\n```")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), {"repaired": True, "value": {"a": True}})

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as sf:
            json.dump(
                {
                    "type": "object",
                    "required": ["n"],
                    "properties": {"n": {"type": "integer", "minimum": 1}},
                },
                sf,
            )
            schema_path = sf.name
        self.addCleanup(os.remove, schema_path)

        rc_ok, out_ok = self._run(["guard", "validate", "--schema", schema_path], stdin_text='{"n": 5}')
        self.assertEqual(rc_ok, 0)
        self.assertTrue(json.loads(out_ok)["valid"])

        rc_bad, out_bad = self._run(["guard", "validate", "--schema", schema_path], stdin_text='{"n": 0}')
        self.assertEqual(rc_bad, 1)
        self.assertFalse(json.loads(out_bad)["valid"])

    def test_ledger_attribute_subcommand(self):
        events = json.dumps([
            {"model": "gpt-4o", "input_tokens": 1000, "output_tokens": 1000, "session": "s1"},
        ])
        rc, out = self._run(["ledger", "attribute", "--by", "session"], stdin_text=events)
        self.assertEqual(rc, 0)
        rows = json.loads(out)
        self.assertEqual(rows[0]["key"], "s1")
        self.assertAlmostEqual(rows[0]["cost"], 0.0125, places=10)

    def test_citations_offline_subcommand(self):
        rc, out = self._run(
            ["citations"],
            stdin_text="See https://example.com/xxx and https://arxiv.org/abs/9999.BAD",
        )
        self.assertEqual(rc, 0)
        res = json.loads(out)
        self.assertIn("https://example.com/xxx", res["suspicious"])
        self.assertIn("arxiv:9999.BAD", res["suspicious"])

    def test_verify_and_review_delegation(self):
        rc, out = self._run(["verify", "check", "--cmd", f"{sys.executable} -c 'print(42)'", "--expect-substr", "42"])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["all_passed"])

        diff = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new\n"
        rc2, out2 = self._run(["review", "--summary-only"], stdin_text=diff)
        self.assertEqual(rc2, 0)
        self.assertEqual(json.loads(out2)[0]["file"], "app.py")

    def test_memory_and_read_subcommands(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "mem.db")
            rc_add, out_add = self._run(["memory", "--db", db, "add", "Alice shipped `v1`"])
            self.assertEqual(rc_add, 0)
            fid = json.loads(out_add)["id"]

            rc_rec, out_rec = self._run(["memory", "--db", db, "recall", "shipped", "--entity", "alice"])
            self.assertEqual(rc_rec, 0)
            self.assertEqual(json.loads(out_rec)[0]["id"], fid)

            rc_del, out_del = self._run(["memory", "--db", db, "delete", str(fid)])
            self.assertEqual(rc_del, 0)
            self.assertTrue(json.loads(out_del)["deleted"])

            sample = Path(tmp) / "hello.txt"
            sample.write_text("hi from cli", encoding="utf-8")
            rc_read, out_read = self._run(["read", "--root", tmp, "hello.txt"])
            self.assertEqual(rc_read, 0)
            self.assertEqual(json.loads(out_read), [{"type": "text", "text": "hi from cli"}])


if __name__ == "__main__":
    unittest.main()
