"""Rutas absolutas del proyecto g360-stock-watch.

Todas las rutas se resuelven en tiempo de llamada (no en la importación) para
que los tests puedan monkeypatchear `RUTA_ENV`, `RUTA_LOG`, etc. sin depender
del directorio de trabajo del proceso.
"""
from __future__ import annotations

import os
from pathlib import Path

# Directorio raíz del repositorio (padre de `src/`).
RAIZ = Path(__file__).resolve().parents[1]

# Archivo de variables de entorno (.env junto a la raíz del repo).
RUTA_ENV = RAIZ / ".env"

# Base de datos SQLite (default: data/stock_watch.db bajo la raíz).
RUTA_DB = RAIZ / "data" / "stock_watch.db"

# Icono de bandeja del sistema.
RUTA_ICONO = RAIZ / "assets" / "icon.ico"

# Log de notificaciones (una línea por alerta notificada).
RUTA_NOTIFICACIONES = RAIZ / "data" / "notificaciones.log"

# Log rotativo de la aplicación.
RUTA_LOG = RAIZ / "data" / "app.log"

# Script VBS de arranque silencioso (autostart de Windows).
RUTA_START_VBS = RAIZ / "start.vbs"


def resolver(ruta: str | os.PathLike[str]) -> Path:
    """Resuelve una ruta: absoluta tal cual, relativa contra `RAIZ`."""
    p = Path(ruta)
    if p.is_absolute():
        return p
    return RAIZ / p
