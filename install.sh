#!/usr/bin/env bash
# ATLAS — one-line install.   curl -fsSL <repo>/install.sh | sh
#
# Order of business: find a usable Python 3.10+, make a private environment under
# ~/.atlas (uv if you have it, otherwise venv, otherwise pip --user), install the
# package, put `atlas` on your PATH, then run `atlas install` — which creates the
# store, downloads the local embedding model, wires itself into the AI tools it
# finds, and runs the first self-maintenance pass.
#
# After this there is nothing to schedule and nothing to maintain: ATLAS checks
# itself from inside whichever process opens the store.
#
# Idempotent: run it again to upgrade. Options:
#   --dry-run            print the plan, change nothing
#   ATLAS_HOME=DIR       where everything lives (default ~/.atlas)
#   ATLAS_BIN_DIR=DIR    where `atlas` is linked (default ~/.local/bin)
#   ATLAS_CLIENTS=list   clients to wire, comma separated, or `none`
#   ATLAS_REPO / ATLAS_REF   install from a git URL / branch or tag
set -eu

ATLAS_HOME="${ATLAS_HOME:-$HOME/.atlas}"
VENV="$ATLAS_HOME/venv"
BIN_DIR="${ATLAS_BIN_DIR:-$HOME/.local/bin}"
REPO="${ATLAS_REPO:-https://github.com/MrAryavart/atlas-memory}"
REF="${ATLAS_REF:-main}"
# PyPI is only used when asked for (ATLAS_PYPI=1) AND the package that comes back
# really is this project: the name `atlas-memory` on PyPI belongs to an unrelated
# 2023 project, so a blind `pip install atlas-memory` would install someone else's
# code. The marker check below is what makes that safe.
PYPI_NAME="${ATLAS_PYPI_NAME:-atlas-memory}"
WANT_PYPI="${ATLAS_PYPI:-0}"
DRY_RUN=0

for a in "$@"; do
  case "$a" in
    --dry-run) DRY_RUN=1 ;;
    --help|-h)
      sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) echo "unknown option: $a (try --help)"; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

# 1. a Python that can actually build an environment -------------------------
PY=""
for cand in python3.13 python3.12 python3.11 python3.10 python3 python; do
  have "$cand" || continue
  "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null || continue
  if have uv || "$cand" -c 'import ensurepip' >/dev/null 2>&1; then PY="$cand"; break; fi
  say "   note: $cand is 3.10+ but has no ensurepip (install python3-venv) — trying the next one"
done
if [ -z "$PY" ]; then
  say "ATLAS needs Python 3.10 or newer with venv support."
  say "  Debian/Ubuntu: sudo apt install python3 python3-venv"
  say "  macOS:         brew install python@3.12   (or: brew install uv)"
  exit 1
fi
say "== python: $PY ($("$PY" -c 'import platform;print(platform.python_version())'))"
say "== home:   $ATLAS_HOME"

if [ "$DRY_RUN" = "1" ]; then
  say "== dry run: would create $VENV, install atlas-memory from $REPO@$REF,"
  say "   link $BIN_DIR/atlas, then run: atlas install"
  exit 0
fi

mkdir -p "$ATLAS_HOME" "$BIN_DIR"

# 2. install into a private environment -------------------------------------
STRATEGY=""
if [ ! -x "$VENV/bin/python" ] && have uv; then
  say "== creating environment (uv)"
  uv venv --python "$PY" "$VENV" >/dev/null 2>&1 && STRATEGY="uv" || true
fi
if [ -z "$STRATEGY" ] && [ ! -x "$VENV/bin/python" ]; then
  say "== creating virtualenv"
  "$PY" -m venv "$VENV" >/dev/null 2>&1 || true
  [ -x "$VENV/bin/python" ] && STRATEGY="venv" || true
fi
if [ -z "$STRATEGY" ] && [ -x "$VENV/bin/python" ]; then STRATEGY="venv"; fi

# is the installed package really ATLAS (this project), not the unrelated
# same-named package that already lives on PyPI?
verify_install() {
  "$1" -c "import atlas_memory.mcp, atlas_memory.installer, atlas_memory.config as c; assert c.PROVIDER_NAME == 'atlas'" >/dev/null 2>&1
}

install_pkg() {
  local vpy="$1"; shift
  say "== installing the package"
  "$vpy" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
  if [ "$WANT_PYPI" = "1" ]; then
    "$vpy" -m pip install --quiet --upgrade "$PYPI_NAME" "$@" 2>/dev/null || true
    if verify_install "$vpy"; then say "   from PyPI ($PYPI_NAME)"; return 0; fi
    say "   PyPI package '$PYPI_NAME' is not this project — falling back to the repository"
    "$vpy" -m pip uninstall -y -q "$PYPI_NAME" >/dev/null 2>&1 || true
  fi
  say "   from $REPO@$REF"
  "$vpy" -m pip install --quiet --upgrade "git+$REPO@$REF" "$@"
  verify_install "$vpy"
}

case "$STRATEGY" in
  uv|venv) install_pkg "$VENV/bin/python" ;;
  *)
    # 3. last resort: the user's own site-packages
    say "== no venv available here: installing for your user account instead"
    "$PY" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
    "$PY" -m pip install --quiet --upgrade "git+$REPO@$REF" --user --break-system-packages 2>/dev/null \
      || "$PY" -m pip install --quiet --upgrade "git+$REPO@$REF" --user
    verify_install "$PY" || { say "installation did not land — try: $PY -m pip install \"git+$REPO@$REF\""; exit 1; }
    ;;
esac

# 4. a command on PATH -------------------------------------------------------
if [ -x "$VENV/bin/atlas" ]; then
  ln -sfn "$VENV/bin/atlas" "$BIN_DIR/atlas"
elif have atlas; then
  ln -sfn "$(command -v atlas)" "$BIN_DIR/atlas"
fi
say "== linked $BIN_DIR/atlas"
[ -x "$BIN_DIR/atlas" ] || { say "the atlas command did not install (no entry point) — see: $VENV/bin"; exit 1; }
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) say "   note: add $BIN_DIR to your PATH, or run $BIN_DIR/atlas" ;;
esac

# 5. first run ---------------------------------------------------------------
say "== first run (creates the store, wires your AI tools, checks itself)"
CLIENTS_ARG=""
if [ -n "${ATLAS_CLIENTS:-}" ]; then CLIENTS_ARG="--clients ${ATLAS_CLIENTS}"; fi
if ! ATLAS_HOME="$ATLAS_HOME" "$BIN_DIR/atlas" install $CLIENTS_ARG; then
  say "== 'atlas install' hit a problem. Run: $BIN_DIR/atlas doctor"
  exit 1
fi

say ""
say "Done. Nothing to schedule, nothing to maintain — ATLAS checks itself."
say "Later:  atlas doctor  |  atlas status  |  atlas uninstall"
