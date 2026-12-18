#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
"""Comprueba las traducciones (es, en, fr, it). Falla (código 1) si:
  * a algún idioma le falta o le sobra una clave respecto a los demás;
  * una traducción está vacía o cambia los {marcadores};
  * el código usa un texto (t("…"), M("…"), data-t="…") que no está en las tablas;
  * una tabla por idioma (kasaii.json, mcp.json) no trae los cuatro idiomas.
Uso: python tools/check_i18n.py
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANGS = ("es", "en", "fr", "it")
I18N = ROOT / "payload" / "i18n"
PY_FILES = sorted((ROOT / "payload" / "src").glob("*.py")) + sorted((ROOT / "installer").glob("*.py"))
HTML_FILES = sorted((ROOT / "payload" / "web").glob("*.html"))
errors: list[str] = []
warnings: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def used_keys() -> dict[str, set[str]]:
    used: dict[str, set[str]] = {}
    for f in PY_FILES:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("t", "M")
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                used.setdefault(node.args[0].value, set()).add(f.name)
    for f in HTML_FILES:
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r'data-t="([^"]+)"', text):
            used.setdefault(m.group(1), set()).add(f.name)
        for m in re.finditer(r'\bt\("((?:[^"\\]|\\.)*)"', text):
            used.setdefault(m.group(1).replace('\\"', '"'), set()).add(f.name)
    return used


def placeholders(s: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", s))


def check_tables() -> dict[str, dict]:
    tables = {}
    for lg in LANGS:
        p = I18N / f"{lg}.json"
        if not p.exists():
            err(f"falta {p.relative_to(ROOT)}")
            continue
        tables[lg] = json.loads(p.read_text(encoding="utf-8"))
    if "es" not in tables:
        return tables
    base = set(tables["es"])
    for lg, tb in tables.items():
        if set(tb) != base:
            for k in sorted(base - set(tb)):
                err(f"{lg}: falta la clave «{k}»")
            for k in sorted(set(tb) - base):
                err(f"{lg}: sobra la clave «{k}»")
        for k, v in tb.items():
            if not isinstance(v, str) or not v.strip():
                err(f"{lg}: traducción vacía para «{k}»")
            elif placeholders(v) != placeholders(k):
                err(f"{lg}: los marcadores de «{k}» no coinciden ({sorted(placeholders(v))} ≠ {sorted(placeholders(k))})")
        if lg == "es":
            for k, v in tb.items():
                if k != v:
                    err(f"es: la clave «{k}» debería ser idéntica a su valor")
    return tables


def walk_lang_tables(obj, path, out) -> None:
    if isinstance(obj, dict):
        keys = set(obj)
        if keys and keys <= set(LANGS) and len(keys) >= 2:
            if keys != set(LANGS):
                out.append(f"{path}: faltan idiomas {sorted(set(LANGS) - keys)}")
            for lg in keys:
                if obj[lg] in ("", [], None):
                    out.append(f"{path}.{lg}: vacío")
        for k, v in obj.items():
            walk_lang_tables(v, f"{path}.{k}", out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            walk_lang_tables(v, f"{path}[{i}]", out)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    tables = check_tables()
    used = used_keys()
    if "es" in tables:
        for k, files in sorted(used.items()):
            if k not in tables["es"]:
                err(f"texto sin traducir en {', '.join(sorted(files))}: «{k}»")
        for k in sorted(set(tables["es"]) - set(used)):
            warnings.append(f"clave sin uso en el código: «{k}»")
    problems: list[str] = []
    for name in ("kasaii.json", "payload/mcp.json"):
        walk_lang_tables(json.loads((ROOT / name).read_text(encoding="utf-8")), name, problems)
    sys.path.insert(0, str(ROOT / "payload" / "src"))
    import i18n
    for label, tb in (("i18n.MCP_NAME", i18n.MCP_NAME), ("i18n.MCP_DESC", i18n.MCP_DESC)):
        walk_lang_tables(tb, label, problems)
        if set(tb) != set(LANGS):
            problems.append(f"{label}: no tiene los cuatro idiomas")
    errors.extend(problems)
    for w in warnings:
        print("aviso:", w)
    for e in errors:
        print("ERROR:", e)
    n = len(tables.get("es", {}))
    print(f"{n} claves × {len(LANGS)} idiomas; {len(used)} textos usados en el código; {len(errors)} errores, {len(warnings)} avisos")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
