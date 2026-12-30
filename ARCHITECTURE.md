[🇫🇷 Français](ARCHITECTURE.fr.md)

<img src="docs/second-brain-icon.svg" alt="Second Brain" height="48">

# Architecture

## Overview

Second Brain runs on a single local architecture, exposed via two entry points depending on the AI client used.

```
Claude Desktop  ──── MCP stdio ───────────────────────────┐
                                                           ├──→  FastMCP server  ──→  pyoxigraph (local)
ChatGPT         ── OpenAI Secure MCP Tunnel (tunnel_id) ──┘      (second_brain/      ~/.second-brain/graph/
                                                                   mcp_server.py)
```

One process. One graph. Two clients.

---

## Components

### 1. Local graph (pyoxigraph)

The core of the system. Stores a structured representation of the user as RDF triples.

**Extracted node types:**

| Type | Parent class | Description |
|---|---|---|
| `Person` | `Entity` | Named contacts, partners, clients |
| `Organisation` | `BusinessEntity` | Companies, schools, institutions |
| `Venture` | `BusinessEntity` | Entrepreneurial ventures owned by the user |
| `Project` | `BusinessEntity` | Time-bounded initiatives |
| `Decision` | `KnowledgeEntity` | Choices taken or still pending |
| `Technology` | `Entity` | Tools, frameworks, technical services |
| `Problem` | `KnowledgeEntity` | Incidents, blockers, dysfunctions |
| `Solution` | `KnowledgeEntity` | Resolutions applied to a problem |
| `Constraint` | `KnowledgeEntity` | Durable rules or limits |
| `Unknown` | `Entity` | Fallback for significant entities not covered |

**Ontological hierarchy** (defined in `ontology.ttl`):

```
Entity
├── BusinessEntity
│   ├── Venture
│   ├── Project
│   └── Organisation
├── KnowledgeEntity
│   ├── Decision
│   ├── Constraint
│   ├── Problem
│   └── Solution
├── Technology
├── Person
└── Unknown
```

A SPARQL query on `BusinessEntity` via `rdfs:subClassOf*` automatically returns Venture, Project and Organisation — this is the ontological reasoning that Cypher cannot do natively.

**Technology:** [pyoxigraph](https://github.com/oxigraph/oxigraph) — Rust RDF engine, `pip install pyoxigraph`, RocksDB storage at `~/.second-brain/graph/`. Portable: W3C standard Turtle (`.ttl`) export.

---

### 2. Entity extractor (instructor + LLM)

**[`second_brain/ingestor.py`]** — structured extraction from text:

- Receives a text (conversation summary, episode)
- Passes the text to the LLM via [instructor](https://github.com/instructor-ai/instructor) with Pydantic classes from `ontology.py` as the output schema
- Obtains a list of typed and validated entities
- Deduplicates by cosine similarity (fastembed, threshold 0.92) before writing
- Writes RDF triples to the pyoxigraph store

**Interchangeable LLM backend** (`second_brain/llm_client.py`):
- `LLM_PROVIDER=anthropic` → Anthropic API (`claude-haiku-4-5-20251001`)
- `LLM_PROVIDER=ollama` → local Ollama (`llama3.2` or other)

**Entity deduplication** (`second_brain/entity_dedup.py`):
- Name embedding via FastEmbed ONNX (MiniLM-L12, 384 dim, 50 languages)
- JSON cache at `~/.second-brain/entity_embeddings.json`
- Cosine similarity ≥ 0.92 → merge with existing entity

---

### 3. MCP server (FastMCP)

**[`second_brain/mcp_server.py`]** — one process, two transports:

```
stdio mode           → Claude Desktop (launched directly by Claude Desktop)
streamable-http mode → OpenAI Secure MCP Tunnel → ChatGPT
                       endpoint: http://127.0.0.1:8000/mcp
```

**7 exposed tools:**

| Tool | Description |
|---|---|
| `get_context(topic, date_after?)` | SPARQL full-text search across all nodes |
| `get_project_status(name)` | Status of a project/venture — uses `rdfs:subClassOf* BusinessEntity` |
| `get_open_decisions(domain?)` | Decisions with `status=open`, filterable by domain |
| `get_stale_decisions(threshold_days=180)` | Open decisions for more than N days |
| `update_node_status(node_id, new_status)` | Status update via uuid |
| `add_episode(content, title?)` | Ingestion via Ingestor (instructor + pyoxigraph) |
| `second_brain_v2_probe(message?)` | Presence test + node count in the graph |

**Valid statuses:** `decided`, `open`, `abandoned`, `reconsidered`, `expired` (decision) · `in_progress`, `done`, `suspended`, `planned`, `cancelled` (project) · `active`, `paused`, `pivot` (venture) · `resolved`, `workaround` (problem)

---

### 4. Claude Desktop entry point — MCP stdio

Claude Desktop supports MCP natively. The server is declared in the Claude Desktop config:

```json
{
  "mcpServers": {
    "second-brain": {
      "command": "/path/to/second-brain/.venv/bin/python",
      "args": ["-m", "second_brain.mcp_server"],
      "cwd": "/path/to/second-brain"
    }
  }
}
```

Config: `~/Library/Application Support/Claude/claude_desktop_config.json`

---

### 5. ChatGPT entry point — OpenAI Secure MCP Tunnel

ChatGPT cannot call a local MCP server over stdio. The official OpenAI solution is the **Secure MCP Tunnel**: the `tunnel-client` opens an outbound connection to the OpenAI control plane. ChatGPT accesses the server via a `tunnel_id`, with no exposed URL.

```
ChatGPT
      ↓  (tunnel_id)
OpenAI control plane
      ↓  (long poll via tunnel-client)
tunnel-client  [local]
      ↓  HTTP POST /mcp
mcp_server.py --http  [localhost:8000]
      ↓
pyoxigraph  [~/.second-brain/graph/]
```

**Configuration:** chatgpt.com → Plugins → Second Brain MCP → Enable

**LaunchAgents (auto-start at login):**
- `com.secondbrain.mcp.plist` — MCP HTTP server in background
- `com.secondbrain.tunnel.plist` — tunnel-client in background

---

### 6. Ontology

**[`ontology.ttl`]** + **[`second_brain/ontology.py`]** + **[`config/domains.json`]**

Two complementary layers:

1. **`ontology.ttl`** (RDFS/OWL Turtle) — defines the class hierarchy and properties. Loaded at startup into the pyoxigraph store. Enables SPARQL queries with property paths (`rdfs:subClassOf*`).

2. **`second_brain/ontology.py`** (Pydantic) — the same 10 types as Pydantic classes with fields and descriptions, used by instructor for structured extraction.

Domains: `Strategy`, `Product`, `Sales`, `Marketing`, `Brand`, `Finance`, `Legal`, `Tech`, `Operations`, `People`, `Customer`, `Partnerships`, `Personal`

---

## Data flow

### Read (live session)

```
User opens a ChatGPT or Claude session
        ↓
LLM calls get_context(topic) or get_project_status(name)
        ↓
mcp_server.py queries pyoxigraph via SPARQL
        ↓
Structured context returned to the LLM
        ↓
LLM replies with full context
```

### Write (via add_episode)

```
End of conversation — user confirms update
        ↓
LLM calls add_episode(content)
        ↓
Ingestor → LLM (instructor) → structured Pydantic entities
        ↓
Cosine deduplication (fastembed) → merge or create
        ↓
RDF triples → pyoxigraph store
        ↓
Graph updated — immediately visible from Claude and ChatGPT
```

---

## Tech stack

| Component | Technology | Version |
|---|---|---|
| Graph | [pyoxigraph](https://github.com/oxigraph/oxigraph) (embedded, `~/.second-brain/`) | 0.3+ |
| Ontology | RDFS/OWL Turtle (`ontology.ttl`) | SPARQL 1.1 |
| Extractor | [instructor](https://github.com/instructor-ai/instructor) + Pydantic | 1.0+ |
| LLM (Anthropic) | Claude Haiku | claude-haiku-4-5-20251001 |
| LLM (Ollama) | llama3.2 (or other) | — |
| Embedder / dedup | FastEmbed ONNX (MiniLM-L12, 384 dim) | fastembed 0.3+ |
| MCP server | [FastMCP](https://github.com/jlowin/fastmcp) (`mcp` SDK) | 1.27.x |
| stdio transport | Native MCP stdio | — |
| HTTP transport | Streamable HTTP (`/mcp`) | — |
| ChatGPT tunnel | [OpenAI Secure MCP Tunnel](https://platform.openai.com/settings/organization/tunnels) | tunnel-client |
| Runtime | Python 3.11 (venv `.venv/`) | — |

---

## Open items

- **Bulk bootstrap** — re-ingestion of conversation history (OpenAI GDPR export) via the V2 Ingestor. V1 scripts (Graphiti) deprecated.
- **Automatic ingestion** — post-session trigger without manual confirmation.
- **sqlite-vec** — replace the JSON deduplication cache with SQL vector search for graphs > 50k nodes.
- **Dashboard** — local graph state visualisation.
- **Linux** — `install.sh` is macOS-only for now (launchd).
