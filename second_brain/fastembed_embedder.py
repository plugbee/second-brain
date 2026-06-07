"""
FastEmbed-based embedder compatible avec graphiti_core.embedder.client.EmbedderClient.

Runs inference locally via ONNX — aucune clé API requise.
Modèle par défaut : sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
  - 0.22 GB  |  384 dim  |  ~50 langues dont FR et EN  |  512 tokens max
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable

from pydantic import Field

from graphiti_core.embedder.client import EmbedderClient, EmbedderConfig

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_DIM = 384


class FastEmbedEmbedderConfig(EmbedderConfig):
    model_name: str = Field(default=DEFAULT_MODEL)
    embedding_dim: int = Field(default=DEFAULT_DIM, frozen=True)


class FastEmbedEmbedder(EmbedderClient):
    """
    Embedder local via fastembed (ONNX, CPU).
    Télécharge le modèle au premier appel (~220 MB dans ~/.cache/fastembed/).
    """

    def __init__(self, config: FastEmbedEmbedderConfig | None = None):
        from fastembed import TextEmbedding

        if config is None:
            config = FastEmbedEmbedderConfig()
        self.config = config
        self._model = TextEmbedding(model_name=config.model_name)

    async def create(
        self,
        input_data: str | list[str] | Iterable[int] | Iterable[Iterable[int]],
    ) -> list[float]:
        if isinstance(input_data, str):
            text = input_data
        else:
            text = " ".join(str(x) for x in input_data)

        loop = asyncio.get_running_loop()
        embeddings = await loop.run_in_executor(None, lambda: list(self._model.embed([text])))
        return [float(x) for x in embeddings[0][: self.config.embedding_dim]]

    async def create_batch(self, input_data_list: list[str]) -> list[list[float]]:
        if not input_data_list:
            return []
        loop = asyncio.get_running_loop()
        embeddings = await loop.run_in_executor(
            None, lambda: list(self._model.embed(input_data_list))
        )
        return [[float(x) for x in emb[: self.config.embedding_dim]] for emb in embeddings]
