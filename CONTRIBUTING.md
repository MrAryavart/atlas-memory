# Contributing to ATLAS

Thanks for taking a look. ATLAS is a local-first memory store for agents; the core value is
provenance and honesty about what is known, so contributions that protect those properties are
the most welcome. This file covers the design rules, getting set up, the branch and commit
workflow, and the PR checklist.

## 1. Ground rules (the design constraints)

1. **One store, views on top.** Do not add a second database for a new feature. Wiki pages,
   thoughts, telemetry, edges — all live in the same SQLite file.
2. **Never lose provenance.** New write paths must record `source_ref`; merges go to
   `atom_sources`; nothing is hard-deleted when supersede/merge works.
3. **Nothing inferred becomes a fact without a gate.** New derived writes go to `review_queue`
   (or an explicit review decision), never straight to `atoms` as `stated`.
4. **Skip hidden atoms.** Any query path over `atoms` must exclude `merged_into` rows and ids
   targeted by `supersedes` unless it asks for history (`include_superseded=True`).
5. **Similarity is not equivalence.** Any dedup/merge decision must pass `claims_compatible()`
   (changed unit values, negations, temporal variants are never folded).
6. **No fixed-cron capture, no network at query time.** Recall and embeddings are local. Optional
   extraction may call an LLM; document any new network use. Maintenance runs itself from inside
   the process — never add a required scheduler, cron job or service.

## 2. Getting set up

Requires Python 3.10+.

```bash
git clone https://github.com/MrAryavart/atlas-memory
cd atlas-memory
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"            # numpy, sqlite-vec, fastembed, pytest, ruff
```

Run what CI runs, in the same order:

```bash
for t in tests/test_*.py; do python "$t" || exit 1; done   # 13 suites, 270 checks, no network
python scripts/atlas-demo.py                               # end-to-end demo on a throwaway store
ruff check .                                               # lint
```

Every suite is a self-contained script on a throwaway DB (`ATLAS_DB_PATH`), so running the tests
never touches a real memory store; if your Python lacks the deps, the suites run under any
interpreter where `import sqlite_vec, fastembed` works.

## 3. Branches and commits

ATLAS uses **GitHub flow**: `main` is always releasable and is protected; every change goes
through a short-lived branch and a pull request.

| branch | for | lifetime |
|---|---|---|
| `main` | the stable, released code | permanent, protected |
| `feat/<short-name>` | a new feature | delete after merge |
| `fix/<short-name>` | a bug fix | delete after merge |
| `docs/<short-name>` | documentation, README, videos | delete after merge |
| `chore/<short-name>` | tooling, CI, dependencies | delete after merge |
| `release/x.y` | only when a release needs stabilising | deleted at release |

Rules enforced by branch protection on `main`:

- no direct pushes — open a pull request;
- the `tests` status check must pass before merge;
- linear history (squash merge), no force pushes, no branch deletion.

Commit messages follow **[Conventional Commits](https://www.conventionalcommits.org/)**:

```
feat(mcp): add atlas_observe tool
fix(dedup): never fold a temporal variant
docs(readme): explain atoms in plain words
test(maintenance): cover the lease path
chore(deps): bump fastembed
```

A PR title is checked in CI (`pr-title` workflow) so the squash commit lands in the right shape.
Types: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `chore`, `ci`. A `!` or a
`BREAKING CHANGE:` footer marks an incompatible change.

## 4. Adding a feature

- Write the test first, in `tests/test_<topic>.py`, following the existing `check(name, cond)`
  pattern and the `RESULT: N passed, M failed` footer.
- Keep the public API in `store.py` (one class) and expose CLI/tool wiring in `cli.py` /
  `tools.py` / `mcp.py`; no new subsystem directories.
- If you add a table, add it to `SCHEMA_SQL` and an idempotent migration in `_migrate()`.
- Run the benchmark if you touch recall ordering: `python scripts/atlas-bench.py`.

## 5. Pull request checklist

- [ ] One logical change; the branch is named `feat/…`, `fix/…`, `docs/…` or `chore/…`
- [ ] Tests added or updated in `tests/test_<topic>.py`, and the whole suite passes locally
- [ ] `ruff check .` is clean
- [ ] Docs updated when behaviour changed (README table, DESIGN.md; SECURITY.md if you added a network call)
- [ ] `CHANGELOG.md` has a line under `## [Unreleased]`
- [ ] No new dependency without a reason in the PR description
- [ ] The design constraints in §1 are respected (say which one applies if the PR writes to the store)

Open the PR against `main`, say *what changed and why*, and link the issue it closes
(`Closes #123`). Review is a conversation, not a gate: expect one round of questions.

## 6. Reporting issues

Open an issue with: what you ran, what you expected, the atom/row you got (redact personal
text), and the relevant `explain=True` block if it is a retrieval issue. That block (`fts_rank`,
`vec_rank`, `vec_sim`, `rrf`, `importance`, `confidence`, `score`) is usually enough to
reproduce ranking bugs. Use the issue templates.

## 7. What is a great contribution here

- A **reproduction** of a memory bug: the query, the `explain=True` output, the atom(s) involved.
- A **benchmark** on the same synthetic corpus so numbers stay comparable — see [BENCHMARKS.md](BENCHMARKS.md).
- **Adversarial tests** for the guards: `claims_compatible()`, superseded filtering, dedup merges,
  the review queue, the maintenance lease.
- **Docs with the plain-language bar**: if someone who has never heard of "embedding" cannot follow
  the paragraph, it is not finished.
- **MCP client reports**: which client, which version, what the handshake said.

## 8. What needs a discussion first

Open an issue before writing code for: a new table or file format; anything that changes the
on-disk schema; anything that adds a network call; changes to the ranking formula; a new
dependency that is not pure-Python.

## 9. Scope notes

Known limits we are not pretending to have solved: wiki `private/fleet/public` tiers are labels,
not enforced access control; retrieval is a full-corpus numpy scan (comfortable to ~100k atoms);
no cross-encoder reranker yet; extraction quality is not benchmarked yet. PRs that move any of
those are welcome. The full list is in the README's *Limits* section and in [ROADMAP.md](ROADMAP.md).

## 10. Review and release

- Reviews: a maintainer reads every PR; small PRs get merged quickly.
- Releases: cut from `main` when a coherent set of changes is ready — see
  [docs/RELEASING.md](docs/RELEASING.md). Version numbers are assigned at release time, not per PR.
- Contributors are credited in the release notes.

## 11. Community and license

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately
through [SECURITY.md](SECURITY.md) — never in a public issue. By contributing you agree your
contribution is licensed under the MIT license.
