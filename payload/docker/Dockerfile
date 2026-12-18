# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
FROM debian:12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    PIP_BREAK_SYSTEM_PACKAGES=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Herramientas de desarrollo. El contenedor corre como root (es desechable):
# la IA puede hacer apt-get / pip / npm directamente. 'iptables' lo usa el sidecar de red.
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash coreutils findutils procps less nano mc file tree unzip zip \
    ca-certificates curl wget iputils-ping iproute2 dnsutils iptables \
    git jq xmlstarlet bc shellcheck pandoc ripgrep \
    build-essential pkg-config libcap2-bin \
    python3 python3-pip python3-venv \
    golang-go nodejs npm \
    && rm -rf /var/lib/apt/lists/*

# 'ping' trae cap_net_raw como capability de archivo: con --cap-drop ALL no se podría ejecutar.
# Se la quitamos y usamos ICMP sin privilegios (sysctl net.ipv4.ping_group_range al crear el contenedor).
RUN setcap -r /usr/bin/ping 2>/dev/null || true

COPY fw.sh /usr/local/bin/sandbox-fw.sh
RUN sed -i 's/\r$//' /usr/local/bin/sandbox-fw.sh && chmod 755 /usr/local/bin/sandbox-fw.sh

WORKDIR /workspace
CMD ["tail", "-f", "/dev/null"]
