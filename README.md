[🇫🇷 Français](README.fr.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/second-brain-logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/second-brain-logo-light.svg">
  <img alt="Second Brain" src="docs/second-brain-logo-light.svg" height="60">
</picture>

# Second Brain

> A local, LLM-agnostic, structured memory layer that sits between the user and any AI assistant — continuously building a living representation of their projects, decisions, and thinking.

---

## The problem

Today's AI assistants have several structural limitations for intensive professional use:

- **Conversation silos** — dozens of threads on different topics, with no connection between them
- **Repeated context** — re-explaining your situation every new session, with every LLM
- **Flat memory** — LLMs store bullet points, not structured understanding
- **Platform lock-in** — Claude doesn't know what you decided with GPT, and vice versa

In practice: a solopreneur or multi-project founder can spend years talking with AI assistants without any of them building a genuine mental model of their projects, decisions, or the evolution of their thinking.

---

## The solution

A local knowledge graph, accessible from any LLM via the MCP protocol.

![Architecture](docs/architecture.svg)

The graph becomes a shared memory across all LLMs. What you decide with Claude, GPT knows too.

---

## What the graph contains

- Active ventures and projects with their current status
- Decisions made and their context
- Open decisions still pending
- Durable constraints (bootstrap only, max N active ventures…)
- Problems encountered and solutions applied
- Technologies used per project
- Contacts, partners, organisations

---

## Key principles

**100% local** — the graph never leaves the machine. pyoxigraph stores RDF triples locally (RocksDB format, exportable as Turtle `.ttl`). Zero Docker, zero server.

**LLM-agnostic** — works with Claude Desktop and ChatGPT via MCP. The extractor is interchangeable: Anthropic API or local Ollama.

**Ontological reasoning** — SPARQL 1.1 with `rdfs:subClassOf*`: a query on `BusinessEntity` automatically returns Venture, Project and Organisation. Impossible with a flat-label graph.

**Portable** — W3C standard RDF format. Turtle import/export. No database lock-in.

---

## Architecture

![Detailed architecture](docs/architecture-detail.svg)

See [ARCHITECTURE.md](./ARCHITECTURE.md) for the full component breakdown.

---

## Tech stack

| Component | Technology |
|---|---|
| Graph database | [pyoxigraph](https://github.com/oxigraph/oxigraph) (embedded, `~/.second-brain/graph/`) |
| Ontology | RDFS/OWL Turtle (`ontology.ttl`) — class hierarchy, SPARQL 1.1 |
| LLM extractor | [instructor](https://github.com/instructor-ai/instructor) + Pydantic |
| LLM backend | Anthropic API (`claude-haiku-4-5-20251001`) or Ollama (local) |
| Embedder / dedup | FastEmbed ONNX local (`paraphrase-multilingual-MiniLM-L12-v2`, 384 dim) |
| MCP server | FastMCP (`mcp` SDK) — stdio + streamable-http |
| ChatGPT tunnel | OpenAI Secure MCP Tunnel (`tunnel-client`) |

---

## Installation

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/plugbee/second-brain/main/install.sh)
```

The script handles everything in 5 minutes: venv, dependencies, Claude Desktop config, ChatGPT tunnel, launchd services.

**Prerequisites**: macOS · Python 3.11+ · Git

<details>
<summary>Manual installation</summary>

```bash
# 1. Clone
git clone https://github.com/plugbee/second-brain
cd second-brain

# 2. Python environment
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 3. Configuration
cp .env.example .env
# Fill in LLM_PROVIDER, ANTHROPIC_API_KEY (or OLLAMA_BASE_URL), AGENT_NAME

# 4. Claude Desktop — add to claude_desktop_config.json:
# {
#   "mcpServers": {
#     "second-brain": {
#       "command": "/path/to/second-brain/.venv/bin/python",
#       "args": ["-m", "second_brain.mcp_server"],
#       "cwd": "/path/to/second-brain"
#     }
#   }
# }
```

</details>

---

## Available MCP tools

| Tool | Parameters | Description |
|---|---|---|
| `get_context` | `topic: str`, `date_after?: str` | Full-text search across the entire graph |
| `get_project_status` | `name: str` | Status of a project or venture (ontology: Venture + Project = BusinessEntity) |
| `get_open_decisions` | `domain?: str` | Open decisions, filterable by domain |
| `get_stale_decisions` | `threshold_days=180` | Decisions inactive for N days |
| `update_node_status` | `node_id: str, new_status: str` | Status update via uuid |
| `add_episode` | `content: str, title?: str` | Ingest a conversation summary into the graph |
| `second_brain_v2_probe` | `message?: str` | Presence test + node count |

---

## Status

V2 in production — pyoxigraph/instructor stack, zero Docker.

Next step: bulk bootstrap scripts (re-ingestion of conversation history).

---

## References

- [Oxigraph — RDF graph database](https://github.com/oxigraph/oxigraph)
- [instructor — structured LLM outputs](https://github.com/instructor-ai/instructor)
- [Model Context Protocol — Specification](https://spec.modelcontextprotocol.io)
- [OpenAI Secure MCP Tunnel](https://platform.openai.com/settings/organization/tunnels)

---

## Contributing

Bug reports and pull requests are welcome. For major changes, open an issue first to discuss the approach.

Please keep PRs focused — one concern per PR. The ontology (`ontology.ttl`) is the source of truth for entity types; any new type needs a corresponding entry there.

---

## License

MIT © 2026 [Amine Lajmi / Plugbee](https://plugbee.com)
