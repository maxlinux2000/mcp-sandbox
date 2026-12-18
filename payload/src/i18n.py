# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Traducciones (es, en, fr, it). El texto en español es la clave; las traducciones están en
../i18n/<idioma>.json. Solo librería estándar.

Convención para que tools/check_i18n.py encuentre los textos:
    t("texto", lang, x=1)   traduce ahora
    M("texto", x=1)         mensaje diferido: se traduce al mostrarlo (estado, excepciones, registro)
"""
from __future__ import annotations

import json
import locale
import os
import subprocess
import sys
from pathlib import Path

SUPPORTED = ("es", "en", "fr", "it")
DIR = Path(__file__).resolve().parent.parent / "i18n"

# Nombres propios: no se traducen, pero mcp.json admite una tabla por idioma.
MCP_NAME = {lg: "Docker Sandbox" for lg in SUPPORTED}
MCP_DESC = {
    "es": "Entorno Debian 12 en Docker: ejecuta comandos y lee/escribe archivos de forma aislada",
    "en": "Debian 12 environment in Docker: runs commands and reads/writes files in isolation",
    "fr": "Environnement Debian 12 dans Docker : exécute des commandes et lit/écrit des fichiers en isolation",
    "it": "Ambiente Debian 12 in Docker: esegue comandi e legge/scrive file in isolamento",
}


def norm(code) -> str | None:
    """'fr-FR' -> 'fr'. Devuelve None si no es uno de los cuatro idiomas."""
    if not code:
        return None
    c = str(code).strip().lower().replace("_", "-")[:2]
    return c if c in SUPPORTED else None


def pick_lang(value, default: str = "en") -> str:
    """Idioma de una cabecera (X-Kasaii-Lang o Accept-Language). Sin cabecera, el predeterminado;
    con un idioma que no es uno de los cuatro, inglés."""
    if not value:
        return default
    first = str(value).split(",")[0].split(";")[0]
    return norm(first) or "en"


def detect_lang() -> str:
    """KASAII_LANG; si no está, el idioma del sistema; si no es uno de los cuatro, inglés."""
    lg = norm(os.environ.get("KASAII_LANG"))
    if lg:
        return lg
    try:
        if os.name == "nt":
            import ctypes
            buf = ctypes.create_unicode_buffer(85)
            ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85)
            lg = norm(buf.value)
        elif sys.platform == "darwin":
            out = subprocess.run(["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True, timeout=5)
            lg = norm(out.stdout)
        if lg:
            return lg
    except Exception:  # noqa: BLE001
        pass
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        lg = norm(os.environ.get(var))
        if lg:
            return lg
    try:
        lg = norm(locale.getlocale()[0])
    except Exception:  # noqa: BLE001
        lg = None
    return lg or "en"


CURRENT = norm(os.environ.get("KASAII_LANG")) or "en"
_cache: dict[str, dict[str, str]] = {}


def set_lang(lang: str) -> None:
    global CURRENT
    CURRENT = norm(lang) or "en"


def _load(lang: str) -> dict[str, str]:
    if lang not in _cache:
        try:
            data = json.loads((DIR / f"{lang}.json").read_text(encoding="utf-8-sig"))
            _cache[lang] = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _cache[lang] = {}
    return _cache[lang]


def t(key: str, lang: str | None = None, **params) -> str:
    """Traduce `key` (texto en español). Si falta la traducción: inglés y luego español.
    Nunca devuelve una cadena vacía."""
    lang = norm(lang) or CURRENT
    val = ""
    for lg in (lang, "en", "es"):
        val = _load(lg).get(key) or ""
        if val:
            break
    val = val or key
    if params:
        try:
            return val.format(**params)
        except (KeyError, IndexError, ValueError):
            return val
    return val


def table(lang: str) -> dict[str, str]:
    """Tabla completa (para la interfaz web): clave -> texto en `lang`, con la misma cadena de respaldo."""
    keys = list(_load("es").keys()) or list(_load("en").keys())
    return {k: t(k, lang) for k in keys}


class Msg:
    """Mensaje diferido: guarda la clave y los parámetros, y se traduce al mostrarlo."""
    __slots__ = ("key", "params")

    def __init__(self, key: str, params: dict):
        self.key, self.params = key, params

    def render(self, lang: str | None = None) -> str:
        return t(self.key, lang, **{k: _r(v, lang) for k, v in self.params.items()})

    def __str__(self) -> str:
        return self.render()


def _r(v, lang):
    if isinstance(v, Msg):
        return v.render(lang)
    if isinstance(v, (list, tuple)):
        return "; ".join(_r(x, lang) for x in v)
    return v


def M(key: str, **params) -> Msg:
    return Msg(key, params)


def render(x, lang: str | None = None) -> str:
    return x.render(lang) if isinstance(x, Msg) else str(x)


def fmt_num(x: float, lang: str | None = None, decimals: int = 1) -> str:
    """Coma decimal en es/fr/it y punto en en."""
    s = f"{x:.{decimals}f}"
    return s if norm(lang) == "en" or (not norm(lang) and CURRENT == "en") else s.replace(".", ",")
