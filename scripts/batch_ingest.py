"""
Phase 2 — Polling et ingestion des résultats batch dans Neo4j.

Lit batch_state.json, vérifie le statut du batch, et si ended :
télécharge les résultats, parse le JSON extrait, écrit directement en Cypher.
Zéro appel LLM, zéro rate limit.

Usage:
    python scripts/batch_ingest.py           # poll + ingère si ended
    python scripts/batch_ingest.py --status  # affiche le statut seulement
    python scripts/batch_ingest.py --resume  # reprend depuis le checkpoint
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ── Paths / Config ────────────────────────────────────────────────────────────

ROOT             = Path(__file__).parent.parent
DATA_DIR         = ROOT / "data"
BATCH_STATE_FILE = DATA_DIR / "batch_state.json"
PROGRESS_FILE    = DATA_DIR / "batch_ingest_progress.json"

NEO4J_URI      = os.getenv("NEO4J_URI",      "bolt://localhost:7687")
NEO4J_USER     = os.getenv("NEO4J_USER",     "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

CHECKPOINT_EVERY = 50  # sauvegarder après N résultats traités

# Types valides — whitelist pour éviter injection Cypher via label
ALLOWED_TYPES = {
    "Personne", "Organisation", "Venture", "Projet", "Decision",
    "Technologie", "Probleme", "Solution", "Contrainte", "Unknown",
}

# Champs réservés — ne pas stocker comme propriétés Neo4j
_SKIP_FIELDS = {"type", "name"}


# ── Checkpoint ────────────────────────────────────────────────────────────────

def load_progress() -> tuple[set[str], dict]:
    if not PROGRESS_FILE.exists():
        return set(), {"ingested": 0, "errors": 0, "empty": 0, "skipped": 0}
    data = json.loads(PROGRESS_FILE.read_text())
    processed = set(data.get("processed_ids", []))
    stats = data.get("stats", {"ingested": 0, "errors": 0, "empty": 0, "skipped": 0})
    print(f"Checkpoint trouvé — {len(processed)} résultats déjà traités")
    return processed, stats


def save_progress(processed_ids: set[str], stats: dict) -> None:
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(json.dumps({
        "last_updated": datetime.now(tz=timezone.utc).isoformat(),
        "processed_ids": sorted(processed_ids),
        "stats": stats,
    }, indent=2, ensure_ascii=False))


# ── Parsing JSON extrait ───────────────────────────────────────────────────────

def parse_entities(text: str) -> list[dict]:
    """
    Parse le JSON retourné par le modèle.
    Robuste aux cas où le modèle entoure le JSON de backticks ou d'espaces.
    """
    text = text.strip()
    # Strip markdown fences si présentes
    if text.startswith("```"):
        lines = text.split("\n")
        # Chercher le début du JSON
        start = next((i for i, l in enumerate(lines) if l.strip().startswith("{")), 1)
        end   = next((i for i in range(len(lines)-1, 0, -1) if lines[i].strip() == "```"), len(lines))
        text  = "\n".join(lines[start:end]).strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON invalide : {e}") from e

    entities = data.get("entities", [])
    if not isinstance(entities, list):
        raise ValueError("Champ 'entities' absent ou non-liste")
    return entities


def validate_entity(entity: dict) -> tuple[bool, str]:
    """Retourne (ok, raison_rejet)."""
    etype = entity.get("type", "")
    name  = (entity.get("name") or "").strip()
    if etype not in ALLOWED_TYPES:
        return False, f"type invalide : '{etype}'"
    if not name:
        return False, "name vide"
    return True, ""


# ── Neo4j ingestion ───────────────────────────────────────────────────────────

def upsert_entity(session, entity: dict, conv_id: str) -> None:
    """
    MERGE sur (label, name) — ajoute les propriétés et trace la conversation source.
    Label = entity["type"], validé contre ALLOWED_TYPES avant appel.
    """
    label = entity["type"]   # déjà validé — alphanum uniquement
    name  = entity["name"].strip()
    props = {k: v for k, v in entity.items()
             if k not in _SKIP_FIELDS and v is not None and v != ""}

    # Les labels Neo4j ne peuvent pas être paramétrés — label validé par whitelist
    cypher = f"""
    MERGE (n:{label} {{name: $name}})
    ON CREATE SET
        n.uuid       = randomUUID(),
        n.created_at = datetime(),
        n.conversation_ids = [$conv_id]
    ON MATCH SET
        n.conversation_ids =
            CASE WHEN $conv_id IN coalesce(n.conversation_ids, [])
                 THEN n.conversation_ids
                 ELSE coalesce(n.conversation_ids, []) + [$conv_id]
            END
    SET n += $props
    SET n.source     = 'batch_openai'
    SET n.updated_at = datetime()
    """
    session.run(cypher, name=name, conv_id=conv_id, props=props)


def ingest_result(session, conv_id: str, text: str, stats: dict) -> None:
    """Parse et ingère un résultat batch pour une conversation."""
    try:
        entities = parse_entities(text)
    except ValueError as e:
        stats["errors"] += 1
        print(f"  ✗ [{conv_id[:8]}] parse error — {e}")
        return

    if not entities:
        stats["empty"] += 1
        print(f"  ∅ [{conv_id[:8]}] aucune entité extraite")
        return

    ok_count = 0
    for entity in entities:
        valid, reason = validate_entity(entity)
        if not valid:
            print(f"    ⚠  entité ignorée ({reason}) : {entity}")
            continue
        try:
            upsert_entity(session, entity, conv_id)
            ok_count += 1
        except Exception as e:
            print(f"    ✗ Neo4j error pour {entity.get('name')} : {e}")

    if ok_count:
        stats["ingested"] += 1
        print(f"  ✓ [{conv_id[:8]}] {ok_count} entités → Neo4j")
    else:
        stats["errors"] += 1
        print(f"  ✗ [{conv_id[:8]}] 0 entités valides sur {len(entities)} extraites")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Ingère les résultats d'un batch Anthropic dans Neo4j")
    parser.add_argument("--status", action="store_true",
                        help="Affiche le statut du batch sans ingérer")
    parser.add_argument("--resume", action="store_true",
                        help="Reprendre depuis le checkpoint (skip les IDs déjà traités)")
    args = parser.parse_args()

    # 1. Lire l'état du batch
    if not BATCH_STATE_FILE.exists():
        sys.exit(f"ERROR: {BATCH_STATE_FILE} introuvable — lance d'abord bootstrap_batch.py")

    state = json.loads(BATCH_STATE_FILE.read_text())
    batch_id = state["batch_id"]
    total_expected = state["conversation_count"]
    print(f"Batch ID     : {batch_id}")
    print(f"Soumis le    : {state['submitted_at'][:19].replace('T', ' ')} UTC")
    print(f"Conversations: {total_expected}")

    # 2. Vérifier le statut
    import anthropic
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    batch = client.messages.batches.retrieve(batch_id)
    counts = batch.request_counts

    print(f"\nStatut : {batch.processing_status}")
    print(f"  succeeded : {counts.succeeded}")
    print(f"  errored   : {counts.errored}")
    print(f"  canceled  : {counts.canceled}")
    print(f"  expired   : {counts.expired}")
    if batch.ended_at:
        print(f"  ended_at  : {batch.ended_at.strftime('%Y-%m-%d %H:%M')} UTC")

    if args.status:
        return

    if batch.processing_status != "ended":
        print(f"\nBatch pas encore terminé ({batch.processing_status}) — relance plus tard.")
        return

    # 3. Checkpoint
    processed_ids, stats = load_progress() if args.resume else (set(), {"ingested": 0, "errors": 0, "empty": 0, "skipped": 0})

    # 4. Connexion Neo4j
    from neo4j import GraphDatabase
    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))

    print(f"\nTéléchargement + ingestion des résultats…\n")
    result_count = 0

    try:
        with driver.session() as session:
            for item in client.messages.batches.results(batch_id):
                conv_id = item.custom_id
                result_count += 1

                if conv_id in processed_ids:
                    stats["skipped"] += 1
                    continue

                if item.result.type == "succeeded":
                    text = item.result.message.content[0].text
                    ingest_result(session, conv_id, text, stats)
                elif item.result.type == "errored":
                    stats["errors"] += 1
                    err = item.result.error
                    print(f"  ✗ [{conv_id[:8]}] API error — {err.type}: {getattr(err, 'message', '')}")
                else:
                    stats["errors"] += 1
                    print(f"  ✗ [{conv_id[:8]}] {item.result.type}")

                processed_ids.add(conv_id)

                if result_count % CHECKPOINT_EVERY == 0:
                    save_progress(processed_ids, stats)
                    print(f"  ── checkpoint {result_count}/{total_expected} — "
                          f"{stats['ingested']} ingérées, {stats['errors']} erreurs ──")

    finally:
        driver.close()
        save_progress(processed_ids, stats)

    print(f"\n{'═'*52}")
    print("Ingestion batch terminée")
    print(f"  ✓ Ingérées (≥1 entité) : {stats['ingested']}")
    print(f"  ∅ Vides (0 entité)     : {stats['empty']}")
    print(f"  ✗ Erreurs              : {stats['errors']}")
    print(f"  ↷ Déjà traitées        : {stats['skipped']}")
    print(f"  Checkpoint             : {PROGRESS_FILE}")
    print(f"{'═'*52}\n")


if __name__ == "__main__":
    main()
