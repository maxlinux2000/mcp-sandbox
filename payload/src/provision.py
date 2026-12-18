# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Aprovisionamiento del sandbox: detectar Docker, construir la imagen y crear los contenedores.

Lo usan el servidor (configuración inicial en /setup) y el instalador manual.
Nada de esto necesita permisos de administrador. Solo librería estándar.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from i18n import M, Msg, render

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
CNW = 0x08000000 if IS_WIN else 0          # CREATE_NO_WINDOW

IMAGE = "sandbox-debian"
DEFAULT_CONTAINER = "sandbox"
DEFAULT_FW = "sandbox-fw"
CAPS = ["CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETUID", "SETFCAP", "SYS_CHROOT", "NET_BIND_SERVICE"]
PING_SYSCTL = "net.ipv4.ping_group_range=0 2147483647"


def extended_env() -> dict:
    """Entorno con los sitios habituales de 'docker' en el PATH (KASAII puede abrirse desde un icono)."""
    env = os.environ.copy()
    if IS_MAC:
        extra = ["/usr/local/bin", "/opt/homebrew/bin", str(Path.home() / ".docker" / "bin"),
                 "/Applications/Docker.app/Contents/Resources/bin"]
    elif IS_WIN:
        extra = [r"C:\Program Files\Docker\Docker\resources\bin"]
    else:
        extra = ["/usr/local/bin", "/usr/bin"]
    cur = env.get("PATH", "")
    env["PATH"] = os.pathsep.join([cur] + [e for e in extra if e not in cur.split(os.pathsep)])
    return env


ENV = extended_env()
DOCKER_CANDIDATES = [
    "/usr/local/bin/docker", "/opt/homebrew/bin/docker", "/Applications/Docker.app/Contents/Resources/bin/docker",
    str(Path.home() / ".docker" / "bin" / "docker"),
    r"C:\Program Files\Docker\Docker\resources\bin\docker.exe",
]


class SetupError(Exception):
    def __init__(self, msg):
        super().__init__(render(msg))
        self.msg = msg


class RebootRequired(SetupError):
    pass


# --------------------------------------------------------------------- tareas con pasos
class Job:
    """Estado de una tarea con pasos (lo consulta la interfaz web)."""

    def __init__(self, steps):
        self.lock = threading.RLock()
        self.defs = steps                       # [(id, Msg)]
        self.reset()

    def reset(self):
        with self.lock:
            self.phase = "idle"                 # idle | running | done | error | reboot
            self.steps = [{"id": i, "title": t, "status": "pending", "detail": None} for i, t in self.defs]
            self.log: list = []
            self.dropped = 0
            self.result: dict = {}
            self.error = None

    def emit(self, line):
        with self.lock:
            self.log.append(line)
            if len(self.log) > 4000:
                del self.log[:1000]
                self.dropped += 1000
        try:
            print(render(line), flush=True)
        except Exception:  # noqa: BLE001
            pass

    def step(self, sid, status, detail=None):
        with self.lock:
            for s in self.steps:
                if s["id"] == sid:
                    s["status"], s["detail"] = status, detail

    def snapshot(self, since: int, lang: str) -> dict:
        with self.lock:
            lines = [render(x, lang) for x in self.log[max(0, since - self.dropped):]]
            return {
                "phase": self.phase,
                "steps": [{"id": s["id"], "title": render(s["title"], lang), "status": s["status"],
                           "detail": render(s["detail"], lang) if s["detail"] else ""} for s in self.steps],
                "log": lines, "next": self.dropped + len(self.log),
                "result": self.result, "error": render(self.error, lang) if self.error else "",
            }


def run_steps(job: Job, funcs: dict, dry: bool = False) -> None:
    """Ejecuta los pasos de `job` en orden. Cada función devuelve None, un Msg o (estado, Msg)."""
    try:
        for sid, title in job.defs:
            job.step(sid, "running")
            job.emit(M("== {title}", title=title))
            if dry:
                time.sleep(0.5)
                job.step(sid, "ok", M("simulado"))
                continue
            res = funcs[sid]()
            status, detail = res if isinstance(res, tuple) else ("ok", res)
            job.step(sid, status, detail)
        with job.lock:
            job.phase = "done"
    except RebootRequired as e:
        _fail(job, e.msg, "reboot")
    except SetupError as e:
        _fail(job, e.msg, "error")
    except Exception as e:  # noqa: BLE001
        _fail(job, M("Error inesperado: {error}", error=f"{e.__class__.__name__}: {e}"), "error")


def _fail(job: Job, msg, phase: str) -> None:
    with job.lock:
        job.error, job.phase = msg, phase
        for s in job.steps:
            if s["status"] == "running":
                s["status"], s["detail"] = "error", msg
    if phase == "error":
        job.emit(M("ERROR: {error}", error=msg))


# --------------------------------------------------------------------------- comandos
def run_cmd(cmd, emit=None, input: str | None = None, timeout: float | None = None, cwd=None):
    """Ejecuta un comando mezclando stdout y stderr; vuelca las líneas a `emit`. Devuelve (código, salida)."""
    if emit:
        emit("$ " + " ".join(shlex.quote(str(c)) for c in cmd))
    try:
        p = subprocess.Popen([str(c) for c in cmd], stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=ENV, cwd=cwd, creationflags=CNW)
    except (FileNotFoundError, PermissionError, OSError) as e:
        return 127, str(e)
    timer = None
    if timeout:
        timer = threading.Timer(timeout, p.kill)
        timer.start()
    if input is not None:
        try:
            p.stdin.write(input.encode("utf-8"))
            p.stdin.close()
        except OSError:
            pass
    out = []
    for raw in iter(p.stdout.readline, b""):
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        out.append(line)
        if emit:
            emit("  " + line)
    rc = p.wait()
    if timer:
        timer.cancel()
    return rc, "\n".join(out)


def capture(cmd, timeout: float, input: str | None = None):
    """Ejecuta un comando y devuelve (código, stdout, stderr) por separado, sin tocar saltos de línea.
    Puede lanzar subprocess.TimeoutExpired."""
    try:
        p = subprocess.run([str(c) for c in cmd], input=input.encode("utf-8") if input is not None else None,
                           stdin=None if input is not None else subprocess.DEVNULL,
                           capture_output=True, timeout=timeout, env=ENV, creationflags=CNW)
    except (FileNotFoundError, PermissionError, OSError) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def in_docker_group() -> bool:
    if not IS_LINUX:
        return False
    try:
        import grp
        user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
        return user in grp.getgrnam("docker").gr_mem
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------- ficheros .env
def load_env(path: Path) -> dict:
    vals: dict = {}
    try:
        for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                    v = v[1:-1]
                vals[k.strip()] = v
    except OSError:
        pass
    return vals


def update_env(path: Path, updates: dict, remove: tuple = ()) -> dict:
    """Actualiza claves de un .env conservando el resto. Escribe de forma atómica."""
    path = Path(path)
    vals = load_env(path)
    for k in remove:
        vals.pop(k, None)
    vals.update({k: v for k, v in updates.items() if v is not None})
    lines = ["# Docker Sandbox MCP (CLAVE=valor). Lo leen el servidor y KASAII."]
    lines += [f"{k}={v}" for k, v in vals.items()]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if not IS_WIN:
        tmp.chmod(0o600)
    os.replace(tmp, path)
    return vals


# ---------------------------------------------------------------------------------- Docker
class Docker:
    """Acceso a Docker. Modos: direct | sg (Linux, grupo 'docker' aún no activo en la sesión) |
    sudo (solo el instalador, mediante `root_run`)."""

    def __init__(self, root_run=None):
        self.exe: str | None = None
        self.mode: str | None = None
        self.root_run = root_run

    @staticmethod
    def find() -> str | None:
        p = shutil.which("docker", path=ENV.get("PATH"))
        if p:
            return p
        for c in DOCKER_CANDIDATES:
            if os.path.exists(c):
                return c
        return None

    def _cmd(self, args, mode=None):
        cmd = [self.exe or "docker"] + [str(a) for a in args]
        return ["sg", "docker", "-c", shlex.join(cmd)] if (mode or self.mode) == "sg" else cmd

    def detect(self, timeout: float = 8):
        self.exe, self.mode = self.find(), None
        if not self.exe:
            return None
        probe = ["info", "--format", "{{.ServerVersion}}"]
        try:
            if capture(self._cmd(probe, "direct"), timeout)[0] == 0:
                self.mode = "direct"
            elif IS_LINUX and in_docker_group() and capture(self._cmd(probe, "sg"), timeout)[0] == 0:
                self.mode = "sg"
            elif self.root_run and self.root_run([self.exe] + probe, quiet=True, timeout=timeout)[0] == 0:
                self.mode = "sudo"
        except subprocess.TimeoutExpired:
            pass
        return self.mode

    def run(self, args, emit=None, timeout=None, input=None, cwd=None):
        if self.mode == "sudo":
            return self.root_run([self.exe] + [str(a) for a in args], emit=emit, timeout=timeout, input=input)
        return run_cmd(self._cmd(args), emit, input, timeout, cwd)

    def capture(self, args, timeout: float = 30, input=None):
        if self.mode == "sudo":
            rc, out = self.root_run([self.exe] + [str(a) for a in args], quiet=True, timeout=timeout, input=input)
            return rc, out, ""
        return capture(self._cmd(args), timeout, input)

    def _ok(self, args, timeout: float = 10) -> bool:
        try:
            return self.capture(args, timeout)[0] == 0
        except subprocess.TimeoutExpired:
            return False

    def inspect(self, name: str, fmt: str, timeout: float = 10):
        try:
            rc, out, _ = self.capture(["inspect", "-f", fmt, name], timeout)
        except subprocess.TimeoutExpired:
            return None
        return out.strip() if rc == 0 else None

    def exists(self, name: str) -> bool:
        return self.inspect(name, "{{.Id}}") is not None

    def running(self, name: str) -> bool:
        return self.inspect(name, "{{.State.Running}}") == "true"

    def image_exists(self) -> bool:
        return self._ok(["image", "inspect", IMAGE])

    def status(self, container: str = DEFAULT_CONTAINER, fw: str = DEFAULT_FW) -> dict:
        st = {"cli": bool(self.find()), "daemon": False, "image": False, "sandbox": False, "fw": False}
        if not st["cli"]:
            return st
        if self.mode is None:
            self.detect()
        if self.mode is None:
            return st
        st.update(daemon=True, image=self.image_exists(), sandbox=self.exists(container), fw=self.exists(fw))
        return st

    def workspace_of(self, container: str) -> str | None:
        src = self.inspect(container, '{{range .Mounts}}{{if eq .Destination "/workspace"}}{{.Source}}{{end}}{{end}}')
        return src if src and Path(src).exists() else None


def launch_desktop() -> bool:
    """macOS/Windows: abre Docker Desktop (aplicación del usuario; sobrevive a este proceso)."""
    try:
        if IS_MAC:
            subprocess.Popen(["open", "-a", "Docker"])
            return True
        if IS_WIN:
            exe = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe"
            if exe.exists():
                subprocess.Popen([str(exe)], creationflags=0x00000008 | 0x00000200, close_fds=True)   # DETACHED | NEW_GROUP
                return True
    except OSError:
        pass
    return False


def wait_daemon(dk: Docker, timeout: float, emit=None) -> bool:
    start, last = time.time(), 0.0
    while time.time() - start < timeout:
        if dk.detect(8):
            return True
        if emit and time.time() - last > 15:
            emit(M("  esperando a que Docker esté listo... ({s} s)", s=int(time.time() - start)))
            last = time.time()
        time.sleep(3)
    return False


# ------------------------------------------------------------------------- aprovisionamiento
def default_workspace(install_dir: Path, env: dict, dk: Docker | None) -> str:
    """Carpeta de trabajo: la configurada, la del sandbox ya existente, /srv/sandbox (instalaciones
    antiguas en Linux) o <carpeta>/workspace."""
    if env.get("SANDBOX_WORKSPACE"):
        return env["SANDBOX_WORKSPACE"]
    if dk and dk.mode:
        ws = dk.workspace_of(env.get("SANDBOX_CONTAINER", DEFAULT_CONTAINER))
        if ws:
            return ws
    if IS_LINUX and Path("/srv/sandbox").is_dir():
        return "/srv/sandbox"
    return str(Path(install_dir) / "workspace")


def build_image(dk: Docker, install_dir: Path, job: Job):
    rc, _ = dk.run(["build", "-t", IMAGE, str(Path(install_dir) / "docker")], emit=job.emit)
    if rc != 0:
        raise SetupError(M("Falló la construcción de la imagen (revisa el registro)."))
    return M("Imagen «{image}» lista", image=IMAGE)


def create_containers(dk: Docker, workspace: str, isolate: bool, job: Job,
                      container: str = DEFAULT_CONTAINER, fw: str = DEFAULT_FW):
    ws = Path(workspace).expanduser()
    ws.mkdir(parents=True, exist_ok=True)
    for name in (container, fw):
        dk.run(["rm", "-f", name])
    dk.run(["network", "rm", "sandbox-net"])              # red de la versión anterior
    ncpu = 2
    try:
        ncpu = max(1, min(2, int(dk.capture(["info", "--format", "{{.NCPU}}"], 15)[1].strip())))
    except (ValueError, subprocess.TimeoutExpired):
        pass
    if isolate:
        rc, _ = dk.run(["run", "-d", "--name", fw, "--init", "--cap-drop", "ALL", "--cap-add", "NET_ADMIN", "--cap-add", "NET_RAW",
                        "--dns", "1.1.1.1", "--dns", "1.0.0.1", "--sysctl", PING_SYSCTL, "--memory", "64m", "--pids-limit", "32",
                        "--entrypoint", "/usr/local/bin/sandbox-fw.sh", IMAGE], emit=job.emit)
        if rc != 0:
            raise SetupError(M("No se pudo crear el contenedor de red «{name}».", name=fw))
        logs = ""
        for _ in range(20):
            logs = dk.run(["logs", fw])[1]
            if "reglas aplicadas" in logs:
                break
            time.sleep(1)
        else:
            raise SetupError(M("El contenedor de red no pudo aplicar las reglas de aislamiento: {logs}", logs=logs[-300:]))
        net = ["--network", f"container:{fw}"]
    else:
        net = ["--dns", "1.1.1.1", "--dns", "1.0.0.1", "--sysctl", PING_SYSCTL]
    args = ["run", "-d", "--name", container, "--init", "--memory", "2g", "--cpus", str(ncpu), "--pids-limit", "512",
            "--shm-size", "512m", "--cap-drop", "ALL"]
    for c in CAPS:
        args += ["--cap-add", c]
    args += ["--security-opt", "no-new-privileges", "-v", f"{ws}:/workspace"] + net + [IMAGE]
    if dk.run(args, emit=job.emit)[0] != 0:
        raise SetupError(M("No se pudo crear el contenedor «{name}».", name=container))
    if isolate:
        return M("Workspace: {ws} · red aislada de tu LAN", ws=str(ws))
    return M("Workspace: {ws} · SIN aislamiento de red", ws=str(ws))


def verify(dk: Docker, isolate: bool, job: Job, container: str = DEFAULT_CONTAINER) -> list:
    """Comprueba internet, ping y aislamiento. Devuelve la lista de problemas (Msg)."""
    problems = []
    rc = dk.run(["exec", container, "bash", "-c", "curl -sS -m 10 -o /dev/null https://example.com"])[0]
    job.emit(M("Internet desde el sandbox: OK") if rc == 0 else M("Internet desde el sandbox: FALLA"))
    if rc != 0:
        problems.append(M("el sandbox no llega a internet"))
    rc = dk.run(["exec", container, "ping", "-c1", "-W3", "1.1.1.1"])[0]
    job.emit(M("Ping desde el sandbox: OK") if rc == 0 else M("Ping desde el sandbox: FALLA"))
    if rc != 0:
        problems.append(M("ping no funciona (internet por TCP sí)"))
    if isolate:
        gw = dk.run(["exec", container, "sh", "-c", "ip route | awk '/default/ {print $3; exit}'"])[1].strip()
        gw = gw.splitlines()[-1] if gw else ""
        if gw:
            rc = dk.run(["exec", container, "curl", "-s", "-m", "4", "-o", "/dev/null", f"http://{gw}:80"])[0]
            blocked = rc == 28
            job.emit(M("Aislamiento de red (puerta de enlace {gw}): bloqueada, OK", gw=gw) if blocked
                     else M("Aislamiento de red (puerta de enlace {gw}): ALCANZABLE (curl rc={rc})", gw=gw, rc=rc))
            if not blocked:
                problems.append(M("el aislamiento de red no parece activo"))
    return problems


def stop_containers(dk: Docker, container: str = DEFAULT_CONTAINER, fw: str = DEFAULT_FW, timeout: float = 12) -> None:
    try:
        dk.capture(["stop", "-t", "3", container, fw], timeout)
    except subprocess.TimeoutExpired:
        pass
