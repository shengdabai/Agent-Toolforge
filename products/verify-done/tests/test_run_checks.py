"""Tests for verify.run_checks — the core check runner.

A fake runner is injected so no real shell is spawned. The fake runner
mimics subprocess behaviour: given a command, it returns (exit_code, output).
"""

import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from verify import DEFAULT_TIMEOUT, MAX_OUTPUT_BYTES, main, run_checks  # noqa: E402


def make_runner(table):
    """Build a fake runner from a {cmd: (exit_code, output)} table."""

    def runner(cmd):
        if cmd not in table:
            raise AssertionError("unexpected command: %r" % (cmd,))
        return table[cmd]

    return runner


class RunChecksAllPass(unittest.TestCase):
    def test_all_pass_sets_all_passed_true(self):
        checks = [
            {"name": "build", "cmd": "make build", "expect_exit": 0},
            {"name": "tests", "cmd": "pytest", "expect_exit": 0},
        ]
        runner = make_runner({"make build": (0, "ok"), "pytest": (0, "5 passed")})

        report = run_checks(checks, runner=runner)

        self.assertTrue(report["all_passed"])
        self.assertEqual(len(report["results"]), 2)
        self.assertTrue(all(r["passed"] for r in report["results"]))

    def test_default_expect_exit_is_zero(self):
        # expect_exit omitted -> defaults to 0
        checks = [{"name": "lint", "cmd": "ruff check"}]
        runner = make_runner({"ruff check": (0, "All checks passed")})

        report = run_checks(checks, runner=runner)

        self.assertTrue(report["all_passed"])
        self.assertEqual(report["results"][0]["actual_exit"], 0)


class RunChecksExitFailure(unittest.TestCase):
    def test_nonzero_exit_fails_and_flags_offending_check(self):
        checks = [
            {"name": "build", "cmd": "make build", "expect_exit": 0},
            {"name": "tests", "cmd": "pytest", "expect_exit": 0},
        ]
        runner = make_runner(
            {"make build": (0, "ok"), "pytest": (1, "1 failed, 4 passed")}
        )

        report = run_checks(checks, runner=runner)

        self.assertFalse(report["all_passed"])
        failed = [r for r in report["results"] if not r["passed"]]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["name"], "tests")
        self.assertEqual(failed[0]["actual_exit"], 1)

    def test_custom_expect_exit_nonzero_passes_when_matched(self):
        # A check that intentionally expects a non-zero exit code.
        checks = [{"name": "should-error", "cmd": "false", "expect_exit": 1}]
        runner = make_runner({"false": (1, "")})

        report = run_checks(checks, runner=runner)

        self.assertTrue(report["all_passed"])
        self.assertTrue(report["results"][0]["passed"])

    def test_output_snippet_captured_on_failure(self):
        checks = [{"name": "tests", "cmd": "pytest", "expect_exit": 0}]
        runner = make_runner({"pytest": (2, "boom traceback line")})

        report = run_checks(checks, runner=runner)

        self.assertFalse(report["all_passed"])
        self.assertIn("boom", report["results"][0]["output_snippet"])


class RunChecksSubstr(unittest.TestCase):
    def test_expect_substr_match_passes(self):
        checks = [
            {
                "name": "tests",
                "cmd": "pytest",
                "expect_exit": 0,
                "expect_substr": "passed",
            }
        ]
        runner = make_runner({"pytest": (0, "5 passed in 0.1s")})

        report = run_checks(checks, runner=runner)

        self.assertTrue(report["all_passed"])

    def test_expect_substr_missing_fails_even_with_exit_zero(self):
        checks = [
            {
                "name": "tests",
                "cmd": "pytest",
                "expect_exit": 0,
                "expect_substr": "5 passed",
            }
        ]
        # Exit code is fine, but the expected substring is absent.
        runner = make_runner({"pytest": (0, "0 passed, all skipped")})

        report = run_checks(checks, runner=runner)

        self.assertFalse(report["all_passed"])
        result = report["results"][0]
        self.assertFalse(result["passed"])
        self.assertEqual(result["actual_exit"], 0)
        # reason should mention substring mismatch
        self.assertIn("substr", result["reason"].lower())


class RunChecksEdge(unittest.TestCase):
    def test_actual_exit_requires_integer_excluding_bool(self):
        for value in (0.0, 1.0, 0j, 1+0j, True, False, None, '0', '1'):
            for expected in (0, 1):
                with self.subTest(value=value, expected=expected):
                    report = run_checks(
                        [{'name': 'x', 'cmd': 'c', 'expect_exit': expected}],
                        runner=lambda c: (value, 'ok'))
                    self.assertFalse(report['all_passed'])
                    self.assertIn('exit', report['results'][0]['reason'])

    def test_integer_exit_codes_still_match(self):
        for value in (-15, 0, 1, 255):
            with self.subTest(value=value):
                self.assertTrue(run_checks(
                    [{'name': 'x', 'cmd': 'c', 'expect_exit': value}],
                    runner=lambda c: (value, ''))['all_passed'])

    def test_empty_checks_is_vacuously_passed(self):
        report = run_checks([], runner=make_runner({}))
        self.assertTrue(report["all_passed"])
        self.assertEqual(report["results"], [])

    def test_runner_exception_is_caught_as_failure(self):
        def boom_runner(cmd):
            raise OSError("command not found")

        checks = [{"name": "missing", "cmd": "nonexistent-bin"}]
        report = run_checks(checks, runner=boom_runner)

        self.assertFalse(report["all_passed"])
        self.assertFalse(report["results"][0]["passed"])
        self.assertIn("not found", report["results"][0]["output_snippet"])

    def test_missing_cmd_key_raises_valueerror(self):
        with self.assertRaises(ValueError):
            run_checks([{"name": "bad"}], runner=make_runner({}))

    # --- b11 regressions: malformed expectations must not pass or crash ---
    def test_bool_expect_exit_rejected(self):
        with self.assertRaises(ValueError):
            run_checks([{"name": "x", "cmd": "c", "expect_exit": True}],
                       runner=lambda c: (1, ""))

    def test_non_string_or_empty_expect_substr_rejected(self):
        for bad in (5, "", ["a"]):
            with self.assertRaises(ValueError):
                run_checks([{"name": "x", "cmd": "c", "expect_substr": bad}],
                           runner=lambda c: (0, "5"))

    def test_bool_actual_exit_never_matches(self):
        report = run_checks([{"name": "x", "cmd": "c", "expect_exit": 1}],
                            runner=lambda c: (True, ""))
        self.assertFalse(report["all_passed"])

    def test_non_string_output_does_not_crash(self):
        report = run_checks([{"name": "x", "cmd": "c", "expect_substr": "ok"}],
                            runner=lambda c: (0, b"ok"))
        self.assertIn("passed", report["results"][0])


class RunChecksHardening(unittest.TestCase):
    def test_require_non_empty_rejects_empty_checks(self):
        with self.assertRaises(ValueError):
            run_checks([], runner=make_runner({}), require_non_empty=True)

    def test_require_non_empty_rejects_non_bool(self):
        with self.assertRaises(ValueError):
            run_checks([{"name": "ok", "cmd": "c"}], runner=lambda c: (0, ""), require_non_empty=1)

    def test_invalid_timeout_and_output_cap_rejected(self):
        for bad_timeout in (0, -1, True, float("nan"), float("inf"), "5"):
            with self.subTest(bad_timeout=bad_timeout):
                with self.assertRaises(ValueError):
                    run_checks([], timeout=bad_timeout)
        for bad_cap in (0, -10, True, 1.5, "1024"):
            with self.subTest(bad_cap=bad_cap):
                with self.assertRaises(ValueError):
                    run_checks([], max_output_bytes=bad_cap)

    def test_timeout_kills_hanging_process_and_reports_reason(self):
        started = time.monotonic()
        report = run_checks(
            [
                {
                    "name": "slow",
                    "cmd": [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(10)"],
                }
            ],
            timeout=0.25,
        )
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 4.0)
        self.assertFalse(report["all_passed"])
        result = report["results"][0]
        self.assertFalse(result["passed"])
        self.assertIsNone(result["actual_exit"])
        self.assertIn("timeout after", result["reason"])
        self.assertIn("0.25s", result["reason"])

    def test_per_check_timeout_override(self):
        report = run_checks(
            [
                {
                    "name": "per-check-slow",
                    "cmd": [sys.executable, "-c", "import time; time.sleep(5)"],
                    "timeout": 0.2,
                }
            ],
            timeout=DEFAULT_TIMEOUT,
        )
        self.assertFalse(report["all_passed"])
        self.assertIn("timeout after", report["results"][0]["reason"])

    def test_output_buffer_is_capped_without_oom(self):
        # Emit 256 KiB of output while capping capture at 4096 bytes.
        report = run_checks(
            [
                {
                    "name": "noisy",
                    "cmd": [sys.executable, "-c", "print('A' * 262144); print('TAIL_MARKER')"],
                    "expect_substr": "TAIL_MARKER",
                }
            ],
            max_output_bytes=4096,
        )
        self.assertTrue(report["all_passed"])
        self.assertIn("TAIL_MARKER", report["results"][0]["output_snippet"])
        self.assertEqual(MAX_OUTPUT_BYTES, 1024 * 1024)

    def test_list_argv_immune_to_shell_injection(self):
        with tempfile.TemporaryDirectory() as tmp:
            sentinel = os.path.join(tmp, "injected.txt")
            payload = f"safe; touch {sentinel} && echo PWNED"
            report = run_checks(
                [
                    {
                        "name": "argv-safe",
                        "cmd": [sys.executable, "-c", "import sys; print(sys.argv[1])", payload],
                        "expect_substr": payload,
                    }
                ]
            )
            self.assertTrue(report["all_passed"])
            self.assertFalse(os.path.exists(sentinel))
            self.assertIn(payload, report["results"][0]["output_snippet"])

    def test_invalid_argv_cmd_rejected(self):
        for bad_cmd in ([], [""], [sys.executable, 123], 42):
            with self.subTest(bad_cmd=bad_cmd):
                with self.assertRaises(ValueError):
                    run_checks([{"name": "bad", "cmd": bad_cmd}])

    def test_cli_check_and_read_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "out.txt")
            with open(target, "w", encoding="utf-8") as fh:
                fh.write("status: ready\n")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["read-back", target, "--contain", "ready"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(buf.getvalue())["passed"])

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["check", "--cmd", f"{sys.executable} -c 'print(123)'", "--expect-substr", "123"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(buf.getvalue())["all_passed"])

            # Empty checks fail by default in CLI (require_non_empty=True).
            err = io.StringIO()
            with redirect_stderr(err):
                rc = main(["check"])
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
