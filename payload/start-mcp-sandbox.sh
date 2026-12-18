#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
# start-mcp-sandbox.sh: arranca el servidor MCP sandbox en primer plano (KASAII lo lanza y lo para).
cd "$(dirname "$0")" || exit 1
# Si KASAII se abre desde un icono, el PATH suele ser mínimo: añadimos dónde vive 'docker'.
PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"
export PATH
# Linux: si acabas de entrar al grupo 'docker' y esta sesión aún no lo tiene, usa 'sg'.
if [ "$(uname -s)" = "Linux" ] && ! docker info >/dev/null 2>&1 \
   && getent group docker | grep -qw "$(id -un)"; then
  exec sg docker -c "exec ./.venv/bin/python -X utf8 src/server.py"
fi
exec ./.venv/bin/python -X utf8 src/server.py "$@"
