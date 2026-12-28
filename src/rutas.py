r"""Rutas absolutas del proyecto g360-stock-watch.

En modo normal (no congelado) todo vive bajo la raíz del repo (`RAIZ`):
datos, DB, logs, icono y `.env` quedan junto al código fuente.

En modo congelado (Nuitka, `sys.frozen` o `__compiled__`) los datos y la
configuración se desplazan a `%LOCALAPPDATA%\g360-stock-watch\` para no
escribir junto al binario (que puede estar en una carpeta protegida de
sistema). `RAIZ` apunta entonces a `LOCALAPPDATA` y `DIR_DATOS` es
siempre `RAIZ / "data"`. `resolver` mantiene `S1_DB_PATH` (y cualquier
ruta relativa) resuelta bajo `RAIZ`, igual que en modo normal.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

NOMBRE_APP = "g360-stock-watch"


def es_congelado() -> bool:
    """True si la app corre congelada (Nuitka/PyInstaller) o en tests de congelado."""
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()


# Directorio raíz del repositorio (padre de `src/`).
# En congelado se reasigna a LOCALAPPDATA para no escribir junto al binario.
RAIZ = (
    Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"))
    / NOMBRE_APP
    if es_congelado()
    else Path(__file__).resolve().parents[1]
)

# Directorio de datos persistentes (DB, logs, notificaciones).
# Siempre `RAIZ / "data"`, en ambos modos (en normal == repo/data).
DIR_DATOS = RAIZ / "data"

# Directorio del bundle ejecutable (normal == RAIZ; congelado == carpeta del .exe).
DIR_BUNDLE = Path(sys.executable).resolve().parent if es_congelado() else RAIZ

# Archivo de variables de entorno (.env junto a la raíz de datos).
RUTA_ENV = RAIZ / ".env"

# Base de datos SQLite (default: data/stock_watch.db bajo RAIZ).
RUTA_DB = DIR_DATOS / "stock_watch.db"

# Icono de bandeja del sistema.
# En normal está junto al código (RAIZ/assets/icon.ico). En congelado se lee
# desde assets/ junto al EXE (DIR_BUNDLE/assets/icon.ico).
RUTA_ICONO = DIR_BUNDLE / "assets" / "icon.ico"

# Log de notificaciones (una línea por alerta notificada).
RUTA_NOTIFICACIONES = DIR_DATOS / "notificaciones.log"

# Log rotativo de la aplicación.
RUTA_LOG = DIR_DATOS / "app.log"

# Script VBS de arranque silencioso (autostart de Windows).
RUTA_START_VBS = RAIZ / "start.vbs"


def resolver(ruta: str | os.PathLike[str]) -> Path:
    """Resuelve una ruta: absoluta tal cual, relativa contra `RAIZ`."""
    p = Path(ruta)
    if p.is_absolute():
        return p
    return RAIZ / p
