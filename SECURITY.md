# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in any Agent Toolforge module, MCP
server, or skill helper, please report it privately before disclosing publicly:

- **Email:** [tony@zturnsgo.com](mailto:tony@zturnsgo.com)
- **Subject line:** `[Agent-Toolforge Security] <short summary>`
- **What to include:** affected tool path, reproduction steps or minimal PoC,
  expected vs. actual behavior, and impact assessment.

We aim to acknowledge reports within 48 hours and provide a remediation plan or
patch timeline within 7 days.

## Supported Versions

Security fixes are applied to the latest `main` branch and `1.x` releases
targeting Python 3.10 through 3.13.

## Security Boundaries by Tool

Agent Toolforge is built on defensive, fail-closed defaults:

- **`multimodal-fs`** — Enforces an explicit `--root` directory via POSIX
  `O_NOFOLLOW` and `dir_fd` traversal, rejects symlinks, hardlinks (`nlink != 1`),
  FIFOs, files over `8 MiB`, and credential/secret filenames (`.env*`, SSH/TLS
  private keys, `.netrc`, `.pypirc`, `.git-credentials`, OAuth token files,
  `.ssh`, `.aws`, `.gnupg`, `.kube`).
- **`citation-verifier`** — Network fetchers reject non-HTTP(S) schemes,
  embedded credentials, loopback/private/link-local/NAT64/multicast IPs, and
  private redirects, and pin the connected socket to the validated IP address
  (preventing DNS rebinding / SSRF). Query strings and URL fragments are never
  forwarded to third-party archives.
- **`verify-done`** — Prefers `list[str]` argv execution with `shell=False` to
  prevent shell injection, bounds execution time (default 60s), kills timed-out
  process groups, and caps captured output at 1 MiB to prevent OOM.
- **`fresh-eyes-review`** — Wraps diffs with dynamic backtick fences
  (`max_backticks + 1`) and an explicit untrusted-data boundary to resist prompt
  injection hidden inside code diffs.
- **`cron-guard`** — Creates lock, budget, and JSONL audit files with `0600`
  permissions, rejects symlink/FIFO state targets via `O_NOFOLLOW | O_NONBLOCK`,
  and enforces private `0700` state directories in `wrapper.sh`.
- **`toolcall-guard`** — Enforces `MAX_INPUT_CHARS` (1,000,000), rejects
  non-finite JSON constants (`NaN`/`Infinity`), rejects unknown schema `type`
  names, and catches pathological nesting before `RecursionError`.
