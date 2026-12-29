"""MCP server for agent-memory-core.

Thin wrapper over the pure-Python `memory.Memory` core. The MCP/FastMCP import
is guarded so the core module and its unittest suite work even when no MCP
runtime is installed.

Run:
    python3 server.py            # starts the MCP server (requires `mcp`)
Env:
    AGENT_MEMORY_DB    path to the SQLite db (resolved at runtime; default: ./agent_memory.db)
"""
from __future__ import annotations

import os
import threading
from typing import List, Optional

from memory import Memory

try:
    from mcp.server.fastmcp import FastMCP  # type: ignore

    _MCP_AVAILABLE = True
except Exception:  # pragma: no cover - exercised only without mcp installed
    FastMCP = None  # type: ignore
    _MCP_AVAILABLE = False

_LOCK = threading.RLock()
_MEMORY: Optional[Memory] = None
_MEMORY_PATH: Optional[str] = None


def _current_db_path() -> str:
    """Resolve AGENT_MEMORY_DB at runtime so env updates take effect cleanly."""
    return os.environ.get("AGENT_MEMORY_DB", "agent_memory.db")


def _get_memory() -> Memory:
    """Thread-safe lazy Memory accessor, rebinding if AGENT_MEMORY_DB changes."""
    global _MEMORY, _MEMORY_PATH
    with _LOCK:
        target = _current_db_path()
        if _MEMORY is not None and _MEMORY_PATH == target:
            return _MEMORY
        if _MEMORY is not None:
            _MEMORY.close()
        _MEMORY = Memory(target)
        _MEMORY_PATH = target
        return _MEMORY


def _reset_memory() -> None:
    """Close and clear the cached Memory instance (primarily for tests/cleanup)."""
    global _MEMORY, _MEMORY_PATH
    with _LOCK:
        if _MEMORY is not None:
            _MEMORY.close()
        _MEMORY = None
        _MEMORY_PATH = None


def add_fact(text: str, ts: Optional[float] = None) -> dict:
    """Store a natural-language fact; auto-extract entities. Returns id+entities."""
    with _LOCK:
        mem = _get_memory()
        fact_id = mem.add_fact(text, ts=ts)
        return {"id": fact_id, "entities": mem.entities_of(fact_id)}


def recall(query: str, limit: int = 5, entity: Optional[str] = None) -> List[dict]:
    """Recall facts ranked by keyword overlap with a recency tie-break."""
    with _LOCK:
        mem = _get_memory()
        return mem.recall(query, limit=limit, entity=entity)


def delete_fact(fact_id: int) -> dict:
    """Delete a stored fact by id. Returns {"id": fact_id, "deleted": bool}."""
    with _LOCK:
        mem = _get_memory()
        return {"id": fact_id, "deleted": mem.delete_fact(fact_id)}


def list_facts(limit: int = 50, offset: int = 0) -> List[dict]:
    """List stored facts ordered newest-first with pagination."""
    with _LOCK:
        mem = _get_memory()
        return mem.list_facts(limit=limit, offset=offset)


def build_server():
    """Construct and return a FastMCP server exposing memory tools."""
    if not _MCP_AVAILABLE:
        raise RuntimeError(
            "mcp/fastmcp is not installed. Install with `pip install mcp` "
            "to run the server. The core module (memory.py) works without it."
        )
    mcp = FastMCP("agent-memory-core")
    mcp.tool()(add_fact)
    mcp.tool()(recall)
    mcp.tool()(delete_fact)
    mcp.tool()(list_facts)
    return mcp


def main() -> None:  # pragma: no cover - runtime entrypoint
    server = build_server()
    server.run()


if __name__ == "__main__":  # pragma: no cover
    main()
