# LoCoMo result — 27 December 2026

One run of [LoCoMo](https://github.com/snap-research/locomo) (`locomo10.json`): 10 conversations,
1,986 questions in five categories. ATLAS 0.8.0, hybrid recall at k=10, `deepseek-flash` as both
answer model and judge.

The current headline is the session-gist + `cot3` + IRCoT configuration: **79.3% overall**
(1,986 questions, 0 errors) and **75.5%** on the 1,540 non-adversarial questions, at k=20 turns
plus 10 gist atoms per question. Earlier runs published here: gists + `cot2` (77.8% / 73.6%), the
evidence-then-answer prompt at k=20 (68.3% / 62.2%), the plain k=20 run (64.6%) and the original
k=10 run (61.2%, below). The diagnostics that explain the differences — evidence-rank curves,
reranker, answer-model and prompt tests — are in
[docs/LOCOMO-IMPROVEMENTS.md](LOCOMO-IMPROVEMENTS.md) and [docs/DESIGN-NEXT.md](DESIGN-NEXT.md).

## Result — current headline (k=20 turns + 10 gists, `cot3` prompt, IRCoT loop)

Ingestion is the turns verbatim **plus** one LLM pass per LoCoMo session that writes 1–10 bullet gist
atoms (`[YYYY-MM-DD] fact`, `source_ref = gist:<sample>:D<session>:<i>`); the ten conversations
produce 2,666 gist atoms (`scripts/atlas-make-gists.py`). Retrieval is hybrid search with a
separate quota: the top 20 turns **and** the top 10 gist atoms (`--gist-quota 10`), then up to two
IRCoT rounds where the reasoning step may emit `Search: <query>`. The answer prompt is `cot3`
(two lines — `Evidence:` then `Final answer:` — with inference allowed for hypothetical/character
questions, refusal only when no excerpt states the fact). `deepseek-flash` answers and judges.

| category | questions | accuracy (LLM judge) | token F1 |
|---|---|---|---|
| 1 multi-hop | 282 | 58.9% | 0.320 |
| 2 temporal | 321 | 77.0% | 0.350 |
| 3 open-domain | 96 | 51.0% | 0.155 |
| 4 single-hop | 841 | 83.4% | 0.491 |
| 5 adversarial (should refuse) | 446 | 92.4% | — |
| **overall** | **1,986** | **79.3%** | **0.409** |
| **cats 1–4 only** (the basis vendors report) | **1,540** | **75.5%** | — |

Per-question results: [reports/locomo-full-cot3-k20q10.json](../reports/locomo-full-cot3-k20q10.json),
gist atoms used: [reports/locomo-gists-10conv.json](../reports/locomo-gists-10conv.json). 2,531 s
on 8 CPU cores (extra LLM calls: gist-quota deep search, IRCoT rounds).
On the 497-question head-to-head set this configuration scores **82.7% vs Hindsight 1.4.1
`reflect` 82.3%** (same answer model, prompt-agnostic judge, same retrieval-free comparison);
per-question: [reports/locomo-497-cot3-k20q10.json](../reports/locomo-497-cot3-k20q10.json).

## Result — gists + `cot2` (previous headline)

| category | questions | accuracy (LLM judge) | token F1 |
|---|---|---|---|
| 1 multi-hop | 282 | 55.0% | 0.335 |
| 2 temporal | 321 | 76.0% | 0.273 |
| 3 open-domain | 96 | 37.5% | 0.155 |
| 4 single-hop | 841 | 83.1% | 0.531 |
| 5 adversarial (should refuse) | 446 | 92.2% | — |
| **overall** | **1,986** | **77.8%** | **0.418** |
| **cats 1–4 only** | **1,540** | **73.6%** | — |

Per-question results: [reports/locomo-full-cot2-ircot-gists.json](../reports/locomo-full-cot2-ircot-gists.json).
Turn-level evidence recall reads 67.3% only because gist atoms take top-20 slots; the same retrieval
without gists scores 75.5% evidence-in-top-20 but 5.4 points less accuracy on the 497-question set.

## Result — evidence-then-answer prompt (k=20, previous headline)

The answer prompt asks for two lines — `Evidence: <the dates and facts used, with the excerpt id and
relative times converted to dates>` then `Final answer: <1–6 words>`; the judge sees only the
final answer. `deepseek-flash` answers and judges; retrieval identical to the k=10 run but k=20.

| category | questions | accuracy (LLM judge) | token F1 | evidence in top-20 |
|---|---|---|---|---|
| 1 multi-hop | 282 | 42.6% | 0.348 | 77.3% |
| 2 temporal | 321 | 65.1% | 0.499 | 79.8% |
| 3 open-domain | 96 | 40.6% | 0.186 | 53.3% |
| 4 single-hop | 841 | 70.2% | 0.530 | 80.6% |
| 5 adversarial (should refuse) | 446 | 89.2% | — | — |
| **overall** | **1,986** | **68.3%** | **0.469** | **75.5%** (cats 1–4) |
| **cats 1–4 only** (the basis vendors report) | **1,540** | **62.2%** | **0.469** | — |

Per-question results: [reports/locomo-k20-cot.json](../reports/locomo-k20-cot.json). The gain over
the plain prompt is concentrated in date handling and open-domain reasoning (temporal +14.3 points,
open-domain +11.5, adversarial +5.8, multi-hop +0.7, single-hop −1.6); token F1 falls because the
final answer carries an "In ..." phrasing.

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
  questions, in the top 20 for 75.5%, and end-to-end accuracy at k=10 is 61.2% (68.3% at k=20 with
  the evidence-then-answer prompt). A better retriever (larger k, reranker for rank 1) moves the
  first number; the answer prompt moves the rest.
- Multi-hop (42.6%) and open-domain (40.6%) remain the weak categories at the headline setting, as
  expected from a single-pass top-k retriever with no multi-step reasoning and no web access.
  A reflect-style re-query loop was tested (`--reflect`) and did not help at this model size.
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
