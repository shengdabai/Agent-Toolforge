# Agent Engineering Problem Catalog

This catalog summarizes the recurring operational pain points observed across
production MCP ecosystems, CLI coding agents, and scheduled agent workflows.
Agent Toolforge prioritizes the highest-frequency, highest-impact failure modes
that can be solved cleanly with deterministic, stdlib-first Python primitives.

## 1. Context & Token Efficiency

- **Payload bloat in MCP responses:** Single API responses (issue trackers,
  browser DOM dumps, log endpoints) regularly exceed 25k–100k tokens and crowd
  out working memory.
  - *Addressed by:* [`mcp-slim-proxy`](../products/mcp-slim-proxy/README.md)
- **Tool schema overhead:** Loading dozens of overlapping MCP tools consumes
  context before the user types a single prompt; narrow skills and focused MCP
  endpoints consistently outperform monolithic servers.

## 2. Persistence, Memory & Recovery

- **Cross-session context reset:** Starting a fresh agent session discards
  project decisions, environment facts, and named entities unless structured
  recall is persisted outside the chat window.
  - *Addressed by:* [`agent-memory-core`](../products/agent-memory-core/README.md)
- **Mid-batch crashes:** Long multi-item pipelines (document extraction, bulk
  migrations, repo sweeps) lose all progress on a single failure without atomic
  checkpoints and crash-safe recovery.
  - *Addressed by:* [`checkpoint-resume`](../products/checkpoint-resume/README.md)

## 3. Verification & Quality Gates

- **False completion ("done" without evidence):** Agents frequently declare a
  task finished without executing build, test, or read-back checks, or mistake
  an empty check list for proof.
  - *Addressed by:* [`verify-done`](../products/verify-done/README.md)
- **Same-session confirmation bias:** Reviewing a diff inside the same context
  that wrote it produces weak self-approvals; fresh-context adversarial prompts
  with untrusted-diff isolation catch high-severity defects earlier.
  - *Addressed by:* [`fresh-eyes-review`](../products/fresh-eyes-review/README.md)
- **Fabricated citations:** Research and report-generating agents frequently
  emit placeholder domains, malformed arXiv/DOI identifiers, or dead URLs.
  - *Addressed by:* [`citation-verifier`](../products/citation-verifier/README.md)

## 4. Reliable Tool Calling & Multimodal I/O

- **Schema drift & broken JSON retries:** Small or fast models emit trailing
  commas, single quotes, Python booleans, or Markdown code fences around tool
  arguments, triggering expensive retry loops without targeted field feedback.
  - *Addressed by:* [`toolcall-guard`](../products/toolcall-guard/README.md)
- **Plain-text filesystem degradation:** Text-only file readers corrupt binary
  images and PDFs or expose sensitive dotfiles unless paired with magic-byte
  classification and strict POSIX boundary checks.
  - *Addressed by:* [`multimodal-fs`](../products/multimodal-fs/README.md)

## 5. Observability & Autonomous Scheduling

- **Unattributed LLM spend:** Aggregate provider invoices hide which session,
  model, or workload tag drove a sudden cost spike.
  - *Addressed by:* [`token-ledger`](../products/token-ledger/README.md)
- **Unbounded scheduled jobs:** Cron and launchd jobs that invoke autonomous
  agents risk overlapping executions, silent overnight budget overruns, and
  missing audit trails.
  - *Addressed by:* [`cron-guard`](../products/cron-guard/README.md)
