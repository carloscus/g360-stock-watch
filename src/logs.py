"""Configuración de logging para g360-stock-watch.

`configurar_logging` instala un RotatingFileHandler (1 MB, 3 rotaciones,
UTF-8) sobre `RUTA_LOG`. Es idempotente: no agrega handlers duplicados.

main.py hace un bootstrap en INFO antes de construir Settings, luego aplica
`settings.log_nivel`. Si Settings falla, se loguea el error y se retorna 1.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from src.rutas import RUTA_LOG

_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"

_configurado = False


def configurar_logging(nivel: str = "INFO") -> logging.Logger:
    """Configura (una sola vez) el logging de la aplicación.

    Retorna el logger raíz para que main pueda seguir emitiendo antes de
    tener Settings listo.
    """
    global _configurado
    logger = logging.getLogger()
    if _configurado:
        logger.setLevel(_nivel_numero(nivel))
        return logger

    # Crear el directorio de logs; si falla (no escribible) caer a StreamHandler.
    try:
        RUTA_LOG.parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = RotatingFileHandler(
            RUTA_LOG, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
    except OSError as exc:  # noqa: BLE001
        logger.warning("No se pudo crear el archivo de log %s: %s", RUTA_LOG, exc)
        handler = logging.StreamHandler()

    handler.setFormatter(logging.Formatter(_FORMAT, datefmt=_DATEFMT))

    logger.handlers.clear()
    logger.addHandler(handler)
    logger.setLevel(_nivel_numero(nivel))
    _configurado = True
    return logger


def _nivel_numero(nivel: str) -> int:
    return getattr(logging, nivel.upper(), logging.INFO)
