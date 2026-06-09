# Runbook — Second Brain

## URLs

| Service | URL |
|---|---|
| Neo4j Browser | http://localhost:7474 |
| MCP server (HTTP) | http://127.0.0.1:8000/mcp |
| tunnel-client health | http://127.0.0.1:8080/ui |

Credentials Neo4j : `neo4j / <NEO4J_PASSWORD dans .env>`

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

Config : `~/Library/Application Support/Claude/claude_desktop_config.json`  
Le process stdio est géré par Claude Desktop — pas besoin d'intervention.

---

## ChatGPT Desktop

Connecteur : Paramètres → Connecteurs → `second-brain`  
Tunnel ID : voir `~/.config/tunnel-client/second-brain.yaml` (`tunnel_id:`)  
Le tunnel doit afficher un PID dans `launchctl list | grep secondbrain`.

---

## Bootstrap (réingestion de l'historique)

```bash
cd /Users/amine/git/second-brain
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
second_brain/mcp_server.py    → serveur MCP (5 outils)
second_brain/ontology.py      → types d'entités extraites
config/domains.json           → liste des domaines
scripts/bootstrap_*.py        → ingestion historique
~/.config/tunnel-client/      → profil tunnel-client
~/Library/LaunchAgents/       → plists launchd (mcp + tunnel)
```
