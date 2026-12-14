"""Consultas de lectura sobre la base de datos para las vistas de la app.

- `obtener_movimientos`: solo alertas TRANSFERENCIA%, filtradas por periodo
  (24h / 7d / todo), ordenadas descendente.
- `obtener_existencias`: último snapshot filtrado por almacén, con búsqueda
  case-insensitive en sku/descripcion. Devuelve (timestamp, filas).

Todo SQL parametrizado; testeable con una DB temporal.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable

from src.database import Database

TIPOS_MOVIMIENTO = ("TRANSFERENCIA_INSPECCION_VES", "TRANSFERENCIA_APT_VES")


def obtener_movimientos(
    db: Database, periodo: str = "24h", limit: int = 2000
) -> list[dict]:
    """Devuelve movimientos de transferencia filtrados por periodo."""
    ahora = datetime.now()
    if periodo == "24h":
        desde = (ahora - timedelta(hours=24)).isoformat()
    elif periodo == "7d":
        desde = (ahora - timedelta(days=7)).isoformat()
    elif periodo == "todo":
        desde = None
    else:
        desde = (ahora - timedelta(hours=24)).isoformat()

    filas = db.obtener_alertas(
        limit=limit, tipos=list(TIPOS_MOVIMIENTO), desde=desde
    )
    resultado: list[dict] = []
    for f in filas:
        delta_o = f.get("delta_stock_origen", 0) or 0
        delta_d = f.get("delta_stock_destino", 0) or 0
        ratio = round(delta_d / delta_o, 2) if delta_o else 0.0
        resultado.append(
            {
                "timestamp": f.get("timestamp", ""),
                "sku": f.get("sku", ""),
                "descripcion": f.get("descripcion", ""),
                "origen": f.get("almacen_origen", ""),
                "destino": f.get("almacen_destino", ""),
                "delta_o": delta_o,
                "delta_d": delta_d,
                "ratio": ratio,
                "predespacho": f.get("predespacho_valor", 0) or 0,
            }
        )
    return resultado


def obtener_existencias(
    db: Database, almacen: str, busqueda: str | None = None, limit: int = 500
) -> tuple[str, list[dict]]:
    """Devuelve (timestamp, filas) del último snapshot filtrado por almacén.

    Búsqueda case-insensitive en sku/descripcion.
    """
    filas = db.obtener_ultimo_snapshot()
    timestamp = db.obtener_ultimo_timestamp() or ""
    resultado: list[dict] = []
    busqueda_lower = (busqueda or "").strip().lower()
    for f in filas:
        if f.get("almacen") != almacen:
            continue
        if busqueda_lower:
            hay_sku = busqueda_lower in str(f.get("sku", "")).lower()
            hay_desc = busqueda_lower in str(f.get("descripcion", "")).lower()
            if not (hay_sku or hay_desc):
                continue
        resultado.append(f)
        if len(resultado) >= limit:
            break
    return timestamp, resultado
