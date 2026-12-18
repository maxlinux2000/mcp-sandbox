#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
# Sidecar de red del sandbox. Aplica reglas de salida en su namespace de red (que el sandbox
# comparte con --network container:sandbox-fw) y lo mantiene vivo. El sandbox no tiene
# NET_ADMIN, así que no puede quitar las reglas. Funciona igual en Linux, macOS y Windows.
IPT=iptables
$IPT -L OUTPUT -n >/dev/null 2>&1 || IPT=iptables-legacy
$IPT -L OUTPUT -n >/dev/null 2>&1 || { echo "iptables no disponible en este kernel" >&2; exit 1; }
set -e
$IPT -F OUTPUT
$IPT -A OUTPUT -o lo -j ACCEPT
for n in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10; do
  $IPT -A OUTPUT -d "$n" -j DROP
done
if command -v ip6tables >/dev/null 2>&1 && ip6tables -L OUTPUT -n >/dev/null 2>&1; then
  ip6tables -F OUTPUT
  ip6tables -A OUTPUT -o lo -j ACCEPT
  for n in fc00::/7 fe80::/10; do ip6tables -A OUTPUT -d "$n" -j DROP; done
fi
echo "[sandbox-fw] reglas aplicadas"
$IPT -S OUTPUT
exec sleep infinity
