#!/usr/bin/env python3
"""
Migrate Second Brain V1 (Neo4j/Graphiti) → V2 (pyoxigraph).

Usage:
    python scripts/migrate_v1_to_v2.py            # full migration
    python scripts/migrate_v1_to_v2.py --dry-run  # count nodes, no writes
    python scripts/migrate_v1_to_v2.py --no-dedup # skip fastembed registration

Neo4j must be running. pyoxigraph store must be empty or idempotent
(existing UUIDs are skipped).
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from pyoxigraph import DefaultGraph, Literal, NamedNode, Quad

from second_brain.graph_store import GraphStore, SB

# ── Mappings ───────────────────────────────────────────────────────────────

# Neo4j label → V2 type (skipped labels: Episodic, Saga, Community, Entity)
TYPE_MAP: dict[str, str] = {
    "Contrainte":   "Constraint",
    "Decision":     "Decision",
    "Organisation": "Organisation",
    "Personne":     "Person",
    "Probleme":     "Problem",
    "Projet":       "Project",
    "Solution":     "Solution",
    "Technologie":  "Technology",
    "Unknown":      "Unknown",
    "Venture":      "Venture",
}

# Neo4j property → V2 property (only _STR_PROPS targets)
PROP_MAP: dict[str, str] = {
    "name":        "name",
    "summary":     "summary",
    "description": "description",
    "role":        "role",
    "domaine":     "domain",
    "enonce":      "statement",
    "contexte":    "context",
    "categorie":   "category",
    # statut handled separately via STATUS_MAP
}

# French / mixed V1 statuses → V2 canonical values
STATUS_MAP: dict[str, str] = {
    # Decision
    "prise":           "decided",
    "décidée":         "decided",
    "open":            "open",
    "en suspens":      "open",
    "suspendue":       "open",
    "abandonnée":      "abandoned",
    "reconsidérée":    "reconsidered",
    "expirée":         "expired",
    # Project
    "en cours":        "in_progress",
    "terminé":         "done",
    "terminée":        "done",
    "suspendu":        "suspended",
    "planifié":        "planned",
    "annulé":          "cancelled",
    "annulée":         "cancelled",
    # Venture
    "actif":           "active",
    "active":          "active",
    "en pause":        "paused",
    "pivot":           "pivot",
    # Problem
    "résolu":          "resolved",
    "résolue":         "resolved",
    "workaround":      "workaround",
}

# V2 canonical statuses (pass through unchanged)
_V2_STATUSES = {
    "decided", "open", "abandoned", "reconsidered", "expired",
    "in_progress", "done", "suspended", "planned", "cancelled",
    "active", "paused", "pivot", "resolved", "workaround",
}

# ── Helpers ────────────────────────────────────────────────────────────────

_RDF_TYPE = NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
_XSD_DT   = NamedNode("http://www.w3.org/2001/XMLSchema#dateTime")


def _sb(local: str) -> NamedNode:
    return NamedNode(SB + local)


def _lit(value: str) -> Literal:
    return Literal(str(value))


def _dt_lit(iso: str) -> Literal:
    return Literal(iso, datatype=_XSD_DT)


def _normalize_status(raw: str | None) -> str | None:
    if not raw:
        return None
    lower = raw.strip().lower()
    if lower in _V2_STATUSES:
        return lower
    return STATUS_MAP.get(lower)


def _iso(neo4j_dt) -> str:
    if neo4j_dt is None:
        return datetime.now(timezone.utc).isoformat()
    if hasattr(neo4j_dt, "isoformat"):
        return neo4j_dt.isoformat()
    return str(neo4j_dt)


# ── Migration ──────────────────────────────────────────────────────────────

def migrate(dry_run: bool = False, register_dedup: bool = True) -> None:
    try:
        from neo4j import GraphDatabase
    except ImportError:
        sys.exit("neo4j package not found — run: pip install neo4j")

    uri      = os.getenv("NEO4J_URI",      "bolt://localhost:7687")
    user     = os.getenv("NEO4J_USER",     "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "password")

    print(f"Neo4j     : {uri}")
    driver = GraphDatabase.driver(uri, auth=(user, password))

    print("pyoxigraph: opening store…")
    graph = GraphStore()
    before = graph.node_count()
    print(f"           {before} nodes already present\n")

    dedup = None
    if register_dedup and not dry_run:
        print("fastembed : loading model for dedup registration…")
        from second_brain.entity_dedup import EntityDedup
        dedup = EntityDedup()
        print("           ready\n")

    total_created  = 0
    total_skipped  = 0
    total_unmapped = 0  # statuses with no mapping
    total_errors   = 0

    with driver.session() as session:
        for label, v2_type in TYPE_MAP.items():
            nodes = list(session.run(f"MATCH (n:`{label}`) RETURN n"))
            line  = f"  {label:<15} → {v2_type:<12}  {len(nodes):>4} nodes"

            created_this_type = 0
            for record in nodes:
                props = {}
                try:
                    props     = dict(record["n"])
                    node_uuid = str(props.get("uuid") or uuid4())
                    name      = str(props.get("name") or "").strip()

                    if not name:
                        total_skipped += 1
                        continue

                    if dry_run:
                        total_created += 1
                        continue

                    # Skip if already migrated
                    subject = NamedNode(f"{SB}entity/{node_uuid}")
                    if graph.ask(f"ASK {{ <{SB}entity/{node_uuid}> ?p ?o }}"):
                        total_skipped += 1
                        continue

                    # ── Write triples ──────────────────────────────────────
                    add = graph.store.add  # direct pyoxigraph Store.add()

                    add(Quad(subject, _RDF_TYPE,     _sb(v2_type),          DefaultGraph()))
                    add(Quad(subject, _sb("uuid"),   _lit(node_uuid),        DefaultGraph()))
                    add(Quad(subject, _sb("createdAt"), _dt_lit(_iso(props.get("created_at"))), DefaultGraph()))

                    # String properties
                    for src, dst in PROP_MAP.items():
                        val = props.get(src)
                        if val and isinstance(val, str) and val.strip():
                            add(Quad(subject, _sb(dst), _lit(val.strip()), DefaultGraph()))

                    # Status (normalized)
                    raw_status = props.get("statut")
                    if raw_status:
                        norm = _normalize_status(raw_status)
                        if norm:
                            add(Quad(subject, _sb("status"), _lit(norm), DefaultGraph()))
                        else:
                            total_unmapped += 1
                            # Keep raw value so it's not lost
                            add(Quad(subject, _sb("status"), _lit(raw_status.strip()), DefaultGraph()))

                    # Register in dedup cache (prevents future duplicates)
                    if dedup:
                        dedup.register(node_uuid, name)

                    total_created += 1
                    created_this_type += 1

                except Exception as exc:
                    uuid_hint = str(props.get("uuid", "?"))
                    print(f"\n    ERROR ({label} uuid={uuid_hint}): {exc}")
                    total_errors += 1

            print(line + (f"  → {created_this_type} written" if not dry_run else ""))

    driver.close()

    after = graph.node_count()

    print()
    if dry_run:
        print(f"[DRY RUN] Would migrate {total_created} nodes.")
    else:
        print(f"Migration complete.")
        print(f"  Created          : {total_created}")
        print(f"  Skipped (dup/no-name): {total_skipped}")
        print(f"  Unmapped statuses: {total_unmapped}  (kept raw value)")
        print(f"  Errors           : {total_errors}")
        print(f"  pyoxigraph       : {before} → {after} nodes")
        if total_unmapped:
            print()
            print("  Tip: search unmapped statuses with:")
            print("    grep 'statut' in Neo4j, or update STATUS_MAP and re-run.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate Second Brain V1 (Neo4j) → V2 (pyoxigraph)")
    parser.add_argument("--dry-run",   action="store_true", help="Count nodes without writing anything")
    parser.add_argument("--no-dedup",  action="store_true", help="Skip fastembed dedup registration (faster, but future add_episode may create duplicates)")
    args = parser.parse_args()

    migrate(dry_run=args.dry_run, register_dedup=not args.no_dedup)
