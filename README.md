# Agent Toolforge

Pick one tool for the problem your agent has today: keep a long job resumable, verify a deliverable, or shrink an oversized MCP response. Agent Toolforge contains ten independent prototypes: five MCP servers and five agent skills, each backed by a Python core and its own tests.

## Choose a tool

### MCP servers

| If you need to… | Start here |
| --- | --- |
| Keep selected fields or cap list lengths in an MCP response | [mcp-slim-proxy](products/mcp-slim-proxy/README.md) |
| Store and retrieve facts across sessions in SQLite | [agent-memory-core](products/agent-memory-core/README.md) |
| Validate tool arguments and return structured correction hints | [toolcall-guard](products/toolcall-guard/README.md) |
| Attribute token usage and estimated cost by session, model, or tag | [token-ledger](products/token-ledger/README.md) |
| Read text, images, or PDFs through a file reader | [multimodal-fs](products/multimodal-fs/README.md) |

### Agent skills

| If you need to… | Start here |
| --- | --- |
| Resume a batch job from a saved checkpoint | [checkpoint-resume](products/checkpoint-resume/README.md) |
| Turn completion claims into checks and readable evidence | [verify-done](products/verify-done/README.md) |
| Prepare a focused prompt for an independent review | [fresh-eyes-review](products/fresh-eyes-review/README.md) |
| Flag placeholder citations and check whether linked URLs respond | [citation-verifier](products/citation-verifier/README.md) |
| Prevent overlapping scheduled runs and record budget decisions | [cron-guard](products/cron-guard/README.md) |

## Try one without configuring an agent

Download or clone the repository. Starting at its root, run the `verify-done` tests with Python 3.13, the version used by CI:

```bash
cd products/verify-done
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

This exercises the completion-check helper and file read-back on test fixtures. It does not install a skill, connect an MCP client, or verify your own project. To try another tool, use its directory and follow its README. The default `verify-done` runner executes shell commands; pass only commands you trust and do not treat an empty check list as evidence.

## Integrate or develop a tool

- **MCP:** follow the selected product README for its server entry point and client setup. Entry paths differ. To run the MCP server, install the `mcp` package; you do not need it just to test a core. PDF text extraction in `multimodal-fs` also needs the optional `pypdf` package.
- **Skill:** open the product's `SKILL.md` for the workflow, and use its README for setup and examples. The Python helpers can be tested separately from the agent client.
- **Contribute:** each product lives under `products/` with a `README.md`, `SPEC.md`, and `tests/`. [GitHub Actions](.github/workflows/test.yml) runs the ten suites separately. The optional PDF extraction test can skip when `pypdf` is absent. See [selection notes](docs/SELECTION.md) for why these ten tools were chosen.

These are MVPs, not a production-readiness claim. Read the selected tool's input contract and limitations before integrating it. Several cores reject malformed inputs with `ValueError` or `TypeError`; do not assume invalid values are silently coerced. A responsive URL is not proof that it supports a claim, and local tests do not prove compatibility with every MCP client.

## License

[MIT](LICENSE)
