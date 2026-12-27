# Release and versioning policy

ATLAS follows **[Semantic Versioning](https://semver.org/)** (`MAJOR.MINOR.PATCH`) and
**[Keep a Changelog](https://keepachangelog.com/en/1.1.0/)**. The point of writing it down is that
version numbers mean something and do not move on every commit.

## What the numbers mean here

| change | bump | example |
|---|---|---|
| incompatible change to a public API, the CLI, the on-disk schema or the MCP tool contract | **MAJOR** (0.x: MINOR, see below) | a tool is removed, an atom field is renamed |
| new capability, backwards compatible | **MINOR** | a new MCP tool, a new `atlas` subcommand, a new table |
| backwards-compatible fix or docs-only change worth shipping | **PATCH** | a ranking bug fix, a README correction |

**Pre-1.0 convention (today):** while the version is `0.x`, a breaking change bumps the MINOR
number and a fix bumps PATCH — `0.8.0 → 0.9.0` for features or breaking changes,
`0.8.0 → 0.8.1` for fixes only. That is the standard way to read SemVer before 1.0, so the
project does not jump numbers to look mature.

**A version is assigned at release time, never in a PR.** A pull request does not touch
`pyproject.toml` or `config.PROVIDER_VERSION`; it adds a line under `## [Unreleased]` in
`CHANGELOG.md` and, where an API changed, notes the migration.

## Release process

Releases are cut from `main`. `main` is always releasable — there is no long-lived `develop`.

1. **Collect.** When a coherent set of changes is ready, open a `release/x.y` branch only if the
   release needs stabilising; otherwise work directly on the changelog with a `chore(release)` PR.
2. **Changelog.** Move everything under `## [Unreleased]` into a new dated section and add the
   comparison link at the bottom of `CHANGELOG.md`.
3. **Version.** Set the same version in `pyproject.toml` and `atlas_memory/config.py`
   (`PROVIDER_VERSION`). Those two are the only places it lives.
4. **Tag and push.**
   ```bash
   git tag -a vX.Y.Z -m "vX.Y.Z — <one line>"
   git push origin main vX.Y.Z
   ```
5. **Release.** The `release` workflow drafts a GitHub Release from the changelog section for that
   tag (`.github/workflows/release.yml`). Attach any demo media there — releases have no 10 MB
   limit, which is why the 60 MB video master lives on the release rather than in the repo.
6. **Announce** in the release notes, with the contributors who made it.

The version is set in two places only:

- `pyproject.toml` → `[project] version`
- `atlas_memory/config.py` → `PROVIDER_VERSION`

The README release badge points at the latest release tag; the release workflow does not edit
source files.

## Branches

See [CONTRIBUTING.md](../CONTRIBUTING.md#3-branches-and-commits). Short version:

- `main` — protected, always releasable, no direct pushes, `tests` must pass, linear history.
- `feat/*`, `fix/*`, `docs/*`, `chore/*` — short-lived, deleted after merge.
- `release/x.y` — only when a release needs stabilising.
- Hotfix for a bad release: branch `fix/…` from the release tag, fix, PR to `main`, tag a PATCH.

## Tags and release notes

- Tags are signed annotated tags named `vX.Y.Z`, on the exact commit that was tested.
- Release notes are the changelog section for that version — no separate prose to drift.
- Breaking changes in `0.x` are called out in a **Changed** subsection with a one-line migration
  note, and the next minor is announced in the same release note.

## Deprecation

A public API, CLI flag or MCP tool is deprecated in a MINOR release with a warning and a changelog
entry, kept working for at least one further MINOR release, and removed in the next MAJOR (or the
next minor while `0.x`). The deprecation is written where the thing is documented.

## What is not a release

A merged PR is not a release. A push to `main` is not a release. A version bump without a changelog
section, a tag and a GitHub Release is not a release. This is how the project avoids the
"version goes up every commit" problem: `main` may be ahead of the latest tag as often as it likes.
