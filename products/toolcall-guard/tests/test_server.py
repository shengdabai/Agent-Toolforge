"""Tests for toolcall-guard MCP server (graceful degradation + mock FastMCP)."""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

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


class ToolcallGuardServerTests(unittest.TestCase):
    def test_build_server_degrades_gracefully_without_mcp(self):
        with patch.object(server, "_MCP_AVAILABLE", False):
            with self.assertRaisesRegex(RuntimeError, "mcp"):
                server.build_server()

    def test_build_server_registers_and_invokes_all_tools(self):
        with patch.object(server, "_MCP_AVAILABLE", True), patch.object(
            server, "FastMCP", FakeFastMCP
        ):
            app = server.build_server()
            self.assertEqual(app.name, "toolcall-guard")
            self.assertEqual(
                set(app.tools.keys()),
                {"validate_call", "repair_call_json"},
            )

            schema = {
                "type": "object",
                "required": ["limit"],
                "additionalProperties": False,
                "properties": {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                },
            }
            valid_res = app.tools["validate_call"]("search", {"limit": 10}, schema)
            self.assertTrue(valid_res["valid"])
            self.assertEqual(valid_res["errors"], [])

            bad_res = app.tools["validate_call"]("search", {"limit": 200, "extra": 1}, schema)
            self.assertFalse(bad_res["valid"])
            self.assertEqual(len(bad_res["errors"]), 2)
            self.assertIn("limit", bad_res["hint"])
            self.assertIn("extra", bad_res["hint"])

            repaired = app.tools["repair_call_json"]("```json\n{'flag': True,}\n```")
            self.assertEqual(repaired, {"repaired": True, "value": {"flag": True}})


if __name__ == "__main__":
    unittest.main()
