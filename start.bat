@echo off
REM g360-stock-watch - Inicio rapido
REM Ejecuta la app en segundo plano (system tray)

cd /d "%~dp0"

REM Preferir el Python local del venv para no depender de uv/red/PATH.
if exist ".venv\Scripts\python.exe" (
    echo Iniciando con .venv\Scripts\python.exe...
    start "" ".venv\Scripts\python.exe" main.py
    echo App iniciada en la bandeja del sistema.
    echo Para detenerla, usa el menu contextual del icono en la bandeja.
    exit /b 0
)

REM Fallback con uv (si no existe el venv local).
REM Verificar que uv esta disponible
where uv >nul 2>&1
if %errorlevel% neq 0 (
    echo Error: uv no esta instalado. Instala con: pip install uv
    pause
    exit /b 1
)

REM Sincronizar dependencias (solo si falta .venv)
if not exist ".venv" (
    echo Instalando dependencias...
    uv sync --extra dev
)

REM Ejecutar la app (sin ventana de consola visible)
start "" uv run python main.py

echo App iniciada en la bandeja del sistema.
echo Para detenerla, usa el menu contextual del icono en la bandeja.
