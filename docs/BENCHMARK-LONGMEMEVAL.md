# LongMemEval result — ATLAS on the oracle split

[LongMemEval](https://github.com/xiaowu0162/LongMemEval) (ICLR 2025) — 500 questions over long
multi-session chat histories. Three splits exist: **oracle** (only the evidence sessions, 15 MB),
**S** (~115k tokens per question, 45–50 sessions, 277 MB) and **M** (~1.5M tokens, 2.7 GB).
This run is the **oracle** split: retrieval is taken out of the test, the reader sees the sessions
that contain the answer. It is an upper-bound measurement of ATLAS's reader over long conversations,
not a retrieval benchmark.

**Run.** `scripts/atlas-longmemeval.py --data ~/longmemeval/longmemeval_oracle.json --k 20
--answer-prompt cot3`, `deepseek-flash` answers and judges, official LongMemEval per-type judge
prompts (copied from `src/evaluation/evaluate_qa.py`), abstention questions judged by the
abstention prompt. Every turn becomes an atom `[YYYY-MM-DD] role: text` (the session date is taken
from `haystack_dates`), hybrid recall at k=20, `cot3` two-line prompt. 500 questions, 0 errors,
3,059 s on 8 CPU cores.

| question type | n | accuracy |
|---|---|---|
| single-session-user | 70 | 92.9% |
| single-session-assistant | 56 | 100.0% |
| single-session-preference | 30 | 56.7% |
| multi-session | 133 | 72.9% |
| temporal-reasoning | 133 | 80.5% |
| knowledge-update | 78 | 91.0% |
| **abstention** (separate count) | 30 | 96.7% |
| **overall** | **500** | **82.6%** |

Per-question records: [reports/longmemeval-atlas-oracle.json](../reports/longmemeval-atlas-oracle.json).

## S split — attempted, not measured

The S split (500 questions, 45–50 sessions each, ~115k tokens per question) was run on this
laptop: 8 sharded processes, one thread each. At ~16 minutes per question the full run needed
another ~10 hours, so it was stopped at **200 of 500 questions**. That 200-question slice
(**77.5%** — knowledge-update 96.4, single-session-user 84.4, single-session-assistant 100,
single-session-preference 42.1, multi-session 61.2, temporal-reasoning 82.0, abstention 100) is
unbalanced across types and is **not** a headline result. The full S run stays open.

## What this is and is not

- It is **oracle**: the haystack contains only the sessions with the answer, so it measures how well
  the reader answers when the evidence is present. It does not measure ATLAS retrieval over
  LongMemEval's long histories — that needs the S or M split.
- Hindsight's published LongMemEval figures (**91.4%**, and 89.0% with GPT-OSS-120B) are on the
  **S** split with a Gemini-3 Pro reader and a GPT-OSS-120B judge (arXiv 2512.12818, Table 3).
  Different split, different answer model, different judge — **not comparable** with this run.
- A like-for-like LongMemEval head-to-head on the S split would need both systems on all 500
  histories of ~48 sessions each; ATLAS can do S on this machine (an overnight run), Hindsight's
  per-session LLM consolidation makes 500 × 48 sessions a multi-day job on the same CPU.
- The split to quote honestly today is the oracle result (82.6%, deepseek-flash judge) or the
  LoCoMo head-to-head ([docs/HINDSIGHT.md](HINDSIGHT.md)).
