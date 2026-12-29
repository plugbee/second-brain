#!/usr/bin/env bash
# Second Brain — installer
#
# Remote (one-liner):
#   bash <(curl -fsSL https://raw.githubusercontent.com/plugbee/second-brain/main/install.sh)
#
# Local (from cloned repo):
#   bash install.sh

set -euo pipefail

# ── Colors & helpers ───────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; CYAN='\033[0;36m'; BOLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

h1()    { echo; echo -e "${BOLD}${BLUE}── $* ──────────────────────────────────────${NC}"; echo; }
info()  { echo -e "  ${CYAN}→${NC} $*"; }
ok()    { echo -e "  ${GREEN}✓${NC} $*"; }
warn()  { echo -e "  ${YELLOW}⚠${NC} $*"; }
die()   { echo -e "\n  ${RED}✗ $*${NC}\n" >&2; exit 1; }
ask()   { echo -e "  ${YELLOW}?${NC} $*"; }

# ── 1. Self-bootstrap ──────────────────────────────────────────────────────
# When piped via curl, BASH_SOURCE[0] is a /dev/fd path — not a repo directory.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-}")" 2>/dev/null && pwd || echo "")"
REPO_URL="https://github.com/plugbee/second-brain"

if [[ ! -f "$SCRIPT_DIR/second_brain/mcp_server.py" ]]; then
    echo -e "${CYAN}→${NC} Cloning second-brain..."
    DEFAULT_DIR="$HOME/second-brain"
    if [[ -d "$DEFAULT_DIR/.git" ]]; then
        info "Repo already at $DEFAULT_DIR — pulling latest..."
        git -C "$DEFAULT_DIR" pull --quiet
    else
        git clone --depth 1 "$REPO_URL" "$DEFAULT_DIR"
    fi
    exec bash "$DEFAULT_DIR/install.sh" "$@"
fi

REPO_DIR="$SCRIPT_DIR"
cd "$REPO_DIR"

# ── 2. macOS guard ─────────────────────────────────────────────────────────
[[ "$(uname -s)" == "Darwin" ]] || die "This installer is macOS-only. Linux support coming soon."

# ── 3. Banner ──────────────────────────────────────────────────────────────
clear
echo
echo -e "${BOLD}╔══════════════════════════════════════════════╗${NC}"
echo -e "${BOLD}║${NC}       ${BOLD}Second Brain${NC} — Personal AI Memory       ${BOLD}║${NC}"
echo -e "${BOLD}║${NC}         Local knowledge graph via MCP        ${BOLD}║${NC}"
echo -e "${BOLD}╚══════════════════════════════════════════════╝${NC}"

# ── 4. Python 3.11+ ────────────────────────────────────────────────────────
h1 "System check"

PYTHON=""
for cmd in python3.13 python3.12 python3.11 python3; do
    if command -v "$cmd" &>/dev/null; then
        if "$cmd" -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" 2>/dev/null; then
            PYTHON="$cmd"
            ok "$("$cmd" --version 2>&1)"
            break
        fi
    fi
done
[[ -z "$PYTHON" ]] && die "Python 3.11+ required — install from https://www.python.org/downloads/"

# ── 5. Existing install detection ─────────────────────────────────────────
INSTALL_DIR="$HOME/.second-brain"
GRAPH_DIR="$INSTALL_DIR/graph"
LOGS_DIR="$INSTALL_DIR/logs"

RESET_GRAPH=false
if [[ -d "$GRAPH_DIR" ]]; then
    warn "Existing graph found at $GRAPH_DIR"
    echo
    ask "What do you want to do?"
    echo "    1) Keep existing data  (upgrade)"
    echo "    2) Start fresh         (delete graph)"
    echo
    read -rp "    Choice [1]: " _choice
    if [[ "${_choice:-1}" == "2" ]]; then
        RESET_GRAPH=true
        warn "Graph will be reset after install."
    else
        ok "Existing graph preserved."
    fi
fi

# ── 6. AI client selection ─────────────────────────────────────────────────
h1 "AI clients"

ask "Which AI assistants do you use?"
echo "    1) Claude Desktop only"
echo "    2) ChatGPT only"
echo "    3) Both  (recommended)"
echo
read -rp "    Choice [3]: " _client
_client="${_client:-3}"

SETUP_CLAUDE=false; SETUP_CHATGPT=false
case "$_client" in
    1) SETUP_CLAUDE=true ;;
    2) SETUP_CHATGPT=true ;;
    *) SETUP_CLAUDE=true; SETUP_CHATGPT=true ;;
esac

# ── 7. LLM backend ─────────────────────────────────────────────────────────
h1 "LLM backend"

ask "Which LLM for entity extraction?"
echo "    1) Anthropic API  (Claude Haiku) — fast, needs API key"
echo "    2) Ollama         (local, free) — needs Ollama running"
echo
read -rp "    Choice [1]: " _llm
_llm="${_llm:-1}"

LLM_PROVIDER=""; LLM_MODEL=""; ANTHROPIC_API_KEY=""

if [[ "$_llm" == "2" ]]; then
    LLM_PROVIDER="ollama"
    curl -sf "http://localhost:11434" &>/dev/null \
        || die "Ollama is not running. Install it from https://ollama.ai and start it, then re-run."
    echo
    read -rp "    Ollama model [llama3.2]: " _model
    LLM_MODEL="${_model:-llama3.2}"
    ok "Ollama / $LLM_MODEL"
else
    LLM_PROVIDER="anthropic"
    LLM_MODEL="claude-haiku-4-5-20251001"

    # Reuse existing key if upgrading
    _existing_key=""
    if [[ -f "$REPO_DIR/.env" ]]; then
        _existing_key="$(grep "^ANTHROPIC_API_KEY=" "$REPO_DIR/.env" 2>/dev/null | sed 's/^ANTHROPIC_API_KEY=//' || echo "")"
    fi

    if [[ -n "$_existing_key" && "$_existing_key" != "sk-ant-..." ]]; then
        ok "Existing API key found (${_existing_key:0:14}...)"
        read -rp "    Replace? [y/N]: " _replace
        [[ "${_replace:-n}" =~ ^[Yy]$ ]] && _existing_key=""
    fi

    if [[ -z "$_existing_key" ]]; then
        echo
        ask "Anthropic API key  (console.anthropic.com):"
        read -rsp "    > " ANTHROPIC_API_KEY; echo
        [[ "$ANTHROPIC_API_KEY" == sk-ant-* ]] || die "Invalid key — must start with sk-ant-"
    else
        ANTHROPIC_API_KEY="$_existing_key"
    fi
    ok "Anthropic / $LLM_MODEL"
fi

# ── 8. Agent identity ──────────────────────────────────────────────────────
h1 "Agent identity"

info "This is how your LLMs will introduce the knowledge graph to themselves."
echo

_prev_name=""; _prev_desc=""
if [[ -f "$REPO_DIR/.env" ]]; then
    _prev_name="$(grep "^AGENT_NAME=" "$REPO_DIR/.env" 2>/dev/null | sed 's/^AGENT_NAME=//' || echo "")"
    _prev_desc="$(grep "^AGENT_DESCRIPTION=" "$REPO_DIR/.env" 2>/dev/null | sed 's/^AGENT_DESCRIPTION=//' || echo "")"
fi

_default_name="${_prev_name:-Knowledge Graph}"
_default_desc="${_prev_desc:-Personal knowledge graph. Contains entities, decisions, projects and constraints.}"

ask "Name  [$_default_name]:"
read -rp "    > " _name
AGENT_NAME="${_name:-$_default_name}"

echo
ask "Description  (Enter = keep default):"
read -rp "    > " _desc
AGENT_DESCRIPTION="${_desc:-$_default_desc}"

# ── 9. Python environment ──────────────────────────────────────────────────
h1 "Python environment"

VENV="$REPO_DIR/.venv"
if [[ ! -d "$VENV" ]]; then
    info "Creating virtual environment..."
    "$PYTHON" -m venv "$VENV"
fi
ok "venv at .venv/"

info "Installing dependencies  (first run: 2-3 min to download ONNX models)..."
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -r "$REPO_DIR/requirements.txt"
ok "Dependencies installed."

info "Pre-loading embedding model (paraphrase-multilingual-MiniLM-L12-v2)..."
"$VENV/bin/python" -c "
from fastembed import TextEmbedding
TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')
" 2>/dev/null && ok "Embedding model ready." || warn "Model will download on first use."

# ── 10. Write .env ─────────────────────────────────────────────────────────
h1 "Configuration"

mkdir -p "$INSTALL_DIR" "$LOGS_DIR"

{
cat <<EOF
# ── Agent identity ─────────────────────────────────────────────────────────
AGENT_NAME=$AGENT_NAME
AGENT_DESCRIPTION=$AGENT_DESCRIPTION

# ── LLM backend ────────────────────────────────────────────────────────────
LLM_PROVIDER=$LLM_PROVIDER
LLM_MODEL=$LLM_MODEL
EOF

if [[ "$LLM_PROVIDER" == "anthropic" ]]; then
    echo "ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY"
else
    echo "OLLAMA_BASE_URL=http://localhost:11434"
fi

cat <<EOF

# ── Graph store ────────────────────────────────────────────────────────────
GRAPH_STORE_PATH=$GRAPH_DIR
DEDUP_DB_PATH=$INSTALL_DIR/entity_embeddings.json
DEDUP_THRESHOLD=0.92
EOF
} > "$REPO_DIR/.env"

chmod 600 "$REPO_DIR/.env"
ok ".env written  (permissions: 600)"

$RESET_GRAPH && { rm -rf "$GRAPH_DIR"; ok "Graph reset."; } || true

# ── 11. Claude Desktop ─────────────────────────────────────────────────────
if [[ "$SETUP_CLAUDE" == "true" ]]; then
    h1 "Claude Desktop"

    mkdir -p "$HOME/Library/Application Support/Claude"

    "$VENV/bin/python" - "$REPO_DIR" "$VENV/bin/python" <<'PYEOF'
import json, pathlib, sys

config_path = pathlib.Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"
repo_dir    = sys.argv[1]
python_bin  = sys.argv[2]

config = {}
if config_path.exists():
    try:
        config = json.loads(config_path.read_text())
    except json.JSONDecodeError:
        config = {}

config.setdefault("mcpServers", {})
config["mcpServers"]["second-brain"] = {
    "command": python_bin,
    "args":    ["-m", "second_brain.mcp_server"],
    "cwd":     repo_dir,
}
config_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
print("done")
PYEOF

    ok "claude_desktop_config.json updated."
    warn "Restart Claude Desktop to load the new MCP server."
fi

# ── 12. ChatGPT — tunnel-client ────────────────────────────────────────────
TUNNEL_BIN="$REPO_DIR/tunnel-client"
MCP_PORT=8000
TUNNEL_PROFILE="second-brain"
TUNNEL_ID=""
CP_API_KEY=""

if [[ "$SETUP_CHATGPT" == "true" ]]; then
    h1 "ChatGPT — Secure MCP Tunnel"

    # Locate binary (repo root or Downloads)
    if [[ ! -f "$TUNNEL_BIN" ]]; then
        for _cand in "$HOME/Downloads/tunnel-client" "$HOME/bin/tunnel-client"; do
            if [[ -f "$_cand" ]]; then
                cp "$_cand" "$TUNNEL_BIN"
                info "Copied from $_cand"
                break
            fi
        done
    fi

    if [[ ! -f "$TUNNEL_BIN" ]]; then
        warn "tunnel-client not found."
        echo
        info "Download it from: https://platform.openai.com/settings/organization/tunnels"
        echo "    Copy the binary to: $REPO_DIR/tunnel-client"
        echo
        command -v open &>/dev/null && {
            read -rp "    Open download page? [Y/n]: " _open_dl
            [[ "${_open_dl:-y}" =~ ^[Yy]$ ]] && open "https://platform.openai.com/settings/organization/tunnels"
        }
        echo
        read -rp "    Press Enter once tunnel-client is at $REPO_DIR/tunnel-client ... "
    fi

    if [[ ! -f "$TUNNEL_BIN" ]]; then
        warn "tunnel-client still not found — skipping ChatGPT setup."
        warn "Re-run install.sh after copying tunnel-client to $REPO_DIR/"
        SETUP_CHATGPT=false
    else
        chmod +x "$TUNNEL_BIN"
        xattr -d com.apple.quarantine "$TUNNEL_BIN" 2>/dev/null && info "Gatekeeper quarantine removed." || true
        ok "tunnel-client ready."

        # Collect credentials (reuse from .env if upgrading)
        _prev_cp="$(grep "^CONTROL_PLANE_API_KEY=" "$REPO_DIR/.env" 2>/dev/null | sed 's/^CONTROL_PLANE_API_KEY=//' || echo "")"
        _prev_tid="$(grep "^OPENAI_TUNNEL_ID=" "$REPO_DIR/.env" 2>/dev/null | sed 's/^OPENAI_TUNNEL_ID=//' || echo "")"

        if [[ -n "$_prev_cp" && "$_prev_cp" != "sk-..." ]]; then
            CP_API_KEY="$_prev_cp"
            ok "Existing Control Plane API key found."
        else
            echo
            ask "Control Plane API key  (from platform.openai.com/settings/organization/tunnels):"
            read -rsp "    > " CP_API_KEY; echo
        fi

        if [[ -n "$_prev_tid" && "$_prev_tid" != "tunnel_xxx"* ]]; then
            TUNNEL_ID="$_prev_tid"
            ok "Existing tunnel ID: $TUNNEL_ID"
        else
            echo
            ask "Tunnel ID  (tunnel_xxx... from the tunnel you created):"
            read -rp "    > " TUNNEL_ID
        fi

        # Append to .env
        {
        cat <<EOF

# ── OpenAI Secure MCP Tunnel ───────────────────────────────────────────────
CONTROL_PLANE_API_KEY=$CP_API_KEY
OPENAI_TUNNEL_ID=$TUNNEL_ID
EOF
        } >> "$REPO_DIR/.env"

        # Init tunnel profile
        info "Initializing tunnel profile..."
        CONTROL_PLANE_API_KEY="$CP_API_KEY" "$TUNNEL_BIN" init \
            --sample sample_mcp_http \
            --profile "$TUNNEL_PROFILE" \
            --tunnel-id "$TUNNEL_ID" \
            --mcp-server-url "http://127.0.0.1:$MCP_PORT/mcp" 2>&1 \
            && ok "Tunnel profile configured." \
            || { warn "Tunnel init failed — check API key and tunnel ID."; warn "Fix .env and re-run."; }
    fi
fi

# ── 13. launchd services ───────────────────────────────────────────────────
if [[ "$SETUP_CHATGPT" == "true" ]]; then
    h1 "Auto-start services"

    AGENTS_DIR="$HOME/Library/LaunchAgents"
    mkdir -p "$AGENTS_DIR"

    MCP_LABEL="com.secondbrain.mcp"
    TUNNEL_LABEL="com.secondbrain.tunnel"

    # Use Python to build proper plists (handles XML escaping + paths with spaces)
    "$VENV/bin/python" - \
        "$REPO_DIR" "$VENV" "$TUNNEL_BIN" \
        "$INSTALL_DIR" "$LOGS_DIR" \
        "$AGENTS_DIR" "$MCP_LABEL" "$TUNNEL_LABEL" \
        "$MCP_PORT" "$TUNNEL_PROFILE" <<'PYEOF'
import plistlib, pathlib, sys

(repo_dir, venv, tunnel_bin,
 install_dir, logs_dir,
 agents_dir, mcp_label, tunnel_label,
 mcp_port, tunnel_profile) = sys.argv[1:]

# Load .env into a dict for EnvironmentVariables
env_vars: dict[str, str] = {}
env_path = pathlib.Path(repo_dir) / ".env"
for line in env_path.read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, _, v = line.partition("=")
        env_vars[k.strip()] = v.strip()

logs = pathlib.Path(logs_dir)
logs.mkdir(parents=True, exist_ok=True)

for label, args, log_base in [
    (mcp_label,
     [f"{venv}/bin/python", "-m", "second_brain.mcp_server",
      "--http", "--port", mcp_port],
     "mcp_launchd"),
    (tunnel_label,
     [tunnel_bin, "run", "--profile", tunnel_profile],
     "tunnel_launchd"),
]:
    plist = {
        "Label":              label,
        "ProgramArguments":   args,
        "WorkingDirectory":   repo_dir,
        "EnvironmentVariables": env_vars,
        "RunAtLoad":          True,
        "KeepAlive":          True,
        "StandardOutPath":    str(logs / f"{log_base}.log"),
        "StandardErrorPath":  str(logs / f"{log_base}_err.log"),
    }
    out = pathlib.Path(agents_dir) / f"{label}.plist"
    with open(out, "wb") as f:
        plistlib.dump(plist, f)
    print(f"wrote {out}")
PYEOF

    for label in "com.secondbrain.mcp" "com.secondbrain.tunnel"; do
        plist="$AGENTS_DIR/$label.plist"
        launchctl unload "$plist" 2>/dev/null || true
        launchctl load   "$plist"
    done

    ok "launchd services installed and started (auto-restart on login)."
fi

# ── 14. Health check ───────────────────────────────────────────────────────
h1 "Health check"

sleep 2  # let services warm up

if [[ "$SETUP_CHATGPT" == "true" ]]; then
    _http=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 \
        "http://127.0.0.1:$MCP_PORT/mcp" 2>/dev/null || echo "000")
    if [[ "$_http" == "406" || "$_http" == "200" ]]; then
        ok "MCP server  http://127.0.0.1:$MCP_PORT/mcp"
    else
        warn "MCP server not responding yet (status $_http)"
        warn "Check: tail -f $LOGS_DIR/mcp_launchd_err.log"
    fi

    _hc=$(curl -sf --max-time 5 "http://127.0.0.1:8080/healthz" 2>/dev/null || echo "")
    if [[ "$_hc" == *"live"* ]]; then
        ok "Tunnel  http://127.0.0.1:8080/healthz"
    else
        warn "Tunnel not ready yet — may take ~10s"
        warn "Check: curl http://127.0.0.1:8080/healthz"
    fi
fi

_nodes=$("$VENV/bin/python" -c "
import os, pathlib
os.environ['GRAPH_STORE_PATH'] = '$GRAPH_DIR'
from second_brain.graph_store import GraphStore
print(GraphStore(pathlib.Path('$GRAPH_DIR')).node_count())
" 2>/dev/null || echo "?")
ok "Graph store  ($_nodes nodes)"

# ── 15. Done ───────────────────────────────────────────────────────────────
echo
echo -e "${BOLD}${GREEN}════════════════════════════════════════════════${NC}"
echo -e "${BOLD}${GREEN}  Installation complete!${NC}"
echo -e "${BOLD}${GREEN}════════════════════════════════════════════════${NC}"
echo

echo -e "  ${BOLD}Next steps:${NC}"
_step=1
[[ "$SETUP_CLAUDE" == "true" ]] && {
    echo "  $_step. Restart Claude Desktop"
    ((_step++))
}
[[ "$SETUP_CHATGPT" == "true" ]] && {
    echo "  $_step. chatgpt.com → Plugins → Second Brain MCP → Enable"
    ((_step++))
}
echo "  $_step. Test:   \"Appelle second_brain_v2_probe\""
((_step++))
echo "  $_step. Ingest: \"Veux-tu mettre à jour mon graphe ?\""
echo
echo -e "  ${DIM}Graph  : $GRAPH_DIR${NC}"
echo -e "  ${DIM}Config : $REPO_DIR/.env${NC}"
[[ "$SETUP_CHATGPT" == "true" ]] && echo -e "  ${DIM}Logs   : $LOGS_DIR/${NC}"
echo
