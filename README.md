# ATLAS

[![tests](https://github.com/MrAryavart/atlas-memory/actions/workflows/tests.yml/badge.svg)](https://github.com/MrAryavart/atlas-memory/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![release](https://img.shields.io/badge/release-v0.9.0-brightgreen)](https://github.com/MrAryavart/atlas-memory/releases)
[![python](https://img.shields.io/badge/python-3.10%2B-3776AB)](pyproject.toml)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

**Your AI chat forgets everything when the conversation ends. ATLAS gives it a long-term memory — on your own computer, in one file, that you can open and read.**

No server. No subscription. No database to run. One command installs it, and then it looks after itself.

https://github.com/user-attachments/assets/3f5457f3-4950-4161-a924-b6fabc1c2b18

*ATLAS explainer — 1:32 walkthrough, 1080p, 4.1 MB. Full narration (4:34, 13 scenes):
[atlas-explainer.mp4 on the v0.9.0 release](https://github.com/MrAryavart/atlas-memory/releases/download/v0.9.0/atlas-explainer.mp4) ·
[docs/media/atlas-explainer.mp4](docs/media/atlas-explainer.mp4).*

*Memory walk-through — 2:03, one memory from message to answer to update (`$2.99` → `$3.15` → "as of May" `$2.99`), 1080p, 5 MB:
[atlas-demo.mp4 on the v0.9.0 release](https://github.com/MrAryavart/atlas-memory/releases/download/v0.9.0/atlas-demo.mp4) ·
[docs/media/atlas-demo.mp4](docs/media/atlas-demo.mp4) ·
[master, 26 MB](https://github.com/MrAryavart/atlas-memory/releases/download/v0.9.0/atlas-demo-master.mp4).*

[![memory walk-through](docs/media/atlas-demo-poster.jpg)](https://github.com/MrAryavart/atlas-memory/releases/download/v0.9.0/atlas-demo.mp4)

---

## The problem, in one paragraph

Every chat you have with an AI starts from zero. It does not remember your name, the price you
quoted last week, or what you decided yesterday — unless somebody bolted a memory service on top.
Most of those services are a hosted database with an API key, a monthly bill, and no way to see
what they stored or why. ATLAS is the opposite: it keeps your AI's memory in **one SQLite file on
your disk**. You can copy it, back it up, open it in any SQLite viewer, and every single thing
your AI "remembers" can be traced back to the sentence it came from.

## What ATLAS does — in plain English

| | |
|---|---|
| 🧠 **Remembers in one-line claims** | Each memory is a single sentence with its source, a confidence score, and a tag saying where it came from (a person said it, a tool showed it, the model guessed it). |
| 🕰 **Never overwrites history** | When a fact changes — a price goes from $99 to $129 — the old one is kept and the new one points back at it. You can always see what the memory used to say. |
| 🔍 **Finds it by meaning, not just by word** | Searches by keywords *and* by meaning at the same time, so "what does the support plan cost" finds "Acme's plan is $99/mo" even with no words in common. |
| 💡 **Speaks up when it matters** | Instead of waiting to be asked, it can surface a relevant memory at the right moment — and it learns from you which kinds of reminders are useful. |
| 📖 **Lets you read it** | Memory is rendered as a wiki you can read, with a citation on every bullet. |
| 🔒 **Stays yours** | Queries are answered on your machine. Nothing is sent anywhere at query time, and there is no vendor to pay. |

## Install — one line, then nothing

```bash
curl -fsSL https://raw.githubusercontent.com/MrAryavart/atlas-memory/main/install.sh | sh
```

That is the whole setup. In about a minute the installer:

1. creates a private Python environment under `~/.atlas` (nothing is installed system-wide),
2. downloads the local embedding model — the thing that understands meaning,
3. **wires ATLAS into the AI tools it finds on your machine** (Claude Desktop, Cursor, VS Code,
   Windsurf, Zed, Codex CLI) so they can use the memory through MCP — the standard "AI plugin" protocol,
4. runs its first maintenance pass and writes its first report.

Backups are made of every config file it edits, and it records what it changed so it can undo it.

**After that there is nothing to do — no cron job, no service, no audit to run.** About every twelve
hours (twelve plus or minus four, deliberately irregular) whichever process opens the memory first
runs the housekeeping pass in the background: ageing old facts, linking related ones, flagging
factual conflicts for a decision, and folding exact duplicates. It writes its own report to
`~/.atlas/reports/` and never bothers you with it. If something goes wrong, it is recorded and
retried — never raised at you.

```
$ atlas status
ATLAS 0.8.0
  store        /home/you/.atlas/atlas.db
  atoms        1284  {'fact': 812, 'preference': 96, ...}
  review       3 item(s) waiting — ignoring them is fine
  maintenance  7 pass(es), last 2026-12-27T09:12:04+00:00, next due in 13.4h
  last report  /home/you/.atlas/reports/maintenance-20261227-091204.md
```

Useful commands: `atlas doctor` (one health check),
`atlas uninstall` (undo the wiring), `atlas uninstall --purge` (and delete the memory too).
If your AI tool is not in the list above, `atlas install --print-config` prints the small JSON
block to paste into it.

> The name `atlas-memory` on PyPI belongs to an unrelated project, so the installer installs from
> this repository and checks the import afterwards rather than trusting the package name.

---

## How it works — the five words you need

| word | what it means |
|---|---|
| **atom** | One memory: a single sentence, a source reference, a confidence, and a veracity tag. That is the only thing ATLAS stores. |
| **veracity** | Where the claim came from — `stated` (a person said it), `tool` (we observed it), `inferred` (the model reasoned it out → goes to a review queue, never live) or `imported`. |
| **supersede** | When a fact changes, the new atom points back at the old one instead of overwriting it. History stays readable: `atlas_history <id>` lists every version, and `atlas_get --as-of 2026-03-01` answers what the value was on that date. A restated claim with a new value (`Bread price is $2.99` → `$3.15`) chains automatically — no id needed. |
| **recall** | Hybrid search: keyword search + meaning search, fused and ranked by importance and confidence. `explain=True` shows exactly how each result scored. |
| **thoughts** | Proactive recall: on every turn ATLAS searches quietly and only surfaces a memory if it clears a similarity floor, a 12-hour cooldown and your own past verdicts. |

> A claim cannot exist twice in two places, and every claim can be traced to the sentence it came from.

**What changed in the recall stack (Dec 2026):** verbatim turn atoms plus one gist pass per session
(6–10 bullet facts per session, same store), a two-quota search (top 20 turns **and** top 10 gists),
an IRCoT answer loop (the model writes `Search: <query>` when a fact is missing), and the `cot3`
two-line answer prompt. Worked example, plain language: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## How it works — for engineers

![ATLAS architecture — one SQLite file, with recall, thoughts, maintenance and the wiki on top](docs/media/atlas-architecture.svg)

One SQLite file. Every claim is an **atom** — one sentence, a source, a confidence, a veracity tag
(`stated` / `tool` / `inferred` / `imported`). Changed facts never contradict, they **supersede**.
Duplicates never pile up, they **merge** without losing sources. Recall is hybrid BM25 + local
embeddings, fused with RRF. Nothing calls a network at query time.

| Most memory layers | ATLAS |
|---|---|
| store chat summaries or vectors | store **atomic claims** with `source_ref`, confidence, veracity |
| overwrite or delete old facts | **supersede** chains + `merged_into` (history stays auditable) |
| merge by cosine similarity | merge only if `claims_compatible()` — changed values, negations, `used to` variants never fold |
| wait to be asked | **thoughts**: proactive recall gated by relevance, cooldown and your own verdicts |
| opaque ranking | `explain=True` shows fts rank, vector sim, RRF, importance, confidence, score |
| no human view | **wiki pages** rendered over atoms, every bullet cites its atom id |
| hosted service, per-query cost | one file, local embeddings, **$0 and offline at query time** |

**What is inside**

| Layer | What it does |
|---|---|
| **Recall** | hybrid FTS5 + bge-small embeddings (384d, local), RRF + importance + confidence; modes `fts`/`vec`/`hybrid`; `explain=True`; optional local cross-encoder rerank (`ATLAS_RERANK_MODEL=jinaai/jina-reranker-v1-turbo-en`, off by default — measured in [docs/LOCOMO-IMPROVEMENTS.md](docs/LOCOMO-IMPROVEMENTS.md)) |
| **Curation** | veracity tags, `supersedes`, `merged_into`, `atom_sources` evidence table, `pinned`, decay, review queue, correction ledger |
| **Thoughts** | proactive recall: cosine floor 0.62, 12 h cooldown, suppressed after 2× `already_knew`, learns from verdicts |
| **Maintenance** | runs itself (jittered 12 h ± 4 h, background thread, lease-guarded): decay · relink · conflicts → review queue · dedup sweep · ANALYZE |
| **Telemetry** | every recall logged (`recall_log`); verdicts `used / already_knew / all_clear / outdated`; `atlas report`; funnel |
| **Wiki** | pages over atoms (prose + cited facts), revision history, agent edits go through review, markdown render |
| **Graph** | `related(atom_id, hops=N)` recursive-CTE traversal over `edges` |
| **MCP server** | `atlas mcp`: 10 tools over stdio for any MCP client — and `initialize` instructions that make recall/observe automatic |
| **Portability** | JSONL export/import with ids, timestamps and status preserved |

Design rationale: [DESIGN.md](DESIGN.md) · measurements and methods: [BENCHMARKS.md](BENCHMARKS.md) ·
maintenance internals: [MAINTENANCE.md](MAINTENANCE.md) · history: [CHANGELOG.md](CHANGELOG.md).

## Benchmarks

Synthetic deterministic ablation, 330 atoms / 50 queries — reproduce with
`python scripts/atlas-bench.py` (method and caveats in [BENCHMARKS.md](BENCHMARKS.md)):

| mode | Recall@1 | Recall@5 | MRR |
|---|---|---|---|
| FTS5 / BM25 only | 0.580 | 0.660 | 0.609 |
| vector only | 0.840 | 0.980 | 0.891 |
| **hybrid (default)** | **0.820** | **0.980** | **0.876** |
| recency baseline | 0.020 | 0.100 | 0.046 |

Thoughts gate: 14/20 relevant contexts delivered a memory, 10/14 correct, **0/20** on irrelevant
contexts.

**LoCoMo (28 Dec 2026, 1,986 questions):** **79.3% overall accuracy** with `deepseek-flash` as both
answer model and judge, hybrid recall at k=20 turns + 10 gist atoms, per-session gist atoms beside
the verbatim turns (one LLM pass per session, 2,666 atoms), the `cot3` prompt and a 2-round IRCoT
loop — 58.9% multi-hop, 77.0% temporal, 51.0% open-domain, 83.4% single-hop, 92.4% adversarial
(refusal). On the 1,540 non-adversarial questions vendors report it is **75.5%**. The previous
headline was 77.8% / 73.6% (`cot2` + gists), before that 68.3% / 62.2% (no gists), plain k=20 64.6%
and k=10 61.2%. Method, judge check (92.5% agreement with a second judge) and caveats:
[docs/BENCHMARK-LOCOMO.md](docs/BENCHMARK-LOCOMO.md) · [BENCHMARKS.md](BENCHMARKS.md) ·
[docs/DESIGN-NEXT.md](docs/DESIGN-NEXT.md).

**LongMemEval (28 Dec 2026, oracle split, 500 questions):** **82.6%** with `deepseek-flash` as
answer model and judge and the official per-type judge prompts — single-session-user 92.9%,
single-session-assistant 100.0%, single-session-preference 56.7%, multi-session 72.9%,
temporal-reasoning 80.5%, knowledge-update 91.0%, abstention 96.7%. The oracle split contains only
the evidence sessions, so this measures the reader, not retrieval; Hindsight's published 91.4% is
on the S split with a Gemini-3 Pro reader and a GPT-OSS-120B judge — not comparable.
[docs/BENCHMARK-LONGMEMEVAL.md](docs/BENCHMARK-LONGMEMEVAL.md).

**How is this different from Hindsight, Mnemosyne or Mem0?** Those projects report higher LoCoMo
numbers under their own harnesses (Hindsight 89.6, Mem0 66.9, Zep 75.1, Letta 74.0, Mnemosyne 54.6);
a matched head-to-head against a self-hosted Hindsight 1.4.1 on 497 questions with the same answer
model and judge put ATLAS at 82.7% and Hindsight `reflect` at 82.3% (recall-only: 73.6% vs 72.2%).
ATLAS's own full-corpus headline is 79.3% (75.5% on the 1,540-question basis).
The differences are runtime,
provenance and cost — [docs/COMPARISONS.md](docs/COMPARISONS.md) has the full comparison,
including where ATLAS is **not** the better choice.

## Command reference

```bash
atlas install                 # one line, then nothing (creates store, wires clients, first pass)
atlas status                  # human summary: atoms, review, maintenance, last report
atlas doctor                  # one health check
atlas recall "what does the support plan cost"
atlas explain "support plan price"        # ranking breakdown per atom
atlas thoughts "how much do we charge?"   # proactive gate
atlas report 7                            # recall telemetry
atlas wiki list
atlas related at_... --hops 2             # graph neighbours
atlas export memories.jsonl               # portability
atlas mcp                     # stdio MCP server (what AI clients launch)
atlas maintain --status       # maintenance state (it normally runs itself)
atlas uninstall [--purge]
```

## Use as a Hermes memory provider

1. Place the code outside `~/.hermes/plugins/` (e.g. `~/atlas-memory/`).
2. `ln -s /path/to/atlas-memory/atlas ~/.hermes/plugins/atlas`
3. `hermes config set memory.provider atlas`, then enable the plugin (`hermes plugins enable atlas`)
   if it sits on the disabled list.
4. Restart the gateway. The provider exposes the `atlas_*` tools below.

| Tool | Purpose |
|---|---|
| `atlas_put` / `atlas_get` | store an atom / hybrid recall (`explain=True` optional; `as_of=DATE` for a past date, `include_superseded=True` for old versions) |
| `atlas_history` | every version of a fact, newest first |
| `atlas_verdict` / `atlas_report` | judge a recall / read telemetry |
| `atlas_thoughts` | proactive recall + funnel |
| `atlas_wiki` | pages over atoms: list / show / upsert (review-gated) / add_facts / render |
| `atlas_stats` / `atlas_capture` | health / force extraction flush |
| `atlas_review_queue` / `atlas_review_decision` | review workflow |
| `atlas_persona` / `atlas_scenarios` | L3 identity card / L2 episodic files |

## Maintenance scripts (the power-user path)

The self-maintenance pass runs all of this for you. The scripts remain for manual control and for
benchmarking — each is a dry run unless asked to write.

| Script | Purpose |
|---|---|
| `scripts/atlas-dedup-sweep.py` | fold cosine ≥ 0.92 near-duplicates into one keeper (`merged_into`, never deleted); dry run by default |
| `scripts/atlas-reembed.py` | detect + repair embeddings that disagree with the current model (cos < 0.95) |
| `scripts/atlas-consolidate.py` | dream cycle: relink → conflicts to review queue → optional dedup sweep |
| `scripts/atlas-relink.py` | edges, duplicate drift, unit-bearing value conflicts, fading atoms |
| `scripts/atlas-correct.py` | wrong answer → superseding atom + source-doc correction ledger |
| `scripts/atlas-bench.py` | retrieval ablation + thoughts-gate benchmark |

## Privacy and network

- **Local, no network at query time:** storage, embeddings (fastembed bge-small), recall, thoughts,
  wiki and maintenance all run on the machine.
- **Extraction can call an LLM.** The extraction stage (turns → atoms) uses the host auxiliary model
  when available, otherwise an OpenAI-compatible endpoint configured via `ATLAS_LLM_BASE_URL`,
  `ATLAS_LLM_API_KEY`, `ATLAS_LLM_MODEL`. If neither is set, extraction does not run. Transcripts sent
  through extraction leave the machine in that case — point it at a local model if that matters.
- **Tiers are labels, not access control.** `private` / `fleet` / `public` on wiki pages describe
  intent; they are not enforced permissions.

## Limits (stated plainly)

Full-corpus numpy vector scan is comfortable to ~100k atoms, not millions. The cross-encoder reranker is
opt-in (`ATLAS_RERANK_MODEL`) and off by default: it lifts rank 1 but not k=20 accuracy
([docs/LOCOMO-IMPROVEMENTS.md](docs/LOCOMO-IMPROVEMENTS.md)). Extraction quality is not benchmarked yet. No built-in
encryption or backup orchestration. Wiki tiers are not enforced. Multi-hop traversal exists
(`related`), graph-assisted recall does not yet fold into `atlas_get` ranking.

## Tests

```bash
for t in tests/test_*.py; do python "$t" || exit 1; done    # 15 suites, 309 checks, no network
```

Every suite is a self-contained script on a throwaway DB (no live store is touched). Individually:
`test_store.py` (schema, put/get, hybrid recall, expiry, decay, supersede) ·
`test_extraction.py` (guardrailed extraction, review routing) · `test_persona.py` ·
`test_telemetry.py` · `test_thoughts.py` · `test_wiki.py` · `test_dedup_guard.py` ·
`test_search_modes.py` · `test_extras.py` · `test_maintenance.py` (self-maintenance, lease, nothing
deleted) · `test_installer.py` (one-click install, wiring, uninstall) · `test_mcp.py` (MCP protocol) ·
`test_rerank.py` (optional cross-encoder: ordering, explain entry, fallbacks) ·
`test_versions.py` (auto-supersede on changed values, history chains, `as_of` recall, guards) ·
`test_conflicts.py` (conflicting atoms flagged in prefetch).

## Contributing

Bug reports, docs fixes, benchmarks and features are all welcome — the project is set up for it:

- **[CONTRIBUTING.md](CONTRIBUTING.md)** — how to set up a dev environment, the branch model
  (`main` is protected; work happens on `feat/…`, `fix/…`, `docs/…` branches), commit style
  (Conventional Commits) and the PR checklist.
- **[ROADMAP.md](ROADMAP.md)** — what is planned, and what is explicitly not.
- **[docs/RELEASING.md](docs/RELEASING.md)** — the versioning and release policy.
- Good first issues are labelled `good first issue`. If a memory you expected is missing, an
  `explain=True` block is the fastest way to reproduce it.
- This project follows a [Code of Conduct](CODE_OF_CONDUCT.md). Security reports go through
  [SECURITY.md](SECURITY.md), privately.

## License

MIT — see [LICENSE](LICENSE).
