#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
# Doble clic en Finder: abre Terminal y lanza el instalador (que continúa en el navegador).
cd "$(dirname "$0")" && exec sh ./install.sh "$@"
