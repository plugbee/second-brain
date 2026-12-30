[🇫🇷 Français](RUNBOOK.fr.md)

# Runbook — Second Brain

## URLs

| Service | URL |
|---|---|
| MCP server (HTTP) | http://127.0.0.1:8000/mcp |
| tunnel-client health | http://127.0.0.1:8080/ui |

---

## End-to-end tests

### 1. Infrastructure (terminal, without opening Claude or ChatGPT)

```bash
# MCP server HTTP responds
curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/mcp
# → 406 (normal: the endpoint expects a JSON-RPC POST, not a GET)

# tunnel-client is connected to the OpenAI control plane
curl -s http://127.0.0.1:8080/healthz
curl -s http://127.0.0.1:8080/readyz
# → "live" and "ready"
```

---

### 2. Claude Desktop

Open a conversation and paste this prompt:

```
Use the get_context tool with the topic "[name of one of your ventures]"
and list the entities found with their type and status.
```

Expected result: Claude calls `get_context`, returns several nodes
(Venture, Project, Decision…) related to the topic.

Second test — open decisions:

```
Use get_open_decisions and tell me how many decisions
are still open and in which domains.
```

Expected result: list of decisions with status `open` in the graph.

---

### 3. ChatGPT Desktop

First verify the plugin is active:
chatgpt.com → your workspace → Plugins → Second Brain MCP → status enabled.

Same prompt as Claude:

```
Use the get_context tool with the topic "[name of one of your ventures]"
and list the entities found with their type and status.
```

Expected result: identical to Claude. If the connector responds,
the tunnel works end-to-end.

Specific project test:

```
Use get_project_status with the name "[name of a project in your graph]"
and tell me what you find.
```

Expected result: matching `Project` node with status and linked decisions.

---

### Diagnosis if a test fails

| Symptom | Probable cause | Command |
|---|---|---|
| `curl :8000` timeout | `mcp_server` down | `launchctl kickstart -k gui/$(id -u)/com.secondbrain.mcp` |
| `/healthz` KO | `tunnel-client` down | `launchctl kickstart -k gui/$(id -u)/com.secondbrain.tunnel` |
| Claude doesn't see the tools | Claude Desktop config missing | Check `claude_desktop_config.json` |
| ChatGPT doesn't see the tools | Plugin disabled or tunnel down | chatgpt.com → Plugins → Second Brain MCP → Enable; check `/healthz` |
| Tools return "no results" | Graph empty or not initialised | Check `~/.second-brain/graph/` exists |

---

## Check everything is running

```bash
# launchd services (should show 2 numeric PIDs, exit 0)
launchctl list | grep secondbrain
```

Expected result:

```
47995   0   com.secondbrain.tunnel
24627   0   com.secondbrain.mcp
```

---

## Start services (after reboot or if not yet started)

launchd services start **automatically** at login.
If not:

```bash
launchctl load ~/Library/LaunchAgents/com.secondbrain.mcp.plist
launchctl load ~/Library/LaunchAgents/com.secondbrain.tunnel.plist
```

---

## Restart a service

```bash
# MCP server
launchctl kickstart -k gui/$(id -u)/com.secondbrain.mcp

# tunnel-client
launchctl kickstart -k gui/$(id -u)/com.secondbrain.tunnel
```

---

## Stop a service

```bash
launchctl unload ~/Library/LaunchAgents/com.secondbrain.mcp.plist
launchctl unload ~/Library/LaunchAgents/com.secondbrain.tunnel.plist
```

---

## Logs

```bash
# MCP server
tail -f ~/.second-brain/logs/mcp_launchd_err.log

# tunnel-client
tail -f ~/.second-brain/logs/tunnel_launchd_err.log

# All logs
ls ~/.second-brain/logs/
```

---

## Claude Desktop

MCP config: `~/Library/Application Support/Claude/claude_desktop_config.json`
The stdio process is managed by Claude Desktop — no intervention needed.

**System prompt** — paste in Claude Desktop → Settings → Custom instructions:

```
You have access to my personal knowledge graph via the second-brain MCP tools.

At the start of a conversation about a project, decision, contact, or past topic:
- Call get_context() on the main subject
- If a project is mentioned: get_project_status()
- If a past decision is relevant: get_open_decisions()

When I indicate a decision has been resolved, abandoned, or cancelled:
- Propose updating it via update_node_status()

At the end of a conversation, if the exchange contains a new decision, project, or constraint:
- Propose: "Do you want me to update the graph?"
- If yes: summarise and call add_episode (30-60s — warn before)
- Never call add_episode without confirmation

Once a week:
- Call get_stale_decisions(threshold_days=90) and ask me about the oldest unresolved decision

Only use the MCP tools when they add useful context — not for conversations unrelated to my projects.

Role: strategic right hand who knows my projects and challenges me on what stagnates.

This graph is shared between Claude and ChatGPT — any update is immediately visible from both sides.
```

---

## ChatGPT

Plugin: **chatgpt.com** → your workspace → Plugins → "Second Brain MCP" → Enable
(The old ChatGPT Desktop → Settings → Connectors path no longer works.)

Tunnel ID: see `~/.config/tunnel-client/second-brain.yaml` (`tunnel_id:`)
The tunnel must show a PID in `launchctl list | grep secondbrain`.

**Reconnect if the plugin has disappeared**

1. chatgpt.com → workspace → Plugins → `+` → Add custom MCP server → Tunnel
2. Enter the `tunnel_id` (see `~/.config/tunnel-client/second-brain.yaml`)
3. Install and activate the plugin
4. Test: *"Call second_brain_v2_probe with message='test'"* → should return `SECOND_BRAIN_V2_OK — test`

**System prompt** — paste in chatgpt.com → Settings → Personalisation → Custom instructions:

_(identical text to Claude — same prompt on both sides)_

```
You have access to my personal knowledge graph via the second-brain MCP tools.

At the start of a conversation about a project, decision, contact, or past topic:
- Call get_context() on the main subject
- If a project is mentioned: get_project_status()
- If a past decision is relevant: get_open_decisions()

When I indicate a decision has been resolved, abandoned, or cancelled:
- Propose updating it via update_node_status()

At the end of a conversation, if the exchange contains a new decision, project, or constraint:
- Propose: "Do you want me to update the graph?"
- If yes: summarise and call add_episode (30-60s — warn before)
- Never call add_episode without confirmation

Once a week:
- Call get_stale_decisions(threshold_days=90) and ask me about the oldest unresolved decision

Only use the MCP tools when they add useful context — not for conversations unrelated to my projects.

Role: strategic right hand who knows my projects and challenges me on what stagnates.

This graph is shared between Claude and ChatGPT — any update is immediately visible from both sides.
```

---

## Bootstrap (re-ingestion of history)

```bash
cd /path/to/second-brain
source .venv/bin/activate

# Check before running
python scripts/bootstrap_batch.py --dry-run
python scripts/bootstrap_batch.py
# ... wait 1-3h ...
python scripts/batch_ingest.py

# Start over from scratch
python scripts/bootstrap_batch.py --clean
```

---

## Key files

```
.env                          → API keys (ANTHROPIC, CONTROL_PLANE_API_KEY)
second_brain/mcp_server.py    → MCP server (7 tools)
second_brain/ontology.py      → extracted entity types
config/domains.json           → domain list
scripts/bootstrap_*.py        → history ingestion
~/.config/tunnel-client/      → tunnel-client profile
~/Library/LaunchAgents/       → launchd plists (mcp + tunnel)
~/.second-brain/graph/        → pyoxigraph RocksDB store
```
