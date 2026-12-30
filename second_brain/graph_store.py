"""
GraphStore — pyoxigraph RDF store, replaces Neo4j.

No server, no Docker. The graph lives in ~/.second-brain/graph/ as a
RocksDB-backed directory managed by pyoxigraph.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pyoxigraph import DefaultGraph, Literal, NamedNode, Quad, Store, RdfFormat

# ── Namespaces ─────────────────────────────────────────────────────────────

SB   = "https://second-brain.plugbee.io/ontology#"
RDF  = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
XSD  = "http://www.w3.org/2001/XMLSchema#"

RDF_TYPE = NamedNode(RDF + "type")

ONTOLOGY_PATH    = Path(__file__).parent.parent / "ontology.ttl"
DEFAULT_STORE_DIR = Path.home() / ".second-brain" / "graph"

# String datatype properties accepted by add_entity
_STR_PROPS = {
    "name", "summary", "status", "domain", "statement",
    "context", "description", "role", "category",
}

SPARQL_PREFIXES = f"""
PREFIX sb:   <{SB}>
PREFIX rdfs: <{RDFS}>
PREFIX xsd:  <{XSD}>
"""


def _sb(local: str) -> NamedNode:
    return NamedNode(SB + local)


def _lit(value: str) -> Literal:
    return Literal(value)


def _dt_lit(iso: str) -> Literal:
    return Literal(iso, datatype=NamedNode(XSD + "dateTime"))


class GraphStore:
    """pyoxigraph-backed RDF store for the personal knowledge graph."""

    def __init__(self, store_path: Path | None = None):
        path = store_path or Path(
            os.getenv("GRAPH_STORE_PATH", str(DEFAULT_STORE_DIR))
        )
        path.mkdir(parents=True, exist_ok=True)
        self.store = Store(str(path))
        self._load_ontology()

    def _load_ontology(self) -> None:
        if ONTOLOGY_PATH.exists():
            with open(ONTOLOGY_PATH, "rb") as f:
                self.store.load(f, RdfFormat.TURTLE)

    # ── Low-level query helpers ────────────────────────────────────────────

    def select(self, sparql: str) -> list[dict[str, str | None]]:
        """Execute a SPARQL SELECT and return rows as dicts of plain strings."""
        results  = self.store.query(SPARQL_PREFIXES + sparql)
        variables = results.variables  # collect before iterating
        rows: list[dict[str, str | None]] = []
        for solution in results:
            row: dict[str, str | None] = {}
            for var in variables:
                val = solution[var]
                row[var.value] = val.value if val is not None else None
            rows.append(row)
        return rows

    def ask(self, sparql: str) -> bool:
        return bool(self.store.query(SPARQL_PREFIXES + sparql))

    def update(self, sparql: str) -> None:
        self.store.update(SPARQL_PREFIXES + sparql)

    # ── Entity CRUD ───────────────────────────────────────────────────────

    def add_entity(self, entity_type: str, props: dict[str, Any]) -> str:
        """Insert an entity; return its UUID."""
        node_uuid = props.get("uuid") or str(uuid.uuid4())
        subject   = NamedNode(f"{SB}entity/{node_uuid}")

        triples = [
            Quad(subject, RDF_TYPE,     _sb(entity_type),  DefaultGraph()),
            Quad(subject, _sb("uuid"),  _lit(node_uuid),   DefaultGraph()),
            Quad(subject, _sb("createdAt"), _dt_lit(
                datetime.now(timezone.utc).isoformat()
            )),
        ]

        for prop, value in props.items():
            if value and prop in _STR_PROPS:
                triples.append(Quad(subject, _sb(prop), _lit(str(value)), DefaultGraph()))

        for triple in triples:
            self.store.add(triple)

        return node_uuid

    def update_entity(self, node_uuid: str, props: dict[str, Any]) -> bool:
        """Update datatype properties of an existing entity. Returns False if not found."""
        iri = f"{SB}entity/{node_uuid}"
        if not self.ask(f"ASK {{ <{iri}> ?p ?o }}"):
            return False

        now = datetime.now(timezone.utc).isoformat()
        props_to_set = {k: v for k, v in props.items() if v and k in _STR_PROPS}
        props_to_set["updatedAt"] = now

        for prop, value in props_to_set.items():
            escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
            self.update(
                f'DELETE {{ <{iri}> sb:{prop} ?old }} '
                f'WHERE  {{ OPTIONAL {{ <{iri}> sb:{prop} ?old }} }} ;'
                f'INSERT {{ <{iri}> sb:{prop} "{escaped}" }} '
                f'WHERE  {{ }}'
            )

        return True

    def add_relation(self, from_uuid: str, predicate: str, to_uuid: str) -> None:
        """Add an object-property relationship between two entities."""
        self.store.add(Quad(
            NamedNode(f"{SB}entity/{from_uuid}"),
            _sb(predicate),
            NamedNode(f"{SB}entity/{to_uuid}"),
            DefaultGraph(),
        ))

    # ── Portability ───────────────────────────────────────────────────────

    def export_turtle(self, output_path: Path) -> None:
        with open(output_path, "wb") as f:
            self.store.dump(f, RdfFormat.TURTLE)

    def import_turtle(self, input_path: Path) -> None:
        with open(input_path, "rb") as f:
            self.store.load(f, RdfFormat.TURTLE)

    def node_count(self) -> int:
        rows = self.select(
            "SELECT (COUNT(DISTINCT ?e) AS ?n) WHERE { ?e a ?t . ?t rdfs:subClassOf* sb:Entity }"
        )
        return int(rows[0]["n"] or 0) if rows else 0
