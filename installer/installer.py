#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Instalador del servidor MCP «sandbox» para KASAII (Linux, macOS y Windows). Solo librería estándar.

Dos modos:
  * Catálogo de KASAII (sin interacción, sin sudo, sin servicios; ligero):
        install.sh --home <carpeta> --no-service -y        install.ps1 -Target <carpeta> -NoService
    Deja el servidor listo (código, .venv, configuración). Docker, la imagen y los contenedores se
    preparan después en la configuración inicial (setup_url), con KASAII o desde el navegador.
  * Manual (doble clic o sin argumentos): una página web en localhost (puerto > 10000, con
    autodescubrimiento) que lo instala TODO, incluido Docker si falta.

Opciones: --dry-run  --no-browser  --uninstall  --service  --token/--no-token  --lang xx
"""
from __future__ import annotations

import argparse
import http.server
import json
import os
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAYLOAD = HERE.parent / "payload"
sys.path.insert(0, str(PAYLOAD / "src"))

import i18n  # noqa: E402
import provision as P  # noqa: E402
from i18n import M, t  # noqa: E402
from provision import RebootRequired, SetupError  # noqa: E402

IS_WIN, IS_MAC, IS_LINUX = P.IS_WIN, P.IS_MAC, P.IS_LINUX
LANG = i18n.detect_lang()
i18n.set_lang(LANG)

IA_DIR = Path(os.environ.get("IA_DIR") or (Path.home() / "IA"))
INSTALL_DIR = IA_DIR / "MCP" / "sandbox"
LAUNCHER = "start-mcp-sandbox.bat" if IS_WIN else "start-mcp-sandbox.sh"
CONTAINER, FW = P.DEFAULT_CONTAINER, P.DEFAULT_FW
DEFAULT_PORT = 8095
SERVICE_NAME, SERVICE_LABEL, TASK_NAME = "mcp-sandbox", "org.kasaii.mcp-sandbox", "KASAII-MCP-sandbox"
OPT: dict = {"workspace": "", "isolate": True, "token": None, "service": False, "headless": False}
ADMIN: dict = {"mode": "none", "password": None}
DRY = False

MANUAL_STEPS = [("system", M("Comprobar el sistema")), ("docker", M("Docker")), ("legacy", M("Limpiar versiones anteriores")),
                ("files", M("Copiar archivos")), ("image", M("Construir la imagen del sandbox")),
                ("containers", M("Crear los contenedores")), ("python", M("Entorno Python del servidor")),
                ("config", M("Escribir la configuración")), ("verify", M("Verificar la instalación"))]
CATALOG_STEPS = [s for s in MANUAL_STEPS if s[0] in ("system", "legacy", "files", "python", "config")]
JOB = P.Job(MANUAL_STEPS)


# ------------------------------------------------------------------- permisos de administrador
def sudo_state() -> str:
    if IS_WIN:
        return "n/a"
    if os.geteuid() == 0:
        return "root"
    if not shutil.which("sudo"):
        return "none"
    return "nopass" if P.run_cmd(["sudo", "-n", "true"])[0] == 0 else "password"


def check_password(pw: str) -> bool:
    return P.run_cmd(["sudo", "-k", "-S", "-p", "", "-v"], input=pw + "\n")[0] == 0


def root_run(cmd, emit=None, quiet=False, timeout=None, input=None):
    """Ejecuta con permisos de administrador (solo en modo manual; el modo catálogo nunca usa sudo)."""
    emit = None if quiet else (emit or JOB.emit)
    mode = ADMIN["mode"]
    if mode == "root":
        return P.run_cmd(cmd, emit, input, timeout)
    if mode == "nopass":
        return P.run_cmd(["sudo", "-n"] + list(cmd), emit, input, timeout)
    if mode == "password" and ADMIN["password"]:
        return P.run_cmd(["sudo", "-S", "-p", ""] + list(cmd), emit, ADMIN["password"] + "\n" + (input or ""), timeout)
    raise SetupError(M("Se necesitan permisos de administrador y no se ha facilitado la contraseña."))


DK = P.Docker(root_run=root_run)


def run_elevated(exe: str, args: list) -> int:
    """Windows: ejecuta con elevación (aviso UAC del sistema) y devuelve el código de salida."""
    q = lambda s: "'" + str(s).replace("'", "''") + "'"       # noqa: E731
    ps = (f"$p = Start-Process -FilePath {q(exe)} -ArgumentList @({','.join(q(a) for a in args)}) "
          "-Verb RunAs -Wait -PassThru; exit $p.ExitCode")
    return P.run_cmd(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], JOB.emit)[0]


def download(url: str, dest: Path) -> None:
    JOB.emit(M("Descargando {url}", url=url))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "sandbox-installer"})
        with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got, mark = 0, 10
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if total and got * 100 // total >= mark:
                    JOB.emit(M("  {pct} % ({mb} MB)", pct=mark, mb=got >> 20))
                    mark += 10
        return
    except Exception as e:  # noqa: BLE001
        JOB.emit(M("  descarga directa fallida ({error}); reintentando con la herramienta del sistema", error=e))
    if IS_WIN:
        rc, _ = P.run_cmd(["powershell", "-NoProfile", "-Command",
                           f"[Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing -Uri '{url}' -OutFile '{dest}'"], JOB.emit)
    else:
        rc, _ = P.run_cmd(["curl", "-fL", "--retry", "3", "-o", str(dest), url], JOB.emit)
    if rc != 0:
        raise SetupError(M("No se pudo descargar {url}", url=url))


# ---------------------------------------------------------------------------- Docker
def install_docker_linux() -> None:
    osr: dict = {}
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                osr[k] = v.strip().strip('"')
    except OSError:
        pass
    ids = [osr.get("ID", "")] + osr.get("ID_LIKE", "").split()
    distro = "ubuntu" if "ubuntu" in ids else "debian" if "debian" in ids else None
    codename = (osr.get("UBUNTU_CODENAME") or osr.get("VERSION_CODENAME")) if distro == "ubuntu" else (osr.get("DEBIAN_CODENAME") or osr.get("VERSION_CODENAME"))
    if distro and codename and shutil.which("apt-get"):
        JOB.emit(M("Instalando Docker desde el repositorio oficial ({distro} {codename})...", distro=distro, codename=codename))
        script = f"""
set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y ca-certificates curl gnupg
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/{distro}/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/{distro} {codename} stable" > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
"""
        rc, _ = root_run(["sh", "-c", script])
    else:
        JOB.emit(M("Distribución sin soporte directo: usando el script oficial get.docker.com..."))
        rc, _ = root_run(["sh", "-c", "curl -fsSL https://get.docker.com | sh"])
    if rc != 0:
        raise SetupError(M("La instalación de Docker falló (revisa el registro)."))
    root_run(["systemctl", "enable", "--now", "docker"])
    root_run(["usermod", "-aG", "docker", os.environ.get("SUDO_USER") or os.environ.get("USER") or "root"])


def install_docker_mac() -> None:
    arch = "arm64" if platform.machine() == "arm64" else "amd64"
    tmp = Path(tempfile.mkdtemp(prefix="sandbox-docker-"))
    dmg, mnt = tmp / "Docker.dmg", "/Volumes/DockerInstall"
    download(f"https://desktop.docker.com/mac/main/{arch}/Docker.dmg", dmg)
    if P.run_cmd(["hdiutil", "attach", str(dmg), "-nobrowse", "-quiet", "-mountpoint", mnt], JOB.emit)[0] != 0:
        raise SetupError(M("No se pudo montar Docker.dmg"))
    try:
        rc, _ = root_run([f"{mnt}/Docker.app/Contents/MacOS/install", "--accept-license", f"--user={os.environ.get('USER', '')}"])
    finally:
        P.run_cmd(["hdiutil", "detach", mnt, "-quiet"])
        shutil.rmtree(tmp, ignore_errors=True)
    if rc != 0:
        raise SetupError(M("La instalación de Docker Desktop falló (revisa el registro)."))


def install_docker_windows() -> None:
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "amd64"
    if P.run_cmd(["wsl", "--status"])[0] != 0:
        JOB.emit(M("Instalando WSL 2 (Windows pedirá permisos de administrador)..."))
        rc = run_elevated("wsl.exe", ["--install", "--no-distribution"])
        if rc == 3010 or P.run_cmd(["wsl", "--status"])[0] != 0:
            raise RebootRequired(M("WSL 2 se ha instalado pero Windows necesita reiniciarse."))
    exe = Path(tempfile.mkdtemp(prefix="sandbox-docker-")) / "DockerDesktopInstaller.exe"
    download(f"https://desktop.docker.com/win/main/{arch}/Docker%20Desktop%20Installer.exe", exe)
    JOB.emit(M("Instalando Docker Desktop (Windows pedirá permisos de administrador)..."))
    rc = run_elevated(str(exe), ["install", "--quiet", "--accept-license", "--backend=wsl-2"])
    if rc == 3010:
        raise RebootRequired(M("Docker Desktop se ha instalado pero Windows necesita reiniciarse."))
    if rc != 0:
        raise SetupError(M("El instalador de Docker Desktop terminó con código {rc}.", rc=rc))
    P.ENV.update(P.extended_env())


def start_docker_engine() -> None:
    if IS_MAC or IS_WIN:
        P.launch_desktop()
    else:
        root_run(["systemctl", "enable", "--now", "docker"])


# ------------------------------------------------------------------------------ pasos
def step_system():
    JOB.emit(M("Sistema: {system} ({arch}), Python {py}", system=(platform.system() + " " + platform.release()).strip(), arch=platform.machine(), py=sys.version.split()[0]))
    JOB.emit(M("Carpeta de instalación: {dir}", dir=INSTALL_DIR))
    if not PAYLOAD.is_dir():
        raise SetupError(M("Falta la carpeta «payload» junto al instalador ({path}).", path=PAYLOAD))
    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    return f"{platform.system()} {platform.machine()}"


def step_docker():
    if DK.detect():
        return M("Docker ya está listo")
    if DK.exe:
        JOB.emit(M("Docker está instalado pero no responde: intentando arrancarlo..."))
    else:
        if IS_LINUX:
            install_docker_linux()
        elif IS_MAC:
            install_docker_mac()
        elif IS_WIN:
            install_docker_windows()
        else:
            raise SetupError(M("Sistema operativo no soportado."))
        P.ENV.update(P.extended_env())
    start_docker_engine()
    if not P.wait_daemon(DK, 300, JOB.emit):
        if IS_WIN:
            raise RebootRequired(M("Docker Desktop no responde todavía. Reinicia Windows y vuelve a ejecutar el instalador."))
        raise SetupError(M("Docker está instalado pero no responde. En macOS abre Docker Desktop una vez y acepta lo que pida."))
    return M("Docker ya está listo")


def remove_services() -> list:
    """Quita los servicios creados por versiones anteriores (o por --service)."""
    notes = []
    if IS_LINUX:
        unit = Path.home() / ".config/systemd/user" / f"{SERVICE_NAME}.service"
        if unit.exists():
            env = dict(P.ENV, XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")
            for cmd in (["disable", "--now", f"{SERVICE_NAME}.service"], ["daemon-reload"]):
                if cmd[0] == "daemon-reload":
                    unit.unlink(missing_ok=True)
                subprocess.run(["systemctl", "--user"] + cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            notes.append(M("servicio systemd de usuario eliminado"))
    elif IS_MAC:
        plist = Path.home() / "Library/LaunchAgents" / f"{SERVICE_LABEL}.plist"
        if plist.exists():
            subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{SERVICE_LABEL}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            plist.unlink(missing_ok=True)
            notes.append(M("LaunchAgent eliminado"))
    elif IS_WIN:
        if P.run_cmd(["schtasks", "/Query", "/TN", TASK_NAME])[0] == 0:
            P.run_cmd(["schtasks", "/End", "/TN", TASK_NAME])
            P.run_cmd(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])
            notes.append(M("tarea programada eliminada"))
    return notes


def step_legacy():
    notes = [] if OPT["service"] else remove_services()
    fwunit = Path("/etc/systemd/system/sandbox-firewall.service")
    if IS_LINUX and fwunit.exists():
        old_fw = ("systemctl disable --now sandbox-firewall.service; "
                  "iptables -D DOCKER-USER -s 172.30.0.0/24 -j SANDBOX-FWD; iptables -D INPUT -s 172.30.0.0/24 -j SANDBOX-IN; "
                  "for c in SANDBOX-FWD SANDBOX-IN; do iptables -F $c; iptables -X $c; done; "
                  "rm -f /etc/systemd/system/sandbox-firewall.service /usr/local/sbin/sandbox-firewall.sh; systemctl daemon-reload; true")
        can_root = ADMIN["mode"] in ("root", "nopass") or (ADMIN["mode"] == "password" and ADMIN["password"])
        if not OPT["headless"] and can_root:
            root_run(["sh", "-c", old_fw])
            notes.append(M("firewall antiguo del host eliminado (ahora el aislamiento va en un contenedor)"))
        else:
            return ("warn", M("Queda el firewall antiguo del host (sandbox-firewall.service): es inofensivo; elimínalo con «sudo systemctl disable --now sandbox-firewall.service»."))
    return notes if notes else M("Nada que limpiar")


OLD_FILES = ["1_Create_image.sh", "2_Create_container.sh", "3_Install_MCP_Service.sh", "4_Setup_Firewall.sh",
             "common.sh", "install.sh", "uninstall.sh", "start_mcp.sh", "mcp_sandbox.py", "Dockerfile", "README.md"]


def step_files():
    for f in OLD_FILES:
        (INSTALL_DIR / f).unlink(missing_ok=True)
    count = 0
    for src in PAYLOAD.rglob("*"):
        rel = src.relative_to(PAYLOAD)
        if "__pycache__" in rel.parts:
            continue
        dst = INSTALL_DIR / rel
        if src.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
        elif not (rel == Path("mcp.json") and dst.exists()):       # mcp.json es del servidor/usuario: se fusiona después
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            count += 1
    for extra in ("LICENSE", "THIRD_PARTY.md"):
        if (HERE.parent / extra).exists():
            shutil.copy2(HERE.parent / extra, INSTALL_DIR / extra)
    if not IS_WIN:
        for f in ("start-mcp-sandbox.sh", "docker/fw.sh"):
            (INSTALL_DIR / f).chmod(0o755)
    return M("{n} archivos en {dir}", n=count, dir=INSTALL_DIR)


def step_image():
    return P.build_image(DK, INSTALL_DIR, JOB)


def step_containers():
    return P.create_containers(DK, OPT["workspace"], OPT["isolate"], JOB, CONTAINER, FW)


def venv_python() -> Path:
    return INSTALL_DIR / ".venv" / ("Scripts/python.exe" if IS_WIN else "bin/python")


def step_python():
    venv, py = INSTALL_DIR / ".venv", venv_python()
    base = os.environ.get("KASAII_PYTHON") or sys.executable
    if not py.exists():
        rc, _ = P.run_cmd([base, "-m", "venv", str(venv)], JOB.emit)
        if rc != 0 and not OPT["headless"] and shutil.which("apt-get"):
            JOB.emit(M("Falta el módulo venv: instalándolo..."))
            root_run(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "python3-venv", "python3-pip"])
            shutil.rmtree(venv, ignore_errors=True)
            rc, _ = P.run_cmd([base, "-m", "venv", str(venv)], JOB.emit)
        if rc != 0:
            raise SetupError(M("No se pudo crear el entorno virtual de Python."))
    rc, _ = P.run_cmd([str(py), "-m", "pip", "install", "--upgrade", "--prefer-binary", "--disable-pip-version-check", "mcp>=1.10,<2"], JOB.emit)
    if rc != 0:
        raise SetupError(M("No se pudo instalar la librería «mcp»."))
    shutil.rmtree(INSTALL_DIR / "venv", ignore_errors=True)    # venv de la versión anterior
    return M("mcp instalado en .venv")


def step_config():
    envp = INSTALL_DIR / "mcp-sandbox.env"
    env, old = P.load_env(envp), P.load_env(INSTALL_DIR / "mcp.env")      # mcp.env: versión anterior
    had_install = envp.exists() or bool(old) or (INSTALL_DIR / "mcp_sandbox.py").exists()
    tok = env.get("MCP_SANDBOX_TOKEN") or old.get("MCP_TOKEN")
    want = OPT["token"]
    if want is None:                         # sin indicación: se conserva lo que había; instalación nueva, con token
        want = bool(tok) if had_install else True
    tok = (tok or secrets.token_hex(32)) if want else None
    defaults = {"SANDBOX_CONTAINER": CONTAINER, "SANDBOX_FW_CONTAINER": FW, "SANDBOX_STOP_ON_EXIT": "1", "SANDBOX_ISOLATED": "1"}
    upd = {k: v for k, v in defaults.items() if k not in env}
    if not OPT["headless"]:
        upd["SANDBOX_WORKSPACE"] = str(Path(OPT["workspace"]).expanduser())
        upd["SANDBOX_ISOLATED"] = "1" if OPT["isolate"] else "0"
    upd["MCP_SANDBOX_TOKEN"] = tok
    P.update_env(envp, upd, remove=() if tok else ("MCP_SANDBOX_TOKEN",))
    (INSTALL_DIR / "mcp.env").unlink(missing_ok=True)

    mj = INSTALL_DIR / "mcp.json"
    try:
        data = json.loads(mj.read_text(encoding="utf-8-sig"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    try:
        port = int(data.get("port") or urllib.parse.urlparse(str(data.get("url", ""))).port or DEFAULT_PORT)
    except ValueError:
        port = DEFAULT_PORT
    data.update({"name": "sandbox", "display_name": i18n.MCP_NAME, "description": i18n.MCP_DESC,
                 "url": f"http://127.0.0.1:{port}/mcp", "port": port})
    data.setdefault("enabled", True)
    data.setdefault("icon", "🖥️")
    for k in ("schema", "transport", "path"):          # claves de una versión anterior
        data.pop(k, None)
    if tok:
        data["auth"] = {"type": "bearer", "token_env": "MCP_SANDBOX_TOKEN"}
    else:
        data.pop("auth", None)
    tmp = mj.with_name("mcp.json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, mj)
    JOB.result.update({"token": tok, "port": port})
    return M("mcp-sandbox.env y mcp.json escritos") if not tok else M("mcp-sandbox.env y mcp.json escritos (con token)")


def install_service():
    """Opcional (--service): para quien usa el servidor sin KASAII."""
    start = INSTALL_DIR / LAUNCHER
    if IS_LINUX:
        d = Path.home() / ".config/systemd/user"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{SERVICE_NAME}.service").write_text(
            f'[Unit]\nDescription=Docker Sandbox MCP\nAfter=network.target\n\n[Service]\nWorkingDirectory={INSTALL_DIR}\n'
            f'ExecStart=/bin/sh "{start}"\nRestart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n', encoding="utf-8")
        env = dict(P.ENV, XDG_RUNTIME_DIR=f"/run/user/{os.getuid()}")
        for cmd in (["daemon-reload"], ["enable", "--now", f"{SERVICE_NAME}.service"]):
            subprocess.run(["systemctl", "--user"] + cmd, env=env)
        P.run_cmd(["loginctl", "enable-linger", os.environ.get("USER", "")])
    elif IS_MAC:
        d = Path.home() / "Library/LaunchAgents"
        d.mkdir(parents=True, exist_ok=True)
        log = IA_DIR / "logs" / "mcp-sandbox.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        plist = d / f"{SERVICE_LABEL}.plist"
        plist.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            f'<plist version="1.0"><dict><key>Label</key><string>{SERVICE_LABEL}</string><key>ProgramArguments</key><array>'
            f'<string>/bin/sh</string><string>{start}</string></array><key>WorkingDirectory</key><string>{INSTALL_DIR}</string>'
            f'<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>StandardOutPath</key><string>{log}</string>'
            f'<key>StandardErrorPath</key><string>{log}</string></dict></plist>\n', encoding="utf-8")
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)])
    elif IS_WIN:
        P.run_cmd(["schtasks", "/Create", "/TN", TASK_NAME, "/TR", f'cmd /c "{start}"', "/SC", "ONLOGON", "/RL", "LIMITED", "/F"], JOB.emit)
        P.run_cmd(["schtasks", "/Run", "/TN", TASK_NAME])
    return M("Servicio instalado (opcional, para usar el servidor sin KASAII)")


def step_verify():
    py, server = str(venv_python()), str(INSTALL_DIR / "src" / "server.py")
    problems = []
    if P.run_cmd([py, "-X", "utf8", server, "--check"], JOB.emit, cwd=str(INSTALL_DIR))[0] != 0:
        problems.append(M("el servidor no pasa su autocomprobación"))
    problems += P.verify(DK, OPT["isolate"], JOB, CONTAINER)
    P.stop_containers(DK, CONTAINER, FW)
    JOB.emit(M("Contenedores detenidos: los arranca el servidor MCP cuando KASAII lo lance."))
    JOB.result.update({"install_dir": str(INSTALL_DIR), "launcher": LAUNCHER, "workspace": str(Path(OPT["workspace"]).expanduser()),
                       "isolated": OPT["isolate"], "mode": "installer"})
    return ("warn", M("Avisos: {list}", list=problems)) if problems else M("Todo correcto")


FUNCS = {"system": step_system, "docker": step_docker, "legacy": step_legacy, "files": step_files, "image": step_image,
         "containers": step_containers, "python": step_python, "config": step_config, "verify": step_verify}


# ----------------------------------------------------------------- modo catálogo (sin interfaz)
def catalog_install() -> int:
    ADMIN["mode"] = "none"                    # contrato: nada de sudo
    JOB.defs = CATALOG_STEPS + ([("service", M("Servicio (opcional)"))] if OPT["service"] else [])
    JOB.reset()
    funcs = dict(FUNCS, service=install_service)
    P.run_steps(JOB, funcs, DRY)
    if JOB.phase != "done":
        return 1                              # el último mensaje («ERROR: …») ya lo ha escrito run_steps
    if not P.Docker.find():
        print(t("Aviso: Docker no está instalado y el sandbox lo necesita. Instálalo desde el aviso de KASAII; después, la configuración inicial de «Docker Sandbox» preparará la imagen y los contenedores.", LANG), flush=True)
    else:
        print(t("Docker detectado. La imagen y los contenedores se preparan en la configuración inicial de «Docker Sandbox».", LANG), flush=True)
    print(t("Instalado en {dir}. Abre KASAII o pulsa ▶ en 🧠 → Servidores MCP.", LANG, dir=INSTALL_DIR), flush=True)
    return 0


# ------------------------------------------------------------------ modo manual (página web)
TOKEN = secrets.token_urlsafe(24)
PORT = 0
QUIT = threading.Event()
LAST = [time.time()]


def legacy_present() -> bool:
    unit = Path.home() / ".config/systemd/user" / f"{SERVICE_NAME}.service"
    return unit.exists() or (INSTALL_DIR / "mcp_sandbox.py").exists()


def preflight() -> dict:
    mode = DK.detect(8)
    docker = "ready" if mode else ("installed" if DK.exe else "missing")
    legacy_fw = IS_LINUX and Path("/etc/systemd/system/sandbox-firewall.service").exists()
    env = P.load_env(INSTALL_DIR / "mcp-sandbox.env")
    return {"mode": "installer", "os": f"{platform.system()} {platform.release()}", "arch": platform.machine(), "windows": IS_WIN,
            "docker": docker, "admin": ADMIN["mode"], "install_dir": str(INSTALL_DIR), "existing": (INSTALL_DIR / LAUNCHER).exists(),
            "legacy": legacy_present() or legacy_fw, "workspace": P.default_workspace(INSTALL_DIR, env, DK if mode else None),
            "isolate": env.get("SANDBOX_ISOLATED", "1") != "0",
            "has_token": _token_default(env),
            "needs_password": ADMIN["mode"] == "password" and (docker != "ready" or legacy_fw)}


def _token_default(env: dict) -> bool:
    """Instalación nueva: token marcado. Si ya había una instalación, se conserva lo que tenía."""
    had = bool(env) or (INSTALL_DIR / "mcp.env").exists() or (INSTALL_DIR / "mcp_sandbox.py").exists()
    tok = env.get("MCP_SANDBOX_TOKEN") or P.load_env(INSTALL_DIR / "mcp.env").get("MCP_TOKEN")
    return bool(tok) if had else True


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "SandboxInstaller"

    def log_message(self, *a):
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj).encode())

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "").lower() in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _authed(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN)

    def do_GET(self):
        LAST[0] = time.time()
        if not self._host_ok():
            return self._json(403, {"error": "host"})
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        lang = i18n.norm(q.get("lang", [""])[0]) or LANG
        if u.path == "/":
            if not secrets.compare_digest(q.get("t", [""])[0], TOKEN):
                return self._send(403, t("Abre el enlace completo que muestra el instalador.", lang).encode(), "text/plain")
            html = (PAYLOAD / "web" / "setup.html").read_text(encoding="utf-8")
            html = html.replace("__TOKEN__", TOKEN).replace("__BASE__", "/api").replace("__MODE__", "installer").replace("__LANG__", LANG)
            return self._send(200, html.encode(), "text/html")
        if not self._authed():
            return self._json(403, {"error": "token"})
        if u.path == "/api/i18n":
            return self._json(200, i18n.table(lang))
        if u.path == "/api/preflight":
            return self._json(200, preflight())
        if u.path == "/api/state":
            try:
                since = int(q.get("since", ["0"])[0])
            except ValueError:
                since = 0
            return self._json(200, JOB.snapshot(since, lang))
        self._json(404, {"error": "not found"})

    def do_POST(self):
        LAST[0] = time.time()
        if not self._host_ok() or not self._authed():
            return self._json(403, {"error": "forbidden"})
        lang = i18n.norm(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("lang", [""])[0]) or LANG
        path = urllib.parse.urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._json(400, {"error": "JSON"})
        if path == "/api/quit":
            QUIT.set()
            return self._json(200, {"ok": True})
        if path == "/api/start":
            if JOB.phase == "running":
                return self._json(409, {"error": t("Ya hay una instalación en curso.", lang)})
            ws = str(body.get("workspace", "")).strip()
            if not ws:
                return self._json(400, {"error": t("Indica la carpeta de trabajo (workspace).", lang)})
            info = preflight()
            pw = body.get("password") or None
            if info["needs_password"] and not pw and info["docker"] != "ready":
                return self._json(400, {"error": t("Se necesita la contraseña de administrador para instalar Docker.", lang)})
            if pw and ADMIN["mode"] == "password" and not check_password(pw):
                return self._json(400, {"error": t("La contraseña de administrador no es correcta.", lang)})
            ADMIN["password"] = pw
            OPT.update(workspace=ws, isolate=bool(body.get("isolate", True)), token=bool(body.get("token")), headless=False)
            JOB.defs = MANUAL_STEPS
            JOB.reset()
            JOB.phase = "running"
            threading.Thread(target=_manual_thread, daemon=True).start()
            return self._json(200, {"ok": True})
        self._json(404, {"error": "not found"})


def _manual_thread():
    try:
        P.run_steps(JOB, FUNCS, DRY)
        if JOB.phase == "done":
            JOB.emit(M("Instalación completada."))
    finally:
        ADMIN["password"] = None


class Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = not IS_WIN        # en Windows SO_REUSEADDR permitiría compartir un puerto ocupado
    daemon_threads = True


def start_server() -> Server:
    global PORT
    for p in range(10001, 11001):            # autodescubrimiento: primer puerto libre por encima de 10000
        try:
            srv = Server(("127.0.0.1", p), Handler)
            PORT = p
            return srv
        except OSError:
            continue
    raise SystemExit(t("No hay ningún puerto libre entre 10001 y 11000.", LANG))


def manual_install(no_browser: bool) -> int:
    ADMIN["mode"] = sudo_state()
    srv = start_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{PORT}/?t={TOKEN}"
    print("\n" + t("Instalador del sandbox MCP — abre esta dirección si no se abre sola:", LANG) + f"\n  {url}\n", flush=True)
    if not no_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    try:
        while not QUIT.is_set():
            idle = time.time() - LAST[0]
            if (JOB.phase in ("done", "reboot") and idle > 300) or (JOB.phase in ("idle", "error") and idle > 1800):
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    time.sleep(0.5)
    srv.shutdown()
    print(t("Instalador cerrado.", LANG))
    return 0 if JOB.phase == "done" else 1


# ------------------------------------------------------------------------ desinstalación
def uninstall() -> int:
    """Quita contenedores, imagen, servicios y la carpeta (conserva workspace/, que son datos del usuario)."""
    print(t("Desinstalando el sandbox...", LANG), flush=True)
    remove_services()
    if DK.detect(10):
        for name in (CONTAINER, FW):
            DK.run(["rm", "-f", name])
        DK.run(["rmi", P.IMAGE])
        DK.run(["network", "rm", "sandbox-net"])
    else:
        print(t("Docker no está accesible: no se han podido quitar contenedores ni imagen.", LANG), flush=True)
    if INSTALL_DIR.is_dir():
        for item in INSTALL_DIR.iterdir():
            if item.name == "workspace":
                continue
            shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink(missing_ok=True)
        if not any(INSTALL_DIR.iterdir()):
            INSTALL_DIR.rmdir()
    print(t("Hecho. Tus archivos de trabajo no se han borrado.", LANG), flush=True)
    return 0


def main() -> int:
    global DRY, INSTALL_DIR, LANG
    ap = argparse.ArgumentParser(description="Docker Sandbox MCP installer for KASAII")
    ap.add_argument("--home", "--target", dest="target")
    ap.add_argument("-y", "--yes", action="store_true")
    ap.add_argument("--service", action="store_true")
    ap.add_argument("--no-service", action="store_true")
    ap.add_argument("--token", dest="token", action="store_true", default=None)
    ap.add_argument("--no-token", dest="token", action="store_false")
    ap.add_argument("--lang")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    args, _ = ap.parse_known_args()
    if args.lang and i18n.norm(args.lang):
        LANG = i18n.norm(args.lang)
        i18n.set_lang(LANG)
    target = args.target or os.environ.get("KASAII_TARGET")
    if target:
        INSTALL_DIR = Path(target).expanduser()
    DRY = args.dry_run
    OPT.update(service=args.service and not args.no_service, token=args.token)
    headless = bool(args.target or args.yes or os.environ.get("KASAII") == "1")
    OPT["headless"] = headless
    if args.uninstall:
        return uninstall()
    if headless:
        OPT["workspace"] = str(INSTALL_DIR / "workspace")
        return catalog_install()
    return manual_install(args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
