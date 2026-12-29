"""
Ingestor — extracts entities from text, deduplicates, writes RDF triples.

Replaces Graphiti. Pipeline:
  text  →  LLM (instructor)  →  Pydantic entities
       →  dedup (fastembed cosine)
       →  GraphStore (pyoxigraph)
"""
from __future__ import annotations

from typing import Union

from pydantic import BaseModel

from second_brain.entity_dedup import EntityDedup
from second_brain.graph_store import GraphStore
from second_brain.llm_client import get_llm_client
from second_brain.ontology import (
    EXTRACTION_SYSTEM_PROMPT,
    Contrainte,
    Decision,
    Organisation,
    Personne,
    Probleme,
    Projet,
    Solution,
    Technologie,
    Unknown,
    Venture,
)

AnyEntity = Union[
    Personne, Organisation, Venture, Projet, Decision,
    Contrainte, Technologie, Probleme, Solution, Unknown,
]


class ExtractionResult(BaseModel):
    entities: list[AnyEntity]


class Ingestor:
    def __init__(
        self,
        store: GraphStore | None = None,
        dedup: EntityDedup | None = None,
    ) -> None:
        self.store = store or GraphStore()
        self.dedup = dedup or EntityDedup()
        self._llm  = get_llm_client()

    def ingest(self, text: str, title: str = "") -> dict:
        """
        Extract entities from `text`, deduplicate, persist to graph.
        Returns a summary dict: {created: N, merged: N, entities: [...]}
        """
        prompt = f"Title: {title}\n\n{text}" if title else text
        result = self._llm.extract(prompt, ExtractionResult, system=EXTRACTION_SYSTEM_PROMPT)

        created: list[str] = []
        merged:  list[str] = []

        for entity in result.entities:
            entity_dict = entity.model_dump(exclude_none=True)
            name        = entity_dict.get("name", "").strip()
            if not name:
                continue

            type_name   = type(entity).__name__
            existing_id = self.dedup.find_duplicate(name)

            if existing_id:
                # Merge: update summary/statut if the new extraction adds info
                update_props = {
                    k: v for k, v in entity_dict.items()
                    if k not in ("name", "uuid") and v
                }
                self.store.update_entity(existing_id, update_props)
                merged.append(f"{type_name}:{name}")
            else:
                node_uuid = self.store.add_entity(type_name, entity_dict)
                self.dedup.register(node_uuid, name)
                created.append(f"{type_name}:{name}")

        return {
            "created":  len(created),
            "merged":   len(merged),
            "entities": created + [f"[merged] {m}" for m in merged],
        }
