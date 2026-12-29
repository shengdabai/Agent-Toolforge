# Contributing to Agent Toolforge

Thank you for your interest in improving Agent Toolforge. Every tool in this
repository follows a strict stdlib-first engineering standard so developers and
agents can inspect, test, and run it anywhere without dependency bloat.

## Core Rules

1. **Zero required runtime dependencies.** All 10 product cores and the unified
   `agent-toolforge` CLI must run on the Python standard library (`>=3.10`).
   Optional extras (`mcp`, `pypdf`) must remain strictly lazy-imported and
   degrade gracefully when absent.
2. **Preserve standalone execution.** Every product under `products/<slug>/`
   must remain self-contained and testable directly from its own directory
   without installing the root package.
3. **Fail closed on malformed inputs.** Reject ambiguous or dangerous values
   (`bool` as `int`, `NaN`/`Infinity`, negative budgets, unknown schema types,
   symlink escapes) with explicit exceptions or structured error responses.
4. **No bytecode, no secrets, no local paths.** Always run tests with
   `PYTHONDONTWRITEBYTECODE=1` / `python3 -B`, never commit `.env*` or private
   keys, and never include machine-local absolute paths in code or docs.

## Running the Test Suite

Run all 10 product suites and the root CLI tests using only the Python standard
library:

```bash
# Root CLI integration tests
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -p 'test_*.py' -v

# All 10 standalone product suites
for d in products/*/; do
  echo "=== $d ==="
  (cd "$d" && PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -p 'test_*.py' -v)
done
```

Optional developer tools (pinned in `requirements-dev.txt` and `uv.lock`):

```bash
uv sync --extra dev
ruff check src tests products
```

## Pull Request Checklist

- [ ] New behavior includes unit tests that fail before the fix and pass after.
- [ ] All 10 product suites and root CLI tests pass under `PYTHONDONTWRITEBYTECODE=1`.
- [ ] MCP server changes include both missing-`mcp` degradation and mock
      `FastMCP` registration tests.
- [ ] Relevant product `README.md` / `SPEC.md` and `CHANGELOG.md` are updated.
- [ ] No broken symlinks, `__pycache__`, or machine-local paths are introduced.

Questions or ideas? Open an issue on GitHub or reach out via
[https://zturnsgo.com](https://zturnsgo.com).
