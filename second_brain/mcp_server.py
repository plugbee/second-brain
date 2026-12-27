"""
Serveur MCP local pour le Second Brain.

Modes de transport :
  stdio (défaut) — Claude Desktop
    python -m second_brain.mcp_server

  Streamable HTTP — OpenAI Secure MCP Tunnel → ChatGPT
    python -m second_brain.mcp_server --http [--port 8000]
    Endpoint MCP : http://127.0.0.1:<port>/mcp
"""

from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ── Config ────────────────────────────────────────────────────────────────────

NEO4J_URI      = os.getenv("NEO4J_URI",      "bolt://localhost:7687")
NEO4J_USER     = os.getenv("NEO4J_USER",     "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

AGENT_NAME        = os.getenv("AGENT_NAME", "Knowledge Graph")
AGENT_DESCRIPTION = os.getenv(
    "AGENT_DESCRIPTION",
    "Personal knowledge graph — entities, decisions, projects and constraints.",
)

# Labels internes Graphiti/batch — exclus des recherches générales
_INTERNAL_LABELS = {"Community", "Episodic", "EpisodicNode", "CommunityNode"}

VALID_STATUSES = {
    "prise", "ouverte", "abandonnée", "reconsidérée", "expirée",   # Decision
    "en cours", "terminé", "suspendu", "planifié", "annulé", "expiré",  # Projet/Venture
    "actif", "pause", "pivot",  # Venture
    "résolu", "ouvert", "contourné",  # Probleme
}

# ── Driver Neo4j (lazy, partagé) ──────────────────────────────────────────────

_driver = None


def _get_driver():
    global _driver
    if _driver is None:
        from neo4j import GraphDatabase
        _driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    return _driver


def _session():
    return _get_driver().session()


# ── FastMCP server ────────────────────────────────────────────────────────────

mcp = FastMCP(
    "second-brain",
    instructions=f"{AGENT_NAME} — {AGENT_DESCRIPTION}",
    # DNS rebinding protection désactivée : tunnel Cloudflare envoie un Host externe ;
    # la sécurité réseau est gérée par cloudflared (connexion sortante uniquement).
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)

# ── Tool 0 : second_brain_v2_probe ──────────────────────────────────────────────────────

@mcp.tool(description="Test de présence de la nouvelle version du Second Brain MCP.")
def second_brain_v2_probe(message: str = "ping") -> str:
    return f"SECOND_BRAIN_V2_OK — {message}"

# ── Tool 1 : get_context ──────────────────────────────────────────────────────

@mcp.tool(description=(
    "Recherche textuelle dans le graphe de connaissance — passer un mot-clé court (ex : « Acme », "
    "« Neo4j », « authentication »). Retourne les entités et relations dont le nom, résumé ou "
    "description contient ce terme. Ne pas passer une phrase complète. "
    "Paramètre optionnel date_after : filtrer les entités créées après cette date (format YYYY-MM-DD)."
    "VERSION MCP: 2 — supporte date_after."
))
def get_context(topic: str, date_after: str | None = None) -> str:
    # Split into tokens, strip punctuation, keep tokens >= 3 chars (filters stopwords/prepositions)
    tokens = [w.lower().strip("?!.,;:«»\"'()[]") for w in topic.split()]
    words = [w for w in tokens if len(w) >= 3] or [topic.lower()]

    date_filter = "AND n.created_at > datetime($date_after)" if date_after else ""

    with _session() as session:
        result = session.run(f"""
            MATCH (n)
            WHERE NOT any(l IN labels(n) WHERE l IN $internal)
              AND ANY(word IN $words WHERE (
                  toLower(coalesce(n.name, ''))        CONTAINS word
               OR toLower(coalesce(n.summary, ''))     CONTAINS word
               OR toLower(coalesce(n.enonce, ''))      CONTAINS word
               OR toLower(coalesce(n.description, '')) CONTAINS word
              ))
              {date_filter}
            WITH n, labels(n) AS lbls,
                 1.0 / (1 + duration.inDays(n.created_at, datetime()).days) AS recency_score
            OPTIONAL MATCH (n)-[r]-(related)
            WHERE NOT any(l IN labels(related) WHERE l IN $internal)
            RETURN
                [l IN lbls WHERE NOT l IN $internal][0] AS type,
                n.name          AS name,
                n.summary       AS summary,
                n.domaine       AS domaine,
                n.statut        AS statut,
                n.uuid          AS uuid,
                n.created_at    AS created_at,
                recency_score,
                collect(DISTINCT related.name)[..5] AS related_names
            ORDER BY recency_score DESC
            LIMIT 20
        """, words=words, internal=list(_INTERNAL_LABELS), date_after=date_after)

        rows = result.data()

    if not rows:
        return f"Aucune entité trouvée pour « {topic} »."

    date_suffix = f" (après {date_after})" if date_after else ""
    lines = [f"# Contexte pour « {topic} » — {len(rows)} entité(s){date_suffix}\n"]
    for r in rows:
        lines.append(f"## [{r['type']}] {r['name']}")
        if r.get("domaine"):
            lines.append(f"  domaine    : {r['domaine']}")
        if r.get("statut"):
            lines.append(f"  statut     : {r['statut']}")
        if r.get("summary"):
            lines.append(f"  résumé     : {r['summary'][:200]}")
        if r.get("related_names"):
            lines.append(f"  lié à      : {', '.join(r['related_names'])}")
        if r.get("created_at"):
            lines.append(f"  créé le    : {str(r['created_at'])[:10]}")
        if r.get("uuid"):
            lines.append(f"  uuid       : {r['uuid']}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 2 : get_project_status ───────────────────────────────────────────────

@mcp.tool(description="État courant d'un projet ou d'une venture par nom (recherche partielle).")
def get_project_status(name: str) -> str:
    with _session() as session:
        result = session.run("""
            MATCH (n)
            WHERE (n:Projet OR n:Venture)
              AND toLower(n.name) CONTAINS toLower($name)
            OPTIONAL MATCH (n)<-[:CONCERNE]-(d:Decision)
            OPTIONAL MATCH (n)-[:UTILISE]->(t:Technologie)
            RETURN
                labels(n)[0]        AS type,
                n.name              AS name,
                n.statut            AS statut,
                n.domaine           AS domaine,
                n.date_debut        AS date_debut,
                n.date_fin          AS date_fin,
                n.summary           AS summary,
                n.uuid              AS uuid,
                collect(DISTINCT d.name)[..10] AS decisions,
                collect(DISTINCT t.name)[..10] AS technos
            ORDER BY n.name
            LIMIT 10
        """, name=name)

        rows = result.data()

    if not rows:
        return f"Aucun projet ou venture trouvé pour « {name} »."

    lines = [f"# Statut projets/ventures — « {name} »\n"]
    for r in rows:
        lines.append(f"## [{r['type']}] {r['name']}")
        lines.append(f"  statut     : {r.get('statut') or '—'}")
        lines.append(f"  domaine    : {r.get('domaine') or '—'}")
        if r.get("date_debut") or r.get("date_fin"):
            lines.append(f"  période    : {r.get('date_debut') or '?'} → {r.get('date_fin') or 'en cours'}")
        if r.get("summary"):
            lines.append(f"  résumé     : {r['summary'][:200]}")
        if r.get("decisions"):
            lines.append(f"  décisions  : {', '.join(r['decisions'])}")
        if r.get("technos"):
            lines.append(f"  techs      : {', '.join(r['technos'])}")
        lines.append(f"  uuid       : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 3 : get_open_decisions ───────────────────────────────────────────────

@mcp.tool(description="Liste les décisions avec statut 'ouverte', filtrables par domaine.")
def get_open_decisions(domain: str | None = None) -> str:
    with _session() as session:
        result = session.run("""
            MATCH (n:Decision)
            WHERE n.statut = 'ouverte'
              AND ($domain IS NULL OR n.domaine = $domain)
            RETURN
                n.name      AS name,
                n.enonce    AS enonce,
                n.contexte  AS contexte,
                n.domaine   AS domaine,
                n.created_at AS created_at,
                n.uuid      AS uuid
            ORDER BY n.created_at
        """, domain=domain)

        rows = result.data()

    if not rows:
        suffix = f" dans le domaine « {domain} »" if domain else ""
        return f"Aucune décision ouverte{suffix}."

    suffix = f" — domaine : {domain}" if domain else ""
    lines = [f"# Décisions ouvertes ({len(rows)}){suffix}\n"]
    for r in rows:
        label = r.get("enonce") or r.get("name") or "?"
        lines.append(f"• {label}")
        if r.get("domaine"):
            lines.append(f"    domaine  : {r['domaine']}")
        if r.get("contexte"):
            lines.append(f"    contexte : {r['contexte'][:150]}")
        if r.get("created_at"):
            lines.append(f"    créée le : {str(r['created_at'])[:10]}")
        lines.append(f"    uuid     : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 4 : get_stale_decisions ──────────────────────────────────────────────

@mcp.tool(description="Décisions ouvertes sans activité depuis N jours — candidats à validation ou expiration.")
def get_stale_decisions(threshold_days: int = 180) -> str:
    with _session() as session:
        result = session.run("""
            MATCH (n:Decision)
            WHERE n.statut = 'ouverte'
              AND n.created_at < datetime() - duration({days: $days})
            RETURN
                n.name      AS name,
                n.enonce    AS enonce,
                n.contexte  AS contexte,
                n.domaine   AS domaine,
                n.created_at AS created_at,
                n.uuid      AS uuid
            ORDER BY n.created_at
        """, days=threshold_days)

        rows = result.data()

    if not rows:
        return f"Aucune décision ouverte sans activité depuis {threshold_days} jours."

    lines = [f"# Décisions périmées — ouvertes depuis > {threshold_days}j ({len(rows)} trouvées)\n"]
    for r in rows:
        label = r.get("enonce") or r.get("name") or "?"
        lines.append(f"• {label}")
        if r.get("domaine"):
            lines.append(f"    domaine  : {r['domaine']}")
        if r.get("contexte"):
            lines.append(f"    contexte : {r['contexte'][:150]}")
        if r.get("created_at"):
            lines.append(f"    créée le : {str(r['created_at'])[:10]}")
        lines.append(f"    uuid     : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 5 : update_node_status ───────────────────────────────────────────────

@mcp.tool(description="Met à jour le statut d'un nœud identifié par son uuid.")
def update_node_status(node_id: str, new_status: str) -> str:
    """
    Valide new_status contre les valeurs connues puis applique la mise à jour.
    node_id : valeur du champ uuid (visible dans les autres outils).
    """
    if new_status not in VALID_STATUSES:
        allowed = ", ".join(sorted(VALID_STATUSES))
        return f"Statut « {new_status} » invalide.\nValeurs autorisées : {allowed}"

    with _session() as session:
        result = session.run("""
            MATCH (n) WHERE n.uuid = $uuid
            SET n.statut     = $status
            SET n.updated_at = datetime()
            RETURN labels(n)[0] AS type, n.name AS name, n.statut AS statut
        """, uuid=node_id, status=new_status)

        row = result.single()

    if row is None:
        return f"Aucun nœud trouvé avec uuid = « {node_id} »."

    return (
        f"✓ [{row['type']}] {row['name']}\n"
        f"  statut mis à jour → {row['statut']}"
    )


# ── Tool 6 : add_episode ─────────────────────────────────────────────────────

# Instance Graphiti partagée — initialisée au premier appel (lourde : modèles ONNX + Neo4j)
_graphiti = None
_graphiti_lock = None


async def _get_graphiti():
    global _graphiti, _graphiti_lock
    import asyncio
    if _graphiti_lock is None:
        _graphiti_lock = asyncio.Lock()
    async with _graphiti_lock:
        if _graphiti is None:
            from graphiti_core import Graphiti
            from graphiti_core.llm_client.anthropic_client import AnthropicClient
            from graphiti_core.llm_client.config import LLMConfig
            from second_brain.fastembed_embedder import FastEmbedEmbedder, FastEmbedEmbedderConfig
            from second_brain.noop_reranker import NoOpReranker

            api_key = os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                raise RuntimeError("ANTHROPIC_API_KEY manquant dans l'environnement")

            _graphiti = Graphiti(
                uri=NEO4J_URI,
                user=NEO4J_USER,
                password=NEO4J_PASSWORD,
                llm_client=AnthropicClient(config=LLMConfig(
                    api_key=api_key,
                    model="claude-haiku-4-5-20251001",
                )),
                embedder=FastEmbedEmbedder(config=FastEmbedEmbedderConfig()),
                cross_encoder=NoOpReranker(),
            )
    return _graphiti


@mcp.tool(
    description=(
        "Ingère un résumé de conversation dans le graphe de connaissance. "
        "À appeler uniquement après confirmation explicite de l'utilisateur. "
        "Extrait entités et relations via Graphiti + Claude Haiku (30-60 s)."
    )
)
async def add_episode(content: str, title: str | None = None) -> str:
    """
    content : résumé structuré de la conversation (décisions, projets, contraintes, contacts).
    title   : titre court de l'épisode (optionnel — généré automatiquement si absent).
    """
    from datetime import datetime, timezone
    from graphiti_core.nodes import EpisodeType
    from second_brain.ontology import ENTITY_TYPES

    now = datetime.now(timezone.utc)
    ep_title = title or f"Session {now.strftime('%Y-%m-%d %H:%M')}"

    graphiti = await _get_graphiti()

    result = await graphiti.add_episode(
        name=ep_title,
        episode_body=content,
        source=EpisodeType.text,
        source_description="MCP live session",
        reference_time=now,
        entity_types=ENTITY_TYPES,
    )

    n_nodes = len(result.nodes)
    n_edges = len(result.edges)

    type_counts: dict[str, int] = {}
    for node in result.nodes:
        t = type(node).__name__
        type_counts[t] = type_counts.get(t, 0) + 1

    lines = [f"✓ Épisode « {ep_title} » ingéré dans le graphe."]
    lines.append(f"  {n_nodes} entité(s) extraite(s) · {n_edges} relation(s)")
    for label, count in sorted(type_counts.items(), key=lambda x: -x[1]):
        lines.append(f"  · {label}: {count}")
    return "\n".join(lines)


# ── Entrypoint ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Second Brain MCP server")
    parser.add_argument(
        "--http",
        action="store_true",
        help="Streamable HTTP sur localhost (pour OpenAI Secure MCP Tunnel / ChatGPT)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        metavar="N",
        help="Port HTTP (défaut: 8000, mode --http uniquement)",
    )
    args = parser.parse_args()

    if args.http:
        mcp.settings.port = args.port
        print(f"Second Brain MCP → streamable-http sur http://127.0.0.1:{args.port}/mcp")
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")
