# Tool Selection Criteria & Engineering Principles

Agent Toolforge focuses on ten high-leverage failure modes that repeatedly break
production AI agent workflows. Rather than shipping a monolithic framework, each
tool isolates one operational failure boundary into a standalone, testable
standard-library Python core.

## Selected Toolkit (10 Tools)

| Slug | Type | Target Failure Mode | Core Guarantee |
| --- | --- | --- | --- |
| `mcp-slim-proxy` | MCP Server | Oversized JSON tool responses blowing up context windows | Deterministic field projection, list capping, string truncation, and token savings telemetry |
| `agent-memory-core` | MCP Server | Loss of architectural facts and decisions across sessions | SQLite (WAL) fact store with indexed case-insensitive entity filtering and recency tie-breaking |
| `toolcall-guard` | MCP Server | Malformed arguments and broken JSON causing infinite retry loops | Strict JSON-Schema subset validation, targeted field hints, and bounded JSON repair |
| `token-ledger` | MCP Server | Opaque aggregate LLM bills without per-session or tag attribution | Strict per-event cost derivation, BYOK/custom pricing overrides, and z-score spike detection |
| `multimodal-fs` | MCP Server | Plain-text filesystem readers corrupting images and PDFs | POSIX `O_NOFOLLOW`/`dir_fd` file boundary with magic-byte classification and bounded reads |
| `checkpoint-resume` | Agent Skill | Long batch jobs crashing mid-run and restarting from item zero | Atomic single-write checkpoints with corrupt-file quarantine and idempotent item tracking |
| `verify-done` | Agent Skill | Agents claiming completion without running verifiable checks | Timeout-bounded, output-capped check runner (`shell=False` argv mode) and file read-back |
| `fresh-eyes-review` | Agent Skill | Same-session self-reviews rubber-stamping defects | Adversarial review prompts with dynamic fence escaping and untrusted-data boundaries |
| `citation-verifier` | Agent Skill | Fabricated URLs, placeholder paths, and malformed paper IDs | Deterministic URL/arXiv/DOI auditing plus DNS-pinned SSRF-safe HTTP/Wayback fetchers |
| `cron-guard` | Agent Skill | Overlapping scheduled agent runs and runaway overnight spend | Advisory-locked liveness-aware mutexes, persistent spend caps, and locked JSONL audit logs |

## Engineering Principles

Every tool in Agent Toolforge adheres to four non-negotiable constraints:

1. **Zero required runtime dependencies.** Every core module runs on the Python
   standard library (`>=3.10`) with zero network calls in core unit tests.
   Optional extras (`mcp` for MCP stdio servers, `pypdf` for PDF text extraction)
   degrade cleanly when absent.
2. **Thin adapter separation.** MCP servers (`server.py`) and skill protocols
   (`SKILL.md`) stay thin wrappers over pure, deterministic Python modules so
   behavior is verifiable without launching an agent runtime.
3. **Fail-closed input contracts.** Malformed types (e.g., `bool` passed as
   `int`, `NaN`/`Infinity`, unknown schema types, negative budgets, empty checks
   when required) raise explicit errors or return structured failures instead of
   silently succeeding.
4. **Independent and unified execution.** Every product directory under
   `products/<slug>/` can be copied, imported, and tested standalone, while the
   repository root provides a unified `pyproject.toml`, `agent-toolforge` CLI,
   and multi-version CI matrix.

See [docs/PROBLEM_CATALOG.md](PROBLEM_CATALOG.md) for the broader engineering
problem taxonomy from which these ten tools were prioritized.
