# Architecture

## Vue d'ensemble

Second Brain repose sur une architecture locale unique, exposée via deux points d'entrée selon le client IA utilisé.

```
Claude Desktop  ──── MCP stdio ────┐
                                    ├──→  Serveur local :8000  ──→  Graphiti  ──→  Neo4j :7687
ChatGPT Desktop ── HTTPS tunnel ───┘
```

Un seul serveur. Un seul graphe. Deux clients.

---

## Composants

### 1. Graphe local (Neo4j)

Le cœur du système. Stocke une représentation structurée et temporelle de l'utilisateur :

- Projets actifs et leur état courant
- Décisions prises et leur contexte
- Décisions ouvertes en suspens
- Hypothèses et croyances
- Préférences et contraintes personnelles
- Évolution de la réflexion dans le temps

Technologie : **Neo4j** (Docker local, port 7687).  
Moteur graphe temporel : **Graphiti** (extraction LLM → entités et relations datées).

Le graphe ne quitte jamais la machine.

---

### 2. Serveur local

Un processus Python (FastAPI) qui tourne en arrière-plan sur `localhost:8000`.

Il expose :

| Outil | Description |
|---|---|
| `get_context(topic)` | Récupère le contexte pertinent du graphe pour un sujet donné |
| `get_project_status(name)` | État courant d'un projet spécifique |
| `get_open_decisions()` | Liste des décisions en suspens |
| `update_graph(content)` | Met à jour le graphe après une conversation |
| `validate_node(node_id)` | Déclenche une question de validation à l'utilisateur |

---

### 3. Point d'entrée Claude Desktop — MCP stdio

Claude Desktop supporte MCP nativement. Le serveur local est déclaré comme serveur MCP dans la config de Claude Desktop :

```json
{
  "mcpServers": {
    "second-brain": {
      "command": "python",
      "args": ["-m", "second_brain.server"],
      "cwd": "/path/to/second-brain"
    }
  }
}
```

Claude peut alors appeler les outils du graphe directement dans la conversation, sans friction.

---

### 4. Point d'entrée ChatGPT Desktop — HTTPS tunnel

ChatGPT ne supporte pas les serveurs MCP locaux en stdio. Il requiert un endpoint HTTPS distant.

Solution : un tunnel sécurisé (Cloudflare Tunnel ou ngrok) qui expose le serveur local sur une URL HTTPS stable.

```
ChatGPT → https://second-brain.example.com → tunnel → localhost:8000
```

Le graphe reste 100% local. Seul le point d'accès est distant.

Configuration dans ChatGPT Developer Mode :

```json
{
  "mcpServers": {
    "second-brain": {
      "url": "https://second-brain.example.com/mcp"
    }
  }
}
```

> ChatGPT MCP requiert Developer Mode (abonnements Plus, Pro, Team ou Enterprise).

---

### 5. LLM extracteur

Après chaque conversation, un LLM léger analyse l'échange et propose des mises à jour au graphe :

- Nouveaux faits, décisions, projets détectés
- Statuts modifiés
- Contradictions avec l'état existant

Le graphe ne se met jamais à jour sans validation — implicite (silence = accord après N secondes) ou explicite (question posée dans la prochaine session).

Modèle recommandé : **Claude Haiku** ou **GPT-4o mini** (structured output, coût minimal).  
Option privacy : **Ollama + Mistral** en local.

---

### 6. System prompt d'amorçage

MCP est un protocole pull — le LLM appelle les outils quand il en a besoin, pas automatiquement. Pour garantir que le contexte est consulté en début de chaque session, un system prompt est configuré sur chaque plateforme :

```
Tu as accès à un graphe de connaissance personnel via les outils second-brain.
En début de chaque conversation, consulte get_context() pour récupérer
le contexte pertinent avant de répondre. Si une décision ou un projet
est mentionné, vérifie son état dans le graphe.
```

---

## Flux de données

### Lecture (enrichissement)

```
Utilisateur ouvre une session
      ↓
LLM consulte get_context(topic)
      ↓
Serveur interroge le graphe Neo4j via Graphiti
      ↓
Contexte pertinent injecté dans la conversation
      ↓
LLM répond avec le contexte complet
```

### Écriture (mise à jour)

```
Conversation terminée
      ↓
LLM extracteur analyse l'échange
      ↓
Propose des mises à jour (JSON structuré)
      ↓
Validation utilisateur (explicite ou implicite)
      ↓
Graphe mis à jour
```

---

## Bootstrap initial

Avant la première utilisation, le graphe est initialisé depuis l'historique existant :

1. Export GDPR OpenAI (`conversations.json`) — mois ou années de contexte existant
2. Processing en une passe avec un LLM de qualité (Claude Sonnet ou GPT-4o)
3. Construction du graphe initial
4. Validation humaine — l'utilisateur confirme que le graphe reflète sa réalité

---

## Stack technique

| Composant | Technologie |
|---|---|
| Graphe | [Neo4j](https://neo4j.com) (Docker local, port 7687) |
| Moteur graphe temporel | [Graphiti](https://github.com/getzep/graphiti) |
| Serveur local | Python + FastAPI |
| MCP (Claude) | stdio natif |
| MCP (ChatGPT) | HTTPS via Cloudflare Tunnel |
| LLM extracteur | Claude Haiku / GPT-4o mini / Ollama |
| Bootstrap | Export OpenAI `conversations.json` |

---

## Ce qui reste ouvert

- **Gemini, DeepSeek et autres** — pas de support MCP natif à ce jour. À suivre selon l'évolution des plateformes.
- **Injection automatique** — le system prompt d'amorçage est manuel pour l'instant. Une évolution possible : hook post-démarrage de session automatique si les plateformes exposent ce mécanisme.
- **Interface de visualisation** — un dashboard local pour visualiser l'état du graphe, les projets actifs, les décisions ouvertes. En scope v2.