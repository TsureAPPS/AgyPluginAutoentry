#!/usr/bin/env bash
# Instalador a nivel de usuario (sin sudo) para AgyPluginAutoentry en Ubuntu / Linux.
# Instala el plugin nativo en Antigravity CLI (`agy`) y el comando auxiliar `agy-autoentry`.
#
# Uso:
#   curl -fsSL https://tsureapps.github.io/AgyPluginAutoentry/install.sh | bash
#   curl -fsSL https://tsureapps.github.io/AgyPluginAutoentry/install.sh | bash -s -- --uninstall

set -euo pipefail

REPO_URL="https://github.com/TsureAPPS/AgyPluginAutoentry"
PLUGIN_NAME="agy-autoentry"
PLUGIN_DIR="${HOME}/.gemini/config/plugins/${PLUGIN_NAME}"
BIN_DIR="${HOME}/.local/bin"
CLI_LINK="${BIN_DIR}/agy-autoentry"
ADD_PATH=1
UNINSTALL=0

usage() {
  cat <<'EOF'
Instalador de AgyPluginAutoentry (TsureAPPS)

Opciones:
  --no-path     No modifica ~/.bashrc ni ~/.zshrc
  --uninstall   Desinstala el plugin de agy y elimina ~/.local/bin/agy-autoentry
  -h, --help    Muestra esta ayuda
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-path) ADD_PATH=0 ;;
    --uninstall) UNINSTALL=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Opción desconocida: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

if ! command -v agy >/dev/null 2>&1; then
  echo "Error: no se encontró el comando 'agy' en PATH. Instala Antigravity CLI primero." >&2
  exit 1
fi

if [[ "$UNINSTALL" -eq 1 ]]; then
  echo "→ Desinstalando plugin '${PLUGIN_NAME}' de agy..."
  agy plugin uninstall "${PLUGIN_NAME}" || true
  if [[ -L "$CLI_LINK" || -f "$CLI_LINK" ]]; then
    rm -f "$CLI_LINK"
    echo "✓ Eliminado ${CLI_LINK}"
  fi
  echo "✓ Desinstalación completa. (Tu configuración en ~/.local/state/agy-plugin-autoentry se conserva.)"
  exit 0
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: se requiere python3 para ejecutar los hooks y el servidor MCP." >&2
  exit 1
fi

echo "→ Instalando/actualizando '${PLUGIN_NAME}' desde ${REPO_URL}..."
agy plugin install "${REPO_URL}"

CTL_SCRIPT="${PLUGIN_DIR}/scripts/autoentry_ctl.py"
if [[ -f "$CTL_SCRIPT" ]]; then
  chmod 0755 "${PLUGIN_DIR}"/scripts/*.py 2>/dev/null || true
  mkdir -p "$BIN_DIR"
  ln -sfn "$CTL_SCRIPT" "$CLI_LINK"
  echo "✓ Comando instalado en ${CLI_LINK}"
else
  echo "⚠ No se encontró ${CTL_SCRIPT}; el plugin quedó instalado en agy pero sin enlace CLI." >&2
fi

if [[ "$ADD_PATH" -eq 1 && ":$PATH:" != *":${BIN_DIR}:"* ]]; then
  LINE='export PATH="$HOME/.local/bin:$PATH"'
  for rc in "${HOME}/.bashrc" "${HOME}/.zshrc"; do
    if [[ -f "$rc" ]] && ! grep -Fq '.local/bin' "$rc"; then
      printf '\n# TsureAPPS AgyPluginAutoentry\n%s\n' "$LINE" >> "$rc"
      echo "✓ Agregado ~/.local/bin a ${rc}"
    fi
  done
fi

echo ""
echo "✔ AgyPluginAutoentry instalado correctamente."
echo "  • Abre una nueva sesión de 'agy' y usa /agy-autoentry:autoentry o /agy-autoentry:autoentry-quota"
echo "  • Desde terminal Ubuntu: agy-autoentry | agy-autoentry set always | agy-autoentry set none | agy-autoentry quota"
