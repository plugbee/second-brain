# Second Brain

> Une couche mémoire locale, agnostique et structurée qui s'intercale entre l'utilisateur et n'importe quel LLM — construisant en continu une représentation vivante de ses projets, décisions et raisonnements.

---

## Le problème

Les assistants IA d'aujourd'hui souffrent de plusieurs limitations structurelles pour un usage professionnel intensif :

- **Silos de conversations** — des dizaines de fils sur des sujets différents, sans lien entre eux
- **Contexte répété** — réexpliquer son contexte à chaque nouvelle session, avec chaque LLM
- **Mémoire plate** — les LLMs stockent des bullet points, pas une compréhension structurée
- **Lock-in plateforme** — Claude ne sait pas ce qu'on a décidé avec GPT, et vice versa

En pratique : un solopreneur ou dirigeant multi-projets peut passer des années à discuter avec des assistants IA sans qu'aucun d'eux développe un véritable modèle mental de ses projets, de ses décisions ou de l'évolution de sa réflexion.

---

## La solution

Un graphe de connaissance local, accessible depuis n'importe quel LLM via le protocole MCP.

```
Claude Desktop  ──── MCP stdio ───────────────────────────┐
                                                           ├──→  FastMCP :8000  ──→  Neo4j :7687
ChatGPT Desktop ── OpenAI Secure MCP Tunnel (tunnel_id) ──┘
```

Le graphe devient une mémoire partagée entre tous les LLMs. Ce que tu décides avec Claude, GPT le sait aussi.

---

## Ce que contient le graphe

- Ventures et projets actifs avec leur état courant
- Décisions prises et leur contexte
- Décisions ouvertes en suspens
- Contraintes durables (bootstrap only, max N ventures actives…)
- Problèmes rencontrés et solutions appliquées
- Technologies utilisées par projet
- Contacts, partenaires, organisations

---

## Principes clés

**100% local** — le graphe ne quitte jamais la machine. Neo4j tourne en Docker local. Zéro donnée en cloud.

**Agnostique au LLM** — fonctionne avec Claude Desktop et ChatGPT Desktop via MCP. Le même graphe, le même serveur.

**Embeddings locaux** — extraction vectorielle via ONNX (MiniLM-L12, 384 dim), zéro appel API pour les embeddings.

**Bootstrap depuis l'historique** — l'export GDPR OpenAI (800 conversations) construit le graphe initial en une passe batch.

---

## Architecture

```
Claude Desktop
      │  stdio
      ▼
second_brain/mcp_server.py           5 outils MCP
      │  Cypher
      ▼
Neo4j :7687  ◄──────────────────  scripts/bootstrap_openai.py
      ▲                                  ou bootstrap_batch.py + batch_ingest.py
      │  streamable-http /mcp
tunnel-client (OpenAI Secure MCP Tunnel)
      │  tunnel_id
      ▼
ChatGPT Desktop
```

Voir [ARCHITECTURE.md](./ARCHITECTURE.md) pour le détail complet des composants.

---

## Stack technique

| Composant | Technologie |
|---|---|
| Base de données graphe | [Neo4j](https://neo4j.com) (Docker local, port 7687) |
| Moteur graphe temporel | [Graphiti](https://github.com/getzep/graphiti) 0.29.x |
| Serveur MCP | FastMCP (`mcp` SDK) — stdio + streamable-http |
| LLM extracteur | Claude Haiku (`claude-haiku-4-5-20251001`) via Anthropic |
| Embedder | FastEmbed ONNX local (`paraphrase-multilingual-MiniLM-L12-v2`) |
| Bootstrap | Export GDPR OpenAI + Anthropic Batch API |
| Tunnel ChatGPT | OpenAI Secure MCP Tunnel (`tunnel-client`) |

---

## Installation

### Prérequis

- Python 3.11+
- Docker (pour Neo4j)
- Clé API Anthropic

### Setup

```bash
# 1. Clone et environnement Python
git clone https://github.com/aminelaj/second-brain
cd second-brain
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Variables d'environnement
cp .env.example .env
# Remplir ANTHROPIC_API_KEY, NEO4J_PASSWORD, et les clés tunnel

# 3. Neo4j en local
docker run -d \
  --name neo4j \
  -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/password \
  neo4j:5
```

### Bootstrap (ingestion de l'historique OpenAI)

```bash
# Option A — Graphiti (qualité maximale, ~60 s/conversation)
python scripts/bootstrap_openai.py --delay 60

# Option B — Batch API (rapide, ~$0.015 pour 800 conversations)
python scripts/bootstrap_batch.py          # soumet le batch
# ... attendre 1-3h ...
python scripts/batch_ingest.py             # ingère les résultats

# Post-traitement
python scripts/fix_names.py
```

### Claude Desktop

Ajouter dans `~/Library/Application Support/Claude/claude_desktop_config.json` :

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

### ChatGPT Desktop (OpenAI Secure MCP Tunnel)

**Setup (une seule fois)**

```bash
# 1. Télécharger tunnel-client
#    https://platform.openai.com/settings/organization/tunnels
cp ~/Downloads/tunnel-client /Users/amine/git/second-brain/
chmod +x /Users/amine/git/second-brain/tunnel-client

# 2. Créer un tunnel sur platform.openai.com → Settings → Tunnels
#    Ajouter dans .env :
echo "CONTROL_PLANE_API_KEY=sk-..." >> .env   # clé API du tunnel
echo "OPENAI_TUNNEL_ID=tunnel_xxx" >> .env    # optionnel, pour init

# 3. Initialiser le profil
source .env
./tunnel-client init \
  --sample sample_mcp_http \
  --profile second-brain \
  --tunnel-id "$OPENAI_TUNNEL_ID" \
  --mcp-server-url http://127.0.0.1:8000/mcp

# 4. Activer le démarrage automatique (une seule fois)
docker update --restart=always neo4j
launchctl load ~/Library/LaunchAgents/com.secondbrain.mcp.plist
launchctl load ~/Library/LaunchAgents/com.secondbrain.tunnel.plist

# 5. Dans ChatGPT Desktop → Paramètres → Connecteurs → Ajouter
#    Type : Tunnel · Tunnel ID : tunnel_xxx (pas d'URL)
```

Après ça : Neo4j, le serveur MCP HTTP et le tunnel démarrent automatiquement à chaque login. Aucune intervention manuelle.

**Vérification**

```bash
# Les deux services doivent afficher un PID (pas de tiret)
launchctl list | grep secondbrain
# 24627  0  com.secondbrain.mcp
# 18432  0  com.secondbrain.tunnel

# Neo4j
docker ps --filter name=neo4j --format "{{.Status}}"
# Up X hours

# Logs en cas de problème
tail -f ~/.second-brain/logs/mcp_launchd_err.log
tail -f ~/.second-brain/logs/tunnel_launchd_err.log
```

---

## Outils MCP disponibles

| Outil | Paramètres | Utilisation |
|---|---|---|
| `get_context` | `topic: str` | Recherche textuelle dans tout le graphe |
| `get_project_status` | `name: str` | État d'un projet ou d'une venture |
| `get_open_decisions` | `domain?: str` | Décisions ouvertes, filtrables par domaine |
| `get_stale_decisions` | `threshold_days=180` | Décisions inactives depuis N jours |
| `update_node_status` | `node_id: str, new_status: str` | Mise à jour de statut via uuid |
| `add_episode` | `content: str, title?: str` | Ingère un résumé de conversation dans le graphe (30-60 s) |

---

## Statut

En production — graphe bootstrappé depuis ~800 conversations OpenAI, utilisé quotidiennement avec Claude Desktop et ChatGPT Desktop.

Prochaine étape : ingestion live (mise à jour du graphe après chaque conversation).

---

## Références

- [Graphiti — Build Temporal Context Graphs for AI Agents](https://github.com/getzep/graphiti)
- [Zep: A Temporal Knowledge Graph Architecture for Agent Memory](https://arxiv.org/abs/2501.13956)
- [Model Context Protocol — Specification](https://spec.modelcontextprotocol.io)
- [OpenAI Secure MCP Tunnel](https://platform.openai.com/settings/organization/tunnels)
