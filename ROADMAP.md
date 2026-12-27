# Roadmap

ATLAS is a small, deliberately narrow project: memory that is local, auditable and honest about
what it knows. The roadmap below says what is being worked on and what is explicitly out of scope,
so nobody has to guess.

## Now (0.8)

- One-line install, self-maintenance, MCP server — shipped in 0.8.0.
- Documentation: plain-language README, contributing guide, security policy, release process.
- Adversarial tests for the guards (`claims_compatible`, superseded filtering, dedup, the lease).

## Next (0.9)

- **`atlas doctor --fix`** — offer to repair the common problems it detects (missing model, broken
  client wiring, a stale lease) instead of only reporting them.
- **Reranker, measured** — a local cross-encoder behind a flag, accepted only if it lifts the
  benchmark's Recall@1 by more than noise.
- **Graph-assisted recall** — fold 1-hop neighbours into `atlas_get` ranking (today `related()`
  walks the graph but ranking ignores it).
- **Windows installer** — the shell script targets macOS/Linux/WSL; a PowerShell equivalent is
  wanted, with the same `install.json` state for uninstall.
- **Longer corpora in the benchmark** — 10k atoms and multi-seed variance.

## Later

- **Extraction evaluation** — does the extraction stage capture the right claims from real
  conversations? Needs a labelled set first; until then the README says it is unmeasured.
- **Encryption at rest** — optional, via SQLCipher or an encrypted volume wrapper; at minimum a
  documented threat model in SECURITY.md.
- **More MCP clients** — the installer wires Claude Desktop, Cursor, VS Code, Windsurf, Zed and
  Codex CLI; reports for others (JetBrains, Neovim, …) are welcome.
- **A sdebench run** — requires running an agent loop with ATLAS as its memory backend; the public
  harness is `hindsightai/agent-memory-benchmark/tree/main/sdebench`.
- **LongMemEval and a LoCoMo rerun with the extraction stage** — the first LoCoMo run (61.2%,
  `deepseek-flash` answer and judge, turns stored as atoms) is published in
  [docs/BENCHMARK-LOCOMO.md](docs/BENCHMARK-LOCOMO.md); the next measurement is the same benchmark
  with LLM extraction on and a stronger answer model.

## Not planned

- A hosted service or a paid tier. ATLAS is a file on your disk.
- A second database, a graph database, or a vector service. One SQLite file, views on top.
- Fixed-schedule cron capture. Extraction is trigger-based (turn count / idle), not a clock.
- Auto-resolving contradictions. A conflict is a human (or an explicit agent) decision.
- Hard deletes. `supersedes` and `merged_into` keep the history auditable.
- Publishing benchmark numbers without the harness named. Any run is published with its corpus,
  answer model, judge and per-question results — the LoCoMo run above is the format.

## How items move

An item leaves this file when there is a PR that closes it and a CHANGELOG line under
`[Unreleased]`. Items that need design discussion first get an issue with the `design` label.
See [CONTRIBUTING.md](CONTRIBUTING.md) for how to propose one.
