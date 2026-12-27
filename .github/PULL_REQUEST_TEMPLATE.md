## What changed

<!-- one paragraph: what changed and why. Link the issue: Closes #123 -->

## How it was tested

<!-- which suites, which new checks; `for t in tests/test_*.py; do python "$t" || exit 1; done` -->

## Checklist

- [ ] Branch named `feat/…`, `fix/…`, `docs/…` or `chore/…`
- [ ] Tests added or updated (and the whole suite passes locally)
- [ ] `ruff check .` is clean
- [ ] `CHANGELOG.md` has a line under `## [Unreleased]`
- [ ] Docs updated if behaviour changed
- [ ] Design constraints respected (CONTRIBUTING.md §1) — if the PR writes to the store, say which one applies
