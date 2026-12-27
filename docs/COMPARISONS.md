# Comparison with other agent memory systems

ATLAS has not run LoCoMo or LongMemEval, so this project publishes no score on either benchmark.
This page records what other systems publish, how the designs differ, and the conditions under
which another system is the better choice.

## Published benchmark results

Each figure below is self-published by the project concerned. Corpora, answer models, judges and
metrics differ between them, so the figures are not comparable with one another, and none of them
is comparable with the ATLAS ablation.

| system | reported result | source |
|---|---|---|
| Hindsight | 89.61 on LoCoMo, 91.4 on LongMemEval; the paper states partial independent reproduction by the Virginia Tech Sanghani Center and The Washington Post | [arXiv 2512.12818](https://arxiv.org/abs/2512.12818), [repository](https://github.com/hindsightai/hindsight) |
| Mnemosyne (Kaliber AI) | 54.6 average on LoCoMo; 65.8% blind human-evaluation win rate on longitudinal healthcare dialogues | [arXiv 2510.08601](https://arxiv.org/abs/2510.08601) |
| Mem0 / Zep / Letta | 66.9 / 75.1 / 74.0 on LoCoMo, as published by each vendor | vendor pages |
| **ATLAS** | retrieval ablation on a 330-atom synthetic corpus (FTS-only 0.58, vector 0.84, hybrid 0.82 Recall@1) and a thoughts-gate test (14/20 delivered, 0/20 false positives). No LoCoMo or LongMemEval run. | [BENCHMARKS.md](../BENCHMARKS.md) |

The name Mnemosyne is shared by unrelated projects: the Kaliber AI paper above (edge-based LLMs),
a SQLite/TypeScript MCP server (`28naem-del/mnemosyne`), a Python MCP server
(`MnemosyneOS/mnemosyne`) and a Rust project (`rand/mnemosyne`). A comparison should state which
one it refers to.

## Design differences

| | ATLAS | Hindsight | Mnemosyne-class systems |
|---|---|---|---|
| runtime | one Python package and one SQLite file in `~/.atlas`; no service, no container | Docker with PostgreSQL/pgvector (or Oracle), Kubernetes or cloud; a Python embedded mode also exists | varies; some ship a single SQLite file with an MCP server |
| cost at query time | **$0, offline** — FTS5 plus local bge-small embeddings, fused with RRF | LLM calls at recall and reflect (25+ providers, local models supported) | hybrid BM25 and vector, optional local reranker |
| requires an LLM | only for optional extraction; recall, thoughts, wiki and maintenance run without one | an LLM provider is required | depends on the project |
| provenance | every atom carries `source_ref`, a `veracity` tag (`stated` / `tool` / `inferred` / `imported`), an `atom_sources` evidence table, a `review_queue` for inferred claims, and the `explain=True` scoring breakdown | four networks (facts, experiences, summaries, beliefs) with traceable reflection | per-claim source metadata where implemented |
| changing facts | `supersedes` chains and `merged_into`; the old claim stays readable and nothing is hard-deleted | consolidation / rewrite | depends |
| proactive recall | `thoughts` gate: cosine floor, per-atom cooldown, adapts to recall verdicts (measured in the gate test above) | thoughts / reflect, LLM-driven | varies |
| self-maintenance | runs inside whichever process opens the store, roughly every 12 h ± 4 h, lease-guarded; no cron and no service | server-side consolidation | depends |
| installation | one line; wires itself into Claude Desktop, Cursor, VS Code, Windsurf, Zed and Codex CLI over MCP, and can uninstall | Docker / pip / Helm, then point a client at it | npm / pip MCP server |

## Where another system is the better choice

- **Accuracy on standard benchmarks:** not measured for ATLAS. Hindsight reports 89.61 on LoCoMo
  and 91.4 on LongMemEval; Mnemosyne reports 54.6 on LoCoMo and a 65.8% human win rate.
- **Scale:** ATLAS performs a full-corpus numpy scan and is comfortable to about 100k atoms; there
  is no multi-tenant support. PostgreSQL/pgvector and graph-based systems are the appropriate tools
  above that range.
- **Maturity:** ATLAS is pre-1.0, maintained by a single maintainer, and has no hosted option, team
  features or dashboards.
- **Extraction quality:** not benchmarked yet (how accurately conversation turns become atoms).
- **Reranker:** none yet; listed on the [roadmap](../ROADMAP.md).

## Open measurement

A LoCoMo or LongMemEval run, or the public `sdebench` agent benchmark, with the corpus, answer
model and judge named and the failures included, is what would let this page report accuracy
rather than design differences. Until that run exists, the comparison here is about design and
cost.
