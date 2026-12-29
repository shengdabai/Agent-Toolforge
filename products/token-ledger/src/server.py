"""Thin MCP server wrapping the token-ledger core.

The core logic lives in ledger.py (pure stdlib, fully testable without this
file). MCP is an optional dependency: if it cannot be imported, the core
remains usable and its tests still pass.

Pricing resolution order (USD per 1,000 tokens):
    1. Dated built-in public reference table (`ledger.PRICING`, as of `PRICING_AS_OF`)
    2. `TOKEN_LEDGER_PRICING_JSON` environment variable (JSON object override, read at call time)
    3. Optional per-call `pricing` tool parameter (highest precedence — use for BYOK / custom rates)
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional

from ledger import (
    PRICING,
    PRICING_AS_OF,
    PRICING_ENV_VAR,
    attribute,
    cost,
    detect_spikes,
    load_pricing,
)

try:
    from mcp.server.fastmcp import FastMCP

    _MCP_AVAILABLE = True
except Exception:  # pragma: no cover - exercised only when mcp is absent
    FastMCP = None  # type: ignore
    _MCP_AVAILABLE = False


def build_server():
    """Construct and return the FastMCP server. Raises if mcp is unavailable."""
    if not _MCP_AVAILABLE:
        raise RuntimeError(
            "The 'mcp' package is not installed. Install it with "
            "`pip install mcp` to run the server; the ledger core works "
            "without it."
        )

    mcp = FastMCP("token-ledger")

    @mcp.tool()
    def attribute_cost(
        events: List[Mapping],
        by: str = "session",
        pricing: Optional[Dict[str, Dict[str, float]]] = None,
    ) -> List[dict]:
        """Attribute total spend across events, grouped by session/model/tag.

        Uses dated public reference pricing (PRICING_AS_OF) merged with
        TOKEN_LEDGER_PRICING_JSON and optional per-call BYOK/custom `pricing`.
        """
        effective_pricing = load_pricing(override=pricing)
        return attribute(events, by=by, pricing=effective_pricing)

    @mcp.tool()
    def event_cost(
        event: Mapping,
        pricing: Optional[Dict[str, Dict[str, float]]] = None,
    ) -> float:
        """Return the USD cost of a single event using resolved pricing.

        Override reference rates via TOKEN_LEDGER_PRICING_JSON or `pricing`
        for BYOK / enterprise contract pricing.
        """
        effective_pricing = load_pricing(override=pricing)
        return cost(event, effective_pricing)

    @mcp.tool()
    def find_spikes(series: List[Mapping], z: float = 2.0) -> List[dict]:
        """Flag cost-series points exceeding mean + z*stddev as spikes."""
        return detect_spikes(series, z=z)

    return mcp


def main() -> None:  # pragma: no cover - process entry point
    build_server().run()


if __name__ == "__main__":  # pragma: no cover
    main()
