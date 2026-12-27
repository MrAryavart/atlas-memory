# Security policy

## Supported versions

ATLAS is pre-1.0. Security fixes land on `main` and in the most recent release only.

| version | supported |
|---|---|
| 0.8.x (latest) | ✅ |
| < 0.8 | ❌ |

## Reporting a vulnerability

**Do not open a public issue.** Use GitHub's private vulnerability reporting:
[Security → Report a vulnerability](https://github.com/MrAryavart/atlas-memory/security/advisories/new).

Please include: what you found, the steps to reproduce it, the version (`atlas status`), and the
impact you believe it has. You can expect an acknowledgement within a few days and a fix or a
clear explanation in the next patch release. Reporters are credited in the release notes unless
they ask not to be.

## What counts as a security issue here

ATLAS is a local, single-file memory store, so the interesting failure modes are specific:

- **Path traversal or unsafe writes** — anything that can make ATLAS write outside the configured
  `ATLAS_HOME` / `ATLAS_DB_PATH` / memory directory (for example the installer's client-wiring
  step, which edits files in `~/.config`).
- **Unexpected network access** — a code path that sends stored memory to a remote endpoint
  without an explicitly configured extraction LLM. Recall, thoughts, wiki and maintenance are
  supposed to be fully offline.
- **Leaking memory content** — an atom's text or `source_ref` appearing in logs, error messages,
  file names or reports readable by other local users.
- **Injection through stored content** — a memory whose text is crafted to change what the
  `atlas mcp` server instructs a client to do, or to break the JSON-RPC framing.
- **Provider boundary breaches** — wiki `tier` (`private`/`fleet`/`public`) being treated as access
  control. It is a label, not a permission (see README → Limits).

## Out of scope

- Anyone with read access to the user's own files can read the SQLite file. **ATLAS does not
  encrypt the store.** Protect it with disk encryption or file permissions.
- The `atlas` CLI running arbitrary code a user explicitly asks it to (`atlas import`, `atlas mcp`
  with a chosen `ATLAS_LLM_BASE_URL`, …).
- Denial of service against a local single-user file.

## Supported hardening you can do today

- `chmod 600 ~/.atlas/atlas.db` (the installer creates the directory with 700).
- Point `ATLAS_DB_PATH` at an encrypted volume (`gsettings`, LUKS, FileVault, VeraCrypt).
- Keep `ATLAS_LLM_*` unset unless you want extraction to talk to a model, and point it at a local
  model if the transcripts must not leave the machine.
