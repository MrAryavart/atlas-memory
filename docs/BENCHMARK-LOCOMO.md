# LoCoMo result — 27 December 2026

One run of [LoCoMo](https://github.com/snap-research/locomo) (`locomo10.json`): 10 conversations,
1,986 questions in five categories. ATLAS 0.8.0, hybrid recall at k=10, `deepseek-flash` as both
answer model and judge.

Two runs are published: k=10 (below) and k=20 (64.6% overall, token F1 0.508). The diagnostics
that explain the difference — evidence-rank curves, a reranker test, a stronger-answer-model test —
are in [docs/LOCOMO-IMPROVEMENTS.md](LOCOMO-IMPROVEMENTS.md).

## Result (k=10)

| category | questions | accuracy (LLM judge) | token F1 | evidence in top-10 |
|---|---|---|---|---|
| 1 multi-hop | 282 | 33.3% | 0.324 | 64.9% |
| 2 temporal | 321 | 49.2% | 0.463 | 71.7% |
| 3 open-domain | 96 | 25.0% | 0.192 | 43.8% |
| 4 single-hop | 841 | 65.3% | 0.525 | 71.0% |
| 5 adversarial (should refuse) | 446 | 87.4% | — | — |
| **overall** | **1,986** | **61.2%** | **0.454** | **68.3%** (cats 1–4) |

Per-question predictions, grades and gold answers: [reports/locomo-k10.json](../reports/locomo-k10.json)
(retrieved atom texts omitted there; re-running the harness regenerates them).

## Method

- **Harness:** `scripts/atlas-locomo.py` — one process, no hidden state.
- **Ingestion:** every conversation turn becomes one atom,
  `[YYYY-MM-DD] Speaker: text`, `source_ref = locomo:<sample>:<dia_id>`, dedup off. **No LLM
  extraction step** — the turns are stored verbatim.
- **Retrieval:** ATLAS `search(question, limit=10, mode="hybrid")` — FTS5 + local bge-small, RRF.
- **Answer model:** `deepseek-flash`, thinking disabled, system prompt in the script: answer from
  the retrieved atoms only, 1–6 words, explicit calendar dates, "No information available" when the
  atoms do not contain the answer.
- **Judge:** `deepseek-flash`, binary CORRECT / INCORRECT, semantic equivalence accepted.
  Category 5 (adversarial) is graded as "should refuse": a specific answer is wrong, a statement
  that the information is not available is right.
- **Cost / time:** 533 s on 8 CPU cores, about 1.2M input tokens for answers plus judges.

### Judge check

200 randomly chosen items were re-judged by `deepseek-v4-pro`: **92.5% agreement**, and the
accuracy on that subset barely moved (58.0% first judge vs 57.5% second). The judge is not perfect;
it is consistent.

## What the numbers say

- Retrieval is the ceiling: the gold evidence appears in the top 10 for 68.3% of answerable
  questions, and end-to-end accuracy is 61.2%. A better retriever (reranker, larger k, LLM
  extraction into atomic claims) moves the first number; the answer prompt moves the rest.
- Multi-hop (33%) and open-domain (25%) are the weak categories, as expected from a single-pass
  top-k retriever with no multi-step reasoning and no web access.
- The adversarial category (87.4%) shows the "answer only from memories" instruction works: the
  model refused 377 of 446 unanswerable questions.

## Caveats — read before quoting the number

- **Not comparable with vendor LoCoMo numbers.** Hindsight reports 89.61, Mem0 66.9, Zep 75.1,
  Letta 74.0, Mnemosyne 54.6 — each measured with its own answer model, judge, prompt, k and
  extraction pipeline. This run uses `deepseek-flash` for both answering and judging and stores
  turns without LLM extraction. Quote the setup alongside the number, or not at all.
- **No extraction stage.** A system that distils turns into claims with an LLM may retrieve better
  at the same k; this run does not use ATLAS's extraction pipeline.
- **Single run, single machine, no confidence intervals.** The 92.5% judge agreement is the only
  stability check performed so far.
- **Answer model = judge model family.** Same family both sides; that is why the re-judge check
  above exists.
- **LoCoMo itself has known noise** (some gold answers are debatable). The token-F1 column is
  included so that a reader can recompute without trusting the judge.

## Reproduce

```bash
curl -O https://raw.githubusercontent.com/snap-research/locomo/main/data/locomo10.json
DEEPSEEK_API_KEY=... python scripts/atlas-locomo.py \
    --data locomo10.json --out reports/locomo-k10.json --k 10 --workers 8
```

Runs in about nine minutes and prints the summary table above.
