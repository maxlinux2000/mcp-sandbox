🇪🇸 [Español](README.md) · 🇬🇧 [English](README.en.md) · 🇫🇷 [Français](README.fr.md) · 🇮🇹 [Italiano](README.it.md)

# 🖥️ Docker Sandbox MCP

Entorno Debian 12 aislado en Docker para que tu IA local ejecute comandos y lea/escriba archivos. Servidor MCP (Streamable HTTP) pensado para [KASAII](https://github.com/maxlinux2000).

## Qué hace

- Ejecuta comandos como **root dentro de un contenedor** (puede instalar paquetes, usar internet, compilar).
- El contenedor **no ve tu red local**: un contenedor auxiliar (`sandbox-fw`) bloquea 10/8, 172.16/12, 192.168/16 y rangos link-local.
- Sin `docker.sock`, sin `--privileged`, capacidades mínimas, límites de 2 GB de RAM, 2 CPU y 512 procesos.
- Solo escucha en `127.0.0.1`; token de acceso opcional (activado en instalaciones nuevas).
- Tus archivos viven en `workspace/` y se ven dentro como `/workspace`.

## Capturas

Página de configuración inicial (`/setup`):

![Docker Sandbox MCP](assets/screenshot-1.png)

## Instalación desde la tienda de KASAII

Desde la tienda de KASAII, pulsa **Instalar** en «Docker Sandbox». KASAII ejecuta el instalador sin pedir nada (sin `sudo`, sin servicio) y, si falta Docker, te avisa para instalarlo.

## Instalación a mano

El instalador a mano abre una pequeña página web en `http://127.0.0.1:<puerto>` (puerto libre por encima de 10000), instala Docker si falta, construye la imagen, crea los contenedores y se cierra solo.

**Linux**

```sh
bash install.sh
```

**macOS**

```sh
bash install.sh   # o doble clic en Install-macOS.command
```

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

Opciones: `--home <carpeta>`, `--no-service`, `--service`, `-y` (sin interfaz), `--uninstall`. Carpeta por defecto: `~/IA/MCP/sandbox`. Pon `KASAII_LANG=es|en|fr|it` para elegir idioma.

## Configuración inicial

La primera vez, el servidor anuncia `setup_url` en `mcp.json` y KASAII abre `/setup`: allí eliges la carpeta de trabajo, el aislamiento de red y el token, y se descarga la imagen de Debian (varios minutos). Después `setup_url` desaparece.

## Herramientas

- `run_in_sandbox`: ejecuta un comando de shell (con tiempo máximo).
- `list_workspace_files`: lista archivos de `/workspace`.
- `read_sandbox_file`: lee un archivo.
- `write_sandbox_file`: escribe un archivo.

## Requisitos

- Linux, macOS o Windows 10/11 (x64 o ARM64).
- Docker (Docker Desktop en macOS/Windows). KASAII lo instala; el instalador a mano también.
- 4 GB de RAM y unos 3 GB de disco tras la configuración.
- Python 3.9+ (se descarga uno portátil si falta).

## Licencia

Este programa es software libre: licencia **GPL-3.0-or-later**. Consulta [LICENSE](LICENSE) y [THIRD_PARTY.md](THIRD_PARTY.md). Sin ninguna garantía.
