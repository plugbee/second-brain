# Current status

⏺ La stack est complète.

  Ce qui tourne :
  - Neo4j, MCP HTTP, tunnel — auto-start launchd
  - Claude Desktop — stdio managé nativement
  - 6 outils MCP des deux côtés, system prompts symétriques

  Ce que le système fait maintenant :
  - Consulte le graphe en début de conversation quand c'est pertinent
  - Propose de mettre à jour après les conversations importantes (avec confirmation)
  - Challenge sur les décisions qui stagnent une fois par semaine
  - Toute mise à jour Claude est visible depuis ChatGPT et vice versa

  Prochaine étape naturelle si tu veux aller plus loin : Option C — ré-ingestion périodique des nouvelles conversations
  en batch pour alimenter le graphe en volume, sans dépendre des confirmations manuelles.

# Runbook — Second Brain

## URLs

| Service | URL |
|---|---|
| Neo4j Browser | http://localhost:7474 |
| MCP server (HTTP) | http://127.0.0.1:8000/mcp |
| tunnel-client health | http://127.0.0.1:8080/ui |

Credentials Neo4j : `neo4j / <NEO4J_PASSWORD dans .env>`

---

## Tests end-to-end

### 1. Infrastructure (terminal, sans ouvrir Claude ni ChatGPT)

```bash
# MCP server HTTP répond
curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/mcp
# → 406 (normal : le endpoint attend un POST JSON-RPC, pas un GET)

# tunnel-client est connecté au control plane OpenAI
curl -s http://127.0.0.1:8080/healthz
curl -s http://127.0.0.1:8080/readyz
# → "live" et "ready"

# Neo4j répond
curl -s http://localhost:7474 -o /dev/null -w "%{http_code}"
# → 200
```

---

### 2. Claude Desktop

Ouvrir une conversation et coller ce prompt :

```
Utilise l'outil get_context avec le topic "[nom d'une de tes ventures]"
et liste-moi les entités trouvées avec leur type et statut.
```

Résultat attendu : Claude appelle `get_context`, retourne plusieurs nœuds
(Venture, Projet, Décision…) liés au topic.

Second test — décisions ouvertes :

```
Utilise get_open_decisions et dis-moi combien de décisions
sont encore ouvertes et dans quels domaines.
```

Résultat attendu : liste des décisions au statut `ouverte` dans le graphe.

---

### 3. ChatGPT Desktop

Vérifier d'abord que le plugin est actif :
chatgpt.com → ton workspace → Plugins → Second Brain MCP → statut activé.

Même prompt que Claude :

```
Utilise l'outil get_context avec le topic "[nom d'une de tes ventures]"
et liste-moi les entités trouvées avec leur type et statut.
```

Résultat attendu : identique à Claude. Si le connecteur répond,
le tunnel fonctionne bout en bout.

Test spécifique projet :

```
Utilise get_project_status avec le nom "[nom d'un projet dans ton graphe]"
et dis-moi ce que tu trouves.
```

Résultat attendu : nœud `Projet` correspondant avec statut et décisions liées.

---

### Diagnostic si un test échoue

| Symptôme | Cause probable | Commande |
|---|---|---|
| `curl :8000` timeout | `mcp_server` KO | `launchctl kickstart -k gui/$(id -u)/com.secondbrain.mcp` |
| `/healthz` KO | `tunnel-client` KO | `launchctl kickstart -k gui/$(id -u)/com.secondbrain.tunnel` |
| Claude ne voit pas les outils | Config Claude Desktop absente | Vérifier `claude_desktop_config.json` |
| ChatGPT ne voit pas les outils | Plugin désactivé ou tunnel KO | chatgpt.com → Plugins → Second Brain MCP → Enable ; vérifier `/healthz` |
| Outils répondent "aucun résultat" | Neo4j vide ou KO | `docker ps --filter name=neo4j` |

---

## Vérifier que tout tourne

```bash
# Services launchd (doit afficher 2 PIDs numériques, exit 0)
launchctl list | grep secondbrain

# Neo4j
docker ps --filter name=neo4j --format "{{.Status}}"

# Claude Desktop → gère son propre process stdio, rien à vérifier
```

Résultat attendu :

```
47995   0   com.secondbrain.tunnel
24627   0   com.secondbrain.mcp
Up X hours
```

---

## Démarrer (si pas encore fait / après reboot)

Neo4j et les services launchd démarrent **automatiquement** au login.  
Si ce n'est pas le cas :

```bash
# Neo4j
docker start neo4j

# Services MCP + tunnel
launchctl load ~/Library/LaunchAgents/com.secondbrain.mcp.plist
launchctl load ~/Library/LaunchAgents/com.secondbrain.tunnel.plist
```

---

## Redémarrer un service

```bash
# MCP server
launchctl kickstart -k gui/$(id -u)/com.secondbrain.mcp

# tunnel-client
launchctl kickstart -k gui/$(id -u)/com.secondbrain.tunnel

# Neo4j
docker restart neo4j
```

---

## Stopper un service

```bash
launchctl unload ~/Library/LaunchAgents/com.secondbrain.mcp.plist
launchctl unload ~/Library/LaunchAgents/com.secondbrain.tunnel.plist
docker stop neo4j
```

---

## Logs

```bash
# MCP server
tail -f ~/.second-brain/logs/mcp_launchd_err.log

# tunnel-client
tail -f ~/.second-brain/logs/tunnel_launchd_err.log

# Tous les logs
ls ~/.second-brain/logs/
```

---

## Claude Desktop

Config MCP : `~/Library/Application Support/Claude/claude_desktop_config.json`  
Le process stdio est géré par Claude Desktop — pas besoin d'intervention.

**System prompt** — à coller dans Claude Desktop → Paramètres → Instructions personnalisées :

```
Tu as accès à mon graphe de connaissance personnel via les outils MCP second-brain.

En début de conversation sur un projet, décision, contact ou sujet passé :
- Appelle get_context() sur le sujet principal
- Si un projet est mentionné : get_project_status()
- Si une décision passée est pertinente : get_open_decisions()

Quand je signale qu'une décision est réglée, abandonnée ou annulée :
- Propose de mettre à jour via update_node_status()

En fin de conversation, si l'échange contient une décision, un projet ou une contrainte nouvelle :
- Propose : « Veux-tu que je mette à jour le graphe ? »
- Si oui : résume et appelle add_episode (30-60 s — prévenir avant)
- Ne jamais appeler add_episode sans confirmation

Une fois par semaine :
- Appelle get_stale_decisions(threshold_days=90) et interroge-moi sur la décision la plus ancienne non résolue

N'utilise les outils MCP que lorsqu'ils apportent un contexte utile — pas pour les conversations sans lien avec mes projets.

Rôle : bras droit stratégique qui connaît mes projets et me challenge sur ce qui stagne.

Ce graphe est partagé entre Claude et ChatGPT — toute mise à jour est immédiatement visible des deux côtés.
```

---

## ChatGPT

Plugin : **chatgpt.com** → ton workspace → Plugins → "Second Brain MCP" → Enable  
(L'ancien parcours ChatGPT Desktop → Paramètres → Connecteurs ne fonctionne plus.)

Tunnel ID : voir `~/.config/tunnel-client/second-brain.yaml` (`tunnel_id:`)  
Le tunnel doit afficher un PID dans `launchctl list | grep secondbrain`.

**Reconnexion si le plugin a disparu**

1. chatgpt.com → workspace → Plugins → `+` → Add custom MCP server → Tunnel
2. Saisir le `tunnel_id` (voir `~/.config/tunnel-client/second-brain.yaml`)
3. Installer et activer le plugin
4. Tester : *"Appelle second_brain_v2_probe avec message='test'"* → doit retourner `SECOND_BRAIN_V2_OK — test`

**System prompt** — à coller dans chatgpt.com → Paramètres → Personnalisation → Instructions personnalisées :

_(texte identique à Claude — même prompt des deux côtés)_

```
Tu as accès à mon graphe de connaissance personnel via les outils MCP second-brain.

En début de conversation sur un projet, décision, contact ou sujet passé :
- Appelle get_context() sur le sujet principal
- Si un projet est mentionné : get_project_status()
- Si une décision passée est pertinente : get_open_decisions()

Quand je signale qu'une décision est réglée, abandonnée ou annulée :
- Propose de mettre à jour via update_node_status()

En fin de conversation, si l'échange contient une décision, un projet ou une contrainte nouvelle :
- Propose : « Veux-tu que je mette à jour le graphe ? »
- Si oui : résume et appelle add_episode (30-60 s — prévenir avant)
- Ne jamais appeler add_episode sans confirmation

Une fois par semaine :
- Appelle get_stale_decisions(threshold_days=90) et interroge-moi sur la décision la plus ancienne non résolue

N'utilise les outils MCP que lorsqu'ils apportent un contexte utile — pas pour les conversations sans lien avec mes projets.

Rôle : bras droit stratégique qui connaît mes projets et me challenge sur ce qui stagne.

Ce graphe est partagé entre Claude et ChatGPT — toute mise à jour est immédiatement visible des deux côtés.
```

---

## Bootstrap (réingestion de l'historique)

```bash
cd /path/to/second-brain
source .venv/bin/activate

# Option rapide — Batch API (~$0.015 pour 800 conversations)
python scripts/bootstrap_batch.py --dry-run   # vérifier avant
python scripts/bootstrap_batch.py
# ... attendre 1-3h ...
python scripts/batch_ingest.py
python scripts/fix_names.py

# Option qualité — Graphiti (~60 s/conversation, lent)
python scripts/bootstrap_openai.py --delay 60

# Tout repartir de zéro
python scripts/bootstrap_batch.py --clean
```

---

## Fichiers clés

```
.env                          → clés API (ANTHROPIC, NEO4J, CONTROL_PLANE_API_KEY)
second_brain/mcp_server.py    → serveur MCP (7 outils)
second_brain/ontology.py      → types d'entités extraites
config/domains.json           → liste des domaines
scripts/bootstrap_*.py        → ingestion historique
~/.config/tunnel-client/      → profil tunnel-client
~/Library/LaunchAgents/       → plists launchd (mcp + tunnel)
```
