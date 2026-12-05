#!/usr/bin/env bash
# Crea la sesión de zellij "portero" (anotador + Caddy/ngrok) en segundo plano.
# Si ya existe, no hace nada. Para verla: zellij attach portero
set -euo pipefail
HERE="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SESSION=portero

if zellij list-sessions --short --no-formatting 2>/dev/null | grep -qx "$SESSION"; then
    echo "La sesión '$SESSION' ya existe: zellij attach $SESSION"
    exit 0
fi
zellij attach --create-background "$SESSION" options --default-layout "$HERE/portero.kdl"
echo "Sesión '$SESSION' creada: zellij attach $SESSION"
