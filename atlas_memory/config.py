"""ATLAS configuration — paths, budgets, defaults."""

from __future__ import annotations

import os
from pathlib import Path

# Provider identity
PROVIDER_NAME = "atlas"
PROVIDER_VERSION = "0.3.0"

# Root of the checkout
ATLAS_ROOT = Path(__file__).resolve().parent.parent

# Default DB — overridden by ATLAS_DB_PATH env var
DEFAULT_DB_PATH = ATLAS_ROOT / "data" / "atlas.db"

# Where white-box layers (scenarios, persona, wiki, canvas) live
DEFAULT_MEMORY_DIR = ATLAS_ROOT / "memory"


def db_path() -> Path:
    """Active DB path; env override wins."""
    return Path(os.environ.get("ATLAS_DB_PATH", str(DEFAULT_DB_PATH)))


def memory_dir() -> Path:
    """Active white-box memory directory (scenarios/persona/canvas)."""
    return Path(os.environ.get("ATLAS_MEMORY_DIR", str(DEFAULT_MEMORY_DIR)))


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
DEFAULT_IMPORTANCE = 0.5
DEFAULT_CONFIDENCE = 0.7

# Recall defaults — design doc §5
RECALL_TOP_K = 8
RECALL_RRF_K = 10          # RRF fusion constant (tuned on the bench: sharper top ranks)
RECALL_FTS_WEIGHT = 0.35   # BM25 is a precision signal, not an equal voter next to cosine
RECALL_VEC_WEIGHT = 1.0
RECALL_CONFIDENCE_WEIGHT = 0.3  # score *= (1-w) + w*confidence — evidence-aware ranking

# Extraction triggers — design doc §7 (human-irregular, NEVER fixed cron)
EXTRACT_EVERY_N_TURNS = 40    # message-count trigger
EXTRACT_IDLE_SECONDS = 600    # 10 min idle trigger
EXTRACT_MIN_TURNS = 3         # don't fire extraction on tiny buffers
