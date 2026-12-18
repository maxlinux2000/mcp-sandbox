# Componentes de terceros

Este proyecto se publica con **GPL-3.0-or-later** (ver `LICENSE`). Lo siguiente **no se incluye** en el
repositorio: se descarga durante la instalación o la configuración inicial, desde su origen oficial.
Todas las licencias son compatibles con la GPL 3.0, salvo Docker Desktop (no se redistribuye: lo descarga el
usuario de docker.com y está sujeto a su propia licencia).

| Componente | Para qué | Licencia | Origen |
| --- | --- | --- | --- |
| `mcp` (SDK de Python de Model Context Protocol) | Servidor MCP | MIT | https://pypi.org/project/mcp/ |
| `uvicorn` | Servidor HTTP | BSD-3-Clause | https://pypi.org/project/uvicorn/ |
| `starlette` | Rutas HTTP | BSD-3-Clause | https://pypi.org/project/starlette/ |
| `pydantic`, `httpx`, `anyio`, `jsonschema`, `sse-starlette`, `pyjwt` (dependencias de `mcp`) | Dependencias | MIT / BSD-3-Clause | PyPI |
| Python portátil (python-build-standalone) | Solo si no hay Python 3.8+ | PSF-2.0 / MPL-2.0 | https://github.com/astral-sh/python-build-standalone |
| Docker Engine (Linux) | Contenedores | Apache-2.0 | https://download.docker.com |
| Docker Desktop (macOS, Windows) | Contenedores | Licencia propia de Docker Inc. (gratuito para uso personal y pequeñas empresas) | https://www.docker.com |
| Imagen `debian:12-slim` y paquetes de Debian de la imagen del sandbox (bash, git, curl, nodejs, golang, pandoc…) | Entorno del sandbox | Licencias libres de cada paquete (GPL, MIT, BSD, Apache…) | https://hub.docker.com/_/debian |

El icono (`assets/icon.svg`) es original de este proyecto.
