# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Servidor MCP «sandbox» (Streamable HTTP) para KASAII.

Contrato de KASAII:
  * se ejecuta en primer plano (KASAII lo lanza y lo para);
  * elige un puerto libre (mejor el de la vez anterior), lo abre y DESPUÉS escribe mcp.json
    (atómico; conserva `enabled` y las claves que no conoce);
  * una sola instancia (bloqueo de fichero) y termina limpio con SIGTERM;
  * toda la configuración está en <carpeta>/mcp-sandbox.env (CLAVE=valor);
  * mientras falte Docker, la imagen o los contenedores, anuncia `setup_url` (configuración
    inicial en /setup) y las herramientas explican qué falta;
  * textos en es/en/fr/it: KASAII_LANG al arrancar y X-Kasaii-Lang / Accept-Language en cada llamada.

Todas las operaciones de archivos se hacen DENTRO del contenedor con 'docker exec': el servidor
nunca toca el disco del host (evita ataques con symlinks en el workspace compartido).
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime as _dt
import hmac
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import i18n
import provision as P
from i18n import M, t

from mcp.server import transport_security as _ts
from mcp.server.fastmcp import Context, FastMCP
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse

# ----------------------------------------------------------------- rutas y configuración
ROOT = Path(__file__).resolve().parent.parent          # <IA>/MCP/sandbox
MCP_JSON = ROOT / "mcp.json"
ENV_FILE = ROOT / "mcp-sandbox.env"
LOCK_FILE = ROOT / "mcp-sandbox.lock"
SETUP_HTML = ROOT / "web" / "setup.html"

HOST = "127.0.0.1"          # fijo: solo loopback
DEFAULT_PORT = 8095
FALLBACK_RANGE = range(10100, 10200)
LANG = i18n.norm(os.environ.get("KASAII_LANG")) or "en"


def env_vals() -> dict:
    return P.load_env(ENV_FILE)


def cfg(key: str, default: str = "") -> str:
    return os.environ.get(key) or env_vals().get(key, default)


CONTAINER = cfg("SANDBOX_CONTAINER", P.DEFAULT_CONTAINER)
FW_CONTAINER = cfg("SANDBOX_FW_CONTAINER", P.DEFAULT_FW)
STOP_ON_EXIT = cfg("SANDBOX_STOP_ON_EXIT", "1").lower() not in ("0", "false", "no")
TOKEN = cfg("MCP_SANDBOX_TOKEN").strip()
WORKSPACE = "/workspace"

DEFAULT_TIMEOUT = 120
MAX_TIMEOUT = 900
MAX_OUTPUT = 20_000
MAX_READ = 200_000
MAX_WRITE = 1_000_000
MAX_LIST = 500

DK = P.Docker()
PORT = 0
SETUP_PENDING = False
_state_lock = threading.RLock()


def log(msg) -> None:
    print(f"[sandbox] {i18n.render(msg, LANG)}", flush=True)


def isolated() -> bool:
    return cfg("SANDBOX_ISOLATED", "1") != "0"


def setup_url() -> str:
    return f"http://{HOST}:{PORT}/setup"


class SandboxError(Exception):
    def __init__(self, msg):
        super().__init__(i18n.render(msg))
        self.msg = msg


# --------------------------------------------------------------- estado: ¿falta configurar?
def set_pending(pending: bool) -> None:
    """Anuncia (o quita) `setup_url` en mcp.json cuando cambia el estado."""
    global SETUP_PENDING
    with _state_lock:
        if pending != SETUP_PENDING and PORT:
            SETUP_PENDING = pending
            write_mcp_json(PORT)
        else:
            SETUP_PENDING = pending


def refresh_setup_state() -> None:
    """Tras abrir el puerto: abre Docker Desktop si hace falta, mira si todo está creado y arranca los contenedores."""
    if not DK.find():
        set_pending(True)
        return
    if not DK.detect(8):
        set_pending(True)                             # mientras Docker no responda, la página de configuración lo explica
        if P.launch_desktop():
            log(M("Docker no responde; abriendo Docker Desktop..."))
        if not P.wait_daemon(DK, 180):
            return                                    # sin saber el estado: las herramientas explicarán qué pasa
    st = DK.status(CONTAINER, FW_CONTAINER)
    ready = st["image"] and st["sandbox"] and (st["fw"] or not isolated())
    set_pending(not ready)
    if ready:
        try:
            ensure_running(120)
            log(M("Sandbox listo."))
        except SandboxError as e:
            log(e.msg)


_ready_lock = threading.Lock()


def ensure_running(max_wait: float = 60) -> None:
    """Garantiza que el contenedor del sandbox está en marcha; si no puede, lanza SandboxError."""
    if DK.mode and DK.running(CONTAINER):
        return
    with _ready_lock:
        if DK.mode and DK.running(CONTAINER):
            return
        if not DK.find():
            set_pending(True)
            raise SandboxError(M("Docker no está instalado. Abre la configuración inicial de Docker Sandbox en KASAII para continuar ({url}).", url=setup_url()))
        deadline = time.time() + max_wait
        launched = False
        while not DK.detect(8):
            if time.time() > deadline:
                raise SandboxError(M("Docker no responde. Arranca Docker (Docker Desktop en macOS y Windows, «sudo systemctl start docker» en Linux) y comprueba que tu usuario está en el grupo «docker»."))
            if not launched:
                launched = P.launch_desktop()
            time.sleep(2)
        if DK.running(CONTAINER):
            return
        if not (DK.exists(CONTAINER) and DK.image_exists()):
            set_pending(True)
            raise SandboxError(M("El sandbox no está configurado todavía. Abre la configuración inicial de Docker Sandbox en KASAII ({url}).", url=setup_url()))
        fw_started = False
        if DK.exists(FW_CONTAINER) and not DK.running(FW_CONTAINER):
            r = DK.capture(["start", FW_CONTAINER], 60)
            if r[0] != 0:
                raise SandboxError(M("No se pudo arrancar «{name}»: {error}", name=FW_CONTAINER, error=r[2].strip()))
            fw_started = True
        # el sandbox comparte la red del sidecar: si éste se reinició, hay que reiniciarlo también
        r = DK.capture(["restart", "-t", "2", CONTAINER] if fw_started and DK.running(CONTAINER) else ["start", CONTAINER], 60)
        if r[0] != 0:
            raise SandboxError(M("No se pudo arrancar «{name}»: {error}", name=CONTAINER, error=r[2].strip()))
        log(M("Contenedores del sandbox en marcha."))


def stop_containers() -> None:
    if STOP_ON_EXIT and DK.mode:
        P.stop_containers(DK, CONTAINER, FW_CONTAINER)
        log(M("Contenedores del sandbox detenidos."))


def _exec(cmd: list, timeout: float, stdin: str | None = None):
    ensure_running(60)
    args = ["exec"] + (["-i"] if stdin is not None else []) + ["-w", WORKSPACE, CONTAINER] + cmd
    return DK.capture(args, timeout, stdin)


# --------------------------------------------------------------------- MCP + herramientas
# El Origin de las extensiones del navegador (moz-extension://, chrome-extension://) no lo puede
# enviar una página web; se acepta. El resto de comprobaciones (Host, Origin web) siguen activas.
_orig_validate_origin = _ts.TransportSecurityMiddleware._validate_origin


def _validate_origin_allow_extensions(self, origin):
    if origin and origin.startswith(("moz-extension://", "chrome-extension://")):
        return True
    return _orig_validate_origin(self, origin)


_ts.TransportSecurityMiddleware._validate_origin = _validate_origin_allow_extensions

mcp = FastMCP("Docker Sandbox Bridge", host=HOST)


def _lang(ctx) -> str:
    """Idioma de la llamada: X-Kasaii-Lang, si no Accept-Language, si no KASAII_LANG."""
    try:
        h = ctx.request_context.request.headers
        return i18n.pick_lang(h.get("x-kasaii-lang") or h.get("accept-language"), LANG)
    except Exception:  # noqa: BLE001
        return LANG


def _truncate(text: str, limit: int = MAX_OUTPUT) -> str:
    if len(text) <= limit:
        return text
    head = limit // 4
    return f"{text[:head]}\n...[{len(text) - limit} characters omitted]...\n{text[-(limit - head):]}"


def _abs_path(filepath: str) -> str:
    return filepath if filepath.startswith("/") else f"{WORKSPACE}/{filepath}"


def _run_in_sandbox(command: str, timeout: int, lang: str) -> str:
    try:
        timeout = max(1, min(int(timeout), MAX_TIMEOUT))
        rc, out, err = _exec(["timeout", "-k", "5", str(timeout), "bash", "-c", "umask 000\n" + command], timeout + 20)
    except subprocess.TimeoutExpired:
        return t("Error: el cliente de docker no respondió a tiempo.", lang)
    except SandboxError as e:
        return i18n.render(e.msg, lang)
    except Exception as e:  # noqa: BLE001
        return t("Error al ejecutar el comando en el sandbox: {error}", lang, error=e)
    res = f"STDOUT:\n{_truncate(out)}\nSTDERR:\n{_truncate(err)}"
    if rc == 124:
        res += f"\n[Timeout: command killed after {timeout}s]"
    elif rc != 0:
        res += f"\n[Exit code: {rc}]"
    return res


@mcp.tool()
async def run_in_sandbox(command: str, timeout: int = DEFAULT_TIMEOUT, ctx: Context = None) -> str:
    """Run a bash command inside the Debian 12 Docker sandbox (runs as root, has internet
    access, cannot reach the local network). The working directory is /workspace, which is
    persistent. You can use apt-get, pip, npm, git, etc. directly (no sudo needed).
    Commands are killed after `timeout` seconds (default 120, max 900). For long-running
    processes (servers), run them in the background with all output redirected, e.g.
    `nohup python3 app.py > /workspace/app.log 2>&1 &`, otherwise the call will hang."""
    return await asyncio.to_thread(_run_in_sandbox, command, timeout, _lang(ctx))


def _list_files(lang: str) -> str:
    script = (
        "find /workspace \\( -name node_modules -o -name .git -o -name __pycache__ "
        "-o -name venv -o -name .venv \\) -prune -o -type f -printf '%P\\t%s\\n' "
        f"| sort | head -n {MAX_LIST + 1}"
    )
    try:
        rc, out, err = _exec(["bash", "-c", script], 30)
    except SandboxError as e:
        return i18n.render(e.msg, lang)
    except Exception as e:  # noqa: BLE001
        return t("Error al listar los archivos: {error}", lang, error=e)
    if rc != 0:
        return t("Error al listar los archivos: {error}", lang, error=err.strip())
    lines = [x for x in out.splitlines() if x]
    if not lines:
        return t("/workspace está vacío.", lang)
    rows = [f"{n} ({s} bytes)" for n, _, s in (x.partition("\t") for x in lines[:MAX_LIST])]
    return "Files in /workspace:\n" + "\n".join(rows) + (f"\n[list truncated at {MAX_LIST}]" if len(lines) > MAX_LIST else "")


@mcp.tool()
async def list_workspace_files(ctx: Context = None) -> str:
    """List files in the persistent /workspace directory (with sizes). Skips .git,
    node_modules, venv and __pycache__ directories."""
    return await asyncio.to_thread(_list_files, _lang(ctx))


_READ_SCRIPT = r'''
p=$(realpath -m -- "$1")
case "$p" in /workspace|/workspace/*) ;; *) echo "Access denied: outside /workspace" >&2; exit 4;; esac
[ -f "$p" ] || { echo "Not a regular file: $p" >&2; exit 5; }
head -c "$2" -- "$p"
'''


def _read_file(filepath: str, lang: str) -> str:
    try:
        rc, out, err = _exec(["bash", "-c", _READ_SCRIPT, "_", _abs_path(filepath), str(MAX_READ + 1)], 30)
    except SandboxError as e:
        return i18n.render(e.msg, lang)
    except Exception as e:  # noqa: BLE001
        return t("Error al leer el archivo: {error}", lang, error=e)
    if rc != 0:
        return t("Error al leer el archivo: {error}", lang, error=err.strip() or f"exit code {rc}")
    if len(out) > MAX_READ:
        return out[:MAX_READ] + f"\n[file truncated at {MAX_READ} characters]"
    return out


@mcp.tool()
async def read_sandbox_file(filepath: str, ctx: Context = None) -> str:
    """Read a text file from /workspace (relative paths are relative to /workspace)."""
    return await asyncio.to_thread(_read_file, filepath, _lang(ctx))


_WRITE_SCRIPT = r'''
umask 000
p=$(realpath -m -- "$1")
case "$p" in /workspace/*) ;; *) echo "Access denied: outside /workspace" >&2; exit 4;; esac
mkdir -p -- "$(dirname -- "$p")" || exit 6
if [ "$2" = "1" ]; then cat >> "$p"; else cat > "$p"; fi
'''


def _write_file(filepath: str, content: str, append: bool, lang: str) -> str:
    size = len(content.encode("utf-8"))
    if size > MAX_WRITE:
        return t("Error: contenido demasiado grande ({size} bytes, máximo {max}).", lang, size=size, max=MAX_WRITE)
    try:
        rc, _, err = _exec(["bash", "-c", _WRITE_SCRIPT, "_", _abs_path(filepath), "1" if append else "0"], 30, stdin=content)
    except SandboxError as e:
        return i18n.render(e.msg, lang)
    except Exception as e:  # noqa: BLE001
        return t("Error al escribir el archivo: {error}", lang, error=e)
    if rc != 0:
        return t("Error al escribir el archivo: {error}", lang, error=err.strip() or f"exit code {rc}")
    return f"{'Appended' if append else 'Wrote'} {size} bytes to {_abs_path(filepath)}"


@mcp.tool()
async def write_sandbox_file(filepath: str, content: str, append: bool = False, ctx: Context = None) -> str:
    """Write (or append to) a text file inside /workspace, creating parent directories.
    Prefer this over shell heredocs for source code. Relative paths are relative to /workspace."""
    return await asyncio.to_thread(_write_file, filepath, content, append, _lang(ctx))


# ------------------------------------------------- configuración inicial (/setup) y su API
SETUP_STEPS = [("docker", M("Comprobar Docker")), ("image", M("Construir la imagen del sandbox")),
               ("containers", M("Crear los contenedores")), ("verify", M("Verificar la instalación"))]
JOB = P.Job(SETUP_STEPS)
SEC_HEADERS = {
    "Cache-Control": "no-store",
    # sin X-Frame-Options: KASAII la incrusta; solo se permiten páginas de este equipo
    "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                               "frame-ancestors http://127.0.0.1:* http://localhost:*",
}


def _host_ok(request: Request) -> bool:
    return request.headers.get("host", "").lower() in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")


def _origin_ok(request: Request) -> bool:
    o = request.headers.get("origin")
    return not o or o.lower() in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")


def _api_lang(request: Request) -> str:
    return i18n.norm(request.query_params.get("lang")) or LANG


def _json(obj, code: int = 200) -> JSONResponse:
    return JSONResponse(obj, status_code=code, headers=SEC_HEADERS)


def setup_preflight() -> dict:
    st = DK.status(CONTAINER, FW_CONTAINER)
    docker = "ready" if st["daemon"] else ("installed" if st["cli"] else "missing")
    return {"mode": "setup", "os": sys.platform, "windows": P.IS_WIN, "mac": P.IS_MAC, "docker": docker,
            "image": st["image"], "sandbox": st["sandbox"], "isolate": isolated(), "has_token": bool(TOKEN),
            "workspace": P.default_workspace(ROOT, env_vals(), DK), "install_dir": str(ROOT),
            "legacy": False, "existing": False, "admin": "n/a", "needs_password": False, "lang": LANG}


def _setup_funcs(opts: dict) -> dict:
    def docker():
        if DK.detect(15):
            return M("Docker ya está listo")
        if not DK.find():
            raise P.SetupError(M("Docker no está instalado. Instálalo desde el aviso de KASAII («necesita instalar Docker») y pulsa «Comprobar de nuevo»."))
        JOB.emit(M("Docker está instalado pero no responde: intentando arrancarlo..."))
        P.launch_desktop()
        if not P.wait_daemon(DK, 240, JOB.emit):
            raise P.SetupError(M("Docker no responde. Arranca Docker (Docker Desktop en macOS y Windows, «sudo systemctl start docker» en Linux) y comprueba que tu usuario está en el grupo «docker»."))
        return M("Docker ya está listo")

    def image():
        return P.build_image(DK, ROOT, JOB)

    def containers():
        res = P.create_containers(DK, opts["workspace"], opts["isolate"], JOB, CONTAINER, FW_CONTAINER)
        P.update_env(ENV_FILE, {"SANDBOX_WORKSPACE": str(Path(opts["workspace"]).expanduser()),
                                "SANDBOX_ISOLATED": "1" if opts["isolate"] else "0"})
        return res

    def verify():
        problems = P.verify(DK, opts["isolate"], JOB, CONTAINER)
        set_pending(False)
        JOB.result.update({"install_dir": str(ROOT), "workspace": str(Path(opts["workspace"]).expanduser()),
                           "isolated": opts["isolate"], "mode": "setup"})
        return ("warn", M("Avisos: {list}", list=problems)) if problems else M("Todo correcto")

    return {"docker": docker, "image": image, "containers": containers, "verify": verify}


@mcp.custom_route("/setup", methods=["GET"])
async def setup_page(request: Request):
    if not _host_ok(request):
        return PlainTextResponse("Forbidden", status_code=403)
    html = SETUP_HTML.read_text(encoding="utf-8").replace("__LANG__", LANG).replace("__BASE__", "/setup/api").replace("__MODE__", "setup")
    return HTMLResponse(html, headers=SEC_HEADERS)


@mcp.custom_route("/setup/api/i18n", methods=["GET"])
async def setup_i18n(request: Request):
    if not _host_ok(request):
        return _json({"error": "host"}, 403)
    return _json(i18n.table(_api_lang(request)))


@mcp.custom_route("/setup/api/preflight", methods=["GET"])
async def setup_preflight_route(request: Request):
    if not _host_ok(request):
        return _json({"error": "host"}, 403)
    return _json(await asyncio.to_thread(setup_preflight))


@mcp.custom_route("/setup/api/state", methods=["GET"])
async def setup_state(request: Request):
    if not _host_ok(request):
        return _json({"error": "host"}, 403)
    try:
        since = int(request.query_params.get("since", "0"))
    except ValueError:
        since = 0
    return _json(JOB.snapshot(since, _api_lang(request)))


@mcp.custom_route("/setup/api/start", methods=["POST"])
async def setup_start(request: Request):
    # cabecera propia (X-Sandbox-UI): una página web ajena no puede enviarla sin permiso CORS
    if not _host_ok(request) or not _origin_ok(request) or request.headers.get("x-sandbox-ui") != "1":
        return _json({"error": "forbidden"}, 403)
    lang = _api_lang(request)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    ws = str(body.get("workspace", "")).strip()
    if not ws:
        return _json({"error": t("Indica la carpeta de trabajo (workspace).", lang)}, 400)
    with JOB.lock:
        if JOB.phase == "running":
            return _json({"error": t("Ya hay una instalación en curso.", lang)}, 409)
        JOB.reset()
        JOB.phase = "running"
    opts = {"workspace": ws, "isolate": bool(body.get("isolate", True))}
    threading.Thread(target=lambda: P.run_steps(JOB, _setup_funcs(opts)), daemon=True).start()
    return _json({"ok": True})


# ------------------------------------------------------------------ autenticación del /mcp
class _BearerAuth:
    """Middleware ASGI mínimo: exige 'Authorization: Bearer <token>' solo en /mcp (la página de
    configuración se muestra dentro de KASAII, que no le pasa el token)."""

    def __init__(self, app, token: str):
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (scope["path"] == "/mcp" or scope["path"].startswith("/mcp/")):
            supplied = dict(scope["headers"]).get(b"authorization", b"")
            if not hmac.compare_digest(supplied, self.expected):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"text/plain"), (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": b"Unauthorized"})
                return
        await self.app(scope, receive, send)


# --------------------------------------------------------- instancia, puerto y mcp.json
_lock_fh = None
_json_lock = threading.Lock()


def acquire_lock() -> bool:
    """Bloqueo exclusivo mientras viva el proceso (se libera solo aunque muera con taskkill/SIGKILL)."""
    global _lock_fh
    fh = open(LOCK_FILE, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    _lock_fh = fh
    return True


def _read_mcp_json() -> dict:
    try:
        data = json.loads(MCP_JSON.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def preferred_port() -> int:
    data = _read_mcp_json()
    for getter in (lambda: int(data["port"]), lambda: urlparse(data["url"]).port):
        try:
            p = getter()
            if p and 1024 <= p <= 65535:
                return p
        except (KeyError, TypeError, ValueError):
            pass
    return DEFAULT_PORT


def _try_bind(port: int):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, port))
        s.listen(128)
        return s
    except OSError:
        s.close()
        return None


def open_socket(preferred: int):
    for p in [preferred, *FALLBACK_RANGE, 0]:
        s = _try_bind(p)
        if s:
            port = s.getsockname()[1]
            if port != preferred:
                log(M("El puerto {old} está ocupado; uso el {new}.", old=preferred, new=port))
            return s, port
    raise SystemExit(t("No se pudo abrir ningún puerto local.", LANG))


def write_mcp_json(port: int) -> None:
    """Escritura atómica; conserva `enabled` y las claves desconocidas."""
    with _json_lock:
        data = _read_mcp_json()
        data.update({
            "name": ROOT.name,
            "display_name": i18n.MCP_NAME, "description": i18n.MCP_DESC,
            "url": f"http://{HOST}:{port}/mcp", "port": port, "pid": os.getpid(),
            "started_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        })
        data.setdefault("enabled", True)
        data.setdefault("icon", "🖥️")
        if TOKEN:
            data["auth"] = {"type": "bearer", "token_env": "MCP_SANDBOX_TOKEN"}
        else:
            data.pop("auth", None)
        if SETUP_PENDING:
            data["setup_url"] = f"http://{HOST}:{port}/setup"
        else:
            data.pop("setup_url", None)
        tmp = MCP_JSON.with_name(MCP_JSON.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for attempt in range(5):                  # en Windows, un lector puede tener el fichero abierto un instante
            try:
                os.replace(tmp, MCP_JSON)
                break
            except PermissionError:
                time.sleep(0.2)


def check() -> int:
    mode = DK.detect(15)
    st = DK.status(CONTAINER, FW_CONTAINER) if mode else {}
    info = {"folder": str(ROOT), "docker": DK.exe, "daemon": bool(mode), "sandbox_exists": bool(st.get("sandbox")),
            "token": bool(TOKEN), "preferred_port": preferred_port(), "lang": LANG}
    print(json.dumps(info))
    return 0


def main() -> int:
    global PORT, SETUP_PENDING
    ap = argparse.ArgumentParser(description="Docker Sandbox MCP server for KASAII")
    ap.add_argument("--check", action="store_true", help="print the installation status as JSON and exit")
    ap.add_argument("--port", type=int, help="preferred port (overrides mcp.json)")
    args = ap.parse_args()
    if args.check:
        return check()

    if not acquire_lock():
        print(t("ERROR: ya hay otra instancia del servidor sandbox en marcha (bloqueo: {lock}). Páralo antes de arrancar otro.", LANG,
                lock=LOCK_FILE), file=sys.stderr, flush=True)
        return 2

    import uvicorn

    sock, PORT = open_socket(args.port or preferred_port())
    SETUP_PENDING = not DK.find()
    app = mcp.streamable_http_app()
    if TOKEN:
        app = _BearerAuth(app, TOKEN)

    class _Server(uvicorn.Server):
        # Gestionamos nosotros SIGTERM/SIGINT para poder limpiar (uvicorn re-lanza la señal al salir)
        def install_signal_handlers(self):  # uvicorn < 0.29
            pass

        @contextlib.contextmanager
        def capture_signals(self):  # uvicorn >= 0.29
            yield

    try:
        config = uvicorn.Config(app, log_level="info", timeout_graceful_shutdown=5)
    except TypeError:
        config = uvicorn.Config(app, log_level="info")
    server = _Server(config)

    def _stop(*_):
        server.should_exit = True

    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _stop)

    def _publish():
        for _ in range(300):          # espera a que uvicorn esté sirviendo; después, mcp.json
            if server.started or server.should_exit:
                break
            time.sleep(0.1)
        if server.started:
            write_mcp_json(PORT)
            log(M("Servidor MCP escuchando en http://{host}:{port}/mcp (mcp.json actualizado)", host=HOST, port=PORT))
            refresh_setup_state()

    threading.Thread(target=_publish, daemon=True).start()
    try:
        server.run(sockets=[sock])
    finally:
        stop_containers()
    return 0


if __name__ == "__main__":
    sys.exit(main())
