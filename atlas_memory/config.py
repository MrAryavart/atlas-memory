"""ATLAS configuration — paths, budgets, defaults."""

from __future__ import annotations

import os
from pathlib import Path

# Provider identity
PROVIDER_NAME = "atlas"
PROVIDER_VERSION = "0.8.0"

# Root of the checkout
ATLAS_ROOT = Path(__file__).resolve().parent.parent

# One place for everything a user owns. Overridable with ATLAS_HOME so a store
# can live on a USB stick, a Dropbox folder or an encrypted volume.
ATLAS_HOME = Path(os.environ.get("ATLAS_HOME", str(Path.home() / ".atlas")))

# Legacy in-checkout locations. An existing install keeps using them so an
# upgrade never looks like "my memory is empty"; a fresh install gets ATLAS_HOME.
_LEGACY_DB = ATLAS_ROOT / "data" / "atlas.db"
_LEGACY_MEMORY_DIR = ATLAS_ROOT / "memory"


def _default_db_path() -> Path:
    """Where the store lives when nothing is configured."""
    if _LEGACY_DB.exists():
        return _LEGACY_DB
    return ATLAS_HOME / "atlas.db"


# Default DB — overridden by ATLAS_DB_PATH env var
DEFAULT_DB_PATH = ATLAS_HOME / "atlas.db"

# Where white-box layers (scenarios, persona, wiki, canvas) live
DEFAULT_MEMORY_DIR = ATLAS_HOME / "memory"

# Where the self-maintenance pass writes its own reports (nobody has to read them)
DEFAULT_REPORT_DIR = ATLAS_HOME / "reports"


def db_path() -> Path:
    """Active DB path; env override wins, then legacy install, then ~/.atlas."""
    return Path(os.environ.get("ATLAS_DB_PATH", str(_default_db_path())))


def memory_dir() -> Path:
    """Active white-box memory directory (scenarios/persona/canvas)."""
    if "ATLAS_MEMORY_DIR" in os.environ:
        return Path(os.environ["ATLAS_MEMORY_DIR"])
    if _LEGACY_MEMORY_DIR.exists():
        return _LEGACY_MEMORY_DIR
    return DEFAULT_MEMORY_DIR


def report_dir() -> Path:
    """Where maintenance writes its own audit trail."""
    return memory_dir().parent / "reports"


def atlas_home() -> Path:
    """The directory this installation owns."""
    return Path(os.environ.get("ATLAS_HOME", str(memory_dir().parent if _LEGACY_MEMORY_DIR.exists() else ATLAS_HOME)))


# Injection budgets (chars) — design doc §5
PERSONA_BUDGET = 800
ATOMS_BUDGET = 1200
CANVAS_BUDGET = 500

# Embedding model (matches Mnemosyne stack: local fastembed, 384d, $0)
# Local fastembed model. Swap via env for other languages/models
# (e.g. ATLAS_EMBEDDING_MODEL=BAAI/bge-m3, ATLAS_EMBEDDING_DIM=1024). The dim is baked
# into the vec0 table at creation, so changing it requires a fresh store or re-embed.
EMBEDDING_MODEL = os.environ.get("ATLAS_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
EMBEDDING_DIM = int(os.environ.get("ATLAS_EMBEDDING_DIM", "384"))

# Curation defaults — design doc §8
IMPORTANCE_DECAY_HALFLIFE_DAYS = 90
DEDUP_SIM_THRESHOLD = 0.92
# A changed-value restatement (auto-version) is found at a lower similarity than a
# duplicate, because the numbers themselves move the embedding.
VERSION_SIM_THRESHOLD = float(os.environ.get("ATLAS_VERSION_SIM", "0.80"))
DEFAULT_IMPORTANCE = 0.5
DEFAULT_CONFIDENCE = 0.7

# Recall defaults — design doc §5
RECALL_TOP_K = 8
RECALL_RRF_K = 10          # RRF fusion constant (tuned on the bench: sharper top ranks)
RECALL_FTS_WEIGHT = 0.35   # BM25 is a precision signal, not an equal voter next to cosine
RECALL_VEC_WEIGHT = 1.0
RECALL_CONFIDENCE_WEIGHT = 0.3  # score *= (1-w) + w*confidence — evidence-aware ranking

# Optional local cross-encoder reranker (fastembed). Empty model = off, which is the default.
# ATLAS_RERANK_MODEL=jinaai/jina-reranker-v1-turbo-en turns it on for every search: the top
# ATLAS_RERANK_TOP_N fused candidates are re-scored by the cross-encoder and re-ordered.
# Measured on LoCoMo (docs/LOCOMO-IMPROVEMENTS.md): evidence@1 32.6% -> 42.0%, evidence@10 +2.9.
RERANK_MODEL = os.environ.get("ATLAS_RERANK_MODEL", "")
RERANK_TOP_N = int(os.environ.get("ATLAS_RERANK_TOP_N", "50"))

# Extraction triggers — design doc §7 (human-irregular, NEVER fixed cron)
EXTRACT_EVERY_N_TURNS = 40    # message-count trigger
EXTRACT_IDLE_SECONDS = 600    # 10 min idle trigger
EXTRACT_MIN_TURNS = 3         # don't fire extraction on tiny buffers

# --- self-maintenance (the part the user never has to think about) ----------
# ATLAS maintains itself: no cron, no scheduler, no "run this monthly" note.
# The pass is due on a jittered interval and runs inside whichever process
# happens to open the store first after it is due.
MAINTENANCE_ENABLED = os.environ.get("ATLAS_MAINTENANCE", "1") not in ("0", "false", "no")
MAINTENANCE_INTERVAL_HOURS = 12      # nominal interval between passes
MAINTENANCE_JITTER_HOURS = 4         # +- jitter, so it is never a fixed clock
MAINTENANCE_MIN_GAP_MINUTES = 20     # never run twice inside this window
MAINTENANCE_LEASE_MINUTES = 30       # a run holds a lease this long
MAINTENANCE_DEDUP = True             # fold >=0.92 duplicates during the pass
RELINK_DAYS = 14                     # window of recently touched atoms to re-link
RELINK_K = 5                         # neighbours kept per atom
RELINK_SEED = 1                      # deterministic edge sampling
# --- end self-maintenance ---------------------------------------------------
