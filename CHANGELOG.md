# Changelog

All notable changes to Agent Toolforge are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-29

### Added
- **Unified packaging & CLI:** Added root `pyproject.toml` (Python `>=3.10`,
  zero required runtime dependencies, optional `[mcp]`/`[pdf]`/`[dev]` extras),
  `uv.lock`, `requirements-dev.txt`, and the `agent-toolforge` console CLI
  (`list`, `doctor`, `verify`, `review`, `slim`, `guard`, `ledger`, `citations`,
  `memory`, `read`) with root integration tests in `tests/test_cli.py`.
- **Full MCP server test coverage:** Added `tests/test_server.py` across all
  five MCP servers (`agent-memory-core`, `mcp-slim-proxy`, `multimodal-fs`,
  `token-ledger`, `toolcall-guard`) verifying graceful degradation without `mcp`
  and full tool registration/invocation via mock `FastMCP`.
- **`agent-memory-core`:** Added `delete_fact` and `list_facts` APIs and MCP
  tools, SQLite WAL mode, `busy_timeout=5000`, `foreign_keys=ON`, and thread
  locking in `server.py`.
- **`checkpoint-resume`:** Added atomic `Checkpoint.complete_item(item_id, next_index, state)`
  with a stat-validated in-memory cache that eliminates `O(N^2)` disk re-reads.
- **`verify-done` & `fresh-eyes-review`:** Added standalone stdlib CLI entry
  points (`verify.py` and `src/review.py`).
- **OSS trust & GEO:** Added `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`,
  `llms.txt`, and `docs/PROBLEM_CATALOG.md`, and upgraded `.github/workflows/test.yml`
  to a Python 3.10–3.13 matrix plus automated repo hygiene checks.

### Changed
- **`verify-done`:** Hardened `_default_runner` with configurable timeout
  (default 60s), process-group cleanup on timeout, 1 MiB rolling output cap,
  preferred `list[str]` argv execution (`shell=False`), and `require_non_empty`.
- **`token-ledger`:** Added dated public reference pricing (`PRICING_AS_OF`),
  `TOKEN_LEDGER_PRICING_JSON` env override, per-call `pricing` MCP parameter,
  and strict `ValueError` validation rejecting `bool`, negative values,
  `NaN`/`Infinity`, and non-numeric strings in `_as_int` and `detect_spikes`.
- **`multimodal-fs`:** Expanded `SECRET_NAMES` and `SECRET_DIRS`, removed
  `.env` from `_TEXT_EXTS`, added default `max_bytes=8 MiB` enforcement in
  `reader.read_path`, surfaced `[TRUNCATED at ... chars]` markers in
  `server.py`, and computed exact PDF `xref`/`startxref` offsets in tests for
  zero `pypdf` warnings.
- **`agent-memory-core`:** Replaced `idx_entities_lower` with a true expression
  index `ON entities (LOWER(entity))` (with automatic legacy DB migration),
  eliminated `recall()` N+1 entity queries via `[:limit]` slicing + single `IN`
  batch fetch, and moved `AGENT_MEMORY_DB` lookup to runtime.
- **`toolcall-guard`:** Implemented `items`, `additionalProperties`,
  `minimum`/`maximum`, `minLength`/`maxLength`, fail-closed rejection of unknown
  `type` names (such as `"int"`), `MAX_INPUT_CHARS` enforcement, Markdown fence
  stripping, `//` comment stripping, Python `True`/`False`/`None` literal repair,
  and `build_server()` refactoring in `server.py`.
- **`fresh-eyes-review`:** Added dynamic Markdown backtick fence length
  (`max_backticks + 1`), explicit untrusted-data prompt-injection boundary, and
  `max_diff_chars` truncation preserving full blast-radius summaries.
- **`cron-guard`:** Rejected `bool` in `cap`/`spend`, fixed trailing-colon
  `PYTHONPATH` expansion in `wrapper.sh`, serialized `audit_log` under an
  advisory mutex, added `read_audit_log(skip_corrupt=False)`, and logged
  `cost`/`total` on `"error"` audit records.
- **`citation-verifier`:** Updated `_USER_AGENT` URL to
  `https://github.com/shengdabai/Agent-Toolforge`.

### Removed
- Removed broken symlink `products/.omc/state`, internal research draft, and
  local environment notes from `.gitignore` and `docs/SELECTION.md`.
