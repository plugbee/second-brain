# Architecture

## Vue d'ensemble

Second Brain repose sur une architecture locale unique, exposée via deux points d'entrée selon le client IA utilisé.

```
Claude Desktop  ──── MCP stdio ───────────────────────────┐
                                                           ├──→  FastMCP server  ──→  Neo4j :7687
ChatGPT Desktop ── OpenAI Secure MCP Tunnel (tunnel_id) ──┘      (second_brain/
                                                                   mcp_server.py)
```

Un seul processus. Un seul graphe. Deux clients.

---

## Composants

### 1. Graphe local (Neo4j)

Le cœur du système. Stocke une représentation structurée et temporelle de l'utilisateur.

**Nœuds extraits :**

| Type | Description |
|---|---|
| `Personne` | Contacts, partenaires, clients nommés |
| `Organisation` | Entreprises, écoles, organismes |
| `Venture` | Ventures entrepreneuriales de l'utilisateur (Coding Park, Plugbee…) |
| `Projet` | Initiatives délimitées dans le temps |
| `Decision` | Décisions prises ou en suspens |
| `Technologie` | Outils, frameworks, services techniques |
| `Probleme` | Incidents, blocages, dysfonctionnements |
| `Solution` | Résolutions apportées à un problème |
| `Contrainte` | Règles ou limites durables (bootstrap only, max 2 ventures actives…) |
| `Unknown` | Fallback pour les entités significatives non couvertes |

**Technologie :** Neo4j (Docker local, port 7687).  
Le graphe ne quitte jamais la machine.

---

### 2. Moteur d'ingestion (Graphiti)

**[`scripts/bootstrap_openai.py`]** — ingestion réelle via Graphiti :

- Lit l'export OpenAI (ZIP de conversations)
- Passe chaque conversation à `graphiti.add_episode()` avec le type d'entités de l'ontologie
- Écrit nœuds et relations datés dans Neo4j
- LLM : `AnthropicClient` + `claude-haiku-4-5-20251001`
- Embedder : `FastEmbedEmbedder` (ONNX local, `paraphrase-multilingual-MiniLM-L12-v2`, 384 dim, 50 langues, zéro API)
- Reranker : `NoOpReranker` (désactivé — évite la dépendance OpenAI)
- Rate limiting : 60 s entre épisodes + retry 429 (3 tentatives, 30 s backoff)
- Checkpoint : reprend là où il s'est arrêté (`data/progress.json`)

**[`scripts/bootstrap_batch.py`] + [`scripts/batch_ingest.py`]** — voie batch (zéro rate limit) :

- Phase 1 : soumet toutes les conversations en un seul batch Anthropic Messages API
- Phase 2 : parse les résultats JSON → upsert Cypher direct dans Neo4j, zéro appel LLM supplémentaire
- Coût estimé : ~$0.015 pour 800 conversations (remise batch 50 %)

**[`scripts/fix_names.py`]** — post-traitement :
- Corrige les nœuds `Decision`/`Contrainte` dont `name` est vide → copie depuis `enonce`
- Corrige les nœuds `Probleme`/`Solution` → copie depuis `description`

---

### 3. Serveur MCP (FastMCP)

**[`second_brain/mcp_server.py`]** — un seul processus, deux transports :

```
Mode stdio          → Claude Desktop (lancé par Claude Desktop directement)
Mode streamable-http → OpenAI Secure MCP Tunnel → ChatGPT Desktop
                        endpoint : http://127.0.0.1:8000/mcp
```

**5 outils exposés :**

| Outil | Description |
|---|---|
| `get_context(topic)` | Recherche textuelle dans tous les nœuds du graphe — retourne entités, statuts, résumés et relations |
| `get_project_status(name)` | État courant d'un projet ou d'une venture (décisions liées, technos, dates) |
| `get_open_decisions(domain?)` | Liste des décisions au statut `ouverte`, filtrables par domaine |
| `get_stale_decisions(threshold_days=180)` | Décisions ouvertes sans activité depuis N jours — candidats à validation ou expiration |
| `update_node_status(node_id, new_status)` | Met à jour le statut d'un nœud via son `uuid` |
| `add_episode(content, title?)` | Ingère un résumé de conversation dans le graphe via Graphiti (30-60 s, sur confirmation utilisateur) |

**Statuts valides :** `prise`, `ouverte`, `abandonnée`, `reconsidérée`, `expirée` (décision) · `en cours`, `terminé`, `suspendu`, `planifié`, `annulé`, `expiré` (projet/venture) · `actif`, `pause`, `pivot` (venture) · `résolu`, `ouvert`, `contourné` (problème)

---

### 4. Point d'entrée Claude Desktop — MCP stdio

Claude Desktop supporte MCP nativement. Le serveur est déclaré dans la config Claude Desktop :

```json
{
  "mcpServers": {
    "second-brain": {
      "command": "/Users/amine/git/second-brain/.venv/bin/python",
      "args": ["-m", "second_brain.mcp_server"],
      "cwd": "/Users/amine/git/second-brain"
    }
  }
}
```

Config : `~/Library/Application Support/Claude/claude_desktop_config.json`

---

### 5. Point d'entrée ChatGPT Desktop — OpenAI Secure MCP Tunnel

ChatGPT ne peut pas appeler un serveur MCP local en stdio. La solution officielle d'OpenAI est le **Secure MCP Tunnel** : le client `tunnel-client` ouvre une connexion sortante vers le control plane OpenAI. ChatGPT accède au serveur via un `tunnel_id`, sans URL exposée.

```
ChatGPT Desktop
      ↓  (tunnel_id)
OpenAI control plane
      ↓  (long poll via tunnel-client)
tunnel-client  [local]
      ↓  HTTP POST /mcp
mcp_server.py --http  [localhost:8000]
      ↓
Neo4j :7687
```

Avantages vs Cloudflare quick tunnel :
- URL stable (pas de regénération à chaque restart)
- Aucune URL exposée côté ChatGPT — seulement un `tunnel_id` opaque
- Authentification via `CONTROL_PLANE_API_KEY` (pas de compte Cloudflare)
- Intégration native ChatGPT Desktop

**Configuration ChatGPT Desktop :** Paramètres → Connecteurs → Ajouter → Type : Tunnel → coller le `tunnel_id`

**Scripts :**
- `scripts/start_tunnel.sh` — démarrage manuel (MCP server + tunnel-client en foreground)
- `scripts/run_tunnel_daemon.sh` — wrapper launchd (charge `.env` → `exec tunnel-client run`)

**LaunchAgents (auto-start au login) :**
- `com.secondbrain.mcp.plist` — serveur MCP HTTP en arrière-plan
- `com.secondbrain.tunnel.plist` — tunnel-client en arrière-plan

---

### 6. Ontologie

**[`second_brain/ontology.py`]** + **[`config/domains.json`]**

Les 10 types d'entités sont des modèles Pydantic passés à `graphiti.add_episode(entity_types=...)`. Chaque type a :
- Un docstring d'instruction pour le LLM extracteur
- Des champs typés avec descriptions (Pydantic `Field`)
- Un champ `domaine` contraint à la liste `config/domains.json`

Domaines : `Strategy`, `Product`, `Sales`, `Marketing`, `Brand`, `Finance`, `Legal`, `Tech`, `Operations`, `People`, `Customer`, `Partnerships`, `Personal`

---

## Flux de données

### Lecture (session live)

```
Utilisateur ouvre une session ChatGPT ou Claude
        ↓
LLM appelle get_context(topic) ou get_project_status(name)
        ↓
mcp_server.py interroge Neo4j en Cypher
        ↓
Contexte structuré retourné au LLM
        ↓
LLM répond avec le contexte complet
```

### Écriture (bootstrap ou future mise à jour live)

```
Export OpenAI (ZIP) ou nouvelle conversation
        ↓
bootstrap_openai.py (Graphiti) ou bootstrap_batch.py (Batch API)
        ↓
Extraction LLM → JSON entités structurées
        ↓
Upsert Neo4j (MERGE sur name + label)
        ↓
Graphe mis à jour
```

---

## Stack technique

| Composant | Technologie | Version |
|---|---|---|
| Graphe | [Neo4j](https://neo4j.com) (Docker local, port 7687) | 5.x |
| Moteur graphe temporel | [Graphiti](https://github.com/getzep/graphiti) | 0.29.x |
| Serveur MCP | [FastMCP](https://github.com/jlowin/fastmcp) (`mcp` SDK) | 1.27.x |
| LLM extracteur | `AnthropicClient` + Claude Haiku | claude-haiku-4-5-20251001 |
| Embedder | `FastEmbedEmbedder` (ONNX local, MiniLM-L12) | fastembed 0.3+ |
| Reranker | `NoOpReranker` (désactivé) | — |
| Batch API | Anthropic Messages Batches API | anthropic 0.30+ |
| Transport stdio | MCP stdio natif | — |
| Transport HTTP | Streamable HTTP (`/mcp`) | — |
| Tunnel ChatGPT | [OpenAI Secure MCP Tunnel](https://platform.openai.com/settings/organization/tunnels) | tunnel-client |
| Runtime | Python 3.11 (venv `.venv/`) | — |

---

## Ce qui reste ouvert

- **Ingestion live** — le graphe est bootstrappé depuis l'historique. La mise à jour en continu (post-session) n'est pas encore implémentée.
- **Validation interactive** — l'outil `update_node_status` permet les mises à jour manuelles, mais il n'y a pas encore de boucle de validation automatique après conversation.
- **Gemini, DeepSeek et autres** — pas de support MCP natif à ce jour.
- **Dashboard** — visualisation locale de l'état du graphe (projets actifs, décisions ouvertes). Scope v2.
- **Cluster Unknown** — `scripts/cluster_unknown.py` pour retyper les nœuds `Unknown` après inspection. En cours.
