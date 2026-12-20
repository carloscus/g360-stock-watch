"""Comparator: detecta transferencias y alertas de predespacho.

Contrato (cerrado):

    def detectar(db, stock_actual, stock_previo, watch_pairs=None, umbrales_predespacho=None) -> list[Alert]
    def ejecutar_check(db, stock_actual, stock_previo, settings) -> list[Alert]

- `stock_actual` y `stock_previo`: dict[(sku, almacen)] -> {"stock": int, "predespacho": int, ...}.
- `stock_previo` lo construye el scheduler desde `db.obtener_ultimo_snapshot()` ANTES de guardar
  el snapshot actual. Si es None o vacío, `detectar` devuelve [] y loguea warning (el scheduler siembra).
- Si un (sku, almacen) falta en prev: prev stock/pred = 0.
- El baseline se carga dentro de `detectar`; si está vacío, devuelve [] y loguea warning.
- Se eliminó `_ratio_correlacion`, `_existe_alerta_reciente` en memoria y el parámetro `umbral_correlacion`.
- `sig(Δo, Δd, ref_o, ref_d)` = Δo > 0 AND Δo >= abs_o AND (ref_o <= 0 OR Δo >= pct_o*ref_o)
  AND Δd >= 0 AND Δd >= abs_d AND (ref_d <= 0 OR Δd >= pct_d*ref_d) AND corr_min <= Δd/Δo <= corr_max.
- `delta_*_cum` contra baseline; `delta_*_int` contra prev.
- Transferencia = sig_int OR (sig_cum_ahora AND NOT sig_cum_previo).
- Predespacho alto = cruce curr_pred > umbral AND NOT (prev_pred > umbral).
- Quiebre = cruce curr_pred > curr_stock AND NOT (prev_pred > prev_stock).
- SKU nuevo SOLO en destino NO dispara transferencia (no hay Δo > 0); puede disparar predespacho/quiebre.
- SKU ausente del actual: no se itera, sin alerta. SKU ausente de prev: prev=0.
- Movimiento que persiste: sig_cum_previo verdadero → no re-alerta. Movimiento nuevo encima: sig_int verdadero → alerta.
"""

from __future__ import annotations

import logging
from datetime import datetime

from src.database import Database
from src.models import Alert, WatchPair, UMBRALES_PREDESPACHO, WATCH_PAIRS
from src.models import campo_valido, valor_disponible

logger = logging.getLogger(__name__)


def _buscar_stock(
    stock: dict[tuple[str, str], dict] | None, sku: str, almacen: str
) -> dict:
    if not stock:
        return {}
    return stock.get((sku, almacen), {})


def _valor_disponible(datos: dict, almacen: str, sku: str) -> int:
    """Valor de `disponible` para `datos` de un registro.

    - Registro vacio (ausente) -> 0 (contrato "ausente=0").
    - Registro presente -> `valor_disponible` (disponible real; ValueError si
      121 sin disponible).
    """
    if not datos:
        return 0
    return valor_disponible(datos, almacen, sku)


def _valor_predespacho(datos: dict) -> int:
    try:
        return int(datos.get("predespacho", 0))
    except (TypeError, ValueError):
        return 0


def _sig(
    delta_o: int,
    delta_d: int,
    ref_o: int,
    ref_d: int,
    abs_o: int,
    pct_o: float,
    abs_d: int,
    pct_d: float,
    corr_min: float,
    corr_max: float,
) -> bool:
    """Evalúa la firma híbrida de movimiento significativo.

    sig = Δo > 0 AND Δo >= abs_o AND (ref_o <= 0 OR Δo >= pct_o*ref_o)
          AND Δd >= 0 AND Δd >= abs_d AND (ref_d <= 0 OR Δd >= pct_d*ref_d)
          AND corr_min <= Δd/Δo <= corr_max
    """
    if delta_o <= 0:
        return False
    if delta_d < 0:
        return False
    if delta_o < abs_o:
        return False
    if ref_o > 0 and delta_o < pct_o * ref_o:
        return False
    if delta_d < abs_d:
        return False
    if ref_d > 0 and delta_d < pct_d * ref_d:
        return False
    if delta_o > 0:
        ratio = delta_d / delta_o
    else:
        ratio = 0.0
    if not (corr_min <= ratio <= corr_max):
        return False
    return True


def detectar(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict] | None = None,
    watch_pairs: list[WatchPair] | None = None,
    umbrales_predespacho: dict[str, int] | None = None,
    dedupe_ventana_segundos: int = 0,
) -> list[Alert]:
    """Ejecuta la detección sobre stock_actual vs stock_previo y baseline.

    Retorna la lista de alertas nuevas insertadas en la DB.
    """
    watch_pairs = watch_pairs or WATCH_PAIRS
    umbrales_predespacho = umbrales_predespacho or UMBRALES_PREDESPACHO
    ahora = datetime.now()
    nuevas: list[Alert] = []

    if not stock_previo:
        logger.warning("detectar: stock_previo vacío o None; sin detección (siembra).")
        return nuevas

    baselines = db.cargar_baselines()
    if not baselines:
        logger.warning("detectar: baseline vacío; sin detección (siembra).")
        return nuevas

    # Índices de SKUs por almacén para recorrer eficientemente.
    skus_actual_por_alm: dict[str, set[str]] = {}
    for (sku, almacen) in stock_actual:
        skus_actual_por_alm.setdefault(almacen, set()).add(sku)

    # ── 1. Transferencias por par vigilado ────────────────────────────
    for par in watch_pairs:
        skus_origen = skus_actual_por_alm.get(par.origen, set())
        skus_destino = skus_actual_por_alm.get(par.destino, set())
        skus = skus_origen | skus_destino

        for sku in sorted(skus):
            datos_o = _buscar_stock(stock_actual, sku, par.origen)
            datos_d = _buscar_stock(stock_actual, sku, par.destino)
            prev_o = _buscar_stock(stock_previo, sku, par.origen)
            prev_d = _buscar_stock(stock_previo, sku, par.destino)

            disp_o = _valor_disponible(datos_o, par.origen, sku)
            disp_d = _valor_disponible(datos_d, par.destino, sku)
            desc = datos_o.get("descripcion") or datos_d.get("descripcion", "")

            base_o = baselines.get((sku, par.origen), {})
            base_d = baselines.get((sku, par.destino), {})
            disp_base_o = _valor_disponible(base_o, par.origen, sku)
            disp_base_d = _valor_disponible(base_d, par.destino, sku)

            # Deltas contra prev (intervalo) y contra baseline (acumulado).
            disp_prev_o = _valor_disponible(prev_o, par.origen, sku)
            disp_prev_d = _valor_disponible(prev_d, par.destino, sku)
            pred_prev_o = _valor_predespacho(prev_o)
            pred_prev_d = _valor_predespacho(prev_d)

            delta_o_int = disp_prev_o - disp_o  # salida del origen vs previo
            delta_d_int = disp_d - disp_prev_d  # entrada al destino vs previo
            delta_o_cum = disp_base_o - disp_o  # salida del origen vs baseline
            delta_d_cum = disp_d - disp_base_d  # entrada al destino vs baseline

            # Firma del intervalo (vs previo).
            sig_int = _sig(
                delta_o_int,
                delta_d_int,
                disp_prev_o,
                disp_prev_d,
                par.umbral_abs_origen,
                par.umbral_pct_origen,
                par.umbral_abs_destino,
                par.umbral_pct_destino,
                par.correlacion_min,
                par.correlacion_max,
            )
            # Firma acumulada ahora y en el previo.
            sig_cum_ahora = _sig(
                delta_o_cum,
                delta_d_cum,
                disp_base_o,
                disp_base_d,
                par.umbral_abs_origen,
                par.umbral_pct_origen,
                par.umbral_abs_destino,
                par.umbral_pct_destino,
                par.correlacion_min,
                par.correlacion_max,
            )
            # Para sig_cum_previo comparamos el previo contra el baseline.
            delta_o_cum_previo = disp_base_o - disp_prev_o
            delta_d_cum_previo = disp_prev_d - disp_base_d
            sig_cum_previo = _sig(
                delta_o_cum_previo,
                delta_d_cum_previo,
                disp_base_o,
                disp_base_d,
                par.umbral_abs_origen,
                par.umbral_pct_origen,
                par.umbral_abs_destino,
                par.umbral_pct_destino,
                par.correlacion_min,
                par.correlacion_max,
            )

            es_transferencia = sig_int or (sig_cum_ahora and not sig_cum_previo)
            if not es_transferencia:
                continue

            # Dedupe SQL: evitar re-alerta de un movimiento persistente.
            if dedupe_ventana_segundos > 0 and db.existe_alerta_reciente(
                par.alerta_tipo, sku, par.origen, par.destino, dedupe_ventana_segundos
            ):
                continue

            # Deltas que dispararon la alerta (no mezclar escalas).
            if sig_int:
                delta_o_alerta, delta_d_alerta = delta_o_int, delta_d_int
            else:
                delta_o_alerta, delta_d_alerta = delta_o_cum, delta_d_cum

            # pred_o = predespacho del origen si es campo valido, si no 0.
            pred_o = (
                _valor_predespacho(datos_o)
                if campo_valido(par.origen, "predespacho")
                else 0
            )
            alerta = Alert(
                timestamp=ahora,
                alert_type=par.alerta_tipo,
                sku=sku,
                descripcion=desc,
                almacen_origen=par.origen,
                almacen_destino=par.destino,
                delta_stock_origen=delta_o_alerta,
                delta_stock_destino=delta_d_alerta,
                predespacho_valor=pred_o,
                stock_actual=disp_o,
                umbral_usado=float(par.umbral_abs_origen),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Transferencia detectada: %s %s→%s sku=%s delta_o=%d delta_d=%d",
                par.alerta_tipo, par.origen, par.destino, sku,
                delta_o_alerta, delta_d_alerta,
            )

    # ── 2. Predespacho alto (cruce) y quiebre (cruce) por almacén ──
    for (sku, almacen), datos in stock_actual.items():
        # Suprime PREDESPACHO_ALTO/QUEBRE en almacenes donde "predespacho" no
        # es campo valido (p.ej. 121), aunque se inyecte umbral para ese almacen.
        if not campo_valido(almacen, "predespacho"):
            continue
        umbral = umbrales_predespacho.get(almacen)
        if umbral is None:
            continue

        disp_curr = valor_disponible(datos, almacen, sku)
        pred_curr = _valor_predespacho(datos)
        desc = datos.get("descripcion", "")

        prev_datos = _buscar_stock(stock_previo, sku, almacen)
        disp_prev = valor_disponible(prev_datos, almacen, sku) if prev_datos else 0
        pred_prev = _valor_predespacho(prev_datos)

        # Predespacho alto: cruce curr_pred > umbral AND NOT (prev_pred > umbral).
        if pred_curr > umbral and not (pred_prev > umbral):
            # Dedupe SQL.
            if dedupe_ventana_segundos > 0 and db.existe_alerta_reciente(
                "PREDESPACHO_ALTO", sku, almacen, "", dedupe_ventana_segundos
            ):
                continue
            alerta = Alert(
                timestamp=ahora,
                alert_type="PREDESPACHO_ALTO",
                sku=sku,
                descripcion=desc,
                almacen_origen=almacen,
                almacen_destino="",
                delta_stock_origen=0,
                delta_stock_destino=0,
                predespacho_valor=pred_curr,
                stock_actual=disp_curr,
                umbral_usado=float(umbral),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Predespacho alto (cruce): almacen=%s sku=%s pred=%d umbral=%d",
                almacen, sku, pred_curr, umbral,
            )

        # Quiebre: cruce curr_pred > disp_curr AND NOT (prev_pred > disp_prev).
        if pred_curr > disp_curr and not (pred_prev > disp_prev):
            # Dedupe SQL.
            if dedupe_ventana_segundos > 0 and db.existe_alerta_reciente(
                "PRED_DESPACHO_QUEBRE", sku, almacen, "", dedupe_ventana_segundos
            ):
                continue
            alerta = Alert(
                timestamp=ahora,
                alert_type="PRED_DESPACHO_QUEBRE",
                sku=sku,
                descripcion=desc,
                almacen_origen=almacen,
                almacen_destino="",
                delta_stock_origen=0,
                delta_stock_destino=0,
                predespacho_valor=pred_curr,
                stock_actual=disp_curr,
                umbral_usado=float(disp_curr),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Riesgo quiebre (cruce): almacen=%s sku=%s pred=%d disponible=%d",
                almacen, sku, pred_curr, disp_curr,
            )

    return nuevas


def _watch_pairs_desde_settings(settings) -> list[WatchPair]:
    """Construye WatchPair desde la configuracion efectiva (umbrales híbridos)."""
    return [
        WatchPair(
            origen="121",
            destino="VES",
            nombre_origen="INSPECCION",
            nombre_destino="VES",
            alerta_tipo="TRANSFERENCIA_INSPECCION_VES",
            descripcion="Retorno para venta desde Inspeccion",
            umbral_abs_origen=getattr(settings, "umbral_abs_inspeccion_ves", 30),
            umbral_pct_origen=getattr(settings, "umbral_pct_inspeccion_ves", 0.15),
            umbral_abs_destino=getattr(settings, "umbral_abs_inspeccion_ves", 30),
            umbral_pct_destino=getattr(settings, "umbral_pct_inspeccion_ves", 0.15),
            correlacion_min=getattr(settings, "umbral_correlacion_min", 0.7),
            correlacion_max=getattr(settings, "umbral_correlacion_max", 1.3),
        ),
        WatchPair(
            origen="40",
            destino="VES",
            nombre_origen="APT",
            nombre_destino="VES",
            alerta_tipo="TRANSFERENCIA_APT_VES",
            descripcion="Liberacion produccion desde APT",
            umbral_abs_origen=getattr(settings, "umbral_abs_apt_ves", 100),
            umbral_pct_origen=getattr(settings, "umbral_pct_apt_ves", 0.20),
            umbral_abs_destino=getattr(settings, "umbral_abs_apt_ves", 100),
            umbral_pct_destino=getattr(settings, "umbral_pct_apt_ves", 0.20),
            correlacion_min=getattr(settings, "umbral_correlacion_min", 0.7),
            correlacion_max=getattr(settings, "umbral_correlacion_max", 1.3),
        ),
    ]


def _umbrales_predespacho_desde_settings(settings) -> dict[str, int]:
    """Umbrales de predespacho por almacén, filtrados por campo valido.

    Se leen `umbral_predespacho_ves` y `umbral_predespacho_apt` de Settings.
    NO se evalúa `settings.umbral_predespacho_inspeccion` (121 ya no tiene
    umbral; su supresión deriva de `campo_valido(almacen,"predespacho")`).
    """
    umbrales = {
        "VES": getattr(settings, "umbral_predespacho_ves", 150),
        "40": getattr(settings, "umbral_predespacho_apt", 200),
    }
    return {a: u for a, u in umbrales.items() if campo_valido(a, "predespacho")}


def ejecutar_check(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict] | None,
    settings,
) -> list[Alert]:
    """Wrapper conveniente que lee umbrales del settings y detecta."""
    return detectar(
        db,
        stock_actual,
        stock_previo,
        watch_pairs=_watch_pairs_desde_settings(settings),
        umbrales_predespacho=_umbrales_predespacho_desde_settings(settings),
        dedupe_ventana_segundos=getattr(settings, "dedupe_ventana_segundos", 0),
    )
