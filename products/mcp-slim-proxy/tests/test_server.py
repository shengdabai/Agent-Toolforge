"""Tests for mcp-slim-proxy MCP server (graceful degradation + mock FastMCP)."""
import os
import sys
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


class McpSlimProxyServerTests(unittest.TestCase):
    def test_build_server_degrades_gracefully_without_mcp(self):
        with patch.object(server, "_MCP_AVAILABLE", False):
            with self.assertRaisesRegex(RuntimeError, "mcp"):
                server.build_server()

    def test_build_server_registers_and_invokes_slim_response(self):
        with patch.object(server, "_MCP_AVAILABLE", True), patch.object(
            server, "FastMCP", FakeFastMCP
        ):
            app = server.build_server()
            self.assertEqual(app.name, "mcp-slim-proxy")
            self.assertIn("slim_response", app.tools)

            payload = {
                "items": [
                    {"id": i, "title": f"Issue {i}", "body": "x" * 200, "extra": None}
                    for i in range(10)
                ],
                "debug": {"trace": "noise" * 100},
            }
            result = app.tools["slim_response"](
                payload,
                {
                    "fields": ["items.id", "items.title", "items.body"],
                    "max_items": 2,
                    "max_chars": 20,
                    "drop_nulls": True,
                },
            )
            self.assertIn("data", result)
            self.assertIn("meta", result)
            self.assertEqual(len(result["data"]["items"]), 2)
            self.assertNotIn("debug", result["data"])
            self.assertGreater(result["meta"]["reduction_pct"], 50.0)


if __name__ == "__main__":
    unittest.main()
