# Agent Toolforge

[![CI](https://github.com/shengdabai/Agent-Toolforge/actions/workflows/test.yml/badge.svg)](https://github.com/shengdabai/Agent-Toolforge/actions/workflows/test.yml)
[![Python 3.10–3.13](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue.svg)](pyproject.toml)
[![Zero Dependencies](https://img.shields.io/badge/runtime%20deps-stdlib%20only-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**Zero-dependency, stdlib-first Python engineering toolkit for reliable AI agents.**

Agent Toolforge packages **5 MCP servers** and **5 Agent skills** that solve the
highest-frequency operational failures in production agent workflows: oversized
MCP payloads, cross-session amnesia, tool-call retry loops, unattributed LLM
spend, broken multimodal file reads, mid-batch crashes, unverified "done"
claims, weak self-reviews, fabricated citations, and runaway scheduled jobs.

Every product runs standalone on the Python standard library (`>=3.10`) with
fail-closed input validation, explicit security boundaries, and offline
standard-library test suites. Built and maintained by the
[zturnsgo.com](https://zturnsgo.com) agent engineering ecosystem.

---

## Capability Matrix

### MCP Servers (5)

| Tool | Core Capability | Hardened Safety / Reliability Boundary | Server Entry Point |
| --- | --- | --- | --- |
| [`mcp-slim-proxy`](products/mcp-slim-proxy/README.md) | Field projection (dotted paths), list capping, string truncation, null stripping, token-savings telemetry | Rejects malformed rules/negative limits; never mutates input payloads | `products/mcp-slim-proxy/server.py` |
| [`agent-memory-core`](products/agent-memory-core/README.md) | Cross-session SQLite fact storage, auto entity extraction, `recall`, `list_facts`, `delete_fact` | SQLite WAL + `busy_timeout=5000` + `foreign_keys=ON`, `LOWER(entity)` expression index, batched recall (no N+1), thread-locked runtime DB path | `products/agent-memory-core/server.py` |
| [`toolcall-guard`](products/toolcall-guard/README.md) | JSON-Schema subset validator, targeted field hints, best-effort JSON repair | Strict `type`/`items`/`additionalProperties`/`minimum`/`maximum`/`minLength`/`maxLength`, rejects unknown `type`, `MAX_INPUT_CHARS` cap, repairs fences/comments/Python literals | `products/toolcall-guard/server.py` |
| [`token-ledger`](products/token-ledger/README.md) | Per-event LLM cost derivation, session/model/tag attribution, z-score spike detection | Dated reference pricing + `TOKEN_LEDGER_PRICING_JSON` + per-call BYOK `pricing`, rejects `bool`/negative/`NaN`/`Inf`/unknown models | `products/token-ledger/src/server.py` |
| [`multimodal-fs`](products/multimodal-fs/README.md) | Magic-byte classification & structured reading for text, images (base64 + MIME), PDFs, and binaries | POSIX `O_NOFOLLOW`/`dir_fd` root boundary, blocks symlinks/hardlinks/FIFOs/secret files, 8 MiB read cap, `[TRUNCATED]` PDF markers | `python3 -m multimodal_fs.server --root <dir>` |

### Agent Skills & Helpers (5)

| Tool | Core Capability | Hardened Safety / Reliability Boundary | Standalone Module / CLI |
| --- | --- | --- | --- |
| [`checkpoint-resume`](products/checkpoint-resume/README.md) | Crash-survivable JSON progress checkpoints for long batch loops | Atomic single-write `complete_item()`, `fsync` + `os.replace`, corrupt-file quarantine, stat-cached O(1) warm reads | `products/checkpoint-resume/checkpoint.py` |
| [`verify-done`](products/verify-done/README.md) | Turn "I'm done" into command-check & file read-back evidence | Preferred `list[str]` argv (`shell=False`), configurable timeout + process-group kill, 1 MiB output cap, `require_non_empty=True` | `products/verify-done/verify.py` |
| [`fresh-eyes-review`](products/fresh-eyes-review/README.md) | Adversarial fresh-context review prompts & hunk-aware unified diff parser | Dynamic backtick fence (`max_backticks + 1`), explicit untrusted-data prompt-injection boundary, `max_diff_chars` truncation | `products/fresh-eyes-review/src/review.py` |
| [`citation-verifier`](products/citation-verifier/README.md) | URL / `[Source: ...]` extraction, placeholder & arXiv/DOI audit, HTTP + Wayback checks | DNS-pinned SSRF-safe socket connector rejecting private/loopback/link-local/NAT64 IPs and private redirects | `products/citation-verifier/src/citations.py` |
| [`cron-guard`](products/cron-guard/README.md) | Overlap locks, persistent spend caps, and JSONL audit trails for cron/launchd jobs | `0600` private state, symlink/FIFO rejection, mutex-serialized `audit_log`, `skip_corrupt` reader, error-run cost accounting | `products/cron-guard/cronguard.py` |

---

## Quickstart

### 1. Run standalone (zero install)

Every tool works directly from a git clone with Python 3.10+:

```bash
git clone https://github.com/shengdabai/Agent-Toolforge.git
cd Agent-Toolforge

# Run root CLI integration tests (stdlib only)
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -p 'test_*.py' -v

# Run any individual product suite
cd products/verify-done
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -p 'test_*.py' -v
```

### 2. Install the unified CLI (optional extras)

```bash
# Core CLI only (zero external packages)
pip install -e .

# Optional extras for running MCP servers and PDF text extraction
pip install -e ".[mcp]"        # adds optional mcp SDK for the 5 MCP servers
pip install -e ".[pdf]"        # adds optional pypdf for multimodal-fs PDF text
pip install -e ".[all]"        # both optional extras
```

```bash
agent-toolforge list
agent-toolforge doctor
agent-toolforge verify check --cmd "python3 -m unittest" --expect-substr "OK"
git diff | agent-toolforge review --context "Release verification"
echo "{'flag': True,}" | agent-toolforge guard repair
```

---

## Copy-Paste MCP Configuration

Use the snippet below with **Claude Desktop**, **Claude Code** (`.mcp.json`),
**Cursor** (`.cursor/mcp.json`), or **Codex CLI** (`mcp_servers`). Replace
`<REPO_PATH>` and `<WORKSPACE_DIR>` with your local checkout paths after
installing `pip install -e ".[mcp]"`:

```json
{
  "mcpServers": {
    "mcp-slim-proxy": {
      "command": "python3",
      "args": ["<REPO_PATH>/products/mcp-slim-proxy/server.py"]
    },
    "agent-memory-core": {
      "command": "python3",
      "args": ["<REPO_PATH>/products/agent-memory-core/server.py"],
      "env": {
        "AGENT_MEMORY_DB": "<WORKSPACE_DIR>/.agent_memory.db"
      }
    },
    "toolcall-guard": {
      "command": "python3",
      "args": ["<REPO_PATH>/products/toolcall-guard/server.py"]
    },
    "token-ledger": {
      "command": "python3",
      "args": ["<REPO_PATH>/products/token-ledger/src/server.py"],
      "env": {
        "TOKEN_LEDGER_PRICING_JSON": "{\"my-byok-model\": {\"input\": 0.002, \"output\": 0.008}}"
      }
    },
    "multimodal-fs": {
      "command": "python3",
      "args": ["-m", "multimodal_fs.server", "--root", "<WORKSPACE_DIR>"],
      "env": {
        "PYTHONPATH": "<REPO_PATH>/products/multimodal-fs/src"
      }
    }
  }
}
```

---

## Architecture & Verification

- **Standalone + Unified:** Each tool lives in `products/<slug>/` with its own
  `README.md`, `SPEC.md`, and `tests/`. Installing the root `pyproject.toml`
  adds the `agent-toolforge` CLI without breaking per-folder execution.
- **Reproducible optional extras:** Cross-platform optional dependencies are
  pinned in [`uv.lock`](uv.lock) and [`requirements-dev.txt`](requirements-dev.txt),
  while `pyproject.toml` keeps `dependencies = []`.
- **Multi-version CI:** [GitHub Actions](.github/workflows/test.yml) tests all
  10 products and the root CLI across Python 3.10, 3.11, 3.12, and 3.13, plus
  an automated hygiene & broken-symlink gate.

## Documentation & Ecosystem

- **Project Hub & Guides:** [https://zturnsgo.com](https://zturnsgo.com)
- **LLM / GEO Index:** [`llms.txt`](llms.txt)
- **Selection Criteria:** [`docs/SELECTION.md`](docs/SELECTION.md)
- **Failure-Mode Catalog:** [`docs/PROBLEM_CATALOG.md`](docs/PROBLEM_CATALOG.md)
- **Security Policy:** [`SECURITY.md`](SECURITY.md) (`tony@zturnsgo.com`)
- **Contributing Guide:** [`CONTRIBUTING.md`](CONTRIBUTING.md)
- **Changelog:** [`CHANGELOG.md`](CHANGELOG.md)

## License

[MIT](LICENSE) — Copyright (c) 2026 Tony Sheng ([@shengdabai](https://github.com/shengdabai)) · [zturnsgo.com](https://zturnsgo.com)
