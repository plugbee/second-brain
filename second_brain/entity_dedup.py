"""
Entity deduplication via cosine similarity on fastembed vectors.

Before creating a new entity node, check whether a similar one already
exists (e.g. "CodingPark" vs "Coding Park"). Uses an on-disk JSON cache
of normalized embeddings. Pure Python — no sqlite-vec dependency.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

DEDUP_DB_PATH = Path(
    os.getenv("DEDUP_DB_PATH", str(Path.home() / ".second-brain" / "entity_embeddings.json"))
)
EMBED_MODEL    = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEDUP_THRESHOLD = float(os.getenv("DEDUP_THRESHOLD", "0.92"))

_embedder: TextEmbedding | None = None


def _get_embedder() -> TextEmbedding:
    global _embedder
    if _embedder is None:
        _embedder = TextEmbedding(EMBED_MODEL)
    return _embedder


def _embed(text: str) -> np.ndarray:
    vec = next(_get_embedder().embed([text]))
    norm = np.linalg.norm(vec)
    return vec / norm if norm > 0 else vec


class EntityDedup:
    """
    Maintains a JSON file of {uuid: normalized_embedding} for fast cosine
    nearest-neighbour lookup at personal-graph scale (<50k entities).
    """

    def __init__(self, db_path: Path = DEDUP_DB_PATH) -> None:
        self._path  = db_path
        self._cache: dict[str, np.ndarray] = {}
        self._load()

    def _load(self) -> None:
        if self._path.exists():
            raw: dict[str, list[float]] = json.loads(self._path.read_text())
            self._cache = {k: np.array(v) for k, v in raw.items()}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps({k: v.tolist() for k, v in self._cache.items()})
        )

    def find_duplicate(self, name: str, threshold: float = DEDUP_THRESHOLD) -> str | None:
        """Return the UUID of an existing entity similar to `name`, or None."""
        if not self._cache:
            return None
        emb = _embed(name)
        best_uuid: str | None = None
        best_sim  = threshold
        for uid, cached in self._cache.items():
            sim = float(np.dot(emb, cached))
            if sim > best_sim:
                best_sim  = sim
                best_uuid = uid
        return best_uuid

    def register(self, node_uuid: str, name: str) -> None:
        """Add or update the embedding for `node_uuid`."""
        self._cache[node_uuid] = _embed(name)
        self._save()
