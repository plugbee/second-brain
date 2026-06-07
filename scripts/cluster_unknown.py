"""
Post-ingestion: cluster les nœuds Unknown du graphe Neo4j,
affiche les clusters par similarité sémantique, et propose une action
pour chaque cluster — sans écrire quoi que ce soit sans validation.

Usage:
    python scripts/cluster_unknown.py [--min-cluster-size N]
"""

import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")
REPORT_FILE = Path(__file__).parent.parent / "data" / "cluster_report.json"

EXISTING_TYPES = [
    "Personne", "Organisation", "Venture", "Projet",
    "Decision", "Technologie", "Probleme", "Solution", "Contrainte",
]


# ── Neo4j ─────────────────────────────────────────────────────────────────────

def load_unknown_nodes() -> list[dict]:
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    try:
        with driver.session() as session:
            result = session.run("""
                MATCH (n:Unknown)
                RETURN
                    n.uuid           AS uuid,
                    n.name           AS name,
                    n.summary        AS summary,
                    n.raw_text       AS raw_text,
                    n.suggested_type AS suggested_type,
                    n.occurrences    AS occurrences,
                    n.domaine        AS domaine
            """)
            return [dict(r) for r in result]
    finally:
        driver.close()


def _safe_label(name: str) -> str:
    """Validate label name — alphanumeric + underscore only."""
    clean = re.sub(r"[^A-Za-z0-9_]", "", name)
    if not clean or not clean[0].isalpha():
        raise ValueError(f"Nom de type invalide : '{name}' → '{clean}'")
    return clean


def apply_promotion(nodes: list[dict], target_type: str) -> None:
    from neo4j import GraphDatabase

    label = _safe_label(target_type)
    uuids = [n["uuid"] for n in nodes if n.get("uuid")]
    if not uuids:
        return

    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    try:
        with driver.session() as session:
            # Can't parameterise labels in Cypher — label is validated above
            session.run(
                f"""
                UNWIND $uuids AS uid
                MATCH (n:Unknown {{uuid: uid}})
                REMOVE n:Unknown
                SET n:{label}
                SET n.promoted_type = $label
                """,
                uuids=uuids,
                label=label,
            )
        print(f"   ✓ {len(uuids)} nœuds promus → :{label}")
    finally:
        driver.close()


# ── Clustering ────────────────────────────────────────────────────────────────

def build_corpus(nodes: list[dict]) -> list[str]:
    texts = []
    for n in nodes:
        parts = [
            n.get("name") or "",
            n.get("suggested_type") or "",
            n.get("raw_text") or "",
            n.get("summary") or "",
        ]
        texts.append(" ".join(p for p in parts if p))
    return texts


def cluster_nodes(nodes: list[dict], min_cluster_size: int) -> list[list[dict]]:
    try:
        from sklearn.cluster import DBSCAN
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        import numpy as np
    except ImportError:
        sys.exit("ERROR: scikit-learn requis — pip install scikit-learn")

    corpus = build_corpus(nodes)

    vectorizer = TfidfVectorizer(min_df=1, max_features=1000, analyzer="char_wb", ngram_range=(3, 5))
    X = vectorizer.fit_transform(corpus)

    sim = cosine_similarity(X)
    dist = np.clip(1 - sim, 0, 2)

    db = DBSCAN(eps=0.5, min_samples=min_cluster_size, metric="precomputed")
    labels = db.fit_predict(dist)

    clusters: dict[int, list[dict]] = {}
    for node, label in zip(nodes, labels):
        clusters.setdefault(label, []).append(node)

    # Noise label (-1) → one singleton cluster per node
    singletons = [
        [n] for n in clusters.pop(-1, [])
        if len([n]) >= 1  # always include singletons in display
    ]

    sorted_clusters = sorted(
        clusters.values(),
        key=len,
        reverse=True,
    )
    return sorted_clusters + singletons


# ── Display ───────────────────────────────────────────────────────────────────

def display_cluster(idx: int, members: list[dict]) -> None:
    types = [m.get("suggested_type") for m in members if m.get("suggested_type")]
    dominant = Counter(types).most_common(1)[0][0] if types else "?"
    domaines = [m.get("domaine") for m in members if m.get("domaine")]
    dom_label = Counter(domaines).most_common(1)[0][0] if domaines else "?"

    print(f"\n{'─'*65}")
    print(f"  Cluster {idx + 1}  ·  {len(members)} nœuds  ·  suggested_type : {dominant}  ·  domaine : {dom_label}")
    print(f"{'─'*65}")
    for m in members[:12]:
        name = (m.get("name") or "?")[:38]
        stype = (m.get("suggested_type") or "?")[:20]
        raw = (m.get("raw_text") or "")[:45].replace("\n", " ")
        print(f"  · {name:<38}  [{stype:<20}]  {raw}")
    if len(members) > 12:
        print(f"  … et {len(members) - 12} autres")


def prompt_action(idx: int, members: list[dict]) -> tuple[str, str]:
    dominant_types = [m.get("suggested_type") for m in members if m.get("suggested_type")]
    suggestion = Counter(dominant_types).most_common(1)[0][0] if dominant_types else ""

    print(f"\n  Existing types : {', '.join(EXISTING_TYPES)}")
    print("  Actions :")
    print("    [n] Nouveau type (promouvoir)")
    print("    [m] Merger dans un type existant")
    print("    [i] Ignorer")
    print("    [q] Quitter (sauvegarde le rapport)")

    raw = input(f"  → Choix [n/m/i/q] : ").strip().lower()

    if raw == "q":
        return "quit", ""
    if raw == "i":
        return "ignore", ""
    if raw in ("n", "m"):
        default = suggestion if raw == "n" else ""
        prompt = (
            f"  → Nom du {'nouveau type' if raw == 'n' else 'type existant'}"
            + (f" [{default}]" if default else "")
            + " : "
        )
        name = input(prompt).strip() or default
        if not name:
            print("  Nom vide — cluster ignoré.")
            return "ignore", ""
        return ("new_type" if raw == "n" else "merge"), name

    print("  Entrée non reconnue — cluster ignoré.")
    return "ignore", ""


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Cluster Unknown nodes and suggest type promotions")
    parser.add_argument(
        "--min-cluster-size",
        type=int,
        default=2,
        help="Taille minimale d'un cluster DBSCAN (défaut: 2)",
    )
    args = parser.parse_args()

    print("Connexion à Neo4j…")
    nodes = load_unknown_nodes()
    print(f"→ {len(nodes)} nœuds Unknown trouvés\n")

    if not nodes:
        print("Aucun nœud Unknown dans le graphe — rien à faire.")
        return

    print("Clustering (TF-IDF char n-gram + DBSCAN)…")
    clusters = cluster_nodes(nodes, min_cluster_size=args.min_cluster_size)
    multi = [c for c in clusters if len(c) > 1]
    singles = [c for c in clusters if len(c) == 1]
    print(f"→ {len(multi)} clusters ({sum(len(c) for c in multi)} nœuds) + {len(singles)} singletons\n")

    report: list[dict] = []
    actions_taken = 0

    # Process multi-node clusters first
    for idx, members in enumerate(multi):
        display_cluster(idx, members)
        action, type_name = prompt_action(idx, members)

        entry = {
            "cluster_idx": idx + 1,
            "size": len(members),
            "dominant_suggested_type": Counter(
                m.get("suggested_type") for m in members if m.get("suggested_type")
            ).most_common(1)[0][0] if any(m.get("suggested_type") for m in members) else None,
            "action": action,
            "promoted_to": type_name if action in ("new_type", "merge") else None,
            "node_names": [m.get("name") for m in members[:5]],
        }
        report.append(entry)

        if action == "quit":
            print("\nArrêt demandé.")
            break

        if action in ("new_type", "merge") and type_name:
            confirm = input(f"  Confirmer écriture en Neo4j ({len(members)} nœuds → :{type_name}) ? [o/N] : ").strip().lower()
            if confirm == "o":
                try:
                    apply_promotion(members, type_name)
                    actions_taken += len(members)
                except ValueError as e:
                    print(f"  ✗ {e} — opération annulée.")
                    entry["action"] = "error"
            else:
                print("  Annulé.")
                entry["action"] = "cancelled"

    # Summary of singletons (display only, no action prompted)
    if singles:
        print(f"\n{'─'*65}")
        print(f"  {len(singles)} singletons (non clusterisés) — affichage seul, aucune action")
        print(f"{'─'*65}")
        for s in singles[:20]:
            print(f"  · {(s[0].get('name') or '?'):<40}  [{s[0].get('suggested_type') or '?'}]")
        if len(singles) > 20:
            print(f"  … et {len(singles) - 20} autres")

    # Save report
    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text(json.dumps(report, indent=2, ensure_ascii=False))

    print(f"\n{'═'*65}")
    print(f"  Nœuds promus     : {actions_taken}")
    print(f"  Clusters traités : {len([r for r in report if r['action'] not in ('ignore', 'quit')])}")
    print(f"  Rapport          : {REPORT_FILE}")
    print(f"{'═'*65}")


if __name__ == "__main__":
    main()
