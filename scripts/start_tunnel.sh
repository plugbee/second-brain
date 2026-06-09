#!/usr/bin/env bash
# Démarre le serveur MCP Second Brain + tunnel OpenAI Secure MCP Tunnel.
#
# ── Setup (une seule fois) ────────────────────────────────────────────────────
#
#  1. Télécharger tunnel-client :
#       https://platform.openai.com/settings/organization/tunnels
#     Placer le binaire dans /usr/local/bin/tunnel-client et le rendre exécutable :
#       chmod +x /usr/local/bin/tunnel-client
#
#  2. Créer un tunnel sur platform.openai.com → Settings → Tunnels → Create tunnel
#     Récupérer le tunnel_id (format : tunnel_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx)
#     Ajouter dans .env :
#       OPENAI_TUNNEL_ID=tunnel_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
#       CONTROL_PLANE_API_KEY=sk-...
#
#  3. Initialiser le profil (une seule fois) :
#       source .env
#       tunnel-client init \
#         --sample sample_mcp_http \
#         --profile second-brain \
#         --tunnel-id "$OPENAI_TUNNEL_ID" \
#         --mcp-server-url http://127.0.0.1:8000/mcp
#
#  4. Vérifier la configuration :
#       tunnel-client doctor --profile second-brain --explain
#
# ── Utilisation courante ──────────────────────────────────────────────────────
#
#   ./scripts/start_tunnel.sh            # port 8000 par défaut
#   ./scripts/start_tunnel.sh --port 9000
#
# → Dans ChatGPT Desktop : Paramètres → Connecteurs → Ajouter
#   Sélectionner "Tunnel" et coller le tunnel_id (pas d'URL à exposer)
#
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

PORT=8000
while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    *) echo "Usage: $0 [--port N]"; exit 1 ;;
  esac
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="$ROOT/.venv/bin/python"
LOG_DIR="$HOME/.second-brain/logs"
PID_FILE="$HOME/.second-brain/mcp.pid"

# ── Charger les variables d'environnement ─────────────────────────────────────

if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ROOT/.env"
  set +a
fi

# ── Résolution du binaire tunnel-client ──────────────────────────────────────
# Cherche dans : répertoire du projet → $PATH

TUNNEL_BIN=""
if [[ -x "$ROOT/tunnel-client" ]]; then
  TUNNEL_BIN="$ROOT/tunnel-client"
elif command -v tunnel-client &>/dev/null; then
  TUNNEL_BIN="tunnel-client"
fi

if [[ -z "$TUNNEL_BIN" ]]; then
  echo "tunnel-client non trouvé (ni dans $ROOT/ ni dans \$PATH)."
  echo "  Télécharger depuis : https://platform.openai.com/settings/organization/tunnels"
  echo "  Puis placer le binaire dans le répertoire du projet ou dans /usr/local/bin/ :"
  echo "    cp ~/Downloads/tunnel-client $ROOT/ && chmod +x $ROOT/tunnel-client"
  exit 1
fi

if [[ -z "${CONTROL_PLANE_API_KEY:-}" ]]; then
  echo "Variable manquante : CONTROL_PLANE_API_KEY"
  echo "  Ajouter dans .env : CONTROL_PLANE_API_KEY=sk-..."
  exit 1
fi

if [[ ! -x "$PYTHON" ]]; then
  echo "Python non trouvé dans .venv. Lance : python -m venv .venv && pip install -e ."
  exit 1
fi

mkdir -p "$LOG_DIR" "$(dirname "$PID_FILE")"

# ── Nettoyage à la sortie ──────────────────────────────────────────────────────

cleanup() {
  echo ""
  if [[ -f "$PID_FILE" ]]; then
    local pid
    pid="$(cat "$PID_FILE")"
    echo "Arrêt du serveur MCP (PID $pid)…"
    kill "$pid" 2>/dev/null || true
    rm -f "$PID_FILE"
  fi
}
trap cleanup EXIT INT TERM

# ── Démarrer le serveur MCP ────────────────────────────────────────────────────

echo "Démarrage du serveur MCP sur port $PORT…"
cd "$ROOT"
"$PYTHON" -m second_brain.mcp_server --http --port "$PORT" \
  >>"$LOG_DIR/mcp_server.log" 2>&1 &
MCP_PID=$!
echo "$MCP_PID" > "$PID_FILE"

sleep 2
if ! kill -0 "$MCP_PID" 2>/dev/null; then
  echo "ERREUR : le serveur MCP n'a pas démarré."
  echo "Logs : $LOG_DIR/mcp_server.log"
  tail -20 "$LOG_DIR/mcp_server.log" 2>/dev/null || true
  exit 1
fi
echo "  → MCP server OK (PID $MCP_PID) — endpoint : http://127.0.0.1:$PORT/mcp"

# ── Démarrer le tunnel OpenAI ─────────────────────────────────────────────────

echo ""
echo "Démarrage du tunnel OpenAI Secure MCP Tunnel…"
echo "  Profil   : second-brain"
echo "  Tunnel ID: ${OPENAI_TUNNEL_ID:-'(non défini — voir OPENAI_TUNNEL_ID dans .env)'}"
echo ""
echo "Ctrl+C pour tout arrêter."
echo ""

"$TUNNEL_BIN" run --profile second-brain 2>&1 | tee -a "$LOG_DIR/tunnel.log"
