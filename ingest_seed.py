"""
Ingest seed.json into Neo4j via Graphiti.

Prerequisites:
  - Neo4j running on bolt://localhost:7687 (docker run or Desktop)
  - ANTHROPIC_API_KEY set (used by Graphiti for entity extraction)
  - pip install graphiti-core anthropic

Usage:
  python ingest_seed.py
"""

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from graphiti_core import Graphiti
from graphiti_core.llm_client.anthropic_client import AnthropicClient
from graphiti_core.nodes import EpisodeType

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")
SEED_FILE = Path(__file__).parent / "data" / "seed.json"

# Reference time: treat seed as reflecting the state at creation date
SEED_DATE = datetime(2026, 6, 6, tzinfo=timezone.utc)


def build_episodes(seed: dict) -> list[dict]:
    """Convert seed.json sections into labelled text episodes."""
    episodes = []

    # --- Utilisateur ---
    u = seed["utilisateur"]
    episodes.append({
        "name": "profil_utilisateur",
        "body": (
            f"Profil de l'utilisateur : {u['nom']}, basé à {u['localisation']}. "
            f"Langues : {', '.join(u['langues'])}. "
            f"Profil : {u['profil']}. "
            f"Style : {u['style']}. "
            f"Contraintes fondamentales : {'; '.join(u['contraintes_fondamentales'])}. "
            f"Croyances : {'; '.join(u['croyances'])}."
        ),
        "description": "Profil, contraintes et croyances de l'utilisateur",
    })

    # --- Projets ---
    for projet in seed["projets"]:
        lines = [
            f"Projet : {projet['nom']} (id: {projet['id']}), statut: {projet['statut']}.",
            f"Description : {projet['description']}",
            f"Focus actuel : {projet['focus_actuel']}",
        ]

        for key, label in [
            ("décisions_prises", "Décisions prises"),
            ("décisions_ouvertes", "Décisions ouvertes"),
            ("hypothèses_actives", "Hypothèses actives"),
            ("projets_en_cours", "Projets en cours"),
            ("cibles", "Cibles"),
        ]:
            if items := projet.get(key):
                lines.append(f"{label} : {'; '.join(items)}.")

        if refs := projet.get("références_clients"):
            lines.append(f"Références clients : {', '.join(refs)}.")

        if clients := projet.get("clients_historiques"):
            lines.append(f"Clients historiques : {', '.join(clients)}.")

        if segments := projet.get("segments"):
            for seg_key, seg_val in segments.items():
                lines.append(f"Segment {seg_key} : {seg_val}.")

        episodes.append({
            "name": f"projet_{projet['id']}",
            "body": " ".join(lines),
            "description": f"État et décisions du projet {projet['nom']}",
        })

    # --- Focus actuel ---
    f = seed["focus_actuel"]
    episodes.append({
        "name": "focus_juin_2026",
        "body": (
            f"Focus de l'utilisateur pour {f['periode']} : "
            f"priorité 1 — {f['priorité_1']}. "
            f"Priorité 2 — {f['priorité_2']}. "
            f"État d'esprit : {f['temps_cerveau']}."
        ),
        "description": "Priorités et focus opérationnel de juin 2026",
    })

    # --- Décisions ouvertes transversales ---
    for d in seed["décisions_ouvertes_transversales"]:
        episodes.append({
            "name": f"decision_ouverte_{d['sujet'].lower().replace(' ', '_')[:40]}",
            "body": (
                f"Décision ouverte transversale — {d['sujet']} : "
                f"{d['question']} "
                f"Enjeu : {d.get('enjeu', 'non précisé')}. "
                f"Statut : {d['statut']}."
            ),
            "description": f"Décision ouverte : {d['sujet']}",
        })

    # --- Instructions agent ---
    inst = seed["instructions_agent"]
    episodes.append({
        "name": "instructions_agent",
        "body": (
            f"Instructions pour l'agent IA : "
            f"Ton : {inst['ton']}. "
            f"Style de réponse : {inst['style_réponse']}. "
            f"À éviter : {inst['ce_à_éviter']}. "
            f"À faire : {inst['ce_à_faire']}."
        ),
        "description": "Directives comportementales pour l'agent",
    })

    return episodes


async def main() -> None:
    seed = json.loads(SEED_FILE.read_text())

    llm_client = AnthropicClient(api_key=os.environ["ANTHROPIC_API_KEY"])

    graphiti = Graphiti(
        neo4j_uri=NEO4J_URI,
        neo4j_user=NEO4J_USER,
        neo4j_password=NEO4J_PASSWORD,
        llm_client=llm_client,
    )

    await graphiti.build_indices_and_constraints()
    print("✓ Index Neo4j prêt")

    episodes = build_episodes(seed)
    print(f"→ {len(episodes)} épisodes à ingérer")

    for ep in episodes:
        print(f"  ingesting: {ep['name']} …", end=" ", flush=True)
        await graphiti.add_episode(
            name=ep["name"],
            episode_body=ep["body"],
            source=EpisodeType.text,
            source_description=ep["description"],
            reference_time=SEED_DATE,
        )
        print("✓")

    print("\nIngestion terminée.")
    await graphiti.close()


if __name__ == "__main__":
    asyncio.run(main())
