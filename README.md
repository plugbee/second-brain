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

Un proxy local transparent entre l'utilisateur et n'importe quel LLM.

```
Utilisateur → [Second Brain — local] → LLM (Claude, GPT, Gemini, ...)
```

À chaque échange, Second Brain :
1. **Enrichit** le prompt avec le contexte pertinent issu du graphe
2. **Met à jour** le graphe avec ce qui ressort de la conversation
3. **Pose ponctuellement** une question de validation si une ambiguïté est détectée

Le graphe devient une mémoire partagée entre tous les LLMs. Ce que tu décides avec Claude, GPT le sait aussi.

---

## Ce que contient le graphe

- Projets actifs et leur état courant
- Décisions prises et leur contexte
- Décisions ouvertes en suspens
- Hypothèses et croyances
- Évolution de la réflexion dans le temps
- Préférences et contraintes personnelles

---

## Principes clés

### 100% local
Le graphe ne quitte jamais la machine. Kuzu ou FalkorDB embarqué, zéro dépendance cloud pour la donnée.

### Agnostique au LLM
Fonctionne avec Claude, GPT, Gemini, Ollama ou n'importe quelle API compatible. Le LLM est une dépendance injectable derrière une interface simple.

### Co-construction humaine
Le graphe se met à jour par extraction LLM + validation conversationnelle. Rien ne s'écrit sans accord implicite ou explicite de l'utilisateur. Le LLM propose, l'humain valide.

### Assistant en arrière-plan
Observe, note, et pose ponctuellement une question chirurgicale pour valider sa compréhension — jamais intrusif, toujours pertinent.

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                    Second Brain                      │
│                                                     │
│  ┌─────────────┐    ┌──────────────┐               │
│  │  Proxy      │    │  Graphe      │               │
│  │  (intercept)│◄──►│  (Kuzu /     │               │
│  │             │    │  FalkorDB)   │               │
│  └──────┬──────┘    └──────────────┘               │
│         │                                           │
│  ┌──────▼──────┐    ┌──────────────┐               │
│  │  Extracteur │    │  Dashboard   │               │
│  │  LLM        │    │  (optionnel) │               │
│  │  (Haiku /   │    │              │               │
│  │  GPT-4o mini│    └──────────────┘               │
│  └─────────────┘                                   │
└─────────────────────────────────────────────────────┘
         │                          │
    ┌────▼────┐                ┌────▼────┐
    │  Claude │                │  GPT    │
    └─────────┘                └─────────┘
```

---

## Stack technique

| Composant | Technologie envisagée |
|---|---|
| Moteur graphe | [Graphiti](https://github.com/getzep/graphiti) (temporel, open-source) |
| Base de données graphe | Kuzu (embarqué) ou FalkorDB (Docker local) |
| LLM extracteur | Claude Haiku ou GPT-4o mini (structured output) |
| LLM local (option privacy) | Ollama + Mistral / Llama |
| Interface desktop | Tauri ou Electron |
| Bootstrap initial | Export GDPR OpenAI (`conversations.json`) |

---

## Séquence de validation (MVP)

**Étape 1 — Bootstrap**
Processer l'export OpenAI existant pour construire un premier graphe à partir de mois de conversations. Une seule passe avec le meilleur modèle disponible.

**Étape 2 — Validation humaine**
Vérifier que le graphe reflète fidèlement la réalité. La confirmation humaine comme premier test de qualité.

**Étape 3 — Proxy live**
Brancher le proxy en temps réel sur Claude et GPT. Enrichissement automatique à chaque nouvelle conversation.

**Étape 4 — Dashboard**
Greffer une interface de visualisation — snapshot de l'état des projets, décisions ouvertes, évolution dans le temps.

---

## Cible

**Primaire** : solopreneurs et dirigeants multi-projets avec un usage quotidien intensif de l'IA — qui jonglent entre plusieurs domaines de responsabilité (BizDev, produit, ops, finance) sans assistant humain, et qui perdent du contexte entre chaque session.

**Adjacents** : managers multi-projets, consultants en cabinet, tout profil qui maintient plusieurs contextes clients ou projets en parallèle.

---

## Statut

🌱 Exploration — en cours de réflexion et de prototypage.

---

## Références

- [Graphiti — Build Temporal Context Graphs for AI Agents](https://github.com/getzep/graphiti)
- [Zep: A Temporal Knowledge Graph Architecture for Agent Memory](https://arxiv.org/abs/2501.13956)
- [Mem0 — State of AI Agent Memory 2026](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
