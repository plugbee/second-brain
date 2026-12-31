"""
Second Brain MCP server — V2.

Transport modes:
  stdio (default) — Claude Desktop
    python -m second_brain.mcp_server

  Streamable HTTP — OpenAI Secure MCP Tunnel → ChatGPT
    python -m second_brain.mcp_server --http [--port 8000]
    MCP endpoint: http://127.0.0.1:<port>/mcp

pyoxigraph (local RDF) + instructor.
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

SB = "https://second-brain.plugbee.com/ontology#"

VALID_STATUSES = {
    # Decision
    "decided", "open", "abandoned", "reconsidered", "expired",
    # Project
    "in_progress", "done", "suspended", "planned", "cancelled",
    # Venture
    "active", "paused", "pivot",
    # Problem
    "resolved", "workaround",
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

@mcp.tool(description="Probe Second Brain V2 (pyoxigraph). Returns OK + node count.", structured_output=False)
def second_brain_v2_probe(message: str = "ping") -> str:
    try:
        n = _get_store().node_count()
        return f"SECOND_BRAIN_V2_OK — {message} | graph: {n} node(s)"
    except Exception as exc:
        return f"SECOND_BRAIN_V2_OK — {message} | store not initialised ({exc})"


# ── Tool 1 : get_context ───────────────────────────────────────────────────

@mcp.tool(description=(
    "Full-text search across the knowledge graph. "
    "Pass a short keyword (e.g. 'Acme', 'Plugbee', 'authentication'). "
    "Do not pass a full sentence. "
    "Optional date_after parameter: filter entities created after a given date (YYYY-MM-DD)."
), structured_output=False)
def get_context(topic: str, date_after: str | None = None) -> str:
    words = _tokenize(topic)
    store = _get_store()

    date_clause = ""
    if date_after:
        date_clause = f'FILTER(!BOUND(?createdAt) || STR(?createdAt) > "{date_after}")'

    sparql = f"""
        SELECT DISTINCT ?typeName ?name ?summary ?domain ?status ?uuid ?createdAt
            (GROUP_CONCAT(DISTINCT ?relatedName; SEPARATOR=", ") AS ?related)
        WHERE {{
            ?entity a ?type .
            ?type rdfs:subClassOf* sb:Entity .
            BIND(STRAFTER(STR(?type), "{SB}") AS ?typeName)
            ?entity sb:name ?name .
            OPTIONAL {{ ?entity sb:summary     ?summary }}
            OPTIONAL {{ ?entity sb:statement   ?stmt }}
            OPTIONAL {{ ?entity sb:description ?descr }}
            OPTIONAL {{ ?entity sb:domain      ?domain }}
            OPTIONAL {{ ?entity sb:status      ?status }}
            OPTIONAL {{ ?entity sb:uuid        ?uuid }}
            OPTIONAL {{ ?entity sb:createdAt   ?createdAt }}
            OPTIONAL {{
                {{ ?entity sb:linkedTo ?rel . }} UNION {{ ?rel sb:linkedTo ?entity . }}
                ?rel sb:name ?relatedName .
            }}
            BIND(CONCAT(
                COALESCE(STR(?name), ""), " ",
                COALESCE(STR(?summary), ""), " ",
                COALESCE(STR(?stmt), ""), " ",
                COALESCE(STR(?descr), "")
            ) AS ?searchText)
            {_search_filter(words)}
            {date_clause}
        }}
        GROUP BY ?typeName ?name ?summary ?domain ?status ?uuid ?createdAt
        ORDER BY DESC(?createdAt)
        LIMIT 20
    """

    rows = store.select(sparql)

    if not rows:
        return f"No entity found for '{topic}'."

    date_suffix = f" (after {date_after})" if date_after else ""
    lines = [f"# Context for '{topic}' — {len(rows)} entity/entities{date_suffix}\n"]
    for r in rows:
        lines.append(f"## [{r.get('typeName') or '?'}] {r.get('name') or '?'}")
        if r.get("domain"):
            lines.append(f"  domain   : {r['domain']}")
        if r.get("status"):
            lines.append(f"  status   : {r['status']}")
        if r.get("summary"):
            lines.append(f"  summary  : {r['summary'][:200]}")
        if r.get("related"):
            lines.append(f"  linked   : {r['related'][:100]}")
        if r.get("createdAt"):
            lines.append(f"  created  : {str(r['createdAt'])[:10]}")
        if r.get("uuid"):
            lines.append(f"  uuid     : {r['uuid']}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 2 : get_project_status ────────────────────────────────────────────

@mcp.tool(description=(
    "Current status of a project or venture by name (partial match). "
    "Uses ontological hierarchy: Venture and Project are both BusinessEntity."
), structured_output=False)
def get_project_status(name: str) -> str:
    store = _get_store()
    name_lc = _sanitize_word(name.lower())

    sparql = f"""
        SELECT DISTINCT ?typeName ?name ?status ?domain ?summary ?uuid
            (GROUP_CONCAT(DISTINCT ?decisionName; SEPARATOR=", ") AS ?decisions)
            (GROUP_CONCAT(DISTINCT ?techName; SEPARATOR=", ")     AS ?techs)
        WHERE {{
            ?entity a ?type .
            ?type rdfs:subClassOf* sb:BusinessEntity .
            BIND(STRAFTER(STR(?type), "{SB}") AS ?typeName)
            ?entity sb:name ?name .
            FILTER(CONTAINS(LCASE(STR(?name)), "{name_lc}"))
            OPTIONAL {{ ?entity sb:summary ?summary }}
            OPTIONAL {{ ?entity sb:domain  ?domain }}
            OPTIONAL {{ ?entity sb:status  ?status }}
            OPTIONAL {{ ?entity sb:uuid    ?uuid }}
            OPTIONAL {{
                ?decision a sb:Decision ;
                          sb:concerns ?entity ;
                          sb:name ?decisionName .
            }}
            OPTIONAL {{
                ?entity sb:uses ?tech .
                ?tech sb:name ?techName .
            }}
        }}
        GROUP BY ?typeName ?name ?status ?domain ?summary ?uuid
        ORDER BY ?name
        LIMIT 10
    """

    rows = store.select(sparql)

    if not rows:
        return f"No project or venture found for '{name}'."

    lines = [f"# Project/venture status — '{name}'\n"]
    for r in rows:
        lines.append(f"## [{r.get('typeName') or '?'}] {r.get('name') or '?'}")
        lines.append(f"  status   : {r.get('status') or '—'}")
        lines.append(f"  domain   : {r.get('domain') or '—'}")
        if r.get("summary"):
            lines.append(f"  summary  : {r['summary'][:200]}")
        if r.get("decisions"):
            lines.append(f"  decisions: {r['decisions'][:200]}")
        if r.get("techs"):
            lines.append(f"  techs    : {r['techs'][:100]}")
        lines.append(f"  uuid     : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 3 : get_open_decisions ────────────────────────────────────────────

@mcp.tool(description="List decisions with status 'open', filterable by domain.", structured_output=False)
def get_open_decisions(domain: str | None = None) -> str:
    store = _get_store()

    domain_clause = ""
    if domain:
        dom = _sanitize_word(domain)
        domain_clause = f'?entity sb:domain "{dom}" .'

    sparql = f"""
        SELECT ?name ?statement ?context ?domain ?uuid ?createdAt WHERE {{
            ?entity a sb:Decision ;
                    sb:status "open" ;
                    sb:name ?name .
            {domain_clause}
            OPTIONAL {{ ?entity sb:statement  ?statement }}
            OPTIONAL {{ ?entity sb:context    ?context }}
            OPTIONAL {{ ?entity sb:domain     ?domain }}
            OPTIONAL {{ ?entity sb:uuid       ?uuid }}
            OPTIONAL {{ ?entity sb:createdAt  ?createdAt }}
        }}
        ORDER BY ?createdAt
    """

    rows = store.select(sparql)

    if not rows:
        suffix = f" in domain '{domain}'" if domain else ""
        return f"No open decision found{suffix}."

    suffix = f" — domain: {domain}" if domain else ""
    lines = [f"# Open decisions ({len(rows)}){suffix}\n"]
    for r in rows:
        label = r.get("statement") or r.get("name") or "?"
        lines.append(f"• {label}")
        if r.get("domain"):
            lines.append(f"    domain   : {r['domain']}")
        if r.get("context"):
            lines.append(f"    context  : {r['context'][:150]}")
        if r.get("createdAt"):
            lines.append(f"    created  : {str(r['createdAt'])[:10]}")
        lines.append(f"    uuid     : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 4 : get_stale_decisions ───────────────────────────────────────────

@mcp.tool(description="Open decisions with no activity for N days — candidates for validation or expiration.", structured_output=False)
def get_stale_decisions(threshold_days: int = 180) -> str:
    store     = _get_store()
    threshold = (datetime.now(timezone.utc) - timedelta(days=threshold_days)).isoformat()

    sparql = f"""
        SELECT ?name ?statement ?context ?domain ?uuid ?createdAt WHERE {{
            ?entity a sb:Decision ;
                    sb:status "open" ;
                    sb:name ?name .
            OPTIONAL {{ ?entity sb:statement  ?statement }}
            OPTIONAL {{ ?entity sb:context    ?context }}
            OPTIONAL {{ ?entity sb:domain     ?domain }}
            OPTIONAL {{ ?entity sb:uuid       ?uuid }}
            OPTIONAL {{ ?entity sb:createdAt  ?createdAt }}
            FILTER(BOUND(?createdAt) && STR(?createdAt) < "{threshold}")
        }}
        ORDER BY ?createdAt
    """

    rows = store.select(sparql)

    if not rows:
        return f"No open decision inactive for more than {threshold_days} days."

    lines = [f"# Stale decisions — open for > {threshold_days}d ({len(rows)} found)\n"]
    for r in rows:
        label = r.get("statement") or r.get("name") or "?"
        lines.append(f"• {label}")
        if r.get("domain"):
            lines.append(f"    domain   : {r['domain']}")
        if r.get("context"):
            lines.append(f"    context  : {r['context'][:150]}")
        if r.get("createdAt"):
            lines.append(f"    created  : {str(r['createdAt'])[:10]}")
        lines.append(f"    uuid     : {r.get('uuid') or '—'}")
        lines.append("")

    return "\n".join(lines)


# ── Tool 5 : update_node_status ────────────────────────────────────────────

@mcp.tool(description="Update the status of a node identified by its uuid.", structured_output=False)
def update_node_status(node_id: str, new_status: str) -> str:
    if new_status not in VALID_STATUSES:
        allowed = ", ".join(sorted(VALID_STATUSES))
        return f"Invalid status '{new_status}'.\nAllowed values: {allowed}"

    store = _get_store()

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
        return f"No node found with uuid = '{node_id}'."

    entity_iri = rows[0].get("entity") or ""
    uuid_from_iri = entity_iri.rsplit("/", 1)[-1] if "/" in entity_iri else node_id

    success = store.update_entity(uuid_from_iri, {"status": new_status})
    if not success:
        return f"Update failed for uuid = '{node_id}'."

    r = rows[0]
    return (
        f"[{r.get('typeName') or '?'}] {r.get('name') or '?'}\n"
        f"  status updated → {new_status}"
    )


# ── Tool 6 : add_episode ───────────────────────────────────────────────────

@mcp.tool(description=(
    "Ingest a conversation summary into the knowledge graph. "
    "Only call after explicit user confirmation. "
    "Extracts entities and relationships via LLM + instructor (10-30s)."
), structured_output=False)
def add_episode(content: str, title: str | None = None) -> str:
    ep_title = title or f"Session {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}"
    result   = _get_ingestor().ingest(content, title=ep_title)

    lines = [f"Episode '{ep_title}' ingested into the graph."]
    lines.append(
        f"  {result['created']} entity/entities created · {result['merged']} merged"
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
