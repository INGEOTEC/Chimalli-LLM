#!/usr/bin/env bash
# ==============================================================================
# run-gateway.sh — levanta el portero: Caddy (:8080) + ngrok apuntando a Caddy.
# Los servidores internos se arrancan aparte (ver la tabla en el Caddyfile).
#
#   ./run-gateway.sh            Caddy + ngrok
#   ./run-gateway.sh --no-ngrok solo Caddy (pruebas locales: http://127.0.0.1:8080/...)
# ==============================================================================
set -euo pipefail

HERE="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CADDYFILE="$HERE/Caddyfile"
CADDY_PORT=8080   # debe coincidir con `http://:8080` del Caddyfile
WITH_NGROK=true
[[ "${1:-}" == "--no-ngrok" ]] && WITH_NGROK=false

for bin in caddy $([[ $WITH_NGROK = true ]] && echo ngrok); do
    command -v "$bin" &>/dev/null || { echo "Error: '$bin' no está en el PATH." >&2; exit 1; }
done

caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null

PIDS=()
cleanup() {
    trap - EXIT INT TERM
    echo; echo "Cerrando portero..."
    for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
}
trap cleanup EXIT INT TERM

caddy run --config "$CADDYFILE" --adapter caddyfile &
PIDS+=($!)

if [[ $WITH_NGROK = true ]]; then
    NGROK_LOG=$(mktemp "${TMPDIR:-/tmp}/ngrok-gateway.XXXXXX.log")
    ngrok http "127.0.0.1:${CADDY_PORT}" --log=stdout > "$NGROK_LOG" 2>&1 &
    PIDS+=($!)
    PUBLIC_URL=""
    for _ in {1..30}; do
        PUBLIC_URL=$(grep -o 'url=https://[-a-zA-Z0-9.]*' "$NGROK_LOG" | head -n1 | cut -d= -f2 || true)
        [[ -n "$PUBLIC_URL" ]] && break
        sleep 0.5
    done
    echo ""
    echo "========================================================================"
    echo "  PORTERO EN LÍNEA"
    echo "  URL pública: ${PUBLIC_URL:-(no detectada; revisa $NGROK_LOG)}"
    echo "  Caddy local: http://127.0.0.1:${CADDY_PORT}"
    echo ""
    echo "  Links del anotador:"
    echo "    ./Compact-Prototypes-Hiram-2026/run-server.sh --links --base-url ${PUBLIC_URL:-https://...}/anotador"
    echo "========================================================================"
fi

wait -n
