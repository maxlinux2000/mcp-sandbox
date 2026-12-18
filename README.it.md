🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md)

# 🖥️ Docker Sandbox MCP

Ambiente Debian 12 isolato in Docker perché la tua IA locale esegua comandi e legga/scriva file. Server MCP (Streamable HTTP) pensato per [KASAII](https://github.com/maxlinux2000).

## Cosa fa

- Esegue comandi come **root dentro un container** (può installare pacchetti, usare internet, compilare).
- Il container **non vede la tua rete locale**: un container ausiliario (`sandbox-fw`) blocca 10/8, 172.16/12, 192.168/16 e gli intervalli link-local.
- Nessun `docker.sock`, nessun `--privileged`, capability minime, limiti di 2 GB di RAM, 2 CPU e 512 processi.
- Ascolta solo su `127.0.0.1`; token di accesso facoltativo (attivo di default nelle nuove installazioni).
- I tuoi file stanno in `workspace/` e all'interno appaiono come `/workspace`.

## Schermate

Pagina di configurazione iniziale (`/setup`):

![Docker Sandbox MCP](assets/screenshot-1.png)

## Installazione dallo store di KASAII

Nello store di KASAII, premi **Installa** su «Docker Sandbox». KASAII esegue l'installatore senza chiedere nulla (niente `sudo`, niente servizio) e, se manca Docker, ti avvisa per installarlo.

## Installazione manuale

L'installatore manuale apre una piccola pagina web su `http://127.0.0.1:<porta>` (porta libera sopra 10000), installa Docker se manca, crea l'immagine, crea i container e si chiude da solo.

**Linux**

```sh
bash install.sh
```

**macOS**

```sh
bash install.sh   # o doppio clic su Install-macOS.command
```

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

Opzioni: `--home <cartella>`, `--no-service`, `--service`, `-y` (senza interfaccia), `--uninstall`. Cartella predefinita: `~/IA/MCP/sandbox`. Imposta `KASAII_LANG=es|en|fr|it` per scegliere la lingua.

## Configurazione iniziale

La prima volta il server annuncia `setup_url` in `mcp.json` e KASAII apre `/setup`: lì scegli la cartella di lavoro, l'isolamento di rete e il token, e viene scaricata l'immagine Debian (alcuni minuti). Poi `setup_url` scompare.

## Strumenti

- `run_in_sandbox`: esegue un comando di shell (con tempo massimo).
- `list_workspace_files`: elenca i file in `/workspace`.
- `read_sandbox_file`: legge un file.
- `write_sandbox_file`: scrive un file.

## Requisiti

- Linux, macOS o Windows 10/11 (x64 o ARM64).
- Docker (Docker Desktop su macOS/Windows). Lo installa KASAII; lo fa anche l'installatore manuale.
- 4 GB di RAM e circa 3 GB di disco dopo la configurazione.
- Python 3.9+ (se manca, ne viene scaricato uno portatile).

## Licenza

Questo programma è software libero: licenza **GPL-3.0-or-later**. Vedi [LICENSE](LICENSE) e [THIRD_PARTY.md](THIRD_PARTY.md). Nessuna garanzia.
