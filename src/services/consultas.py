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
from src.models import campo_valido

TIPOS_MOVIMIENTO = ("TRANSFERENCIA_INSPECCION_VES", "TRANSFERENCIA_APT_VES")
# SIN CAMBIOS: MovimientosView sigue mostrando solo transferencias.
# ENVIO_VES_121 y TRANSFERENCIA_INSPECCION_VES se usan para permanencia en 121.

PERIODOS_VALIDOS = ("24h", "7d", "todo")
# Fallbacks efectivos por consulta (fuente única; las vistas los usan también
# para rotular el periodo, así la etiqueta nunca diverge del filtro real).
PERIODO_DEFECTO_MOVIMIENTOS = "24h"
PERIODO_DEFECTO_PERMANENCIAS = "todo"


def resolver_periodo(periodo: str, defecto: str) -> str:
    """Periodo efectivo de filtrado: desconocido -> `defecto`."""
    return periodo if periodo in PERIODOS_VALIDOS else defecto


def desde_de_periodo(
    periodo: str,
    ahora: datetime | None = None,
    defecto: str = PERIODO_DEFECTO_MOVIMIENTOS,
) -> datetime | None:
    """Corte temporal (datetime) del periodo: 24h / 7d / todo -> None.

    Fuente única de la ventana; periodo desconocido cae a `defecto`.
    """
    periodo = resolver_periodo(periodo, defecto)
    if ahora is None:
        ahora = datetime.now()
    if periodo == "24h":
        return ahora - timedelta(hours=24)
    if periodo == "7d":
        return ahora - timedelta(days=7)
    return None


def formatear_duracion(td: timedelta | None) -> str:
    """Formatea una duración timedelta en texto legible.

    - None -> "—"
    - >= 1 día -> "Xd Yh"
    - >= 1 hora -> "Xh Ym"
    - si no -> "Xm" (minutos truncados, sin segundos)
    """
    if td is None:
        return "—"
    segundos = int(td.total_seconds())
    if segundos < 0:
        segundos = 0
    dias = segundos // 86400
    residuo = segundos % 86400
    horas = residuo // 3600
    residuo %= 3600
    minutos = residuo // 60
    if dias >= 1:
        return f"{dias}d {horas}h"
    if horas >= 1:
        return f"{horas}h {minutos}m"
    return f"{minutos}m"


def obtener_movimientos(
    db: Database, periodo: str = "24h", limit: int = 2000
) -> list[dict]:
    """Devuelve movimientos de transferencia filtrados por periodo.

    Un periodo desconocido cae al fallback de 24h (PERIODO_DEFECTO_MOVIMIENTOS).
    """
    desde_dt = desde_de_periodo(periodo)
    desde = desde_dt.isoformat() if desde_dt is not None else None

    filas = db.obtener_alertas(
        limit=limit, tipos=list(TIPOS_MOVIMIENTO), desde=desde
    )
    resultado: list[dict] = []
    for f in filas:
        delta_o = f.get("delta_stock_origen", 0) or 0
        delta_d = f.get("delta_stock_destino", 0) or 0
        ratio = round(delta_d / delta_o, 2) if delta_o else 0.0
        origen = f.get("almacen_origen", "")
        # None = la fila no tiene predespacho valido en su origen (ej. 121);
        # la UI lo muestra como "—" (no se inventa 0).
        predespacho = (
            (f.get("predespacho_valor", 0) or 0)
            if campo_valido(origen, "predespacho")
            else None
        )
        resultado.append(
            {
                "timestamp": f.get("timestamp", ""),
                "sku": f.get("sku", ""),
                "descripcion": f.get("descripcion", ""),
                "origen": origen,
                "destino": f.get("almacen_destino", ""),
                "delta_o": delta_o,
                "delta_d": delta_d,
                "ratio": ratio,
                "predespacho": predespacho,
            }
        )
    return resultado


def obtener_existencias(
    db: Database,
    almacen: str,
    busqueda: str | None = None,
    limit: int = 500,
    incluir_referencia_ves: bool = False,
) -> tuple[str, list[dict]]:
    """Devuelve (timestamp, filas) del último snapshot filtrado por almacén.

    Búsqueda case-insensitive en sku/descripcion.

    Cuando `incluir_referencia_ves=True`: se agrega referencia VES al mismo SKU
    del último snapshot, con campo `disponible_ves` y `predespacho_ves`.
    Si el SKU no existe en VES, ambos campos son None (la UI muestra "—");
    un cero real en VES se devuelve como 0.
    """
    filas = db.obtener_ultimo_snapshot()
    timestamp = db.obtener_ultimo_timestamp() or ""

    # Si se solicita referencia VES, construir mapa de VES por SKU
    mapa_ves: dict[str, dict] = {}
    if incluir_referencia_ves:
        for f in filas:
            if f.get("almacen") == "VES":
                sku = f.get("sku", "")
                if sku:
                    mapa_ves[sku] = {
                        "disponible_ves": f.get("disponible", 0) or 0,
                        "predespacho_ves": f.get("predespacho", 0) or 0,
                    }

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
        fila_resultado = dict(f)  # Copia la fila filtrada
        if incluir_referencia_ves:
            sku = f.get("sku", "")
            ref = mapa_ves.get(sku)
            if ref is None:
                fila_resultado["disponible_ves"] = None
                fila_resultado["predespacho_ves"] = None
            else:
                fila_resultado["disponible_ves"] = ref["disponible_ves"]
                fila_resultado["predespacho_ves"] = ref["predespacho_ves"]
        resultado.append(fila_resultado)
        if len(resultado) >= limit:
            break
    return timestamp, resultado


def _calcular_permanencias(
    eventos: list[dict], ahora: datetime
) -> list[dict]:
    """Máquina de estados por SKU sobre eventos ordenados ascendente.

    Reglas por SKU (eventos con timestamp parseable vía datetime.fromisoformat;
    eventos con timestamp inválido se ignoran):
      - ENVIO_VES_121: si no hay ciclo abierto → abre con timestamp (ingreso).
        Si ya hay abierto → absorbe (mantiene el PRIMER ingreso).
      - TRANSFERENCIA_INSPECCION_VES: si hay abierto → cierra
        (ingreso=abierto, salida=timestamp, duracion=salida−ingreso,
        estado="Retornado"), abierto=None. Si no hay abierto → descarta.
      - Al final: abiertos → estado "En inspección", salida=None,
        duracion=ahora−ingreso.

    Cada resultado: dict con claves sku, descripcion, ingreso (str ISO),
    salida (str ISO|None), duracion (timedelta|None), texto (formateado),
    estado. Orden estable: por ingreso descendente.
    """
    # Agrupar eventos por sku, ordenados por (timestamp, id) ascendente.
    eventos_por_sku: dict[str, list[dict]] = {}
    for ev in eventos:
        ts = _parsear_ts(ev.get("timestamp", ""))
        if ts is None:  # timestamp inválido: se ignora el evento
            continue
        sku = ev.get("sku", "")
        eventos_por_sku.setdefault(sku, []).append(ev)

    resultados: list[dict] = []
    for sku, evs in eventos_por_sku.items():
        evs_ordenados = sorted(
            evs,
            key=lambda e: (
                _parsear_ts(e.get("timestamp", "")),
                int(e.get("id", 0)) if e.get("id") is not None else 0,
            ),
        )

        abierto_ts: datetime | None = None
        descripcion = ""
        for ev in evs_ordenados:
            ts = _parsear_ts(ev.get("timestamp", ""))
            if ts is None:
                continue
            tipo = ev.get("alert_type", "")
            descripcion = ev.get("descripcion", "") or descripcion

            if tipo == "ENVIO_VES_121":
                if abierto_ts is None:
                    abierto_ts = ts  # abrir ciclo (primer ingreso)
                # si ya hay abierto: absorber (mantener el primero)
            elif tipo == "TRANSFERENCIA_INSPECCION_VES":
                if abierto_ts is not None:
                    duracion = ts - abierto_ts
                    resultados.append(
                        {
                            "sku": sku,
                            "descripcion": descripcion,
                            "ingreso": abierto_ts.isoformat(),
                            "salida": ts.isoformat(),
                            "duracion": duracion,
                            "texto": formatear_duracion(duracion),
                            "estado": "Retornado",
                        }
                    )
                    abierto_ts = None
                # si no hay abierto: descartar

        # Al final, ciclo aún abierto → "En inspección".
        if abierto_ts is not None:
            duracion = ahora - abierto_ts
            resultados.append(
                {
                    "sku": sku,
                    "descripcion": descripcion,
                    "ingreso": abierto_ts.isoformat(),
                    "salida": None,
                    "duracion": duracion,
                    "texto": formatear_duracion(duracion),
                    "estado": "En inspección",
                }
            )

    # Orden estable: por ingreso descendente.
    resultados.sort(
        key=lambda r: _parsear_ts(r.get("ingreso", "")), reverse=True
    )
    return resultados


def _parsear_ts(ts: str) -> datetime | None:
    """Parsea un timestamp ISO; devuelve None si es inválido."""
    try:
        return datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return None


def obtener_permanencias_121(
    db: Database,
    ahora: datetime | None = None,
    limit: int = 2000,
) -> list[dict]:
    """Calcula permanencias en almacén 121 (ciclos de inspección).

    Lee alertas `ENVIO_VES_121` y `TRANSFERENCIA_INSPECCION_VES` (más recientes
    primero, hasta `limit`) y las reordena en Python por (timestamp, id)
    ascendente antes de aplicar la máquina de estados por SKU.

    `limit` aplica a las alertas más recientes leídas de la DB (las alertas
    no se purgan). `ahora` default datetime.now(); se usa para duraciones de
    ciclos aún abiertos.

    Cada resultado: sku, descripcion, ingreso (ISO), salida (ISO|None),
    duracion (timedelta|None), texto (formateado), estado.
    """
    if ahora is None:
        ahora = datetime.now()

    filas = db.obtener_alertas(
        tipos=["ENVIO_VES_121", "TRANSFERENCIA_INSPECCION_VES"],
        limit=limit,
    )
    # obtener_alertas devuelve DESC; reordenar ASC por (timestamp, id).
    filas.sort(
        key=lambda f: (
            _parsear_ts(f.get("timestamp", "")) or datetime.min,
            int(f.get("id", 0)) if f.get("id") is not None else 0,
        )
    )
    return _calcular_permanencias(filas, ahora)
