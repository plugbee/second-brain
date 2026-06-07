"""
Reranker no-op compatible avec graphiti_core.cross_encoder.client.CrossEncoderClient.

Retourne les passages dans l'ordre d'arrivée avec un score uniforme — aucune clé API requise.
Utilisé pour l'ingestion bootstrap où le reranking n'a pas de valeur ajoutée.
"""

from __future__ import annotations

from graphiti_core.cross_encoder.client import CrossEncoderClient


class NoOpReranker(CrossEncoderClient):
    async def rank(self, query: str, passages: list[str]) -> list[tuple[str, float]]:
        return [(p, 1.0) for p in passages]
