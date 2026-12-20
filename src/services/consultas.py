"""Consultas de lectura sobre la base de datos para las vistas de la app.

- `obtener_movimientos`: solo alertas TRANSFERENCIA%, filtradas por periodo
  (24h / 7d / todo), ordenadas descendente.
- `obtener_existencias`: último snapshot filtrado por almacén, con búsqueda
  case-insensitive en sku/descripcion. Devuelve (timestamp, filas).

Todo SQL parametrizado; testeable con una DB temporal.

Columnas de vistas derivadas de `src.models.campos_validos` / `campo_valido`
(funciones puras, sin tkinter).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterable

from src.database import Database
from src.models import campo_valido, campos_validos

TIPOS_MOVIMIENTO = ("TRANSFERENCIA_INSPECCION_VES", "TRANSFERENCIA_APT_VES")

# Encabezados/orden/anchos por id de columna (usados por las vistas).
ENCABEZADOS_EXISTENCIAS = {
    "sku": "SKU",
    "descripcion": "Descripción",
    "um": "UM",
    "stock": "Stock",
    "predespacho": "Predespacho",
    "disponible": "Disponible",
}

ANCHOS_EXISTENCIAS = {
    "sku": 100,
    "descripcion": 300,
    "um": 60,
    "stock": 80,
    "predespacho": 100,
    "disponible": 100,
}

ENCABEZADOS_MOVIMIENTOS = {
    "hora": "Hora",
    "sku": "SKU",
    "descripcion": "Descripción",
    "origen_destino": "Origen → Destino",
    "delta_o": "Δ Origen",
    "delta_d": "Δ Destino",
    "ratio": "Ratio",
    "predespacho": "Predespacho",
}

ANCHOS_MOVIMIENTOS = {
    "hora": 130,
    "sku": 80,
    "descripcion": 240,
    "origen_destino": 160,
    "delta_o": 100,
    "delta_d": 100,
    "ratio": 80,
    "predespacho": 100,
}


def columnas_existencias(almacen: str) -> tuple[str, ...]:
    """Columnas de la vista de existencias para `almacen`.

    Base ("sku","descripcion","um") + campos validos de negocio en orden.
    Derivado de campos_validos/campo_valido (no se duplica la lista).
    """
    base = ("sku", "descripcion", "um")
    # Orden exacto de los campos validos de negocio para el almacen.
    # 121 -> disponible; VES/40 -> disponible, predespacho; desconocido ->
    # stock, predespacho, disponibile (legado). stock no se duplica porque
    # solo aparece en campos_validos de almacenes desconocidos.
    return base + campos_validos(almacen)


def columnas_movimientos(origenes: Iterable[str]) -> tuple[str, ...]:
    """Columnas de la vista de movimientos para los `origenes` dados.

    Base + "predespacho" solo si alguno de los origenes lo tiene como campo valido.
    """
    base = (
        "hora",
        "sku",
        "descripcion",
        "origen_destino",
        "delta_o",
        "delta_d",
        "ratio",
    )
    if any(campo_valido(o, "predespacho") for o in origenes):
        return base + ("predespacho",)
    return base


def obtener_movimientos(
    db: Database, periodo: str = "24h", limit: int = 2000
) -> list[dict]:
    """Devuelve movimientos de transferencia filtrados por periodo.

    Cada fila incluye la clave "predespacho" solo si `campo_valido(origen,
    "predespacho")`; en 121 se omite la clave (no se inventan valores).
    """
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
        origen = f.get("almacen_origen", "")
        fila = {
            "timestamp": f.get("timestamp", ""),
            "sku": f.get("sku", ""),
            "descripcion": f.get("descripcion", ""),
            "origen": f.get("almacen_origen", ""),
            "destino": f.get("almacen_destino", ""),
            "delta_o": delta_o,
            "delta_d": delta_d,
            "ratio": ratio,
        }
        if campo_valido(origen, "predespacho"):
            fila["predespacho"] = f.get("predespacho_valor", 0) or 0
        resultado.append(fila)
    return resultado


def obtener_existencias(
    db: Database, almacen: str, busqueda: str | None = None, limit: int = 500
) -> tuple[str, list[dict]]:
    """Devuelve (timestamp, filas) del último snapshot filtrado por almacén.

    Cada fila resultado se PROYECTA solo a las claves de
    `columnas_existencias(almacen)` (sin claves invalidas para ese almacen).
    """
    filas = db.obtener_ultimo_snapshot()
    timestamp = db.obtener_ultimo_timestamp() or ""
    columnas = columnas_existencias(almacen)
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
        resultado.append({c: f.get(c, "") for c in columnas})
        if len(resultado) >= limit:
            break
    return timestamp, resultado
