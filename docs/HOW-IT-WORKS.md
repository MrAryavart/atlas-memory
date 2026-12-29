# How ATLAS remembers — the current stack (Dec 2026), in plain words

ATLAS is one SQLite file. Nothing leaves the machine. This page explains what happens when you
tell it something and when you ask it something, using one worked example throughout.

## 1. What gets stored

Everything you say is saved as an **atom** — one sentence, one claim, with its source.

```
[2026-05-04] You: The bread at the corner shop is $2.99 a loaf.
   atom_id  a1c4…
   source_ref  chat:2026-05-04:17       ← the exact message it came from
   veracity    stated                   ← you said it (vs tool / inferred / imported)
   importance  0.5      created_at  2026-05-04T09:12
```

Two kinds of atoms end up in the same store:

| kind | who writes it | example |
|---|---|---|
| **turn atoms** | the raw message, verbatim, never summarised | `[2026-05-04] You: The bread… $2.99` |
| **gist atoms** | once per session, the model writes 6–10 bullet facts (`gist:` in `source_ref`) | `[2026-05-04] bread at the corner shop costs $2.99 per loaf` |

The turns are the record; the gists are a summary layer that makes facts easier to find. If a
summary is wrong, the original sentence is still there.

## 2. How it is found

A question runs one local search that fuses keyword (BM25) and meaning (384-dim local embeddings)
and then keeps two quotas:

- **top 20 turn atoms** — the exact sentences,
- **top 10 gist atoms** — the summaries (so summaries never push the real sentence out).

No network, no API call for this step; it takes about 35 ms for a 10-conversation store.

## 3. How it answers

The answer path is a small loop, not one shot (IRCoT):

1. The model writes a one-line reasoning step over what it retrieved.
2. If a fact is still missing, it emits `Search: <query>`, ATLAS searches again, appends the new
   atoms — up to two rounds.
3. Then the two-line answer prompt (`cot3`):

```
Evidence: 2026-05-04 the corner shop bread was $2.99 [a1c4], 2026-06-02 it went to $3.15 [b7e2]
Final answer: $3.15
```

Hypothetical or character questions ("would Caroline…?", "what traits might…?") get the most
likely answer with a brief reason instead of a refusal; factual questions refuse only when no
excerpt states the fact.

## 4. When a fact changes

New facts supersede old ones instead of overwriting them.

```
[2026-06-02] You: Bread is $3.15 now.
   → new atom b7e2  supersedes  a1c4
```

- `search("what is the bread price")` → **$3.15** (the old atom is hidden from recall)
- `search("bread price", as_of="2026-05-10")` → **$2.99** (the price on that date)
- `history(b7e2)` → both versions, who said what, when
- conflicts that are not a clear update are queued for review (`may_conflict` edges), never
  auto-resolved.

## 5. What it costs and where it sits

| | turn atoms | + one gist pass per session | recall | answer |
|---|---|---|---|---|
| cost | $0, local embedding | one small LLM call per session at ingest | $0, ~35 ms | 1–3 small LLM calls |
| store | same SQLite file | same SQLite file | — | — |

Measured on LoCoMo (1,986 questions, `deepseek-flash` answer + judge): **79.3% overall / 75.5%**
on the 1,540 non-adversarial questions, and **82.7% vs Hindsight 1.4.1 `reflect` 82.3%** on the
497-question matched head-to-head. Details: [BENCHMARK-LOCOMO.md](BENCHMARK-LOCOMO.md),
[HINDSIGHT.md](HINDSIGHT.md).
