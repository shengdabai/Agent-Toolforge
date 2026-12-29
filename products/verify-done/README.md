# verify-done

Prove a task is actually done before claiming it. A Claude Code / agent skill
plus a stdlib-only Python helper that turns "I'm done" into evidence.

> "14,400 tests green while the money bled." Writing code is not the same as the
> code working.

## What it does

- **`run_checks`** — run a batch of verification checks (build, tests, smoke
  test, ...) and return a per-check pass/fail report with an aggregate verdict.
  An `expect_substr` guard catches the "exit 0 but wrong output" trap.
- **`read_back`** — confirm a file you just wrote actually exists and contains
  the content you intended.
- **`SKILL.md`** — a three-step verification protocol (read-back →
  restart-aware → smoke test) that an agent loads before claiming completion.

## Install

No installation needed for the core logic — it is pure Python standard library.

- **As a skill:** copy this directory into your skills folder (e.g.
  `~/.claude/skills/verify-done/`). The agent picks it up via `SKILL.md`.
- **As a library:** import `verify.py` directly, or copy it into your project.

```python
from verify import run_checks, read_back
```

## Usage

```python
from verify import run_checks, read_back

# 1. Read-back: did the write land?
rb = read_back("config.json", must_contain=["model", "opus"])
if not rb["passed"]:
    print("write incomplete, missing:", rb["missing"])

# 2 & 3. Restart the service, then smoke test (prefer argv lists with shell=False).
report = run_checks([
    {"name": "build", "cmd": ["make", "build"], "expect_exit": 0},
    {"name": "tests", "cmd": ["pytest", "-q"], "expect_exit": 0, "expect_substr": "passed", "timeout": 120},
    {"name": "smoke", "cmd": ["curl", "-fsS", "http://localhost:8080/health"], "expect_substr": "ok"},
], timeout=60, require_non_empty=True)

print("all_passed:", report["all_passed"])
for r in report["results"]:
    if not r["passed"]:
        print(r["name"], "FAILED:", r["reason"])
        print(r["output_snippet"])
```

### CLI usage

```bash
python3 verify.py check --cmd "python3 -m unittest" --expect-substr "OK" --timeout 60
python3 verify.py read-back config.json --contain "model" --contain "opus"
```

### Testing your own logic without a shell

`run_checks` accepts an injectable `runner(cmd) -> (exit_code, output)`, so you
can unit-test verification flows without spawning real processes:

```python
def fake_runner(cmd):
    return (0, "5 passed")

run_checks([{"name": "t", "cmd": "pytest"}], runner=fake_runner)
```

## Input contract

Malformed input raises `ValueError` instead of silently passing:

- `run_checks`: a check without `cmd`; `expect_exit` that is not an `int` (a
  `bool` such as `True` is rejected, since `True == 1`); `expect_substr` that is
  not a non-empty string. The whole call raises, so no partial report is
  returned.
- `read_back`: any `must_contain` entry that is not a non-empty string (an empty
  string is a substring of everything and would "confirm" nothing).
- A runner that returns a `bool` exit code never matches `expect_exit`; a runner
  that returns non-`str` output has it converted with `str()`; a runner that
  raises yields a failed check with `reason: "runner raised: <ExceptionName>"`.
- `read_back` on a missing or unreadable (non-UTF-8) file returns
  `{"passed": False, "exists": False, "missing": [...all required...]}` rather
  than raising.

## Known limitations

- **`run_checks([])` returns `all_passed=True` by default for backward compatibility.**
  Pass `require_non_empty=True` (recommended for completion gates and enabled by
  default in the CLI) so an empty check list raises `ValueError` instead of
  passing vacuously.
- **Prefer `list[str]` argv commands (`shell=False`).** Passing a plain string
  runs with `shell=True` for backward compatibility; only pass trusted shell
  strings.
- The default runner bounds execution to `timeout=60` seconds (configurable
  globally or per check) and caps buffered output at 1 MiB (`MAX_OUTPUT_BYTES`),
  keeping the last 2,000 characters in `output_snippet`.

## Test

```bash
cd products/verify-done
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

All tests use only the Python standard library (`unittest`, `tempfile`). No
network, no third-party packages, no `pip install`.

## Files

| File                       | Purpose                                  |
|----------------------------|------------------------------------------|
| `verify.py`                | Core logic: `run_checks`, `read_back`    |
| `SKILL.md`                 | Skill definition + verification protocol |
| `SPEC.md`                  | Requirements and interface contract      |
| `tests/test_run_checks.py` | Tests for `run_checks`                    |
| `tests/test_read_back.py`  | Tests for `read_back`                     |
