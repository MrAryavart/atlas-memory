"""ATLAS store — SQLite schema (atoms + FTS5 + vec0) and operations.

Phase 2 scope:
  - atoms table (design doc §4 schema)
  - FTS5 virtual table for keyword recall
  - vec0 virtual table (sqlite-vec) for semantic recall
  - put / get_by_id / search (hybrid RRF: BM25 + vector + importance)
  - dedup on write (embedding sim threshold)
  - expiry filtering (valid_until)
  - importance decay read-through (design doc §8)

Storage is local SQLite. Embeddings are computed by embedding.py using
local fastembed (bge-small-en-v1.5, 384d) — no network, no cost.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import sqlite_vec

from . import config

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS atoms (
  id          TEXT PRIMARY KEY,
  text        TEXT NOT NULL,
  kind        TEXT NOT NULL,            -- preference|fact|identity|decision|metric|lesson|entity
  veracity    TEXT NOT NULL,            -- stated|tool|inferred|imported
  confidence  REAL NOT NULL DEFAULT 0.7,
  source_ref  TEXT NOT NULL,            -- session:msgid | file:line | doc:page
  importance  REAL NOT NULL DEFAULT 0.5,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  valid_until TEXT,
  supersedes  TEXT,                     -- id of the older atom this atom replaces
  merged_into TEXT,                     -- id of the atom this duplicate was folded into
  pinned      INTEGER NOT NULL DEFAULT 0,
  tags        TEXT                      -- JSON array
);

CREATE VIRTUAL TABLE IF NOT EXISTS atoms_fts USING fts5(
  text,
  content='atoms',
  content_rowid='rowid'
);

CREATE VIRTUAL TABLE IF NOT EXISTS atoms_vec USING vec0(
  embedding float[{dim}]
);

-- Plain JSON embedding store (Phase 2 brute-force search): vec0's binary
-- format doesn't round-trip json.loads, so we keep a simple table instead.
CREATE TABLE IF NOT EXISTS atom_embeddings (
  atom_id    TEXT PRIMARY KEY,
  embedding  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_emb_atom ON atom_embeddings(atom_id);

CREATE TABLE IF NOT EXISTS review_queue (
  id          TEXT PRIMARY KEY,
  text        TEXT NOT NULL,
  kind        TEXT NOT NULL,
  veracity    TEXT NOT NULL,            -- inferred items land here by default
  confidence  REAL NOT NULL,
  source_ref  TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  status      TEXT NOT NULL DEFAULT 'pending'  -- pending|approved|rejected
);

CREATE TABLE IF NOT EXISTS edges (
  from_id    TEXT NOT NULL,
  to_id      TEXT NOT NULL,
  relation   TEXT NOT NULL,
  weight     REAL NOT NULL DEFAULT 0.5,
  created_at TEXT NOT NULL,
  PRIMARY KEY (from_id, to_id, relation)
);

CREATE INDEX IF NOT EXISTS idx_atoms_kind ON atoms(kind);
CREATE INDEX IF NOT EXISTS idx_atoms_veracity ON atoms(veracity);
CREATE INDEX IF NOT EXISTS idx_atoms_valid_until ON atoms(valid_until);
CREATE INDEX IF NOT EXISTS idx_atoms_importance ON atoms(importance);

-- Provider-internal bookkeeping (decay last-run, etc.)
CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- Every recall is logged (Phase 11 telemetry): what was asked, what came back,
-- how long it took, and what the agent/reader said the recall was worth.
CREATE TABLE IF NOT EXISTS recall_log (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ts          TEXT NOT NULL,
  query       TEXT NOT NULL,
  source      TEXT,                                 -- prefetch|tool|cli|test
  n_results   INTEGER NOT NULL DEFAULT 0,
  result_ids  TEXT,                                 -- JSON array of atom ids
  latency_ms  REAL,
  verdict     TEXT,                                 -- used|already_knew|all_clear|outdated
  verdict_at  TEXT,
  verdict_atom_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_recall_log_ts ON recall_log(ts);

-- Per-atom usefulness counters, folded from recall verdicts.
CREATE TABLE IF NOT EXISTS atom_feedback (
  atom_id      TEXT PRIMARY KEY,
  used         INTEGER NOT NULL DEFAULT 0,
  already_knew INTEGER NOT NULL DEFAULT 0,
  all_clear    INTEGER NOT NULL DEFAULT 0,
  outdated     INTEGER NOT NULL DEFAULT 0,
  last_at      TEXT
);

-- Evidence table: every independent source that supports an atom. A dedup
-- merge does NOT throw the incoming provenance away — it is recorded here so
-- one canonical claim can carry many supporting sources.
CREATE TABLE IF NOT EXISTS atom_sources (
  atom_id    TEXT NOT NULL,
  source_ref TEXT NOT NULL,
  first_seen TEXT NOT NULL,
  last_seen  TEXT NOT NULL,
  PRIMARY KEY (atom_id, source_ref)
);

-- ATLAS Wiki (Phase 12): pages are rendered views over atoms, shared by
-- agents and humans. Prose lives here; facts are atoms tagged wiki:<slug>.
CREATE TABLE IF NOT EXISTS wiki_pages (
  slug        TEXT PRIMARY KEY,
  title       TEXT NOT NULL,
  summary     TEXT NOT NULL DEFAULT '',
  body        TEXT NOT NULL DEFAULT '',
  tier        TEXT NOT NULL DEFAULT 'public',     -- private|fleet|public
  owners      TEXT NOT NULL DEFAULT '[]',         -- JSON array
  updated_at  TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  source_ref  TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS wiki_revisions (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  slug        TEXT NOT NULL,
  ts          TEXT NOT NULL,
  title       TEXT,
  summary     TEXT,
  body        TEXT,
  atom_ids    TEXT,                                -- JSON array (the facts on the page at that revision)
  source_ref  TEXT,
  note        TEXT
);
CREATE INDEX IF NOT EXISTS idx_wiki_rev_slug ON wiki_revisions(slug);

-- ATLAS Thoughts (Phase 13): proactive recall. One thought is offered at a
-- time, gated by relevance and by whether the reader already knew it.
CREATE TABLE IF NOT EXISTS thought_log (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  ts        TEXT NOT NULL,
  context   TEXT NOT NULL,
  atom_id   TEXT,
  sim       REAL,
  delivered INTEGER NOT NULL DEFAULT 1,
  reason    TEXT
);
CREATE INDEX IF NOT EXISTS idx_thought_atom ON thought_log(atom_id);
CREATE INDEX IF NOT EXISTS idx_thought_ts ON thought_log(ts);
"""

# Keep FTS5 in sync with atoms (external-content table)
FTS_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS atoms_ai AFTER INSERT ON atoms BEGIN
  INSERT INTO atoms_fts(rowid, text) VALUES (new.rowid, new.text);
END;
CREATE TRIGGER IF NOT EXISTS atoms_ad AFTER DELETE ON atoms BEGIN
  INSERT INTO atoms_fts(atoms_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
END;
CREATE TRIGGER IF NOT EXISTS atoms_au AFTER UPDATE ON atoms BEGIN
  INSERT INTO atoms_fts(atoms_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
  INSERT INTO atoms_fts(rowid, text) VALUES (new.rowid, new.text);
END;
"""

VALID_KINDS = {"preference", "fact", "identity", "decision", "metric", "lesson", "entity", "task", "event"}
VALID_VERACITY = {"stated", "tool", "inferred", "imported"}
VERACITY_RANK = {"stated": 4, "tool": 3, "imported": 2, "inferred": 1}

# --- dedup guard: semantic similarity is NOT factual equivalence --------------
# High cosine similarity can pair two claims that are NOT duplicates: a current
# price and its old price, a statement and its negation, "costs $99" and "used
# to cost $99". Merging those loses information, so put() and the dedup sweep
# refuse to merge unless the claims are compatible.

# Unit-bearing values with the same unit must not disagree between the two
# texts. (Bare numbers are codes/ports/dates — not compared.)
_VALUE_RX = re.compile(
    r"(?P<cur>C\$|CA\$|\$)\s?(?P<curnum>\d[\d,]*(?:\.\d+)?)"
    r"|(?P<pct>\d[\d,]*(?:\.\d+)?)\s?%"
    r"|(?P<pernum>\d[\d,]*(?:\.\d+)?)\s?/\s?(?:mo|month|hr|hour|wk|week|yr|year)\b",
    re.IGNORECASE,
)

# Markers that flip the meaning of a claim relative to its near-identical twin.
# If one text has it and the other does not, they are not the same claim.
_TEMPORAL_MARKERS = [
    r"\bused to\b", r"\bno longer\b", r"\bformerly\b", r"\bpreviously\b",
    r"\bwill be\b", r"\bwon'?t be\b", r"\bwill not\b", r"\bscheduled to\b",
    r"\bplanned\b", r"\bupcoming\b", r"\bdeprecated\b", r"\bretired\b",
    r"\bnot\b", r"\bnever\b", r"\bwas\b", r"\bwere\b", r"\bwasn'?t\b",
    r"\bwere not\b", r"\bisn'?t\b", r"\bdoesn'?t\b", r"\bdo not\b", r"\bdoes not\b",
    r"\bbefore\b", r"\bafter\b", r"\buntil\b",
]
_TEMPORAL_RX = [re.compile(p, re.IGNORECASE) for p in _TEMPORAL_MARKERS]


def _unit_values(text: str) -> Dict[str, set]:
    """Unit-bearing values grouped by unit ('usd', 'pct', 'per')."""
    out: Dict[str, set] = {}
    for m in _VALUE_RX.finditer(text or ""):
        if m.group("curnum"):
            out.setdefault("currency", set()).add(float(m.group("curnum").replace(",", "")))
        elif m.group("pct"):
            out.setdefault("pct", set()).add(float(m.group("pct").replace(",", "")))
        elif m.group("pernum"):
            out.setdefault("per", set()).add(float(m.group("pernum").replace(",", "")))
    return out


def claims_compatible(a: str, b: str) -> bool:
    """False when two near-duplicate texts are NOT the same claim.

    Cheap, deterministic guard used before any dedup merge. Refuses when:
      - both texts state unit-bearing values of the same unit and the sets differ
        (a price/rate change is an update, not a duplicate)
      - a negation/temporal marker appears in exactly one of the two texts
        ("costs $99" vs "used to cost $99", "is live" vs "is not live")
    """
    va, vb = _unit_values(a), _unit_values(b)
    for unit in va.keys() & vb.keys():
        if va[unit] != vb[unit]:
            return False
    la, lb = a or "", b or ""
    for rx in _TEMPORAL_RX:
        if bool(rx.search(la)) != bool(rx.search(lb)):
            return False
    return True


# --- automatic versioning: the same claim with a changed value --------------
# "Bread price is $2.99" then "Bread price is $3.15" is one claim with a new
# value: the new atom supersedes the old one even when the caller does not know
# the old atom's id. Guarded so that a different subject, a negation, or an
# explicitly historical statement ("used to", "before", "until") never becomes
# a version chain.
_VERSIONED_KINDS = {"fact", "metric", "preference", "entity", "decision"}
_VERSION_BLOCK_RX = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bused to\b", r"\bno longer\b", r"\bformerly\b", r"\bpreviously\b",
        r"\bwill be\b", r"\bwon'?t be\b", r"\bwill not\b", r"\bscheduled to\b",
        r"\bplanned\b", r"\bupcoming\b", r"\bdeprecated\b", r"\bretired\b",
        r"\bbefore\b", r"\bafter\b", r"\buntil\b", r"\bnot\b", r"\bnever\b",
    )
]
_SKELETON_RX = re.compile(
    r"(?:C\$|CA\$|\$)\s?\d[\d,]*(?:\.\d+)?"
    r"|\d[\d,]*(?:\.\d+)?\s?%"
    r"|\d[\d,]*(?:\.\d+)?\s?/\s?(?:mo|month|hr|hour|wk|week|yr|year)"
    r"|\d[\d,]*(?:\.\d+)?"
    r"|\[?\d{4}-\d{2}-\d{2}\]?",
    re.IGNORECASE,
)
_BARE_NUM_RX = re.compile(r"(?<![\d.])(\d[\d,]*(?:\.\d+)?)(?![\d%])")
_SKELETON_STOP = {
    "the", "and", "for", "was", "were", "is", "are", "be", "been", "has", "have",
    "had", "now", "but", "with", "from", "that", "this", "its", "will", "per",
    "each", "still", "currently",
}


def _version_values(text: str) -> Dict[str, set]:
    """Values a claim carries, grouped by unit ('currency', 'pct', 'per', 'num')."""
    vals: Dict[str, set] = {u: set(v) for u, v in _unit_values(text or "").items()}
    body = _VALUE_RX.sub(" ", text or "")
    for m in _BARE_NUM_RX.finditer(body):
        try:
            x = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        if x.is_integer() and 1900 <= x <= 2100:  # a year, not a value
            continue
        vals.setdefault("num", set()).add(x)
    return vals


def _claim_skeleton(text: str) -> set:
    """The words of a claim with its values and dates removed (light stemming)."""
    body = _SKELETON_RX.sub(" ", text or "").lower()
    words = {w for w in re.findall(r"[a-z']+", body) if len(w) > 2 and w not in _SKELETON_STOP}
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in words}


def is_value_update(new_text: str, old_text: str) -> bool:
    """True when new_text restates old_text with a different value.

    All must hold: both carry values of the same unit(s), at least one value
    differs, neither uses an explicit history/negation marker, and the
    value-free wording matches (Jaccard >= 0.6 over stemmed words).
    """
    va, vb = _version_values(new_text), _version_values(old_text)
    if not va or set(va) != set(vb):
        return False
    if all(va[u] == vb[u] for u in va):
        return False
    for rx in _VERSION_BLOCK_RX:
        if rx.search(new_text or "") or rx.search(old_text or ""):
            return False
    sa, sb = _claim_skeleton(new_text), _claim_skeleton(old_text)
    if not sa or not sb:
        return False
    return len(sa & sb) / len(sa | sb) >= 0.6


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_of_bound(value: str) -> str:
    """'2026-03-01' -> end of that UTC day; full ISO timestamps pass through."""
    v = (value or "").strip().replace(" ", "T")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return v + "T23:59:59.999999+00:00"
    return v


class AtlasStore:
    """SQLite-backed store for ATLAS. WAL mode; one connection PER THREAD.

    Thread-safety: the Hermes gateway calls the provider from multiple
    threads (each session/tool call can run on a different thread). SQLite
    connections are bound to the creating thread, so a single shared
    connection raises "SQLite objects created in a thread can only be used
    in that same thread". We keep a thread-local connection instead; WAL
    mode handles concurrent access across connections. The embedder and the
    recent-write vector cache are shared mutable state, guarded by _lock.
    """

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = str(db_path or config.db_path())
        self._local = threading.local()
        self._lock = threading.RLock()  # guards _embedder + _vec_rows (shared across threads)
        self._embedder = None  # lazy import in embedding.py
        self._reranker = None  # lazy optional cross-encoder (ATLAS_RERANK_MODEL)
        self._vec_rows: Dict[str, List[float]] = {}  # id -> embedding (recent writes)
        # Full-corpus vector index: (ids, L2-normalized matrix, data stamp).
        # Rebuilt lazily whenever the atoms table's count/max-rowid/sum-rowid changes
        # (i.e. any insert/delete from any process). Fixes the LIMIT 2000 blind spot.
        self._matrix = None
        self._matrix_ids: List[str] = []
        self._matrix_stamp: Optional[tuple] = None
        # Self-maintenance on open (see maintenance.py). Set False for tooling
        # that wants a read that never writes.
        self.maintenance_on_open = True

    # -- lifecycle ----------------------------------------------------------

    def _new_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")   # concurrent writers wait instead of failing
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.executescript(SCHEMA_SQL.format(dim=config.EMBEDDING_DIM))
        conn.executescript(FTS_TRIGGERS)
        self._migrate(conn)
        conn.commit()
        return conn

    def open(self) -> "AtlasStore":
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        # Touch the thread-local so the calling thread has a connection.
        _ = self.conn
        # Self-maintenance: nobody has to remember a cron job. If the pass is
        # due, this process starts it on a daemon thread and returns immediately.
        if self.maintenance_on_open:
            try:
                from . import maintenance

                maintenance.ensure(self)
            except Exception:
                pass          # maintenance must never be able to break a read
        return self

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Idempotent schema upgrades for DBs created by older versions.

        CREATE TABLE IF NOT EXISTS never adds columns to an existing table,
        so columns added after launch are ALTERed in here.
        """
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(atoms)")}
        if "pinned" not in cols:
            conn.execute("ALTER TABLE atoms ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_atoms_pinned ON atoms(pinned)")
        if "merged_into" not in cols:
            conn.execute("ALTER TABLE atoms ADD COLUMN merged_into TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_atoms_merged_into ON atoms(merged_into)")
        # Backfill the evidence table for stores created before it existed.
        n_src = conn.execute("SELECT COUNT(*) AS c FROM atom_sources").fetchone()["c"]
        if n_src == 0:
            conn.execute(
                "INSERT OR IGNORE INTO atom_sources (atom_id, source_ref, first_seen, last_seen) "
                "SELECT id, source_ref, created_at, updated_at FROM atoms"
            )

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._new_conn()
            self._local.conn = conn
        return conn

    # -- embeddings ---------------------------------------------------------

    def _get_embedder(self):
        with self._lock:
            if self._embedder is None:
                from .embedding import get_embedder
                self._embedder = get_embedder()
            return self._embedder

    def _embed(self, texts: List[str]) -> List[List[float]]:
        return [[float(x) for x in v] for v in self._get_embedder().embed(texts)]

    def _get_reranker(self):
        """Optional cross-encoder. Returns None when ATLAS_RERANK_MODEL is unset or fails."""
        name = (config.RERANK_MODEL or "").strip()
        if not name:
            return None
        with self._lock:
            if self._reranker is None:
                try:
                    from fastembed.rerank.cross_encoder import TextCrossEncoder
                    self._reranker = TextCrossEncoder(model_name=name)
                except Exception as e:  # optional feature must never break recall
                    logger.debug("reranker unavailable: %s", e)
                    self._reranker = False
            return self._reranker or None

    def _rerank(self, query: str, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Re-score the top RERANK_TOP_N fused candidates with the cross-encoder."""
        model = self._get_reranker()
        if model is None:
            return results
        n = max(1, config.RERANK_TOP_N)
        head, tail = results[:n], results[n:]
        try:
            scores = [float(x) for x in model.rerank(query, [h["text"] for h in head])]
        except Exception as e:
            logger.debug("rerank failed: %s", e)
            return results
        for h, sc in zip(head, scores):
            h["rerank_score"] = round(sc, 4)
            if isinstance(h.get("explain"), dict):
                h["explain"]["rerank"] = h["rerank_score"]
        head.sort(key=lambda x: x.get("rerank_score", 0.0), reverse=True)
        return head + tail

    # -- full-corpus vector index ------------------------------------------

    def _data_stamp(self) -> tuple:
        """Cheap fingerprint of the atoms table: any insert/delete changes it."""
        r = self.conn.execute(
            "SELECT COUNT(*) AS c, COALESCE(MAX(rowid),0) AS m, COALESCE(SUM(rowid),0) AS s FROM atoms"
        ).fetchone()
        return (r["c"], r["m"], r["s"])

    def _vector_index(self):
        """Return (ids, normalized float32 matrix) for EVERY atom with an embedding.

        Cached and rebuilt only when the atoms table's fingerprint changes. This is
        what replaces the old `SELECT id FROM atoms LIMIT 2000` scans: recall and
        dedup now see the whole store (4,200+ atoms), not the oldest 2,000 rows.
        """
        import numpy as np

        stamp = self._data_stamp()
        with self._lock:
            if self._matrix is not None and self._matrix_stamp == stamp:
                return self._matrix_ids, self._matrix
        rows = self.conn.execute(
            "SELECT a.id AS id, e.embedding AS emb FROM atoms a "
            "JOIN atom_embeddings e ON e.atom_id = a.id"
        ).fetchall()
        ids = [r["id"] for r in rows]
        if not rows:
            mat = np.zeros((0, config.EMBEDDING_DIM), dtype=np.float32)
        else:
            mat = np.asarray([json.loads(r["emb"]) for r in rows], dtype=np.float32)
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            mat = mat / norms
        with self._lock:
            self._matrix_ids, self._matrix, self._matrix_stamp = ids, mat, stamp
        return ids, mat

    @staticmethod
    def _normalize(q) -> "object":
        import numpy as np

        v = np.asarray(q, dtype=np.float32)
        n = float(np.linalg.norm(v))
        return v / n if n else v

    # -- writes -------------------------------------------------------------

    def put(
        self,
        text: str,
        *,
        kind: str = "fact",
        veracity: str = "stated",
        confidence: float = config.DEFAULT_CONFIDENCE,
        source_ref: str = "manual:test",
        importance: float = config.DEFAULT_IMPORTANCE,
        tags: Optional[List[str]] = None,
        valid_until: Optional[str] = None,
        supersedes: Optional[str] = None,
        pinned: bool = False,
        dedup: bool = True,
        auto_version: bool = True,
        embedding: Optional[List[float]] = None,
    ) -> Dict[str, Any]:
        """Insert an atom. Returns the stored record dict.

        dedup=True runs an embedding-similarity check first; if a near-
        duplicate exists (sim >= DEDUP_SIM_THRESHOLD), we update the
        existing atom's updated_at/importance instead of inserting.

        supersedes=<atom_id> marks this atom as the successor of another
        (version chaining): recall excludes the superseded atom unless
        include_superseded=True.

        pinned=True marks the atom as permanent: importance decay never
        touches it and recall always keeps it eligible.

        auto_version=True (default): when the new text is the same claim with a
        changed value ("Bread price is $2.99" -> "Bread price is $3.15") the new
        atom supersedes the old one automatically and the old version is hidden
        from recall but kept in history (store.history / search(as_of=...)).
        The returned record carries `auto_superseded` = the old atom's id.
        """
        if kind not in VALID_KINDS:
            raise ValueError(f"invalid kind {kind!r}; expected one of {sorted(VALID_KINDS)}")
        if veracity not in VALID_VERACITY:
            raise ValueError(f"invalid veracity {veracity!r}; expected one of {sorted(VALID_VERACITY)}")
        if not (0.0 <= confidence <= 1.0):
            raise ValueError("confidence must be in [0,1]")
        if not (0.0 <= importance <= 1.0):
            raise ValueError("importance must be in [0,1]")

        now = _now()
        atom_id = f"at_{time.time_ns()}"

        # Dedup: check against existing atoms via vector similarity.
        # When supersedes is explicitly provided we SKIP dedup — a version
        # chain must create a new atom (the whole point is a new version),
        # otherwise identical-text updates (e.g. task completion) would merge
        # into the old atom and self-supersede, losing the update.
        if embedding is None:
            embedding = self._embed([text])[0]
        auto_superseded: Optional[str] = None
        if dedup and not supersedes:
            existing = self._dedup_candidate(text, embedding)
            if existing is not None and not claims_compatible(text, existing["text"]):
                # Wording is near-identical but it is a different claim. If it is
                # the same claim with a new value (and the kind is versioned),
                # chain it as a new version so recall returns the current value
                # only. Otherwise merging would lose information — write instead.
                if auto_version and kind in _VERSIONED_KINDS and is_value_update(text, existing["text"]):
                    supersedes = existing["id"]
                    auto_superseded = existing["id"]
                existing = None
            if existing is None and auto_version and not supersedes and kind in _VERSIONED_KINDS:
                # The dedup floor missed it (the value change moves the embedding)
                # — look for the same claim one similarity band lower.
                vc = self._version_candidate(text, embedding)
                if vc is not None:
                    supersedes = vc["id"]
                    auto_superseded = vc["id"]
            if existing is not None:
                # Merge without losing evidence: union tags, keep the stronger
                # veracity and the higher confidence, and record the incoming
                # source in atom_sources so one claim can carry many sources.
                merged_tags = json.loads(existing["tags"] or "[]")
                for t in tags or []:
                    if t not in merged_tags:
                        merged_tags.append(t)
                merged_veracity = (
                    veracity
                    if VERACITY_RANK.get(veracity, 0) > VERACITY_RANK.get(existing["veracity"], 0)
                    else existing["veracity"]
                )
                merged_confidence = max(float(existing["confidence"] or 0), float(confidence))
                self.conn.execute(
                    "UPDATE atoms SET importance = MAX(importance, ?), updated_at = ?, "
                    "pinned = MAX(pinned, ?), supersedes = COALESCE(?, supersedes), "
                    "tags = ?, veracity = ?, confidence = ? WHERE id = ?",
                    (importance, now, int(pinned), supersedes, json.dumps(merged_tags),
                     merged_veracity, merged_confidence, existing["id"]),
                )
                self._record_source(existing["id"], source_ref, now)
                self.conn.commit()
                row = self.get_by_id(existing["id"])
                row["deduped"] = True
                return row

        self.conn.execute(
            """INSERT INTO atoms
               (id, text, kind, veracity, confidence, source_ref, importance,
                created_at, updated_at, valid_until, supersedes, pinned, tags)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                atom_id, text, kind, veracity, confidence, source_ref, importance,
                now, now, valid_until, supersedes, int(pinned),
                json.dumps(tags or []),
            ),
        )
        self.conn.execute(
            "INSERT INTO atoms_vec(rowid, embedding) VALUES (?, ?)",
            (self._rowid_of(atom_id), json.dumps(embedding)),
        )
        self.conn.execute(
            "INSERT OR REPLACE INTO atom_embeddings(atom_id, embedding) VALUES (?, ?)",
            (atom_id, json.dumps(embedding)),
        )
        self._record_source(atom_id, source_ref, now)
        self.conn.commit()
        with self._lock:
            self._vec_rows[atom_id] = embedding
        if supersedes:
            self.conn.execute(
                "INSERT OR REPLACE INTO edges(from_id, to_id, relation, weight, created_at) "
                "VALUES (?,?,?,?,?)",
                (atom_id, supersedes, "supersedes", 1.0, now),
            )
            self.conn.commit()

        row = self.get_by_id(atom_id)
        if auto_superseded:
            row["auto_superseded"] = auto_superseded
        return row

    def embed_batch(self, texts: List[str], batch_size: int = 256) -> List[List[float]]:
        """Embed many texts in batches (same model as put) — for bulk ingest."""
        out: List[List[float]] = []
        for i in range(0, len(texts), batch_size):
            out.extend(self._embed(texts[i:i + batch_size]))
        return out

    def _dedup_candidate(self, text: str, emb: Optional[List[float]] = None,
                         threshold: Optional[float] = None) -> Optional[sqlite3.Row]:
        """Return the most-similar existing atom if sim >= threshold.

        Full-store numpy scan (was: first 2,000 rows only). Superseded atoms are
        skipped — merging a new fact into a hidden old version would silently make
        the new fact invisible to recall.
        """
        import numpy as np

        emb = emb if emb is not None else self._embed([text])[0]
        ids, mat = self._vector_index()
        if not ids:
            return None
        sims = mat @ self._normalize(emb)
        superseded = {
            r["supersedes"]
            for r in self.conn.execute("SELECT supersedes FROM atoms WHERE supersedes IS NOT NULL")
        }
        thr = config.DEDUP_SIM_THRESHOLD if threshold is None else float(threshold)
        for i in np.argsort(-sims):
            i = int(i)
            if float(sims[i]) < thr:
                break
            aid = ids[i]
            if aid in superseded:
                continue
            row = self.conn.execute("SELECT * FROM atoms WHERE id=?", (aid,)).fetchone()
            if row is None or row["merged_into"]:
                continue
            return row
        return None

    # -- reads --------------------------------------------------------------

    def _version_candidate(self, text: str, emb: List[float]) -> Optional[sqlite3.Row]:
        """Most similar live atom that is the SAME claim with a different value.

        Uses a lower similarity floor than dedup (the changed number moves the
        embedding), then requires is_value_update() on the wording.
        """
        import numpy as np

        ids, mat = self._vector_index()
        if not ids:
            return None
        sims = mat @ self._normalize(emb)
        superseded = {
            r["supersedes"]
            for r in self.conn.execute("SELECT supersedes FROM atoms WHERE supersedes IS NOT NULL")
        }
        for i in np.argsort(-sims):
            i = int(i)
            if float(sims[i]) < config.VERSION_SIM_THRESHOLD:
                break
            aid = ids[i]
            if aid in superseded:
                continue
            row = self.conn.execute("SELECT * FROM atoms WHERE id=?", (aid,)).fetchone()
            if row is None or row["merged_into"] or row["kind"] not in _VERSIONED_KINDS:
                continue
            if is_value_update(text, row["text"]):
                return row
        return None

    def get_by_id(self, atom_id: str) -> Dict[str, Any]:
        row = self.conn.execute("SELECT * FROM atoms WHERE id=?", (atom_id,)).fetchone()
        if row is None:
            return {}
        return dict(row)

    def _record_source(self, atom_id: str, source_ref: str, now: str) -> None:
        """Record independent evidence for an atom (does not overwrite old rows)."""
        if not source_ref:
            return
        self.conn.execute(
            "INSERT INTO atom_sources (atom_id, source_ref, first_seen, last_seen) VALUES (?,?,?,?) "
            "ON CONFLICT(atom_id, source_ref) DO UPDATE SET last_seen=excluded.last_seen",
            (atom_id, source_ref, now, now),
        )

    def get_sources(self, atom_id: str) -> List[Dict[str, Any]]:
        """All sources supporting an atom (primary + every merged duplicate's source)."""
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT atom_id, source_ref, first_seen, last_seen FROM atom_sources "
                "WHERE atom_id=? ORDER BY first_seen",
                (atom_id,),
            )
        ]

    # -- graph + portability -------------------------------------------------

    def conflicts_for(self, atom_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """Atoms that may conflict with each given id (`may_conflict` edges from curation).

        Read-only: curation flags conflicts and queues them for review; this makes
        them visible at recall time so an agent can prefer the newer value.
        """
        out: Dict[str, List[Dict[str, Any]]] = {}
        ids = [i for i in atom_ids if i]
        if not ids:
            return out
        marks = ",".join("?" for _ in ids)
        rows = self.conn.execute(
            f"SELECT from_id, to_id FROM edges WHERE relation='may_conflict' "
            f"AND (from_id IN ({marks}) OR to_id IN ({marks}))",
            (*ids, *ids),
        ).fetchall()
        want = set(ids)
        for r in rows:
            for me, other in ((r["from_id"], r["to_id"]), (r["to_id"], r["from_id"])):
                if me in want and other not in {c["id"] for c in out.get(me, [])}:
                    o = self.get_by_id(other)
                    if o:
                        out.setdefault(me, []).append(
                            {"id": other, "text": o["text"], "created_at": o["created_at"]}
                        )
        return out

    def history(self, atom_id: str) -> List[Dict[str, Any]]:
        """Full version chain of an atom, newest first (current value at index 0).

        Accepts any version's id: walks `supersedes` up to the original, then
        forward through successors. Superseded versions stay readable here —
        they are only hidden from recall.
        """
        cur = self.get_by_id(atom_id)
        if not cur:
            return []
        root, seen = cur, set()
        while root.get("supersedes") and root["id"] not in seen:
            seen.add(root["id"])
            prev = self.get_by_id(root["supersedes"])
            if not prev:
                break
            root = prev
        chain = [root]
        while True:
            row = self.conn.execute(
                "SELECT id FROM atoms WHERE supersedes=? ORDER BY created_at DESC LIMIT 1",
                (chain[-1]["id"],),
            ).fetchone()
            if row is None or any(c["id"] == row["id"] for c in chain):
                break
            nxt = self.get_by_id(row["id"])
            if not nxt:
                break
            chain.append(nxt)
        chain.reverse()
        return chain

    def related(self, atom_id: str, hops: int = 1, limit: int = 25) -> List[Dict[str, Any]]:
        """Neighbours of an atom in the edges graph (both directions), up to `hops`."""
        rows = self.conn.execute(
            """
            WITH RECURSIVE walk(id, depth) AS (
                SELECT to_id, 1 FROM edges WHERE from_id = ?
                UNION
                SELECT from_id, 1 FROM edges WHERE to_id = ?
                UNION
                SELECT e.to_id, w.depth + 1 FROM edges e JOIN walk w ON e.from_id = w.id
                    WHERE w.depth + 1 <= ?
                UNION
                SELECT e.from_id, w.depth + 1 FROM edges e JOIN walk w ON e.to_id = w.id
                    WHERE w.depth + 1 <= ?
            )
            SELECT a.*, MIN(w.depth) AS depth
            FROM walk w JOIN atoms a ON a.id = w.id
            WHERE a.id != ? AND a.merged_into IS NULL
            GROUP BY a.id
            ORDER BY depth, a.importance DESC
            LIMIT ?
            """,
            (atom_id, atom_id, hops, hops, atom_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    EXPORT_FIELDS = (
        "id", "text", "kind", "veracity", "confidence", "source_ref", "importance",
        "created_at", "updated_at", "valid_until", "supersedes", "merged_into", "pinned", "tags",
    )

    def export_jsonl(self, path: str) -> int:
        """Portability: write every atom (all statuses) as JSONL. Embeddings are recomputed on import."""
        n = 0
        with open(path, "w", encoding="utf-8") as f:
            cols = ", ".join(self.EXPORT_FIELDS)
            for r in self.conn.execute(f"SELECT {cols} FROM atoms ORDER BY rowid"):
                f.write(json.dumps({k: r[k] for k in self.EXPORT_FIELDS}) + "\n")
                n += 1
        return n

    def import_jsonl(self, path: str, *, reembed: bool = True) -> Dict[str, int]:
        """Portability: import atoms from JSONL, preserving ids/timestamps/status.

        Existing ids are skipped. Embeddings are recomputed for imported atoms.
        """
        inserted = skipped = 0
        cols = ", ".join(self.EXPORT_FIELDS)
        placeholders = ",".join("?" for _ in self.EXPORT_FIELDS)
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                aid = rec.get("id")
                if not aid or self.conn.execute("SELECT 1 FROM atoms WHERE id=?", (aid,)).fetchone():
                    skipped += 1
                    continue
                values = []
                for k in self.EXPORT_FIELDS:
                    v = rec.get(k)
                    values.append(json.dumps(v) if k == "tags" and not isinstance(v, str) else v)
                self.conn.execute(
                    f"INSERT INTO atoms ({cols}) VALUES ({placeholders})", values
                )
                if reembed:
                    emb = self._embed([rec["text"]])[0]
                    self.conn.execute(
                        "INSERT INTO atoms_vec(rowid, embedding) VALUES (?, ?)",
                        (self._rowid_of(aid), json.dumps(emb)),
                    )
                    self.conn.execute(
                        "INSERT OR REPLACE INTO atom_embeddings(atom_id, embedding) VALUES (?, ?)",
                        (aid, json.dumps(emb)),
                    )
                self._record_source(aid, rec.get("source_ref") or "import:jsonl", _now())
                inserted += 1
        self.conn.commit()
        with self._lock:
            self._matrix = None
        return {"inserted": inserted, "skipped": skipped}

    def _rowid_of(self, atom_id: str) -> int:
        return self.conn.execute("SELECT rowid FROM atoms WHERE id=?", (atom_id,)).fetchone()["rowid"]

    def _vector_of(self, atom_id: str) -> Optional[List[float]]:
        with self._lock:
            if atom_id in self._vec_rows:
                return self._vec_rows[atom_id]
        row = self.conn.execute(
            "SELECT embedding FROM atom_embeddings WHERE atom_id=?", (atom_id,)
        ).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row["embedding"])
        except Exception:
            return None

    def search(
        self,
        query: str,
        *,
        limit: int = config.RECALL_TOP_K,
        include_expired: bool = False,
        include_superseded: bool = False,
        log: bool = True,
        source: str = "search",
        mode: str = "hybrid",
        feedback: bool = False,
        explain: bool = False,
        as_of: Optional[str] = None,
        rerank: Optional[bool] = None,
    ) -> List[Dict[str, Any]]:
        """Recall: BM25 (FTS5) + vector (cosine) + importance, fused with RRF.

        mode: "hybrid" (default) | "fts" (BM25 only) | "vec" (cosine only).
        feedback: boost atoms the reader has marked `used` in atom_feedback.
        Returns atoms sorted by score.

        Superseded atoms (targets of another atom's `supersedes`) and merged
        duplicates (merged_into) are excluded by default — the newest version
        of a fact is what recall returns. Pass include_superseded=True to see
        the full history.

        Every recall is logged to recall_log (timing, result ids) unless
        log=False; pass source= to tag the caller (prefetch|tool|cli|...).

        as_of="2026-03-01" answers "what did memory hold on that date": atoms created
        later are invisible, and a version that was superseded only AFTER that date
        is still returned (its successor did not exist yet). Expiry is judged
        against the same date.

        rerank: None follows ATLAS_RERANK_MODEL (off when unset); True forces the local
        cross-encoder over the top ATLAS_RERANK_TOP_N candidates; False disables it.
        Reranked atoms carry `rerank_score` (and `explain["rerank"]` with explain=True).
        """
        if mode not in {"hybrid", "fts", "vec"}:
            raise ValueError(f"invalid search mode {mode!r}; expected hybrid|fts|vec")
        t0 = time.perf_counter()
        # Opportunistic maintenance: decay importance of stale atoms at most
        # once per decay interval (cheap meta check; no cron, no bot tell).
        self._maybe_decay()

        # Atom IDs that have been superseded (an atom whose id appears in any
        # other atom's `supersedes` column is an OLD version — hide it).
        bound = _as_of_bound(as_of) if as_of else None
        superseded_ids: set[str] = set()
        if not include_superseded:
            if bound:
                # only successors that already existed at `as_of` hide their predecessor
                superseded_ids = {
                    r["supersedes"]
                    for r in self.conn.execute(
                        "SELECT supersedes FROM atoms WHERE supersedes IS NOT NULL AND created_at <= ?",
                        (bound,),
                    )
                }
            else:
                superseded_ids = {
                    r["supersedes"]
                    for r in self.conn.execute(
                        "SELECT supersedes FROM atoms WHERE supersedes IS NOT NULL"
                    )
                }

        q_emb = self._embed([query])[0] if mode != "fts" else None

        # 1) FTS5 (keyword) hits
        fts_rows = []
        if mode != "vec":
            try:
                fts_rows = self.conn.execute(
                    "SELECT rowid, bm25(atoms_fts) AS rank FROM atoms_fts WHERE atoms_fts MATCH ? ORDER BY rank LIMIT ?",
                    (_fts_query(query), limit * 4),
                ).fetchall()
            except Exception:
                fts_rows = []  # query syntax errors -> keyword path empty

        # 2) Vector (semantic) hits — full-corpus numpy scan over the cached
        #    normalized matrix. This is what makes every atom semantically
        #    reachable; the previous Phase-2 loop only scanned the oldest 2,000 rows.
        import numpy as np

        vec_hits = []
        if mode != "fts" and q_emb is not None:
            ids, mat = self._vector_index()
            if len(ids):
                sims = mat @ self._normalize(q_emb)
                top = np.argsort(-sims)[: limit * 4]
                vec_hits = [(ids[int(i)], float(sims[int(i)])) for i in top]

        # 3) RRF fusion
        fused: Dict[str, float] = {}
        parts: Dict[str, Dict[str, Any]] = {}
        for rank, fts_row in enumerate(fts_rows):
            rowid = fts_row["rowid"]
            atom = self.conn.execute("SELECT * FROM atoms WHERE rowid=?", (rowid,)).fetchone()
            if atom is None:
                continue
            p = parts.setdefault(atom["id"], {})
            p.setdefault("fts_rank", rank + 1)
            fused[atom["id"]] = fused.get(atom["id"], 0.0) + config.RECALL_FTS_WEIGHT / (
                config.RECALL_RRF_K + rank + 1
            )
        for rank, (atom_id, sim) in enumerate(vec_hits):
            p = parts.setdefault(atom_id, {})
            p.setdefault("vec_rank", rank + 1)
            p.setdefault("vec_sim", round(float(sim), 4))
            fused[atom_id] = fused.get(atom_id, 0.0) + config.RECALL_VEC_WEIGHT / (
                config.RECALL_RRF_K + rank + 1
            )

        # 4) Importance boost + expiry/supersede filter
        results = []
        now = _now()
        for atom_id, rrf in fused.items():
            atom = self.conn.execute("SELECT * FROM atoms WHERE id=?", (atom_id,)).fetchone()
            if atom is None:
                continue
            if bound and (atom["created_at"] or "") > bound:
                continue  # did not exist yet at as_of
            expires_against = bound or now
            if not include_expired and atom["valid_until"] and atom["valid_until"] < expires_against:
                continue
            if atom_id in superseded_ids:
                continue
            if not include_superseded and atom["merged_into"]:
                continue
            score = rrf * (0.5 + 0.5 * atom["importance"])
            conf = float(atom["confidence"] if atom["confidence"] is not None else 0.7)
            w = config.RECALL_CONFIDENCE_WEIGHT
            score *= (1.0 - w) + w * max(0.0, min(1.0, conf))
            if feedback:
                fb = self.conn.execute(
                    "SELECT used FROM atom_feedback WHERE atom_id=?", (atom_id,)
                ).fetchone()
                if fb and fb["used"]:
                    score *= 1.0 + 0.25 * math.log1p(fb["used"])
            d = dict(atom)
            d["score"] = round(score, 6)
            if explain:
                pp = parts.get(atom_id, {})
                d["explain"] = {
                    "fts_rank": pp.get("fts_rank"),
                    "vec_rank": pp.get("vec_rank"),
                    "vec_sim": pp.get("vec_sim"),
                    "rrf": round(rrf, 6),
                    "importance": atom["importance"],
                    "confidence": atom["confidence"],
                    "veracity": atom["veracity"],
                    "score": round(score, 6),
                }
            results.append(d)

        results.sort(key=lambda x: x["score"], reverse=True)
        want_rerank = bool(config.RERANK_MODEL) if rerank is None else bool(rerank)
        if want_rerank and len(results) > 1:
            results = self._rerank(query, results)
        out = results[:limit]
        if log:
            try:
                self._log_recall(query, out, (time.perf_counter() - t0) * 1000.0, source)
            except Exception:
                pass  # telemetry must never break recall
        return out

    # -- recall telemetry (Phase 11) ---------------------------------------

    def _log_recall(self, query: str, results: List[Dict[str, Any]], latency_ms: float, source: str) -> None:
        self.conn.execute(
            "INSERT INTO recall_log (ts, query, source, n_results, result_ids, latency_ms) "
            "VALUES (?,?,?,?,?,?)",
            (
                _now(), query[:2000], source, len(results),
                json.dumps([r.get("id") for r in results]), round(latency_ms, 1),
            ),
        )
        # keep the log bounded: prune entries older than 90 days
        cutoff = datetime.now(timezone.utc).timestamp() - 90 * 86400
        row = self.conn.execute("SELECT MAX(id) AS m FROM recall_log").fetchone()
        self.conn.commit()
        if row and row["m"] and int(row["m"]) % 500 == 0:
            self.conn.execute(
                "DELETE FROM recall_log WHERE ts < ?",
                (datetime.fromtimestamp(cutoff, timezone.utc).isoformat(),),
            )
            self.conn.commit()

    def verdict(self, verdict: str, *, atom_id: str = "", recall_id: int = 0,
                query: str = "") -> Dict[str, Any]:
        """Record what a recall was worth: used | already_knew | all_clear | outdated.

        Attaches to the latest matching recall_log row, updates atom_feedback,
        and returns the row. An 'outdated' verdict is a signal to run
        atlas-correct.py, it does not change the atom by itself.
        """
        verdict = verdict.strip().lower()
        if verdict not in {"used", "already_knew", "all_clear", "outdated"}:
            return {"ok": False, "error": "verdict must be used|already_knew|all_clear|outdated"}
        now = _now()
        row = None
        if recall_id:
            row = self.conn.execute("SELECT * FROM recall_log WHERE id=?", (recall_id,)).fetchone()
        elif atom_id:
            # Only attach to a recall that actually returned this atom. Never
            # fall back to "the latest recall" — that misattributes feedback.
            for cand in self.conn.execute(
                "SELECT * FROM recall_log WHERE result_ids LIKE ? ORDER BY id DESC LIMIT 20",
                (f'%"{atom_id}"%',),
            ):
                row = cand
                break
            if row is None:
                return {"ok": False, "error": f"no recall_log row returned {atom_id}; pass recall_id explicitly"}
        else:
            row = self.conn.execute("SELECT * FROM recall_log ORDER BY id DESC LIMIT 1").fetchone()
        if row is None:
            return {"ok": False, "error": "no recall_log row to attach the verdict to"}
        self.conn.execute(
            "UPDATE recall_log SET verdict=?, verdict_at=?, verdict_atom_id=? WHERE id=?",
            (verdict, now, atom_id or None, row["id"]),
        )
        if atom_id:
            self.conn.execute(
                "INSERT INTO atom_feedback (atom_id, used, already_knew, all_clear, outdated, last_at) "
                "VALUES (?,0,0,0,0,?) ON CONFLICT(atom_id) DO NOTHING",
                (atom_id, now),
            )
            self.conn.execute(
                f"UPDATE atom_feedback SET {verdict} = {verdict} + 1, last_at=? WHERE atom_id=?",
                (now, atom_id),
            )
            # Feedback nudges importance: a memory that changed behaviour gets
            # slightly more weight; one called outdated fades.
            if verdict == "used":
                self.conn.execute(
                    "UPDATE atoms SET importance = MIN(1.0, importance + 0.05) WHERE id=?", (atom_id,)
                )
            elif verdict == "outdated":
                self.conn.execute(
                    "UPDATE atoms SET importance = importance * 0.85 WHERE id=?", (atom_id,)
                )
        self.conn.commit()
        return {"ok": True, "recall_id": row["id"], "verdict": verdict, "atom_id": atom_id or None}

    def recall_report(self, days: int = 7) -> Dict[str, Any]:
        """Weekly funnel: volume, latency, verdict distribution, top atoms."""
        cutoff = (datetime.now(timezone.utc).timestamp() - days * 86400)
        cut_iso = datetime.fromtimestamp(cutoff, timezone.utc).isoformat()
        rows = self.conn.execute(
            "SELECT * FROM recall_log WHERE ts >= ?", (cut_iso,)
        ).fetchall()
        lat = sorted(float(r["latency_ms"] or 0) for r in rows)
        verdicts: Dict[str, int] = {}
        for r in rows:
            if r["verdict"]:
                verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
        top = [dict(r) for r in self.conn.execute(
            "SELECT * FROM atom_feedback ORDER BY used DESC, last_at DESC LIMIT 10"
        )]
        return {
            "days": days,
            "recalls": len(rows),
            "avg_results": round(sum(r["n_results"] for r in rows) / len(rows), 2) if rows else 0,
            "latency_ms": {
                "p50": lat[len(lat) // 2] if lat else 0,
                "p95": lat[int(len(lat) * 0.95) - 1] if lat else 0,
            },
            "verdicts": verdicts,
            "top_atoms": top,
        }

    # -- curation primitives (Phase 8 will schedule these) ------------------

    def decay_importance(self, days: int = config.IMPORTANCE_DECAY_HALFLIFE_DAYS) -> int:
        """Half-life decay: importance *= 0.5 every N days without update.

        Pinned atoms (permanent facts) are never decayed.
        """
        cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
        rows = self.conn.execute(
            "SELECT id, updated_at, importance FROM atoms "
            "WHERE importance > 0.05 AND pinned = 0"
        ).fetchall()
        n = 0
        for r in rows:
            try:
                ts = datetime.fromisoformat(r["updated_at"]).timestamp()
            except Exception:
                continue
            if ts < cutoff:
                new_imp = r["importance"] * 0.5
                self.conn.execute("UPDATE atoms SET importance=? WHERE id=?", (new_imp, r["id"]))
                n += 1
        self.conn.commit()
        return n

    def _maybe_decay(self) -> None:
        """Run importance decay at most once per half-life interval.

        Uses the meta table to remember the last run, so recall calls are
        cheap (one indexed lookup) and decay happens opportunistically —
        no cron, no fixed schedule (bot-tell rule).
        """
        row = self.conn.execute(
            "SELECT value FROM meta WHERE key='decay_last_run'"
        ).fetchone()
        last_run = float(row["value"]) if row else 0.0
        interval_s = config.IMPORTANCE_DECAY_HALFLIFE_DAYS * 86400
        if time.time() - last_run >= interval_s:
            self.decay_importance()
            self.conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('decay_last_run', ?)",
                (str(time.time()),),
            )
            self.conn.commit()

    # -- review queue (honesty layer: inferred/low-confidence land here) ----

    def open_tasks(self, limit: int = 50) -> List[Dict[str, Any]]:
        """All open (not completed) task atoms, newest first.

        Tasks are kind='task'. A completed task is represented by a NEWER
        task atom with supersedes=<old_id> whose text starts with '[DONE]'.
        """
        return self.search("kind task open", limit=limit, include_expired=False, log=False)

    def recent_events(self, days: int = 7, limit: int = 20) -> List[Dict[str, Any]]:
        """Events (kind='event') from the last N days, newest first."""
        cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
        rows = self.conn.execute(
            "SELECT * FROM atoms WHERE kind='event' ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            try:
                ts = datetime.fromisoformat(r["created_at"]).timestamp()
            except Exception:
                continue
            if ts >= cutoff:
                out.append(dict(r))
        return out

    def add_review(self, text: str, *, kind: str, veracity: str, confidence: float,
                   source_ref: str) -> Dict[str, Any]:
        """Add a candidate to the review queue (never auto-promotes)."""
        now = _now()
        rid = f"rv_{time.time_ns()}"
        self.conn.execute(
            "INSERT INTO review_queue (id, text, kind, veracity, confidence, source_ref, created_at, status) "
            "VALUES (?,?,?,?,?,?,?, 'pending')",
            (rid, text, kind, veracity, confidence, source_ref, now),
        )
        self.conn.commit()
        return {"id": rid, "text": text, "kind": kind, "veracity": veracity,
                "confidence": confidence, "source_ref": source_ref, "status": "pending"}

    def list_review(self, status: str = "pending", limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM review_queue WHERE status=? ORDER BY created_at LIMIT ?",
            (status, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def review_decision(self, review_id: str, approve: bool, *, source_ref: str = "manual:review") -> Dict[str, Any]:
        """Approve (promote to atom, veracity stays inferred but now human-backed)
        or reject (mark rejected, never becomes memory)."""
        row = self.conn.execute("SELECT * FROM review_queue WHERE id=?", (review_id,)).fetchone()
        if row is None:
            return {"ok": False, "error": f"review item {review_id} not found"}
        if row["status"] != "pending":
            return {"ok": False, "error": f"review item {review_id} already {row['status']}"}

        if approve:
            atom = self.put(
                text=row["text"], kind=row["kind"], veracity=row["veracity"],
                confidence=row["confidence"], source_ref=f"{row['source_ref']} | {source_ref}",
            )
            self.conn.execute("UPDATE review_queue SET status='approved' WHERE id=?", (review_id,))
            self.conn.commit()
            return {"ok": True, "action": "approved", "atom_id": atom["id"]}
        self.conn.execute("UPDATE review_queue SET status='rejected' WHERE id=?", (review_id,))
        self.conn.commit()
        return {"ok": True, "action": "rejected"}

    def stats(self) -> Dict[str, Any]:
        n_atoms = self.conn.execute("SELECT COUNT(*) c FROM atoms").fetchone()["c"]
        n_fts = self.conn.execute("SELECT COUNT(*) c FROM atoms_fts").fetchone()["c"]
        n_vec = self.conn.execute("SELECT COUNT(*) c FROM atoms_vec").fetchone()["c"]
        kinds = {
            r["kind"]: r["c"]
            for r in self.conn.execute("SELECT kind, COUNT(*) c FROM atoms GROUP BY kind")
        }
        veracity = {
            r["veracity"]: r["c"]
            for r in self.conn.execute("SELECT veracity, COUNT(*) c FROM atoms GROUP BY veracity")
        }
        return {
            "db_path": self.db_path,
            "atoms": n_atoms,
            "fts_rows": n_fts,
            "vec_rows": n_vec,
            "kinds": kinds,
            "veracity": veracity,
        }


def _fts_query(query: str) -> str:
    """Build a safe FTS5 MATCH query: quote each token, OR them.

    OR semantics: a multi-word query must not require every word to appear
    in a single atom (recall-first; RRF + importance rank the results).
    """
    tokens = [t for t in query.replace('"', " ").split() if t]
    if not tokens:
        return '""'
    if len(tokens) == 1:
        return f'"{tokens[0]}"'
    return " OR ".join(f'"{t}"' for t in tokens)


def _cosine(a: List[float], b: List[float]) -> float:
    """Cosine similarity of two vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)
