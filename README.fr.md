🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md)

# 🖥️ Docker Sandbox MCP

Environnement Debian 12 isolé dans Docker pour que votre IA locale exécute des commandes et lise/écrive des fichiers. Serveur MCP (Streamable HTTP) conçu pour [KASAII](https://github.com/maxlinux2000).

## Ce que ça fait

- Exécute des commandes en **root dans un conteneur** (installation de paquets, internet, compilation).
- Le conteneur **ne voit pas votre réseau local** : un conteneur auxiliaire (`sandbox-fw`) bloque 10/8, 172.16/12, 192.168/16 et les plages link-local.
- Pas de `docker.sock`, pas de `--privileged`, capacités minimales, limites de 2 Go de RAM, 2 CPU et 512 processus.
- N'écoute que sur `127.0.0.1` ; jeton d'accès facultatif (activé par défaut dans les nouvelles installations).
- Vos fichiers sont dans `workspace/` et apparaissent à l'intérieur comme `/workspace`.

## Captures d'écran

Page de configuration initiale (`/setup`) :

![Docker Sandbox MCP](assets/screenshot-1.png)

## Installation depuis la boutique KASAII

Dans la boutique KASAII, appuyez sur **Installer** pour « Docker Sandbox ». KASAII lance l'installateur sans rien demander (ni `sudo`, ni service) et, si Docker manque, vous avertit pour l'installer.

## Installation manuelle

L'installateur manuel ouvre une petite page web sur `http://127.0.0.1:<port>` (port libre au-dessus de 10000), installe Docker s'il manque, construit l'image, crée les conteneurs et se ferme tout seul.

**Linux**

```sh
bash install.sh
```

**macOS**

```sh
bash install.sh   # ou double-clic sur Install-macOS.command
```

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

Options : `--home <dossier>`, `--no-service`, `--service`, `-y` (sans interface), `--uninstall`. Dossier par défaut : `~/IA/MCP/sandbox`. Définissez `KASAII_LANG=es|en|fr|it` pour choisir la langue.

## Configuration initiale

La première fois, le serveur annonce `setup_url` dans `mcp.json` et KASAII ouvre `/setup` : vous y choisissez le dossier de travail, l'isolation réseau et le jeton, puis l'image Debian est téléchargée (plusieurs minutes). Ensuite `setup_url` disparaît.

## Outils

- `run_in_sandbox` : exécute une commande shell (avec délai maximal).
- `list_workspace_files` : liste les fichiers de `/workspace`.
- `read_sandbox_file` : lit un fichier.
- `write_sandbox_file` : écrit un fichier.

## Prérequis

- Linux, macOS ou Windows 10/11 (x64 ou ARM64).
- Docker (Docker Desktop sous macOS/Windows). KASAII l'installe ; l'installateur manuel aussi.
- 4 Go de RAM et environ 3 Go de disque après la configuration.
- Python 3.9+ (un Python portable est téléchargé s'il manque).

## Licence

Ce programme est un logiciel libre : licence **GPL-3.0-or-later**. Voir [LICENSE](LICENSE) et [THIRD_PARTY.md](THIRD_PARTY.md). Aucune garantie.
