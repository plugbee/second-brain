[🇬🇧 English](README.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/second-brain-logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/second-brain-logo-light.svg">
  <img alt="Second Brain" src="docs/second-brain-logo-light.svg" height="60">
</picture>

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

![Architecture](docs/architecture.svg)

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

**100% local** — le graphe ne quitte jamais la machine. pyoxigraph stocke les triples RDF localement (format RocksDB, exportable en Turtle `.ttl`). Zéro Docker, zéro serveur.

**Agnostique au LLM** — fonctionne avec Claude Desktop et ChatGPT via MCP. L'extracteur est interchangeable : API Anthropic ou Ollama local.

**Raisonnement ontologique** — SPARQL 1.1 avec `rdfs:subClassOf*` : une requête sur `BusinessEntity` retourne automatiquement Venture, Project et Organisation. Impossible avec un graphe à labels plats.

**Portable** — format RDF standard W3C. Import/export Turtle. Pas de lock-in base de données.

---

## Architecture

![Architecture détaillée](docs/architecture-detail.svg)

Voir [ARCHITECTURE.fr.md](./ARCHITECTURE.fr.md) pour le détail complet des composants.

---

## Stack technique

| Composant | Technologie |
|---|---|
| Base de données graphe | [pyoxigraph](https://github.com/oxigraph/oxigraph) (embedded, `~/.second-brain/graph/`) |
| Ontologie | RDFS/OWL Turtle (`ontology.ttl`) — hiérarchie de classes, SPARQL 1.1 |
| Extracteur LLM | [instructor](https://github.com/instructor-ai/instructor) + Pydantic |
| LLM backend | Anthropic API (`claude-haiku-4-5-20251001`) ou Ollama (local) |
| Embedder / dedup | FastEmbed ONNX local (`paraphrase-multilingual-MiniLM-L12-v2`, 384 dim) |
| Serveur MCP | FastMCP (`mcp` SDK) — stdio + streamable-http |
| Tunnel ChatGPT | OpenAI Secure MCP Tunnel (`tunnel-client`) |

---

## Installation

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/plugbee/second-brain/main/install.sh)
```

Le script gère tout en 5 minutes : venv, dépendances, config Claude Desktop, tunnel ChatGPT, services launchd.

**Prérequis** : macOS · Python 3.11+ · Git

<details>
<summary>Installation manuelle</summary>

```bash
# 1. Clone
git clone https://github.com/plugbee/second-brain
cd second-brain

# 2. Environnement Python
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 3. Configuration
cp .env.example .env
# Remplir LLM_PROVIDER, ANTHROPIC_API_KEY (ou OLLAMA_BASE_URL), AGENT_NAME

# 4. Claude Desktop — ajouter dans claude_desktop_config.json :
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

## Outils MCP disponibles

| Outil | Paramètres | Description |
|---|---|---|
| `get_context` | `topic: str`, `date_after?: str` | Recherche textuelle dans tout le graphe |
| `get_project_status` | `name: str` | État d'un projet ou d'une venture (ontologie : Venture + Project = BusinessEntity) |
| `get_open_decisions` | `domain?: str` | Décisions ouvertes, filtrables par domaine |
| `get_stale_decisions` | `threshold_days=180` | Décisions inactives depuis N jours |
| `update_node_status` | `node_id: str, new_status: str` | Mise à jour de statut via uuid |
| `add_episode` | `content: str, title?: str` | Ingère un résumé de conversation dans le graphe |
| `second_brain_v2_probe` | `message?: str` | Test de présence + nombre de nœuds |

---

## Statut

V2 en production — stack pyoxigraph/instructor, zéro Docker.

Prochaine étape : scripts de bootstrap bulk (ré-ingestion de l'historique de conversations).

---

## Références

- [Oxigraph — base de données graphe RDF](https://github.com/oxigraph/oxigraph)
- [instructor — structured LLM outputs](https://github.com/instructor-ai/instructor)
- [Model Context Protocol — Spécification](https://spec.modelcontextprotocol.io)
- [OpenAI Secure MCP Tunnel](https://platform.openai.com/settings/organization/tunnels)

---

## Contribuer

Les rapports de bugs et les pull requests sont les bienvenus. Pour les changements importants, ouvrez d'abord une issue pour discuter de l'approche.

Une PR = une préoccupation. L'ontologie (`ontology.ttl`) est la source de vérité pour les types d'entités ; tout nouveau type doit y être ajouté.

---

## Licence

MIT © 2026 [Amine Lajmi / Plugbee](https://plugbee.com)
