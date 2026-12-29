"""
Serveur MCP local — Second Brain V2.

Modes de transport :
  stdio (défaut) — Claude Desktop
    python -m second_brain.mcp_server

  Streamable HTTP — OpenAI Secure MCP Tunnel → ChatGPT
    python -m second_brain.mcp_server --http [--port 8000]
    Endpoint MCP : http://127.0.0.1:<port>/mcp

Remplace Neo4j+Graphiti par pyoxigraph (RDF local) + instructor.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ── Config ─────────────────────────────────────────────────────────────────

AGENT_NAME        = os.getenv("AGENT_NAME", "Knowledge Graph")
AGENT_DESCRIPTION = os.getenv(
    "AGENT_DESCRIPTION",
    "Personal knowledge graph — entities, decisions, projects and constraints.",
)

SB = "https://second-brain.plugbee.io/ontology#"

VALID_STATUSES = {
    "prise", "ouverte", "abandonnée", "reconsidérée", "expirée",
    "en cours", "terminé", "suspendu", "planifié", "annulé", "expiré",
    "actif", "pause", "pivot",
    "résolu", "ouvert", "contourné",
}

# ── Lazy singletons ────────────────────────────────────────────────────────

_store    = None
_ingestor = None


def _get_store():
    global _store
    if _store is None:
        from second_brain.graph_store import GraphStore
        _store = GraphStore()
    return _store


def _get_ingestor():
    global _ingestor
    if _ingestor is None:
        from second_brain.ingestor import Ingestor
        _ingestor = Ingestor(store=_get_store())
    return _ingestor


# ── Helpers ────────────────────────────────────────────────────────────────

def _tokenize(topic: str) -> list[str]:
    tokens = [w.lower().strip("?!.,;:«»\"'()[]") for w in topic.split()]
    return [w for w in tokens if len(w) >= 3] or [topic.lower()]


def _sanitize_word(word: str) -> str:
    """Remove characters that could break a SPARQL string literal."""
    return re.sub(r'["\\\n\r]', "", word)


def _search_filter(words: list[str]) -> str:
    """Build a SPARQL FILTER clause for multi-word full-text search."""
    parts = []
    for w in words:
        sw = _sanitize_word(w)
        parts.append(
            f'CONTAINS(LCASE(?searchText), "{sw}")'
        )
    return "FILTER(" + " || ".join(parts) + ")"


# ── FastMCP server ─────────────────────────────────────────────────────────

mcp = FastMCP(
    "second-brain",
    instructions=f"{AGENT_NAME} — {AGENT_DESCRIPTION}",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


# ── Tool 0 : second_brain_v2_probe ─────────────────────────────────────────

@mcp.tool(description="Test de présence du Second Brain V2 (pyoxigraph). Retourne OK + nombre de nœuds.")
def second_brain_v2_probe(message: str = "ping") -> str:
    try:
        n = _get_store().node_count()
        return f"SECOND_BRAIN_V2_OK — {message} | graphe : {n} nœud(s)"
    except Exception as exc:
        return f"SECOND_BRAIN_V2_OK — {message} | store non initialisé ({exc})"


# ── Tool 1 : get_context ───────────────────────────────────────────────────

@mcp.tool(description=(
    "Recherche textuelle dans le graphe de connaissance. "
    "Passer un mot-clé court (ex : « Acme », « Neo4j », « authentication »). "
    "Ne pas passer une phrase complète. "
    "Paramètre optionnel date_after : filtrer les entités créées après cette date (YYYY-MM-DD)."
))
def get_context(topic: str, date_after: str | None = None) -> str:
    words = _tokenize(topic)
    store = _get_store()

    date_clause = ""
    if date_after:
        date_clause = f'FILTER(!BOUND(?createdAt) || STR(?createdAt) > "{date_after}")'

    sparql = f"""
        SELECT DISTINCT ?typeName ?name ?summary ?domaine ?statut ?uuid ?createdAt
            (GROUP_CONCAT(DISTINCT ?relatedName; SEPARATOR=", ") AS ?related)
        WHERE {{
            ?entity a ?type .
            ?type rdfs:subClassOf* sb:Entity .
            BIND(STRAFTER(STR(?type), "{SB}") AS ?typeName)
            ?entity sb:name ?name .
            OPTIONAL {{ ?entity sb:summary     ?summary }}
            OPTIONAL {{ ?entity sb:enonce      ?enonce }}
            OPTIONAL {{ ?entity sb:description ?descr }}
            OPTIONAL {{ ?entity sb:domaine     ?domaine }}
            OPTIONAL {{ ?entity sb:statut      ?statut }}
            OPTIONAL {{ ?entity sb:uuid        ?uuid }}
            OPTIONAL {{ ?entity sb:createdAt   ?createdAt }}
            OPTIONAL {{
                {{ ?entity sb:lieeA ?rel . }} UNION {{ ?rel sb:lieeA ?entity . }}
                ?rel sb:name ?relatedName .
            }}
            BIND(CONCAT(
                COALESCE(STR(?name), ""), " ",
                COALESCE(STR(?summary), ""), " ",
                COALESCE(STR(?enonce), ""), " ",
                COALESCE(STR(?descr), "")
            ) AS ?searchText)
            {_search_filter(words)}
            {date_clause}
        }}
        GROUP BY ?typeName ?name ?summary ?domaine ?statut ?uuid ?createdAt
        ORDER BY DESC(?createdAt)
        LIMIT 20
    """

    rows = store.select(sparql)

    if not rows:
        return f"Aucune entité trouvée pour « {topic} »."

    date_suffix = f" (après {date_after})" if date_after else ""
    lines = [f"# Contexte pour « {topic} » — {len(rows)} entité(s){date_suffix}\n"]
    for r in rows:
        lines.append(f"## [{r.get('typeName') or '?'}] {r.get('name') or '?'}")
        if r.get("domaine"):
            lines.append(f"  domaine    : {r['domaine']}")
        if r.get("statut"):
            lines.append(f"  statut     : {r['statut']}")
        if r.get("summary"):
            lines.append(f"  résumé     : {r['summary'][:200]}")
        if r.get("related"):
            lines.append(f"  lié à      : {r['related'][:100]}")
        if r.get("createdAt"):
            lines.append(f"  créé le    : {str(r['createdAt'])[:10]}")
        if r.get("uuid"):
            lines.append(f"  uuid       : {r['uuid']}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 2 : get_project_status ────────────────────────────────────────────

@mcp.tool(description=(
    "État courant d'un projet ou d'une venture par nom (recherche partielle). "
    "Utilise la hiérarchie ontologique : Venture et Projet sont tous deux des BusinessEntity."
))
def get_project_status(name: str) -> str:
    store = _get_store()
    name_lc = _sanitize_word(name.lower())

    sparql = f"""
        SELECT DISTINCT ?typeName ?name ?statut ?domaine ?summary ?uuid
            (GROUP_CONCAT(DISTINCT ?decisionName; SEPARATOR=", ") AS ?decisions)
            (GROUP_CONCAT(DISTINCT ?techName; SEPARATOR=", ")     AS ?technos)
        WHERE {{
            ?entity a ?type .
            ?type rdfs:subClassOf* sb:BusinessEntity .
            BIND(STRAFTER(STR(?type), "{SB}") AS ?typeName)
            ?entity sb:name ?name .
            FILTER(CONTAINS(LCASE(STR(?name)), "{name_lc}"))
            OPTIONAL {{ ?entity sb:summary ?summary }}
            OPTIONAL {{ ?entity sb:domaine ?domaine }}
            OPTIONAL {{ ?entity sb:statut  ?statut }}
            OPTIONAL {{ ?entity sb:uuid    ?uuid }}
            OPTIONAL {{
                ?decision a sb:Decision ;
                          sb:concerne ?entity ;
                          sb:name ?decisionName .
            }}
            OPTIONAL {{
                ?entity sb:utilise ?tech .
                ?tech sb:name ?techName .
            }}
        }}
        GROUP BY ?typeName ?name ?statut ?domaine ?summary ?uuid
        ORDER BY ?name
        LIMIT 10
    """

    rows = store.select(sparql)

    if not rows:
        return f"Aucun projet ou venture trouvé pour « {name} »."

    lines = [f"# Statut projets/ventures — « {name} »\n"]
    for r in rows:
        lines.append(f"## [{r.get('typeName') or '?'}] {r.get('name') or '?'}")
        lines.append(f"  statut     : {r.get('statut') or '—'}")
        lines.append(f"  domaine    : {r.get('domaine') or '—'}")
        if r.get("summary"):
            lines.append(f"  résumé     : {r['summary'][:200]}")
        if r.get("decisions"):
            lines.append(f"  décisions  : {r['decisions'][:200]}")
        if r.get("technos"):
            lines.append(f"  techs      : {r['technos'][:100]}")
        lines.append(f"  uuid       : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 3 : get_open_decisions ────────────────────────────────────────────

@mcp.tool(description="Liste les décisions avec statut 'ouverte', filtrables par domaine.")
def get_open_decisions(domain: str | None = None) -> str:
    store = _get_store()

    domain_clause = ""
    if domain:
        dom = _sanitize_word(domain)
        domain_clause = f'?entity sb:domaine "{dom}" .'

    sparql = f"""
        SELECT ?name ?enonce ?contexte ?domaine ?uuid ?createdAt WHERE {{
            ?entity a sb:Decision ;
                    sb:statut "ouverte" ;
                    sb:name ?name .
            {domain_clause}
            OPTIONAL {{ ?entity sb:enonce    ?enonce }}
            OPTIONAL {{ ?entity sb:contexte  ?contexte }}
            OPTIONAL {{ ?entity sb:domaine   ?domaine }}
            OPTIONAL {{ ?entity sb:uuid      ?uuid }}
            OPTIONAL {{ ?entity sb:createdAt ?createdAt }}
        }}
        ORDER BY ?createdAt
    """

    rows = store.select(sparql)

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
        if r.get("createdAt"):
            lines.append(f"    créée le : {str(r['createdAt'])[:10]}")
        lines.append(f"    uuid     : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 4 : get_stale_decisions ───────────────────────────────────────────

@mcp.tool(description="Décisions ouvertes sans activité depuis N jours — candidats à validation ou expiration.")
def get_stale_decisions(threshold_days: int = 180) -> str:
    store     = _get_store()
    threshold = (datetime.now(timezone.utc) - timedelta(days=threshold_days)).isoformat()

    sparql = f"""
        SELECT ?name ?enonce ?contexte ?domaine ?uuid ?createdAt WHERE {{
            ?entity a sb:Decision ;
                    sb:statut "ouverte" ;
                    sb:name ?name .
            OPTIONAL {{ ?entity sb:enonce    ?enonce }}
            OPTIONAL {{ ?entity sb:contexte  ?contexte }}
            OPTIONAL {{ ?entity sb:domaine   ?domaine }}
            OPTIONAL {{ ?entity sb:uuid      ?uuid }}
            OPTIONAL {{ ?entity sb:createdAt ?createdAt }}
            FILTER(BOUND(?createdAt) && STR(?createdAt) < "{threshold}")
        }}
        ORDER BY ?createdAt
    """

    rows = store.select(sparql)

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
        if r.get("createdAt"):
            lines.append(f"    créée le : {str(r['createdAt'])[:10]}")
        lines.append(f"    uuid     : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 5 : update_node_status ────────────────────────────────────────────

@mcp.tool(description="Met à jour le statut d'un nœud identifié par son uuid.")
def update_node_status(node_id: str, new_status: str) -> str:
    if new_status not in VALID_STATUSES:
        allowed = ", ".join(sorted(VALID_STATUSES))
        return f"Statut « {new_status} » invalide.\nValeurs autorisées : {allowed}"

    store = _get_store()

    # Find the entity by uuid property
    rows = store.select(f"""
        SELECT ?entity ?typeName ?name WHERE {{
            ?entity sb:uuid "{_sanitize_word(node_id)}" ;
                    a ?type ;
                    sb:name ?name .
            BIND(STRAFTER(STR(?type), "{SB}") AS ?typeName)
        }}
        LIMIT 1
    """)

    if not rows:
        return f"Aucun nœud trouvé avec uuid = « {node_id} »."

    # Extract the UUID from the entity IRI (sb:entity/{uuid})
    entity_iri = rows[0].get("entity") or ""
    uuid_from_iri = entity_iri.rsplit("/", 1)[-1] if "/" in entity_iri else node_id

    success = store.update_entity(uuid_from_iri, {"statut": new_status})
    if not success:
        return f"Mise à jour échouée pour uuid = « {node_id} »."

    r = rows[0]
    return (
        f"[{r.get('typeName') or '?'}] {r.get('name') or '?'}\n"
        f"  statut mis à jour → {new_status}"
    )


# ── Tool 6 : add_episode ───────────────────────────────────────────────────

@mcp.tool(description=(
    "Ingère un résumé de conversation dans le graphe de connaissance. "
    "À appeler uniquement après confirmation explicite de l'utilisateur. "
    "Extrait entités et relations via LLM + instructor (10-30 s)."
))
def add_episode(content: str, title: str | None = None) -> str:
    ep_title = title or f"Session {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}"
    result   = _get_ingestor().ingest(content, title=ep_title)

    lines = [f"Épisode « {ep_title} » ingéré dans le graphe."]
    lines.append(
        f"  {result['created']} entité(s) créée(s) · {result['merged']} fusionnée(s)"
    )
    for name in result["entities"][:20]:
        lines.append(f"  · {name}")
    return "\n".join(lines)


# ── Entrypoint ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Second Brain MCP server V2")
    parser.add_argument("--http", action="store_true",
                        help="Streamable HTTP (OpenAI Secure MCP Tunnel / ChatGPT)")
    parser.add_argument("--port", type=int, default=8000, metavar="N")
    args = parser.parse_args()

    if args.http:
        mcp.settings.port = args.port
        print(f"Second Brain MCP V2 → http://127.0.0.1:{args.port}/mcp")
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")
