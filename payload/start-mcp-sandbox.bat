@echo off
rem SPDX-License-Identifier: GPL-3.0-or-later
rem Copyright (C) 2026 maxlinux2000
rem start-mcp-sandbox.bat: arranca el servidor MCP sandbox en primer plano (KASAII lo lanza y lo para).
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 src\server.py %*
