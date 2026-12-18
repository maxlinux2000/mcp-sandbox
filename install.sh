#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
#
# Instalador del servidor MCP «sandbox» para KASAII (Linux y macOS).
#   Catálogo de KASAII:  sh install.sh --home <carpeta> --no-service -y
#   Manual:              sh install.sh        (abre una página web en localhost)
# Solo prepara Python si falta y lanza installer/installer.py; el resto lo hace él.
# Compatible con sh (Debian) y con el bash 3.2 de macOS.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)

case "${KASAII_LANG:-${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}}" in
  es*) LG=es ;; fr*) LG=fr ;; it*) LG=it ;; *) LG=en ;;
esac
say() {  # say <es> <en> <fr> <it>
  case "$LG" in
    es) printf '%s\n' "$1" ;; fr) printf '%s\n' "$3" ;; it) printf '%s\n' "$4" ;; *) printf '%s\n' "$2" ;;
  esac
}

if [ "$(id -u)" -eq 0 ]; then
  say "No ejecutes este instalador como root: usa tu usuario normal." \
      "Do not run this installer as root: use your normal user." \
      "N'exécutez pas cet installateur en tant que root : utilisez votre utilisateur normal." \
      "Non eseguire questo installatore come root: usa il tuo utente normale." >&2
  exit 1
fi

# Carpeta de destino (para el Python portátil): --home/--target, KASAII_TARGET o ~/IA/MCP/sandbox
TARGET=""; prev=""
for a in "$@"; do
  case "$prev" in --home|--target) TARGET="$a" ;; esac
  prev="$a"
done
BASE="${TARGET:-${KASAII_TARGET:-${IA_DIR:-$HOME/IA}/MCP/sandbox}}"

py_ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; }

find_python() {
  for c in "${KASAII_PYTHON:-}" "$BASE/.python/bin/python3" python3 python; do
    [ -n "$c" ] || continue
    p="$c"; [ -x "$p" ] || p=$(command -v "$c" 2>/dev/null || true)
    [ -n "$p" ] || continue
    # macOS: /usr/bin/python3 es un «stub» que abre un diálogo si faltan las Command Line Tools
    if [ "$(uname -s)" = Darwin ] && [ "$p" = /usr/bin/python3 ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
    if py_ok "$p"; then printf '%s\n' "$p"; return 0; fi
  done
  return 1
}

download_python() {
  os=$(uname -s); arch=$(uname -m)
  case "$os-$arch" in
    Darwin-arm64)  triple=aarch64-apple-darwin ;;
    Darwin-x86_64) triple=x86_64-apple-darwin ;;
    Linux-x86_64)  triple=x86_64-unknown-linux-gnu ;;
    Linux-aarch64) triple=aarch64-unknown-linux-gnu ;;
    *) return 1 ;;
  esac
  command -v curl >/dev/null 2>&1 || return 1
  say "Python no encontrado: descargando uno portátil (no necesita permisos de administrador)..." \
      "Python not found: downloading a portable one (no administrator rights needed)..." \
      "Python introuvable : téléchargement d'une version portable (aucun droit d'administrateur requis)..." \
      "Python non trovato: scarico una versione portatile (non servono permessi di amministratore)..."
  api="https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest"
  url=$(curl -fsSL "$api" | grep -o "https://[^\"]*cpython-3\.12\.[0-9]*%2B[0-9]*-$triple-install_only\.tar\.gz" | head -n 1 || true)
  [ -n "$url" ] || return 1
  mkdir -p "$BASE"
  tmp=$(mktemp)
  curl -fL --progress-bar "$url" -o "$tmp" || return 1
  rm -rf "$BASE/.python" "$BASE/.python-tmp"; mkdir -p "$BASE/.python-tmp"
  tar -xzf "$tmp" -C "$BASE/.python-tmp" && mv "$BASE/.python-tmp/python" "$BASE/.python"
  rm -rf "$BASE/.python-tmp" "$tmp"
}

PY=$(find_python || true)
if [ -z "$PY" ]; then
  download_python || true
  PY=$(find_python || true)
fi
if [ -z "$PY" ]; then
  say "No se pudo preparar Python 3.8 o superior. Instálalo (Linux: sudo apt install python3 python3-venv; macOS: brew install python) y repite." \
      "Could not set up Python 3.8 or later. Install it (Linux: sudo apt install python3 python3-venv; macOS: brew install python) and try again." \
      "Impossible de préparer Python 3.8 ou supérieur. Installez-le (Linux : sudo apt install python3 python3-venv ; macOS : brew install python) puis réessayez." \
      "Impossibile preparare Python 3.8 o superiore. Installalo (Linux: sudo apt install python3 python3-venv; macOS: brew install python) e riprova." >&2
  exit 1
fi
exec "$PY" -X utf8 "$HERE/installer/installer.py" "$@"
