#!/usr/bin/env bash
# Wrapper launchd : charge .env puis lance tunnel-client.
# Ce script est référencé par com.secondbrain.tunnel.plist.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -f "$ROOT/.env" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ROOT/.env"
  set +a
fi

# Cherche le binaire dans le projet d'abord, puis dans $PATH
if [[ -x "$ROOT/tunnel-client" ]]; then
  TUNNEL_BIN="$ROOT/tunnel-client"
elif command -v tunnel-client &>/dev/null; then
  TUNNEL_BIN="tunnel-client"
else
  echo "tunnel-client non trouvé dans $ROOT/ ni dans \$PATH" >&2
  exit 1
fi

exec "$TUNNEL_BIN" run --profile second-brain
