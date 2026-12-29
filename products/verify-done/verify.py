"""verify-done core: turn "I'm done" into evidence.

Pure stdlib. No network, no third-party packages. The check runner is
injectable so tests can prove the logic without spawning a real shell.

Public API
----------
run_checks(checks, runner=None, timeout=DEFAULT_TIMEOUT,
           max_output_bytes=MAX_OUTPUT_BYTES, require_non_empty=False) -> report
    checks: list of dicts, each:
        name         (str, optional)         human label
        cmd          (list[str] | str, req)  argv list (shell=False, preferred)
                                             or shell command string
        expect_exit  (int, optional)         default 0
        expect_substr(str, optional)         if set, must appear in output
        timeout      (float, optional)       per-check timeout in seconds
    report:
        {"all_passed": bool, "results": [ {name, passed, actual_exit,
          output_snippet, reason}, ... ]}

read_back(path, must_contain) -> result
    Confirm a file exists and contains the required substring(s).
        {"passed": bool, "exists": bool, "missing": [str, ...]}
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import os
import shlex
import signal
import subprocess
import sys
import threading

SNIPPET_LIMIT = 2000
DEFAULT_TIMEOUT = 60
MAX_OUTPUT_BYTES = 1024 * 1024  # 1 MiB cap to prevent OOM on noisy commands


def _validate_timeout(timeout, label="timeout"):
    if timeout is None:
        return None
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError(f"{label} must be a finite positive number")
    return float(timeout)


def _validate_max_output_bytes(max_output_bytes):
    if (
        isinstance(max_output_bytes, bool)
        or not isinstance(max_output_bytes, int)
        or max_output_bytes <= 0
    ):
        raise ValueError("max_output_bytes must be a positive integer")
    return max_output_bytes


def _validate_cmd(cmd):
    if isinstance(cmd, str):
        if not cmd:
            raise ValueError("cmd must be a non-empty string or list[str]")
        return True  # use_shell
    if isinstance(cmd, list):
        if not cmd or not isinstance(cmd[0], str) or not cmd[0]:
            raise ValueError("argv cmd must be a non-empty list of strings")
        if not all(isinstance(part, str) for part in cmd):
            raise ValueError("all argv cmd entries must be strings")
        return False  # shell=False
    raise ValueError("cmd must be a non-empty string or list[str]")


def _read_stream_capped(stream, max_bytes):
    """Drain stream while keeping at most the last `max_bytes` bytes in RAM."""
    chunks = collections.deque()
    buffered = 0
    total = 0
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if len(chunk) >= max_bytes:
                chunks.clear()
                chunks.append(chunk[-max_bytes:])
                buffered = max_bytes
            else:
                chunks.append(chunk)
                buffered += len(chunk)
                while buffered > max_bytes and chunks:
                    excess = buffered - max_bytes
                    head = chunks[0]
                    if len(head) <= excess:
                        chunks.popleft()
                        buffered -= len(head)
                    else:
                        chunks[0] = head[excess:]
                        buffered -= excess
    except OSError:
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass
    return b"".join(chunks), total > max_bytes


def _kill_process_tree(proc):
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _default_runner(cmd, timeout=DEFAULT_TIMEOUT, max_output_bytes=MAX_OUTPUT_BYTES):
    """Run cmd and return (exit_code, combined_output).

    Prefers argv lists (`shell=False`) to avoid shell injection; accepts a
    command string (`shell=True`) for backward compatibility. Output capture is
    bounded to `max_output_bytes` and execution is bounded by `timeout` seconds.
    """
    use_shell = _validate_cmd(cmd)
    effective_timeout = _validate_timeout(timeout)
    cap = _validate_max_output_bytes(max_output_bytes)

    popen_kwargs = {
        "shell": use_shell,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
    }
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **popen_kwargs)
    captured = [b"", False]

    def _reader():
        captured[0], captured[1] = _read_stream_capped(proc.stdout, cap)

    thread = threading.Thread(target=_reader, daemon=True)
    thread.start()

    try:
        returncode = proc.wait(timeout=effective_timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_process_tree(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        thread.join(timeout=2)
        text = captured[0].decode("utf-8", errors="replace")
        if captured[1]:
            text = f"...(output capped at {cap} bytes)...\n" + text
        raise subprocess.TimeoutExpired(cmd, effective_timeout, output=text) from exc

    thread.join()
    text = captured[0].decode("utf-8", errors="replace")
    if captured[1]:
        text = f"...(output capped at {cap} bytes)...\n" + text
    return returncode, text


def _snippet(text):
    text = text or ""
    if len(text) <= SNIPPET_LIMIT:
        return text
    # Keep the tail — failures usually surface at the end of output.
    return "...(truncated)...\n" + text[-SNIPPET_LIMIT:]


def _format_timeout_seconds(seconds):
    if seconds is None:
        return "configured limit"
    if float(seconds).is_integer():
        return f"{int(seconds)}s"
    return f"{seconds:g}s"


def _run_one(check, runner, default_timeout, max_output_bytes):
    if not isinstance(check, dict):
        raise ValueError("each check must be a dict: %r" % (check,))
    name = check.get("name")
    cmd = check.get("cmd")
    if not cmd:
        raise ValueError("check is missing required 'cmd' key: %r" % (check,))
    _validate_cmd(cmd)
    if name is None:
        name = " ".join(cmd) if isinstance(cmd, list) else cmd

    expect_exit = check.get("expect_exit", 0)
    expect_substr = check.get("expect_substr")
    check_timeout = (
        _validate_timeout(check["timeout"], label=f"check {name!r} timeout")
        if "timeout" in check
        else default_timeout
    )
    # A malformed expectation must never be able to pass (True == 1 in
    # Python) or crash the run with an unrelated TypeError mid-report.
    if not isinstance(expect_exit, int) or isinstance(expect_exit, bool):
        raise ValueError("check %r: 'expect_exit' must be an int" % (name,))
    if expect_substr is not None and (
        not isinstance(expect_substr, str) or expect_substr == ""
    ):
        raise ValueError(
            "check %r: 'expect_substr' must be a non-empty string" % (name,)
        )

    try:
        if runner is _default_runner:
            actual_exit, output = _default_runner(
                cmd,
                timeout=check_timeout,
                max_output_bytes=max_output_bytes,
            )
        else:
            actual_exit, output = runner(cmd)
    except subprocess.TimeoutExpired as exc:
        partial = exc.output
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", errors="replace")
        elif partial is None:
            partial = ""
        else:
            partial = str(partial)
        timed = exc.timeout if exc.timeout is not None else check_timeout
        return {
            "name": name,
            "passed": False,
            "actual_exit": None,
            "output_snippet": _snippet(partial),
            "reason": f"timeout after {_format_timeout_seconds(timed)}",
        }
    except Exception as exc:  # runner blew up (e.g. binary not found)
        return {
            "name": name,
            "passed": False,
            "actual_exit": None,
            "output_snippet": _snippet(str(exc)),
            "reason": "runner raised: %s" % (exc.__class__.__name__,),
        }

    if not isinstance(output, str):
        output = "" if output is None else str(output)
    passed = True
    reasons = []

    if not isinstance(actual_exit, int) or isinstance(actual_exit, bool):
        passed = False
        reasons.append("runner exit code must be an int (excluding bool)")
    elif actual_exit != expect_exit:
        passed = False
        reasons.append("exit %r != expected %r" % (actual_exit, expect_exit))

    if expect_substr is not None and expect_substr not in output:
        passed = False
        reasons.append("expect_substr %r not found in output" % (expect_substr,))

    return {
        "name": name,
        "passed": passed,
        "actual_exit": actual_exit,
        "output_snippet": _snippet(output),
        "reason": "ok" if passed else "; ".join(reasons),
    }


def run_checks(
    checks,
    runner=None,
    timeout=DEFAULT_TIMEOUT,
    max_output_bytes=MAX_OUTPUT_BYTES,
    require_non_empty=False,
):
    """Run every check, collect per-check results, and return an aggregate verdict.

    Set ``require_non_empty=True`` (recommended for completion gates) to reject
    an empty check list with ``ValueError`` instead of returning a vacuous pass.
    """
    if not isinstance(require_non_empty, bool):
        raise ValueError("require_non_empty must be a bool")
    default_timeout = _validate_timeout(timeout)
    cap = _validate_max_output_bytes(max_output_bytes)
    check_list = list(checks)
    if require_non_empty and not check_list:
        raise ValueError(
            "checks must be non-empty when require_non_empty=True"
        )

    if runner is None:
        runner = _default_runner

    results = [
        _run_one(check, runner, default_timeout, cap) for check in check_list
    ]
    all_passed = all(r["passed"] for r in results)
    return {"all_passed": all_passed, "results": results}


def read_back(path, must_contain):
    """Verify `path` exists and contains every required substring.

    `must_contain` may be a single string or a list of strings. Returns a
    result with the list of substrings that were NOT found.
    """
    if isinstance(must_contain, str):
        required = [must_contain]
    else:
        required = list(must_contain)
    # "" is a substring of everything; accepting it would confirm nothing.
    for needle in required:
        if not isinstance(needle, str) or needle == "":
            raise ValueError("must_contain entries must be non-empty strings")

    try:
        with open(path, "r", encoding="utf-8") as fh:
            content = fh.read()
        exists = True
    except (OSError, UnicodeDecodeError):
        # Missing file (or unreadable) -> nothing can be confirmed present.
        return {"passed": False, "exists": False, "missing": required}

    missing = [needle for needle in required if needle not in content]
    return {
        "passed": exists and not missing,
        "exists": exists,
        "missing": missing,
    }


def _build_cli_parser():
    parser = argparse.ArgumentParser(
        prog="verify-done",
        description="Run verification checks or read-back assertions and return structured evidence.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    check_p = sub.add_parser("check", help="Run one or more verification checks")
    check_p.add_argument(
        "--checks-file",
        help="Path to a JSON file containing a list of check dicts",
    )
    check_p.add_argument(
        "--cmd",
        action="append",
        default=[],
        help="Command to execute (parsed via shlex.split and run with shell=False; repeatable)",
    )
    check_p.add_argument(
        "--shell-cmd",
        action="append",
        default=[],
        help="Trusted shell command to execute with shell=True (repeatable)",
    )
    check_p.add_argument(
        "--expect-exit",
        type=int,
        default=0,
        help="Expected exit code for --cmd / --shell-cmd entries (default: 0)",
    )
    check_p.add_argument(
        "--expect-substr",
        default=None,
        help="Substring required in output for --cmd / --shell-cmd entries",
    )
    check_p.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"Per-check timeout in seconds (default: {DEFAULT_TIMEOUT})",
    )
    check_p.add_argument(
        "--allow-empty",
        action="store_true",
        help="Allow an empty check list to pass vacuously (not recommended)",
    )

    rb_p = sub.add_parser("read-back", help="Confirm a file contains required substrings")
    rb_p.add_argument("path", help="File path to inspect")
    rb_p.add_argument(
        "--contain",
        action="append",
        required=True,
        help="Required substring (repeatable)",
    )
    return parser


def main(argv=None):
    """CLI entry point returning 0 on pass, 1 on verification failure, 2 on usage/input error."""
    parser = _build_cli_parser()
    args = parser.parse_args(argv)

    if args.command == "check":
        checks = []
        if args.checks_file:
            try:
                with open(args.checks_file, "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
            except (OSError, ValueError) as exc:
                print(json.dumps({"error": f"failed to load checks file: {exc}"}), file=sys.stderr)
                return 2
            if not isinstance(loaded, list):
                print(json.dumps({"error": "checks file must contain a JSON list"}), file=sys.stderr)
                return 2
            checks.extend(loaded)

        for raw_cmd in args.cmd:
            argv_cmd = shlex.split(raw_cmd)
            entry = {"name": raw_cmd, "cmd": argv_cmd, "expect_exit": args.expect_exit}
            if args.expect_substr is not None:
                entry["expect_substr"] = args.expect_substr
            checks.append(entry)

        for shell_cmd in args.shell_cmd:
            entry = {"name": shell_cmd, "cmd": shell_cmd, "expect_exit": args.expect_exit}
            if args.expect_substr is not None:
                entry["expect_substr"] = args.expect_substr
            checks.append(entry)

        try:
            report = run_checks(
                checks,
                timeout=args.timeout,
                require_non_empty=not args.allow_empty,
            )
        except ValueError as exc:
            print(json.dumps({"error": str(exc)}), file=sys.stderr)
            return 2

        print(json.dumps(report, indent=2))
        return 0 if report["all_passed"] else 1

    if args.command == "read-back":
        try:
            result = read_back(args.path, args.contain)
        except ValueError as exc:
            print(json.dumps({"error": str(exc)}), file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2))
        return 0 if result["passed"] else 1

    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
