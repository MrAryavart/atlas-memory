# Comparison with other agent memory systems

ATLAS has run LoCoMo six times — 61.2% (k=10), 64.6% (k=20), 68.3% at k=20 with the
evidence-then-answer prompt, 74.9% with the relaxed `cot2` prompt, 77.8% with per-session gist
atoms (`cot2`), and **79.3%** on the full 1,986 questions (**75.5%** on the 1,540 non-adversarial
questions vendors report) with `cot3`, gist quota and the IRCoT loop; `deepseek-flash` as answer
model and judge
([docs/BENCHMARK-LOCOMO.md](BENCHMARK-LOCOMO.md), [docs/LOCOMO-IMPROVEMENTS.md](LOCOMO-IMPROVEMENTS.md))
— and has a LongMemEval oracle run (82.6%, [docs/BENCHMARK-LONGMEMEVAL.md](BENCHMARK-LONGMEMEVAL.md)). What Hindsight
does differently is analysed in [docs/HINDSIGHT.md](HINDSIGHT.md). This page records what other systems publish, how the designs differ, and
the conditions under which another system is the better choice. A matched head-to-head against a
self-hosted Hindsight 1.4.1 on 497 LoCoMo questions (same answer model, prompt and judge) is in
[docs/HINDSIGHT.md](HINDSIGHT.md#head-to-head-run-28-december-2026): Hindsight recall 72.2% vs
ATLAS k=20 plain 68.2%, ATLAS k=20 with the evidence-then-answer prompt 73.6%, ATLAS with gists, `cot3` and
the IRCoT loop **82.7%**, and Hindsight's own `reflect` loop 82.3% at 29 s per question.

## Published benchmark results

Each figure below is self-published by the project concerned. Corpora, answer models, judges and
metrics differ between them, so the figures are not comparable with one another, and none of them
is comparable with the ATLAS ablation.

| system | reported result | source |
|---|---|---|
| Hindsight | 89.61 on LoCoMo, 91.4 on LongMemEval; the paper states partial independent reproduction by the Virginia Tech Sanghani Center and The Washington Post | [arXiv 2512.12818](https://arxiv.org/abs/2512.12818), [repository](https://github.com/hindsightai/hindsight) |
| Mnemosyne (Kaliber AI) | 54.6 average on LoCoMo; 65.8% blind human-evaluation win rate on longitudinal healthcare dialogues | [arXiv 2510.08601](https://arxiv.org/abs/2510.08601) |
| Mem0 / Zep / Letta | 66.9 / 75.1 / 74.0 on LoCoMo, as published by each vendor | vendor pages |
| **ATLAS** | 79.3% on LoCoMo (1,986 questions, k=20 turns + 10 gists, `cot3` prompt + IRCoT loop; **75.5%** on the 1,540 non-adversarial), `deepseek-flash` answer + judge, one LLM pass per session at ingest. LongMemEval oracle 82.6% (500 q, deepseek-flash judge, different split from Hindsight's S). | [docs/BENCHMARK-LOCOMO.md](BENCHMARK-LOCOMO.md), [docs/LOCOMO-IMPROVEMENTS.md](LOCOMO-IMPROVEMENTS.md) |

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

- **Accuracy on standard benchmarks:** Hindsight reports 89.61 on LoCoMo and 91.4 on LongMemEval;
  Mnemosyne reports 54.6 on LoCoMo and a 65.8% human win rate. ATLAS's own LoCoMo headline is 79.3%
  (75.5% on the 1,540-question basis) on a different answer model and judge, so treat cross-harness
  comparison as indicative only.
- **Scale:** ATLAS performs a full-corpus numpy scan and is comfortable to about 100k atoms; there
  is no multi-tenant support. PostgreSQL/pgvector and graph-based systems are the appropriate tools
  above that range.
- **Maturity:** ATLAS is pre-1.0, maintained by a single maintainer, and has no hosted option, team
  features or dashboards.
- **Extraction quality:** measured on one conversation — the extractor keeps durable user facts and
  drops most conversational detail (evidence found 2.0% vs 72.7% for verbatim turns), so ATLAS
  keeps turns verbatim and treats extraction as an addition, not the record.
- **Reranker:** optional (`ATLAS_RERANK_MODEL`), off by default — it lifts rank 1 but not k=20 accuracy.

## Open measurement

A LongMemEval run, a LoCoMo run with an extraction stage and a GPT-class answer model, and the
public `sdebench` agent benchmark remain open. What each of those needs is the same: the corpus,
answer model and judge named, and the failures included.
