"""Tests for token-ledger MCP server (graceful degradation + mock FastMCP)."""
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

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


class TokenLedgerServerTests(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("TOKEN_LEDGER_PRICING_JSON", None)

    def test_build_server_degrades_gracefully_without_mcp(self):
        with patch.object(server, "_MCP_AVAILABLE", False):
            with self.assertRaisesRegex(RuntimeError, "mcp"):
                server.build_server()

    def test_build_server_registers_and_invokes_all_tools(self):
        with patch.object(server, "_MCP_AVAILABLE", True), patch.object(
            server, "FastMCP", FakeFastMCP
        ):
            app = server.build_server()
            self.assertEqual(app.name, "token-ledger")
            self.assertEqual(
                set(app.tools.keys()),
                {"attribute_cost", "event_cost", "find_spikes"},
            )

            c = app.tools["event_cost"](
                {"model": "gpt-4o", "input_tokens": 1000, "output_tokens": 1000}
            )
            self.assertAlmostEqual(c, 0.0125, places=10)

            attr = app.tools["attribute_cost"](
                [
                    {"model": "gpt-4o", "input_tokens": 1000, "output_tokens": 0, "session": "s1"},
                    {"model": "gpt-4o-mini", "input_tokens": 2000, "output_tokens": 0, "session": "s2"},
                ],
                by="session",
            )
            self.assertEqual([row["key"] for row in attr], ["s1", "s2"])

            series = [{"key": f"s{i}", "cost": 1.0} for i in range(10)] + [
                {"key": "outlier", "cost": 50.0}
            ]
            spikes = app.tools["find_spikes"](series, z=2.0)
            self.assertEqual([s["key"] for s in spikes], ["outlier"])

    def test_env_var_and_per_call_pricing_override(self):
        os.environ["TOKEN_LEDGER_PRICING_JSON"] = json.dumps(
            {"byok-model": {"input": 0.01, "output": 0.02}}
        )
        with patch.object(server, "_MCP_AVAILABLE", True), patch.object(
            server, "FastMCP", FakeFastMCP
        ):
            app = server.build_server()
            # Env override works out of the box.
            ev = {"model": "byok-model", "input_tokens": 1000, "output_tokens": 1000, "session": "s1"}
            self.assertAlmostEqual(app.tools["event_cost"](ev), 0.03, places=10)

            # Per-call pricing parameter takes precedence over env var.
            custom = {"byok-model": {"input": 0.05, "output": 0.10}}
            self.assertAlmostEqual(app.tools["event_cost"](ev, pricing=custom), 0.15, places=10)
            attr = app.tools["attribute_cost"]([ev], by="session", pricing=custom)
            self.assertAlmostEqual(attr[0]["cost"], 0.15, places=10)

    def test_invalid_env_pricing_json_raises_value_error(self):
        os.environ["TOKEN_LEDGER_PRICING_JSON"] = "{broken-json"
        with patch.object(server, "_MCP_AVAILABLE", True), patch.object(
            server, "FastMCP", FakeFastMCP
        ):
            app = server.build_server()
            with self.assertRaises(ValueError):
                app.tools["event_cost"]({"model": "gpt-4o", "input_tokens": 10})


if __name__ == "__main__":
    unittest.main()
