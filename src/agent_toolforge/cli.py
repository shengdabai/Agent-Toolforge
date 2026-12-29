"""Unified stdlib-first CLI for Agent Toolforge.

Wraps the 10 standalone products under ``products/`` without changing their
self-contained directory layout or adding any runtime dependencies.
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

from . import __version__

TOOLS: List[Dict[str, str]] = [
    {
        "slug": "mcp-slim-proxy",
        "kind": "mcp",
        "module_path": "products/mcp-slim-proxy/slim.py",
        "server_path": "products/mcp-slim-proxy/server.py",
        "summary": "Project fields, cap lists, and truncate strings in oversized MCP JSON responses",
    },
    {
        "slug": "agent-memory-core",
        "kind": "mcp",
        "module_path": "products/agent-memory-core/memory.py",
        "server_path": "products/agent-memory-core/server.py",
        "summary": "SQLite WAL cross-session fact store with indexed entity recall",
    },
    {
        "slug": "toolcall-guard",
        "kind": "mcp",
        "module_path": "products/toolcall-guard/guard.py",
        "server_path": "products/toolcall-guard/server.py",
        "summary": "Validate tool-call JSON-Schema subsets, generate hints, and repair broken JSON",
    },
    {
        "slug": "token-ledger",
        "kind": "mcp",
        "module_path": "products/token-ledger/src/ledger.py",
        "server_path": "products/token-ledger/src/server.py",
        "summary": "Attribute LLM token spend by session/model/tag and detect cost spikes",
    },
    {
        "slug": "multimodal-fs",
        "kind": "mcp",
        "module_path": "products/multimodal-fs/src/multimodal_fs/reader.py",
        "server_path": "products/multimodal-fs/src/multimodal_fs/server.py",
        "summary": "POSIX-bounded multimodal file reader for text, images, PDFs, and binaries",
    },
    {
        "slug": "checkpoint-resume",
        "kind": "skill",
        "module_path": "products/checkpoint-resume/checkpoint.py",
        "server_path": "",
        "summary": "Atomic single-write progress checkpoints with corruption quarantine",
    },
    {
        "slug": "verify-done",
        "kind": "skill",
        "module_path": "products/verify-done/verify.py",
        "server_path": "",
        "summary": "Timeout-bounded, output-capped completion checks and file read-back",
    },
    {
        "slug": "fresh-eyes-review",
        "kind": "skill",
        "module_path": "products/fresh-eyes-review/src/review.py",
        "server_path": "",
        "summary": "Adversarial fresh-context code review prompts with untrusted-diff fencing",
    },
    {
        "slug": "citation-verifier",
        "kind": "skill",
        "module_path": "products/citation-verifier/src/citations.py",
        "server_path": "",
        "summary": "Audit URLs, arXiv/DOI identifiers, and DNS-pinned SSRF-safe link status",
    },
    {
        "slug": "cron-guard",
        "kind": "skill",
        "module_path": "products/cron-guard/cronguard.py",
        "server_path": "",
        "summary": "Overlap-preventing locks, persistent spend caps, and locked JSONL audit logs",
    },
]


def _repo_root() -> Path:
    override = os.environ.get("AGENT_TOOLFORGE_ROOT")
    if override:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[2]


def _load_module_file(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_product_module(slug: str):
    root = _repo_root()
    if slug == "multimodal-fs":
        src_dir = str(root / "products" / "multimodal-fs" / "src")
        if src_dir not in sys.path:
            sys.path.insert(0, src_dir)
        return importlib.import_module("multimodal_fs")
    entry = next((t for t in TOOLS if t["slug"] == slug), None)
    if entry is None:
        raise KeyError(f"Unknown tool slug: {slug}")
    mod_path = root / entry["module_path"]
    safe_name = "_toolforge_" + slug.replace("-", "_")
    return _load_module_file(mod_path, safe_name)


def _read_text_input(path: Optional[str]) -> str:
    if path:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    return sys.stdin.read()


def _cmd_list(as_json: bool) -> int:
    if as_json:
        print(json.dumps(TOOLS, indent=2))
        return 0
    for tool in TOOLS:
        print(f"{tool['slug']:20s} [{tool['kind']:5s}]  {tool['summary']}")
    return 0


def _cmd_doctor(as_json: bool) -> int:
    root = _repo_root()
    results = []
    ok = True
    for tool in TOOLS:
        slug = tool["slug"]
        try:
            _load_product_module(slug)
            results.append({"slug": slug, "status": "ok"})
        except Exception as exc:
            ok = False
            results.append({"slug": slug, "status": "error", "error": str(exc)})

    extras = {}
    for pkg in ("mcp", "pypdf"):
        extras[pkg] = importlib.util.find_spec(pkg) is not None

    broken_symlinks = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {".git", ".venv", "venv", "__pycache__"}]
        for name in dirnames + filenames:
            full = Path(dirpath) / name
            if full.is_symlink() and not full.exists():
                broken_symlinks.append(str(full.relative_to(root)))
                ok = False

    report = {
        "version": __version__,
        "python": sys.version.split()[0],
        "ok": ok,
        "tools": results,
        "optional_extras": extras,
        "broken_symlinks": broken_symlinks,
    }
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        status = "OK" if ok else "ISSUES FOUND"
        print(f"agent-toolforge {__version__} (Python {report['python']}): {status}")
        for r in results:
            print(f"  - {r['slug']:20s} {r['status']}")
        print(
            "  extras: "
            + ", ".join(f"{k}={'installed' if v else 'not installed'}" for k, v in extras.items())
        )
        if broken_symlinks:
            print("  broken symlinks: " + ", ".join(broken_symlinks))
    return 0 if ok else 1


def _cmd_slim(args: argparse.Namespace) -> int:
    mod = _load_product_module("mcp-slim-proxy")
    payload = json.loads(_read_text_input(args.input))
    rules: Dict[str, Any] = {}
    if args.fields:
        rules["fields"] = [f.strip() for f in args.fields.split(",") if f.strip()]
    if args.max_items is not None:
        rules["max_items"] = args.max_items
    if args.max_chars is not None:
        rules["max_chars"] = args.max_chars
    if args.drop_nulls:
        rules["drop_nulls"] = True
    data, meta = mod.slim(payload, rules)
    print(json.dumps({"data": data, "meta": meta}, indent=2, ensure_ascii=False))
    return 0


def _cmd_guard(args: argparse.Namespace) -> int:
    mod = _load_product_module("toolcall-guard")
    raw = _read_text_input(args.input)
    if args.guard_action == "repair":
        ok, obj = mod.repair_json(raw)
        print(json.dumps({"repaired": ok, "value": obj}, indent=2, ensure_ascii=False))
        return 0 if ok else 1
    with open(args.schema, "r", encoding="utf-8") as fh:
        schema = json.load(fh)
    payload = json.loads(raw)
    errors = mod.validate(payload, schema)
    print(
        json.dumps(
            {
                "valid": not errors,
                "errors": errors,
                "hint": mod.correction_hint(errors),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0 if not errors else 1


def _cmd_ledger(args: argparse.Namespace) -> int:
    mod = _load_product_module("token-ledger")
    data = json.loads(_read_text_input(args.input))
    pricing = mod.load_pricing()
    if args.ledger_action == "cost":
        result = {"cost": mod.cost(data, pricing=pricing)}
    elif args.ledger_action == "attribute":
        result = mod.attribute(data, by=args.by, pricing=pricing)
    else:
        result = mod.detect_spikes(data, z=args.z)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def _cmd_citations(args: argparse.Namespace) -> int:
    mod = _load_product_module("citation-verifier")
    text = _read_text_input(args.input)
    if args.live:
        fetchers = _load_module_file(
            _repo_root() / "products" / "citation-verifier" / "src" / "fetchers.py",
            "_toolforge_citation_fetchers",
        )
        result = mod.audit(text, fetchers.http_fetcher)
    else:
        extracted = mod.extract_citations(text)
        result = {
            "urls": extracted["urls"],
            "sources": extracted["sources"],
            "suspicious": mod.find_suspicious(text, extracted["urls"]),
        }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def _cmd_memory(args: argparse.Namespace) -> int:
    mod = _load_product_module("agent-memory-core")
    with mod.Memory(args.db) as mem:
        if args.memory_action == "add":
            fid = mem.add_fact(args.text)
            out: Any = {"id": fid, "entities": mem.entities_of(fid)}
        elif args.memory_action == "recall":
            out = mem.recall(args.query, limit=args.limit, entity=args.entity)
        elif args.memory_action == "list":
            out = mem.list_facts(limit=args.limit, offset=args.offset)
        else:
            out = {"id": args.fact_id, "deleted": mem.delete_fact(args.fact_id)}
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def _cmd_read(args: argparse.Namespace) -> int:
    _load_product_module("multimodal-fs")
    access_mod = importlib.import_module("multimodal_fs.access")
    server_mod = importlib.import_module("multimodal_fs.server")
    access = access_mod.FileAccess(args.root)
    try:
        blocks = server_mod.read_authorized_blocks(access, args.path)
    finally:
        access.close()
    print(json.dumps(blocks, indent=2, ensure_ascii=False))
    if len(blocks) == 1 and blocks[0].get("type") == "text" and blocks[0].get("text", "").startswith("Error:"):
        return 1
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    """Unified Agent Toolforge console entry point."""
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Pass-through subcommands that own their own full CLI parsers.
    if raw_argv and raw_argv[0] == "verify":
        mod = _load_product_module("verify-done")
        return int(mod.main(raw_argv[1:]))
    if raw_argv and raw_argv[0] == "review":
        mod = _load_product_module("fresh-eyes-review")
        return int(mod.main(raw_argv[1:]))

    parser = argparse.ArgumentParser(
        prog="agent-toolforge",
        description="Zero-dependency stdlib-first CLI for the 10 Agent Toolforge utilities.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    list_p = sub.add_parser("list", help="List all 10 Agent Toolforge tools")
    list_p.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    doc_p = sub.add_parser("doctor", help="Check all 10 product cores, optional extras, and repo health")
    doc_p.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    sub.add_parser("verify", help="Delegate to verify-done CLI (check / read-back)")
    sub.add_parser("review", help="Delegate to fresh-eyes-review CLI")

    slim_p = sub.add_parser("slim", help="Shrink an oversized JSON payload via mcp-slim-proxy")
    slim_p.add_argument("--input", default=None, help="JSON file path (default: stdin)")
    slim_p.add_argument("--fields", default=None, help="Comma-separated field whitelist")
    slim_p.add_argument("--max-items", type=int, default=None, help="Maximum list length")
    slim_p.add_argument("--max-chars", type=int, default=None, help="Maximum string length")
    slim_p.add_argument("--drop-nulls", action="store_true", help="Drop keys whose value is null")

    guard_p = sub.add_parser("guard", help="Validate or repair JSON tool-call payloads via toolcall-guard")
    guard_sub = guard_p.add_subparsers(dest="guard_action", required=True)
    gr_p = guard_sub.add_parser("repair", help="Repair broken JSON")
    gr_p.add_argument("--input", default=None, help="Raw input file (default: stdin)")
    gv_p = guard_sub.add_parser("validate", help="Validate JSON payload against a schema")
    gv_p.add_argument("--schema", required=True, help="Path to JSON-Schema file")
    gv_p.add_argument("--input", default=None, help="JSON payload file (default: stdin)")

    ledger_p = sub.add_parser("ledger", help="Attribute LLM cost or detect spikes via token-ledger")
    ledger_sub = ledger_p.add_subparsers(dest="ledger_action", required=True)
    lc_p = ledger_sub.add_parser("cost", help="Calculate cost of a single JSON event")
    lc_p.add_argument("--input", default=None)
    la_p = ledger_sub.add_parser("attribute", help="Attribute cost across a JSON list of events")
    la_p.add_argument("--by", default="session", choices=["session", "model", "tag"])
    la_p.add_argument("--input", default=None)
    ls_p = ledger_sub.add_parser("spikes", help="Detect cost anomalies in a JSON series")
    ls_p.add_argument("--z", type=float, default=2.0)
    ls_p.add_argument("--input", default=None)

    cit_p = sub.add_parser("citations", help="Audit citations in text via citation-verifier")
    cit_p.add_argument("--input", default=None, help="Text file path (default: stdin)")
    cit_p.add_argument("--live", action="store_true", help="Perform live SSRF-safe HTTP checks")

    mem_p = sub.add_parser("memory", help="Manage facts in SQLite via agent-memory-core")
    mem_p.add_argument("--db", required=True, help="Path to SQLite database")
    mem_sub = mem_p.add_subparsers(dest="memory_action", required=True)
    ma_p = mem_sub.add_parser("add", help="Add a natural-language fact")
    ma_p.add_argument("text")
    mr_p = mem_sub.add_parser("recall", help="Recall matching facts")
    mr_p.add_argument("query")
    mr_p.add_argument("--limit", type=int, default=5)
    mr_p.add_argument("--entity", default=None)
    ml_p = mem_sub.add_parser("list", help="List facts newest-first")
    ml_p.add_argument("--limit", type=int, default=50)
    ml_p.add_argument("--offset", type=int, default=0)
    md_p = mem_sub.add_parser("delete", help="Delete a fact by id")
    md_p.add_argument("fact_id", type=int)

    read_p = sub.add_parser("read", help="Read a file inside an authorized root via multimodal-fs")
    read_p.add_argument("--root", required=True, help="Authorized directory root")
    read_p.add_argument("path", help="Relative or scoped path inside --root")

    args = parser.parse_args(raw_argv)
    try:
        if args.command == "list":
            return _cmd_list(args.as_json)
        if args.command == "doctor":
            return _cmd_doctor(args.as_json)
        if args.command == "slim":
            return _cmd_slim(args)
        if args.command == "guard":
            return _cmd_guard(args)
        if args.command == "ledger":
            return _cmd_ledger(args)
        if args.command == "citations":
            return _cmd_citations(args)
        if args.command == "memory":
            return _cmd_memory(args)
        if args.command == "read":
            return _cmd_read(args)
    except (OSError, ValueError, TypeError, PermissionError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
