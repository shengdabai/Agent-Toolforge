"""Tests for agent-memory-core MCP server (graceful degradation, mock FastMCP, thread safety)."""
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402


class FakeFastMCP:
    def __init__(self, name):
        self.name = name
        self.tools = {}

    def tool(self):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn
        return decorator


class AgentMemoryServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_a = os.path.join(self.tmp.name, "a.db")
        self.db_b = os.path.join(self.tmp.name, "b.db")
        self._old_env = os.environ.get("AGENT_MEMORY_DB")
        server._reset_memory()

    def tearDown(self):
        server._reset_memory()
        if self._old_env is None:
            os.environ.pop("AGENT_MEMORY_DB", None)
        else:
            os.environ["AGENT_MEMORY_DB"] = self._old_env
        self.tmp.cleanup()

    def test_build_server_degrades_gracefully_without_mcp(self):
        with patch.object(server, "_MCP_AVAILABLE", False):
            with self.assertRaisesRegex(RuntimeError, "mcp"):
                server.build_server()

    def test_build_server_registers_and_invokes_all_tools(self):
        os.environ["AGENT_MEMORY_DB"] = self.db_a
        with patch.object(server, "_MCP_AVAILABLE", True), patch.object(
            server, "FastMCP", FakeFastMCP
        ):
            app = server.build_server()
            self.assertEqual(app.name, "agent-memory-core")
            self.assertEqual(
                set(app.tools.keys()),
                {"add_fact", "recall", "delete_fact", "list_facts"},
            )

            created = app.tools["add_fact"]("Alice deployed `payments-api`", ts=100.0)
            self.assertIn("id", created)
            self.assertIn("Alice", created["entities"])
            self.assertIn("payments-api", created["entities"])

            recalled = app.tools["recall"]("payments deployed", entity="alice")
            self.assertEqual(len(recalled), 1)
            self.assertEqual(recalled[0]["id"], created["id"])

            listed = app.tools["list_facts"](limit=10, offset=0)
            self.assertEqual(len(listed), 1)

            deleted = app.tools["delete_fact"](created["id"])
            self.assertEqual(deleted, {"id": created["id"], "deleted": True})
            self.assertEqual(app.tools["list_facts"](), [])

    def test_db_path_resolved_at_runtime_not_import_time(self):
        os.environ["AGENT_MEMORY_DB"] = self.db_a
        server.add_fact("Fact in DB A", ts=1.0)
        self.assertEqual(len(server.list_facts()), 1)

        os.environ["AGENT_MEMORY_DB"] = self.db_b
        self.assertEqual(server.list_facts(), [])
        server.add_fact("Fact in DB B", ts=2.0)
        self.assertEqual(len(server.list_facts()), 1)
        self.assertIn("DB B", server.list_facts()[0]["text"])

    def test_concurrent_thread_access_is_serialized(self):
        os.environ["AGENT_MEMORY_DB"] = self.db_a

        def worker(idx):
            res = server.add_fact(f"Worker{idx} completed batch job", ts=float(idx))
            recalled = server.recall("batch job", limit=5)
            return res["id"], len(recalled)

        with ThreadPoolExecutor(max_workers=6) as pool:
            outputs = list(pool.map(worker, range(18)))

        self.assertEqual(len({fid for fid, _ in outputs}), 18)
        self.assertEqual(len(server.list_facts(limit=50)), 18)


if __name__ == "__main__":
    unittest.main()
