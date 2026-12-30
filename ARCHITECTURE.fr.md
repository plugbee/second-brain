[🇬🇧 English](ARCHITECTURE.md)

<img src="docs/second-brain-icon.svg" alt="Second Brain" height="48">

# Architecture

## Vue d'ensemble

Second Brain repose sur une architecture locale unique, exposée via deux points d'entrée selon le client IA utilisé.

```
Claude Desktop  ──── MCP stdio ───────────────────────────┐
                                                           ├──→  FastMCP server  ──→  pyoxigraph (local)
ChatGPT         ── OpenAI Secure MCP Tunnel (tunnel_id) ──┘      (second_brain/      ~/.second-brain/graph/
                                                                   mcp_server.py)
```

Un seul processus. Un seul graphe. Deux clients.

---

## Composants

### 1. Graphe local (pyoxigraph)

Le cœur du système. Stocke une représentation structurée de l'utilisateur sous forme de triples RDF.

**Types de nœuds extraits :**

| Type | Classe parente | Description |
|---|---|---|
| `Person` | `Entity` | Contacts, partenaires, clients nommés |
| `Organisation` | `BusinessEntity` | Entreprises, écoles, organismes |
| `Venture` | `BusinessEntity` | Ventures entrepreneuriales de l'utilisateur |
| `Project` | `BusinessEntity` | Initiatives délimitées dans le temps |
| `Decision` | `KnowledgeEntity` | Décisions prises ou en suspens |
| `Technology` | `Entity` | Outils, frameworks, services techniques |
| `Problem` | `KnowledgeEntity` | Incidents, blocages, dysfonctionnements |
| `Solution` | `KnowledgeEntity` | Résolutions apportées à un problème |
| `Constraint` | `KnowledgeEntity` | Règles ou limites durables |
| `Unknown` | `Entity` | Fallback pour les entités significatives non couvertes |

**Hiérarchie ontologique** (définie dans `ontology.ttl`) :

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

Une requête SPARQL sur `BusinessEntity` via `rdfs:subClassOf*` retourne automatiquement Venture, Project et Organisation — c'est le raisonnement ontologique que Cypher ne peut pas faire nativement.

**Technologie :** [pyoxigraph](https://github.com/oxigraph/oxigraph) — moteur RDF Rust, `pip install pyoxigraph`, stockage RocksDB dans `~/.second-brain/graph/`. Portable : export Turtle (`.ttl`) standard W3C.

---

### 2. Extracteur d'entités (instructor + LLM)

**[`second_brain/ingestor.py`]** — extraction structurée depuis le texte :

- Reçoit un texte (résumé de conversation, épisode)
- Passe le texte au LLM via [instructor](https://github.com/instructor-ai/instructor) avec les classes Pydantic de `ontology.py` comme schéma de sortie
- Obtient une liste d'entités typées et validées
- Déduplique par similarité cosine (fastembed, seuil 0.92) avant d'écrire
- Écrit les triples RDF dans le store pyoxigraph

**LLM backend interchangeable** (`second_brain/llm_client.py`) :
- `LLM_PROVIDER=anthropic` → Anthropic API (`claude-haiku-4-5-20251001`)
- `LLM_PROVIDER=ollama` → Ollama local (`llama3.2` ou autre)

**Déduplication d'entités** (`second_brain/entity_dedup.py`) :
- Embedding des noms via FastEmbed ONNX (MiniLM-L12, 384 dim, 50 langues)
- Cache JSON dans `~/.second-brain/entity_embeddings.json`
- Cosine similarity ≥ 0.92 → fusion avec l'entité existante

---

### 3. Serveur MCP (FastMCP)

**[`second_brain/mcp_server.py`]** — un seul processus, deux transports :

```
Mode stdio           → Claude Desktop (lancé par Claude Desktop directement)
Mode streamable-http → OpenAI Secure MCP Tunnel → ChatGPT
                       endpoint : http://127.0.0.1:8000/mcp
```

**7 outils exposés :**

| Outil | Description |
|---|---|
| `get_context(topic, date_after?)` | Recherche SPARQL full-text dans tous les nœuds |
| `get_project_status(name)` | État d'un projet/venture — exploite `rdfs:subClassOf* BusinessEntity` |
| `get_open_decisions(domain?)` | Décisions `status=open`, filtrables par domaine |
| `get_stale_decisions(threshold_days=180)` | Décisions ouvertes depuis > N jours |
| `update_node_status(node_id, new_status)` | Mise à jour statut via uuid |
| `add_episode(content, title?)` | Ingestion via Ingestor (instructor + pyoxigraph) |
| `second_brain_v2_probe(message?)` | Test de présence + nombre de nœuds dans le graphe |

**Statuts valides :** `decided`, `open`, `abandoned`, `reconsidered`, `expired` (décision) · `in_progress`, `done`, `suspended`, `planned`, `cancelled` (projet) · `active`, `paused`, `pivot` (venture) · `resolved`, `workaround` (problème)

---

### 4. Point d'entrée Claude Desktop — MCP stdio

Claude Desktop supporte MCP nativement. Le serveur est déclaré dans la config Claude Desktop :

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

Config : `~/Library/Application Support/Claude/claude_desktop_config.json`

---

### 5. Point d'entrée ChatGPT — OpenAI Secure MCP Tunnel

ChatGPT ne peut pas appeler un serveur MCP local en stdio. La solution officielle d'OpenAI est le **Secure MCP Tunnel** : le client `tunnel-client` ouvre une connexion sortante vers le control plane OpenAI. ChatGPT accède au serveur via un `tunnel_id`, sans URL exposée.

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

**Configuration :** chatgpt.com → Plugins → Second Brain MCP → Enable

**LaunchAgents (auto-start au login) :**
- `com.secondbrain.mcp.plist` — serveur MCP HTTP en arrière-plan
- `com.secondbrain.tunnel.plist` — tunnel-client en arrière-plan

---

### 6. Ontologie

**[`ontology.ttl`]** + **[`second_brain/ontology.py`]** + **[`config/domains.json`]**

Deux couches complémentaires :

1. **`ontology.ttl`** (RDFS/OWL Turtle) — définit la hiérarchie de classes et les propriétés. Chargée au démarrage dans le store pyoxigraph. Permet les requêtes SPARQL avec property paths (`rdfs:subClassOf*`).

2. **`second_brain/ontology.py`** (Pydantic) — les mêmes 10 types sous forme de classes Pydantic avec champs et descriptions, utilisées par instructor pour l'extraction structurée.

Domaines : `Strategy`, `Product`, `Sales`, `Marketing`, `Brand`, `Finance`, `Legal`, `Tech`, `Operations`, `People`, `Customer`, `Partnerships`, `Personal`

---

## Flux de données

### Lecture (session live)

```
Utilisateur ouvre une session ChatGPT ou Claude
        ↓
LLM appelle get_context(topic) ou get_project_status(name)
        ↓
mcp_server.py interroge pyoxigraph en SPARQL
        ↓
Contexte structuré retourné au LLM
        ↓
LLM répond avec le contexte complet
```

### Écriture (via add_episode)

```
Fin de conversation — utilisateur confirme la mise à jour
        ↓
LLM appelle add_episode(content)
        ↓
Ingestor → LLM (instructor) → entités Pydantic structurées
        ↓
Déduplication cosine (fastembed) → fusion ou création
        ↓
Triples RDF → pyoxigraph store
        ↓
Graphe mis à jour — visible immédiatement de Claude et ChatGPT
```

---

## Stack technique

| Composant | Technologie | Version |
|---|---|---|
| Graphe | [pyoxigraph](https://github.com/oxigraph/oxigraph) (embedded, `~/.second-brain/`) | 0.3+ |
| Ontologie | RDFS/OWL Turtle (`ontology.ttl`) | SPARQL 1.1 |
| Extracteur | [instructor](https://github.com/instructor-ai/instructor) + Pydantic | 1.0+ |
| LLM (Anthropic) | Claude Haiku | claude-haiku-4-5-20251001 |
| LLM (Ollama) | llama3.2 (ou autre) | — |
| Embedder / dedup | FastEmbed ONNX (MiniLM-L12, 384 dim) | fastembed 0.3+ |
| Serveur MCP | [FastMCP](https://github.com/jlowin/fastmcp) (`mcp` SDK) | 1.27.x |
| Transport stdio | MCP stdio natif | — |
| Transport HTTP | Streamable HTTP (`/mcp`) | — |
| Tunnel ChatGPT | [OpenAI Secure MCP Tunnel](https://platform.openai.com/settings/organization/tunnels) | tunnel-client |
| Runtime | Python 3.11 (venv `.venv/`) | — |

---

## Ce qui reste ouvert

- **Bootstrap bulk** — ré-ingestion de l'historique de conversations (export GDPR OpenAI) via l'Ingestor V2. Scripts V1 (Graphiti) dépréciés.
- **Ingestion automatique** — déclenchement post-session sans confirmation manuelle.
- **sqlite-vec** — remplacement du cache JSON de déduplication par une recherche vectorielle SQL pour les graphes > 50k nœuds.
- **Dashboard** — visualisation locale de l'état du graphe.
- **Linux** — le script `install.sh` est macOS-only pour l'instant (launchd).
