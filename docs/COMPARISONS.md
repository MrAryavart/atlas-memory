# How ATLAS compares to other memory systems

Short answer: **not on their benchmark.** ATLAS has not run LoCoMo or LongMemEval, so it publishes
no score there and claims none. What it offers is a different trade-off — one auditable file on
your disk, no server and no LLM needed to answer a query. The people behind Hindsight report
higher numbers on benchmarks we do not run; that is a real difference and it is not hidden here.

## The numbers you will hear

All of these are published by the projects themselves, on corpora and judges that differ from one
another — so they do not compare to each other either, and none of them compares to ATLAS.

| system | what it reports | where |
|---|---|---|
| Hindsight | 89.61 on LoCoMo, 91.4 on LongMemEval; paper says partly independently reproduced (Virginia Tech Sanghani Center, Washington Post) | [arXiv 2512.12818](https://arxiv.org/abs/2512.12818), [repo](https://github.com/hindsightai/hindsight) |
| Mnemosyne (Kaliber AI) | 54.6 average on LoCoMo; 65.8% blind human-eval win rate on longitudinal healthcare dialogues | [arXiv 2510.08601](https://arxiv.org/abs/2510.08601) |
| Mem0 / Zep / Letta | 66.9 / 75.1 / 74.0 on LoCoMo, as each vendor published it | vendor pages |
| **ATLAS** | retrieval ablation on a 330-atom synthetic corpus (FTS-only 0.58, vector 0.84, hybrid 0.82 Recall@1) and a thoughts-gate test (14/20 delivered, 0/20 false positives). **No LoCoMo or LongMemEval run.** | [BENCHMARKS.md](../BENCHMARKS.md) |

Note on the name: several unrelated projects are called Mnemosyne — the paper above (Kaliber AI,
edge-based LLMs), a SQLite/TypeScript MCP server (`28naem-del/mnemosyne`), an MCP server
(`MnemosyneOS/mnemosyne`) and a Rust one (`rand/mnemosyne`). Ask which one before comparing.

## Where ATLAS is actually different

| | ATLAS | Hindsight | Mnemosyne-class systems |
|---|---|---|---|
| runtime | one Python package + one SQLite file in `~/.atlas`; no service, no container | Docker + PostgreSQL/pgvector (or Oracle), Kubernetes or cloud; Python embedded mode also exists | varies; some ship a single SQLite file with an MCP server |
| cost at query time | **$0, offline** — FTS5 + local bge-small embeddings, fused with RRF | LLM calls at recall / reflect (any of 25+ providers, local models supported) | hybrid BM25 + vector, optional local reranker |
| needs an LLM to work | only for optional extraction; recall, thoughts, wiki and maintenance run without one | yes, an LLM provider is required | depends on the project |
| provenance | every atom carries `source_ref`, a `veracity` tag (`stated` / `tool` / `inferred` / `imported`), an evidence table `atom_sources`, a `review_queue` for inferred claims, and `explain=True` scoring breakdown | four networks (facts, experiences, summaries, beliefs) with traceable reflection | per-claim source metadata where implemented |
| changing facts | `supersedes` chains and `merged_into` — the old claim stays readable; nothing is hard-deleted | consolidation / rewrite | depends |
| proactive recall | `thoughts` gate: cosine floor, per-atom cooldown, learns from your verdicts (measured in the gate test above) | "thoughts" / reflect, LLM-driven | varies |
| self-maintenance | runs itself inside whichever process opens the store, ~12 h ± 4 h, lease-guarded; no cron, no service | server-side consolidation | depends |
| install | one line, wires itself into Claude Desktop / Cursor / VS Code / Windsurf / Zed / Codex CLI over MCP, and can uninstall | Docker / pip / Helm, then point a client at it | npm / pip MCP server |

## Where ATLAS is not the better choice

Say these out loud in a comparison thread; it is why people trust the rest:

- **Accuracy on standard benchmarks:** unmeasured. Hindsight reports 89.61 LoCoMo / 91.4
  LongMemEval; Mnemosyne reports 54.6 LoCoMo and a 65.8% human win rate. ATLAS has no comparable number.
- **Scale:** full-corpus numpy scan, comfortable to ~100k atoms — not millions, no multi-tenant.
  Postgres/pgvector and graph systems are the right tools there.
- **Maturity:** pre-1.0, single maintainer, no hosted option, no team features or dashboards.
- **Extraction quality:** not benchmarked yet (how well turns become atoms from real conversations).
- **Reranker:** none yet (on the [roadmap](../ROADMAP.md)).

## What would change the answer

A LoCoMo / LongMemEval run — or the public `sdebench` agent benchmark — with the corpus, the
answer model and the judge named, including the losses. Until that exists, the claim is "different
trade-off, with provenance you can inspect", never "more accurate". The roadmap says the same.
