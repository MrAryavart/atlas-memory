"""ATLAS embeddings — local fastembed (bge-small-en-v1.5, 384d).

Uses the same model + cache as the Mnemosyne stack so no extra download
is needed and cost stays $0. Pure local inference via fastembed/ONNX.
"""

from __future__ import annotations

import os
from typing import List

from . import config

_embedder = None


def get_embedder():
    """Lazy singleton. Reuses Mnemosyne's fastembed cache dir if present."""
    global _embedder
    if _embedder is None:
        from fastembed import TextEmbedding

        cache_dir = os.environ.get("FASTEMBED_CACHE_PATH", "")
        # Prefer Hermes' cache (already has bge-small downloaded)
        hermes_cache = os.path.expanduser("~/.hermes/cache/fastembed")
        if not cache_dir and os.path.isdir(hermes_cache):
            cache_dir = hermes_cache

        kwargs = dict(model_name=config.EMBEDDING_MODEL)
        if cache_dir:
            kwargs["cache_dir"] = cache_dir
        # optional: cap onnxruntime threads (ATLAS_EMBED_THREADS=1 lets N processes share a CPU)
        _threads = os.environ.get("ATLAS_EMBED_THREADS", "").strip()
        if _threads:
            try:
                kwargs["threads"] = int(_threads)
            except ValueError:
                pass
        _embedder = TextEmbedding(**kwargs)
    return _embedder


def embed(texts: List[str]) -> List[List[float]]:
    """Embed a list of strings; returns list of 384-d float lists."""
    emb = get_embedder()
    return [list(v) for v in emb.embed(texts)]
