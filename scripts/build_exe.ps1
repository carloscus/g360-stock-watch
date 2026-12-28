#!/usr/bin/env powershell
# Build EXE standalone (Nuitka) de g360-stock-watch — Opcion A.
#
# Reglas AGENTS.md:
# - Nuitka vive solo en el extra `build` de pyproject.toml (nunca en `dev`).
#   `uv sync --extra dev` NO instala Nuitka y el script lo restaura al final.
# - Se instala Nuitka temporalmente con `uv sync --extra dev --extra build` sobre
#   una cache de build aislada en Temp (`--cache-dir`), porque la cache default
#   de `uv` bajo AppData/Local/uv/cache sufre WinError 5 al limpiar temporales
#   de setuptools al compilar la sdist de Nuitka (bloqueo AV/ACL en esta
#   maquina). Con `--cache-dir` aislado la compilacion e instalacion en
#   Python 3.14.6 funciona con gestion estandar de `uv` (.dist-info).
# - Al terminar (siempre, incluso si Nuitka falla) se ejecuta `uv sync
#   --extra dev` (cache default) para desinstalar Nuitka y dejar `.venv`
#   limpio, verificando con `find_spec('nuitka') is None`.
# - Offline por defecto (--offline en todos los uv sync, salvo -AllowNetwork).
#   No descarga MinGW ni Dependency Walker (usa MSVC instalado).
# - Sin rutas absolutas de maquina.
# - Compatible powershell.exe 5.1 y pwsh 7 (sin ??, sin ternarios ? :).
#   Mensajes sin tildes para evitar problemas de encoding en PS 5.1.
param(
    [string]$OutputDir = "dist",
    [switch]$AllowNetwork,
    [string]$BuildCacheDir = ""
)

$ErrorActionPreference = "Stop"

function Assert-Cero {
    param($Codigo, $Mensaje)
    if ($Codigo -ne 0) {
        throw $Mensaje
    }
}

# Ejecuta un comando nativo (exe) de forma segura en PS 5.1 y pwsh 7:
# - Evita que $ErrorActionPreference = "Stop" convierta el progreso/stderr de
#   uv en un NativeCommandError terminante.
# - Devuelve unicamente el codigo de salida (int), sin contaminar el pipeline.
# - Opcionalmente captura stdout en $script:ultimaSalidaNativa (para leer
#   version de Python etc. sin redirecciones crudas de stderr).
function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [switch]$SilenciarSalida,
        [switch]$CapturarSalida
    )
    $prevEap = $ErrorActionPreference
    $script:ultimaSalidaNativa = ""
    try {
        $ErrorActionPreference = "Continue"
        if ($CapturarSalida) {
            $out = & $FilePath @Arguments
            $script:ultimaSalidaNativa = ($out | Out-String)
        } elseif ($SilenciarSalida) {
            & $FilePath @Arguments 2>&1 | Out-Null
        } else {
            & $FilePath @Arguments 2>&1 | ForEach-Object { Write-Host $_ }
        }
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

# Variables inicializadas ANTES del try para sobrevivir al finally y evitar
# problemas de scope de PowerShell.
$OfflineArgs = @()
if (-not $AllowNetwork) {
    $OfflineArgs = @("--offline")
}
if ([string]::IsNullOrWhiteSpace($BuildCacheDir)) {
    $BuildCacheDir = Join-Path $env:TEMP "g360-stock-watch-uv-cache"
}
$BuildCacheArgs = @("--cache-dir", $BuildCacheDir)
$script:buildExit = 1
$script:restoreOk = $false
$pushed = $false

Write-Host "[build_exe] Iniciando build EXE (Nuitka, Opcion A)"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PyExe = Join-Path $RepoRoot ".venv/Scripts/python.exe"

if (-not (Test-Path $PyExe)) {
    throw "No se encontro el interprete del proyecto: $PyExe. Ejecuta uv sync --extra dev primero."
}

try {
    Push-Location $RepoRoot
    $pushed = $true

    # Paso 1: garantir .venv con dev (pytest presente).
    Write-Host "[build_exe] Paso 1: uv sync --extra dev"
    $exitSyncDev = Invoke-Native -FilePath "uv" -Arguments (@("sync", "--python", $PyExe, "--extra", "dev") + $OfflineArgs)
    Assert-Cero $exitSyncDev "Fallo en uv sync --extra dev. Offline y sin cache => ejecuta una vez con -AllowNetwork para poblar la cache."

    # Paso 2: SIEMPRE instalar Nuitka con el extra build sobre cache aislada.
    Write-Host "[build_exe] Paso 2: uv sync --extra dev --extra build (cache aislada en Temp)"
    $exitSyncBuild = Invoke-Native -FilePath "uv" -Arguments (@("sync", "--python", $PyExe, "--extra", "dev", "--extra", "build") + $OfflineArgs + $BuildCacheArgs)
    Assert-Cero $exitSyncBuild "No se pudo instalar Nuitka offline desde la cache de build ($BuildCacheDir). Ejecuta una vez con red: powershell -File scripts/build_exe.ps1 -AllowNetwork"

    # Paso 3: smoke gate Nuitka (version + Python 3.14 del venv del proyecto).
    Write-Host "[build_exe] Paso 3: smoke gate Nuitka"
    $exitNuitkaVer = Invoke-Native -FilePath $PyExe -Arguments @("-m", "nuitka", "--version") -SilenciarSalida
    Assert-Cero $exitNuitkaVer "Nuitka no respondio. Esta instalado en $PyExe?"
    $exitVer = Invoke-Native -FilePath $PyExe -Arguments @("-c", "import sys; print('%d.%d' % sys.version_info[:2])") -CapturarSalida
    Assert-Cero $exitVer "No se pudo leer la version de Python en $PyExe"
    $verSalida = $script:ultimaSalidaNativa.Trim()
    Write-Host ("[build_exe] Python del venv: " + $verSalida)
    if ($verSalida -ne "3.14") {
        throw ("El interprete de build debe ser Python 3.14 (el del .venv del proyecto). Detectado: " + $verSalida)
    }

    # Paso 4: compilar main.py con Nuitka (standalone, sin consola).
    Write-Host "[build_exe] Paso 4: compilando main.py con Nuitka"
    $NuitkaFlags = @(
        "--standalone",
        "--enable-plugin=tk-inter",
        "--windows-console-mode=disable",
        "--include-package-data=customtkinter",
        "--include-data-dir=assets=assets",
        "--windows-icon-from-ico=assets/icon.ico",
        "--file-reference-choice=runtime",
        "--output-dir=$OutputDir",
        "--remove-output",
        "--include-module=plyer.platforms.win.notification",
        "--include-package=pystray",
        "--include-package=windows_toasts",
        "main.py"
    )
    # -m nuitka es obligatorio: sin el modulo, python.exe interpreta --standalone como flag propia y falla.
    Write-Host ("[build_exe] Nuitka flags: " + ($NuitkaFlags -join " "))
    $script:buildExit = Invoke-Native -FilePath $PyExe -Arguments (@("-m", "nuitka") + $NuitkaFlags)
} finally {
    # Paso 5: SIEMPRE restaurar .venv a `dev` (sin Nuitka via uv).
    Write-Host "[build_exe] Paso 5: restaurando .venv a dev"
    $restoreSyncExit = Invoke-Native -FilePath "uv" -Arguments (@("sync", "--python", $PyExe, "--extra", "dev") + $OfflineArgs)

    # Verificar ausencia real de Nuitka.
    $cleanExit = Invoke-Native -FilePath $PyExe -Arguments @("-c", "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('nuitka') is None else 1)") -SilenciarSalida

    $script:restoreOk = ($restoreSyncExit -eq 0 -and $cleanExit -eq 0)
    if ($script:restoreOk) {
        Write-Host "[build_exe] .venv restaurado a dev sin Nuitka: OK"
    } else {
        Write-Host ("[build_exe] ADVERTENCIA: .venv restaurado a dev PERO Nuitka aun presente o sync fallo (syncExit=" + $restoreSyncExit + ", cleanExit=" + $cleanExit + ")")
    }
    if ($pushed) {
        try {
            Pop-Location
        } finally {
            $pushed = $false
        }
    }
}

# No lanzar throw dentro del finally para no pisar excepciones del try.
if (-not $script:restoreOk) {
    throw "No se pudo restaurar .venv a dev sin Nuitka (revisar salida de uv sync --extra dev)"
}
if ($script:buildExit -ne 0) {
    throw ("Nuitka fallo con exit code " + $script:buildExit + ". Revisa las warnings de modulos no resueltos arriba y ajusta solo los flags de este script.")
}

# Paso 6: verificacion post-build (solo si build exit 0).
$Exe = Join-Path $RepoRoot (Join-Path $OutputDir "main.dist/main.exe")
$Icono = Join-Path $RepoRoot (Join-Path $OutputDir "main.dist/assets/icon.ico")
Write-Host ("[build_exe] Verificando EXE: " + $Exe)
if (-not (Test-Path $Exe)) {
    throw ("No se genero " + $Exe)
}
$len = (Get-Item $Exe).Length
if ($len -le 0) {
    throw ($Exe + " existe pero tiene 0 bytes")
}
if (-not (Test-Path $Icono)) {
    throw ("No se copio assets/icon.ico a " + $Icono)
}

# Chequeo PE Subsystem == 2 (IMAGE_SUBSYSTEM_WINDOWS_GUI).
function Assert-PeGuiSubsystem {
    param([string]$RutaExe)
    $bytes = [System.IO.File]::ReadAllBytes($RutaExe)
    if ($bytes.Length -lt 96) { throw "EXE demasiado corto para leer PE header" }
    $e_lfanew = [System.BitConverter]::ToInt32($bytes, 0x3C)
    if ($e_lfanew -lt 0 -or $e_lfanew + 96 -gt $bytes.Length) { throw ("e_lfanew invalido: " + $e_lfanew) }
    $subsystem = [System.BitConverter]::ToUInt16($bytes, $e_lfanew + 92)
    Write-Host ("[build_exe] PE e_lfanew = " + $e_lfanew + ", Subsystem = " + $subsystem + " (2 = Windows GUI sin consola)")
    if ($subsystem -ne 2) {
        throw ("PE Subsystem es " + $subsystem + ", se esperaba 2 (GUI sin consola).")
    }
    return $subsystem
}
$sub = Assert-PeGuiSubsystem $Exe

# Presencia real de archivos/carpetas fisicas en main.dist (verificados en builds reales).
$DistDir = Join-Path (Join-Path $RepoRoot $OutputDir) "main.dist"
$modulosEsperados = @(
    "customtkinter",
    "PIL",
    "winrt",
    "tcl86t.dll",
    "tk86t.dll",
    "tcl",
    "tk"
)
foreach ($rel in $modulosEsperados) {
    $ruta = Join-Path $DistDir $rel
    if (-not (Test-Path $ruta)) {
        throw ("No se esperaba la ruta en main.dist: " + $ruta)
    }
    Write-Host ("[build_exe] Presente en main.dist: " + $rel)
}

Write-Host ""
Write-Host "=============================================="
Write-Host ("BUILD OK: " + $Exe)
Write-Host ("Tamano: " + $len + " bytes")
Write-Host ("PE Subsystem = " + $sub + " (GUI sin consola)")
Write-Host ("Icono empaquetado: " + $Icono)
Write-Host ".venv restaurado a dev sin Nuitka: OK"
Write-Host ("Distribucion completa: " + $DistDir + " (distribuir la carpeta main.dist entera)")
Write-Host "Bandeja visible: NO_VERIFICADO (Subsystem PE = GUI sin consola verificado; requiere ejecucion y observacion humana)."
Write-Host "=============================================="
