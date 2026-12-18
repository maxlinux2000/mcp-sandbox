# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 maxlinux2000
#
# Instalador del servidor MCP sandbox para KASAII (Windows PowerShell 5.1 o superior).
#   Catalogo de KASAII:  powershell -ExecutionPolicy Bypass -File install.ps1 -Target <carpeta> -NoService
#   Manual:              doble clic en install.bat (abre una pagina web en localhost)
# Solo prepara Python si falta y lanza installer\installer.py; el resto lo hace el.
param(
  [string]$Target = "",
  [switch]$NoService,
  [switch]$Service,
  [switch]$Y,
  [switch]$DryRun,
  [switch]$NoBrowser,
  [switch]$Uninstall,
  [string]$Lang = ""
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

function Get-Lang {
  $l = $env:KASAII_LANG
  if (-not $l) { $l = (Get-UICulture).TwoLetterISOLanguageName }
  $l = "$l".ToLower()
  if ($l.Length -ge 2) { $l = $l.Substring(0, 2) }
  if (@("es", "en", "fr", "it") -contains $l) { return $l } else { return "en" }
}
$lg = Get-Lang
function Say([string]$es, [string]$en, [string]$fr, [string]$it) {
  switch ($lg) { "es" { return $es } "fr" { return $fr } "it" { return $it } default { return $en } }
}

if ($env:IA_DIR) { $ia = $env:IA_DIR } else { $ia = Join-Path $env:USERPROFILE "IA" }
if ($Target) { $base = $Target } elseif ($env:KASAII_TARGET) { $base = $env:KASAII_TARGET } else { $base = Join-Path $ia "MCP\sandbox" }

function Test-Python([string]$exe, [string[]]$pre) {
  try {
    & $exe @pre -c "import sys; sys.exit(0 if sys.version_info >= (3,8) else 1)" *> $null
    return ($LASTEXITCODE -eq 0)
  } catch { return $false }
}

function Find-Python {
  if ($env:KASAII_PYTHON -and (Test-Path $env:KASAII_PYTHON) -and (Test-Python $env:KASAII_PYTHON @())) { return @($env:KASAII_PYTHON) }
  $local = Join-Path $base ".python\python.exe"
  if ((Test-Path $local) -and (Test-Python $local @())) { return @($local) }
  foreach ($c in @(@("py", "-3"), @("python"), @("python3"))) {
    if (Get-Command $c[0] -ErrorAction SilentlyContinue) {
      $pre = @()
      if ($c.Length -gt 1) { $pre = $c[1..($c.Length - 1)] }
      if (Test-Python $c[0] $pre) { return $c }
    }
  }
  return $null
}

function Install-Python {
  Write-Host (Say "Python no encontrado: instalando uno solo para tu usuario (sin permisos de administrador)..." `
                  "Python not found: installing one for your user only (no administrator rights)..." `
                  "Python introuvable : installation d'une version pour votre utilisateur uniquement (sans droits d'administrateur)..." `
                  "Python non trovato: installo una versione solo per il tuo utente (senza permessi di amministratore)...")
  if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { $arch = "arm64" } else { $arch = "amd64" }
  $ver = "3.12.8"
  $url = "https://www.python.org/ftp/python/$ver/python-$ver-$arch.exe"
  $tmp = Join-Path $env:TEMP "python-$ver-$arch.exe"
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing
  New-Item -ItemType Directory -Force -Path $base | Out-Null
  $target = Join-Path $base ".python"
  $a = @("/quiet", "InstallAllUsers=0", "PrependPath=0", "Include_launcher=0", "Include_test=0", "Include_doc=0", "Shortcuts=0", ('TargetDir="' + $target + '"'))
  $p = Start-Process -FilePath $tmp -ArgumentList $a -Wait -PassThru
  if ($p.ExitCode -ne 0) { throw ("Python installer exit code " + $p.ExitCode) }
}

$py = Find-Python
if (-not $py) {
  try { Install-Python } catch { Write-Host $_.Exception.Message }
  $py = Find-Python
}
if (-not $py) {
  [Console]::Error.WriteLine((Say "No se pudo preparar Python 3.8 o superior. Instalalo desde python.org y repite." `
                                  "Could not set up Python 3.8 or later. Install it from python.org and try again." `
                                  "Impossible de preparer Python 3.8 ou superieur. Installez-le depuis python.org puis reessayez." `
                                  "Impossibile preparare Python 3.8 o superiore. Installalo da python.org e riprova."))
  exit 1
}
$exe = $py[0]
$pre = @()
if ($py.Length -gt 1) { $pre = $py[1..($py.Length - 1)] }

$a = @()
if ($Target) { $a += @("--target", $Target) }
if ($Service) { $a += "--service" }
if ($NoService) { $a += "--no-service" }
if ($Y) { $a += "-y" }
if ($DryRun) { $a += "--dry-run" }
if ($NoBrowser) { $a += "--no-browser" }
if ($Uninstall) { $a += "--uninstall" }
if ($Lang) { $a += @("--lang", $Lang) }

$env:PYTHONIOENCODING = "utf-8"
& $exe @pre -X utf8 (Join-Path $here "installer\installer.py") @a
exit $LASTEXITCODE
