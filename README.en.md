🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md)

# 🖥️ Docker Sandbox MCP

Isolated Debian 12 environment in Docker so your local AI can run commands and read/write files. MCP server (Streamable HTTP) designed for [KASAII](https://github.com/maxlinux2000).

## What it does

- Runs commands as **root inside a container** (can install packages, use the internet, compile).
- The container **cannot see your local network**: a helper container (`sandbox-fw`) blocks 10/8, 172.16/12, 192.168/16 and link-local ranges.
- No `docker.sock`, no `--privileged`, minimal capabilities, limits of 2 GB RAM, 2 CPUs and 512 processes.
- Listens only on `127.0.0.1`; optional access token (on by default in new installs).
- Your files live in `workspace/` and appear inside as `/workspace`.

## Screenshots

Initial setup page (`/setup`):

![Docker Sandbox MCP](assets/screenshot-1.png)

## Installing from the KASAII store

In the KASAII store, press **Install** on “Docker Sandbox”. KASAII runs the installer without asking anything (no `sudo`, no service) and, if Docker is missing, notifies you so it can be installed.

## Manual installation

The manual installer opens a small web page at `http://127.0.0.1:<port>` (free port above 10000), installs Docker if missing, builds the image, creates the containers and closes itself.

**Linux**

```sh
bash install.sh
```

**macOS**

```sh
bash install.sh   # or double-click Install-macOS.command
```

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

Options: `--home <folder>`, `--no-service`, `--service`, `-y` (no interface), `--uninstall`. Default folder: `~/IA/MCP/sandbox`. Set `KASAII_LANG=es|en|fr|it` to choose the language.

## Initial setup

The first time, the server announces `setup_url` in `mcp.json` and KASAII opens `/setup`: there you choose the working folder, network isolation and token, and the Debian image is downloaded (several minutes). Afterwards `setup_url` disappears.

## Tools

- `run_in_sandbox`: runs a shell command (with a time limit).
- `list_workspace_files`: lists files in `/workspace`.
- `read_sandbox_file`: reads a file.
- `write_sandbox_file`: writes a file.

## Requirements

- Linux, macOS or Windows 10/11 (x64 or ARM64).
- Docker (Docker Desktop on macOS/Windows). KASAII installs it; so does the manual installer.
- 4 GB RAM and about 3 GB of disk after setup.
- Python 3.9+ (a portable one is downloaded if missing).

## License

This program is free software: **GPL-3.0-or-later** license. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md). No warranty of any kind.
