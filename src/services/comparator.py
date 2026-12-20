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
from src.models import (
    Alert,
    UmbralIngreso,
    UMBRALES_INGRESO,
    WatchPair,
    UMBRALES_PREDESPACHO,
    WATCH_PAIRS,
)

logger = logging.getLogger(__name__)


def _buscar_stock(
    stock: dict[tuple[str, str], dict] | None, sku: str, almacen: str
) -> dict:
    if not stock:
        return {}
    return stock.get((sku, almacen), {})


def _valor(stock: dict, clave: str, default: int = 0) -> int:
    try:
        return int(stock.get(clave, default))
    except (TypeError, ValueError):
        return default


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


def _firma_ingreso(
    delta_int: int,
    delta_cum: int,
    delta_cum_previo: int,
    ref_int: int,
    ref_cum: int,
    abs_u: int,
    pct_u: float,
) -> tuple[bool, int]:
    """Firma híbrida de ingreso de stock.

    Firma(d, ref, abs_u, pct_u) = d > 0 AND d >= abs_u AND (ref <= 0 OR d >= pct_u * ref).

    Dispara si:
      - firma(delta_int, ref_int, ...)  (ingreso contra el previo), o
      - firma(delta_cum, ref_cum, ...) AND NOT firma(delta_cum_previo, ref_cum, ...)
        (nuevo ingreso contra el baseline que no ya estaba reportado).

    Devuelve (dispara, delta_reportado) donde delta_reportado es delta_int si
    disparó por intervalo, o delta_cum si disparó por acumulado.
    """
    def firma(d: int, ref: int) -> bool:
        if d <= 0:
            return False
        if d < abs_u:
            return False
        if ref > 0 and d < pct_u * ref:
            return False
        return True

    dispara_int = firma(delta_int, ref_int)
    dispara_cum = firma(delta_cum, ref_cum) and not firma(delta_cum_previo, ref_cum)
    dispara = dispara_int or dispara_cum
    delta_reportado = delta_int if dispara_int else delta_cum
    return dispara, delta_reportado


def _residual_ves(
    curr_ves: int,
    prev_ves: int,
    base_ves: int,
    curr_40: int,
    prev_40: int,
    base_40: int,
    curr_121: int,
    prev_121: int,
    base_121: int,
) -> tuple[int, int, int]:
    """Residual de VES no explicado por caídas en 40 y 121.

    Con ΔX = curr−prev y cumX = curr−base:
      res_int  = ΔVES − máx(0, −Δ40) − máx(0, −Δ121)
      res_cum  = cumVES − máx(0, −cum40) − máx(0, −cum121)
      res_cum_prev = (prevVES−baseVES) − máx(0, −(prev40−base40)) − máx(0, −(prev121−base121))

    Un caída en 40 o 121 "explica" una caída en VES (merma interna), por lo que
    el residual es el incremento de VES que no se justifica por esas caídas.
    Devuelve (res_int, res_cum, res_cum_prev).
    """
    delta_ves = curr_ves - prev_ves
    delta_40 = curr_40 - prev_40
    delta_121 = curr_121 - prev_121

    cum_ves = curr_ves - base_ves
    cum_40 = curr_40 - base_40
    cum_121 = curr_121 - base_121

    prev_cum_ves = prev_ves - base_ves
    prev_cum_40 = prev_40 - base_40
    prev_cum_121 = prev_121 - base_121

    res_int = delta_ves - max(0, -delta_40) - max(0, -delta_121)
    res_cum = cum_ves - max(0, -cum_40) - max(0, -cum_121)
    res_cum_prev = prev_cum_ves - max(0, -prev_cum_40) - max(0, -prev_cum_121)

    return res_int, res_cum, res_cum_prev


def detectar(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict] | None = None,
    watch_pairs: list[WatchPair] | None = None,
    umbrales_predespacho: dict[str, int] | None = None,
    dedupe_ventana_segundos: int = 0,
    umbrales_ingreso: dict[str, UmbralIngreso] | None = None,
) -> list[Alert]:
    """Ejecuta la detección sobre stock_actual vs stock_previo y baseline.

    Contrato (cerrado):

    - `stock_actual` y `stock_previo`: dict[(sku, almacen)] -> {"stock": int, "predespacho": int, ...}.
    - `stock_previo` lo construye el scheduler desde `db.obtener_ultimo_snapshot()` ANTES de guardar
      el snapshot actual. Si es None o vacío, `detectar` devuelve [] y loguea warning (el scheduler siembra).
    - Si un (sku, almacen) falta en prev: prev stock/pred = 0. Si falta en base: base = 0.
    - El baseline se carga dentro de `detectar`; si está vacío, devuelve [] y loguea warning.
    - `dedupe_ventana_segundos`: si >0, `db.existe_alerta_reciente` evita re-alerta de una misma señal
      en la ventana (clave alert_type, sku, almacen_origen, almacen_destino).
    - `umbrales_ingreso`: dict[str, UmbralIngreso] con las señales de ingreso. Default `UMBRALES_INGRESO`.

    Secciones (en orden):
      1. Transferencias por par vigilado (TRANSFERENCIA_*), incluyendo
         ENVIO_VES_121 (par VES→121).
      2. Ingresos (INGRESO_APT, INGRESO_VES_EXTERNO).
      3. Predespacho alto (PREDESPACHO_ALTO) y quiebre (PRED_DESPACHO_QUEBRE) por almacén.

    Campos de Alert por sección:
      - Transferencia: descripcion del origen, almacen_origen/destino = par, deltas reportados,
        predespacho_valor = pred origen, stock_actual = stock origen, umbral_usado = abs_origen.
      - Ingreso: descripcion de datos del almacén destino, almacen_origen="", almacen_destino=almacén,
        delta_stock_origen=0, delta_stock_destino=delta reportado, predespacho_valor=0,
        stock_actual=stock destino, umbral_usado=float(absoluto).
      - ENVIO_VES_121: como transferencia (origen VES, destino 121).
      - Predespacho/quiebre: almacen_origen=almacén, almacen_destino="", deltas 0,
        predespacho_valor=pred curr, stock_actual=stock curr.

    Retorna la lista de alertas nuevas insertadas en la DB.
    """
    watch_pairs = watch_pairs or WATCH_PAIRS
    umbrales_predespacho = umbrales_predespacho or UMBRALES_PREDESPACHO
    umbrales_ingreso = umbrales_ingreso or UMBRALES_INGRESO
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

            stock_o = _valor(datos_o, "stock")
            stock_d = _valor(datos_d, "stock")
            pred_o = _valor(datos_o, "predespacho")
            desc = datos_o.get("descripcion") or datos_d.get("descripcion", "")

            base_o = baselines.get((sku, par.origen), {})
            base_d = baselines.get((sku, par.destino), {})
            stock_base_o = _valor(base_o, "stock")
            stock_base_d = _valor(base_d, "stock")

            # Deltas contra prev (intervalo) y contra baseline (acumulado).
            stock_prev_o = _valor(prev_o, "stock")
            stock_prev_d = _valor(prev_d, "stock")
            pred_prev_o = _valor(prev_o, "predespacho")
            pred_prev_d = _valor(prev_d, "predespacho")

            delta_o_int = stock_prev_o - stock_o  # salida del origen vs previo
            delta_d_int = stock_d - stock_prev_d  # entrada al destino vs previo
            delta_o_cum = stock_base_o - stock_o  # salida del origen vs baseline
            delta_d_cum = stock_d - stock_base_d  # entrada al destino vs baseline

            # Firma del intervalo (vs previo).
            sig_int = _sig(
                delta_o_int,
                delta_d_int,
                stock_prev_o,
                stock_prev_d,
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
                stock_base_o,
                stock_base_d,
                par.umbral_abs_origen,
                par.umbral_pct_origen,
                par.umbral_abs_destino,
                par.umbral_pct_destino,
                par.correlacion_min,
                par.correlacion_max,
            )
            # Para sig_cum_previo comparamos el previo contra el baseline.
            delta_o_cum_previo = stock_base_o - stock_prev_o
            delta_d_cum_previo = stock_prev_d - stock_base_d
            sig_cum_previo = _sig(
                delta_o_cum_previo,
                delta_d_cum_previo,
                stock_base_o,
                stock_base_d,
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
                stock_actual=stock_o,
                umbral_usado=float(par.umbral_abs_origen),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Transferencia detectada: %s %s→%s sku=%s delta_o=%d delta_d=%d",
                par.alerta_tipo, par.origen, par.destino, sku,
                delta_o_alerta, delta_d_alerta,
            )

    # ── 2. Ingresos (antes de predespacho, después de transferencias) ────
    # skus_actual_por_alm ya está definido arriba (línea 231) para transferencias;
    # se reutiliza aquí sin reconstruir.

    def _stock_en(almacen: str, sku: str) -> int:
        """Stock de un SKU en un almacén de stock_actual (0 si no existe)."""
        return _valor(_buscar_stock(stock_actual, sku, almacen), "stock")

    def _stock_prev_en(almacen: str, sku: str) -> int:
        return _valor(_buscar_stock(stock_previo, sku, almacen), "stock")

    def _stock_base_en(almacen: str, sku: str) -> int:
        base = baselines.get((sku, almacen), {})
        return _valor(base, "stock")

    # 2a. INGRESO_APT: SKUs presentes en almacén "40".
    umbral_apt = umbrales_ingreso.get("ingreso_apt")
    if umbral_apt is not None:
        for sku in sorted(skus_actual_por_alm.get("40", set())):
            datos40 = _buscar_stock(stock_actual, sku, "40")
            curr40 = _valor(datos40, "stock")
            desc = datos40.get("descripcion", "")

            prev40 = _stock_prev_en("40", sku)
            base40 = _stock_base_en("40", sku)

            delta_int = curr40 - prev40
            delta_cum = curr40 - base40
            delta_cum_prev = prev40 - base40

            dispara, delta_reportado = _firma_ingreso(
                delta_int, delta_cum, delta_cum_prev,
                prev40, base40, umbral_apt.absoluto, umbral_apt.pct,
            )
            if not dispara:
                continue

            if dedupe_ventana_segundos > 0 and db.existe_alerta_reciente(
                "INGRESO_APT", sku, "", "40", dedupe_ventana_segundos
            ):
                continue

            alerta = Alert(
                timestamp=ahora,
                alert_type="INGRESO_APT",
                sku=sku,
                descripcion=desc,
                almacen_origen="",
                almacen_destino="40",
                delta_stock_origen=0,
                delta_stock_destino=delta_reportado,
                predespacho_valor=0,
                stock_actual=curr40,
                umbral_usado=float(umbral_apt.absoluto),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Ingreso APT detectado: sku=%s almacen=40 delta=%d curr=%d umbral=%d",
                sku, delta_reportado, curr40, umbral_apt.absoluto,
            )

    # 2b. INGRESO_VES_EXTERNO: SKUs presentes en almacén "VES".
    umbral_ves = umbrales_ingreso.get("ingreso_ves_externo")
    if umbral_ves is not None:
        for sku in sorted(skus_actual_por_alm.get("VES", set())):
            datos_ves = _buscar_stock(stock_actual, sku, "VES")
            curr_ves = _valor(datos_ves, "stock")
            desc = datos_ves.get("descripcion", "")

            prev_ves = _stock_prev_en("VES", sku)
            base_ves = _stock_base_en("VES", sku)
            curr_40 = _stock_en("40", sku)
            prev_40 = _stock_prev_en("40", sku)
            base_40 = _stock_base_en("40", sku)
            curr_121 = _stock_en("121", sku)
            prev_121 = _stock_prev_en("121", sku)
            base_121 = _stock_base_en("121", sku)

            res_int, res_cum, res_cum_prev = _residual_ves(
                curr_ves, prev_ves, base_ves,
                curr_40, prev_40, base_40,
                curr_121, prev_121, base_121,
            )

            dispara, delta_reportado = _firma_ingreso(
                res_int, res_cum, res_cum_prev,
                prev_ves, base_ves, umbral_ves.absoluto, umbral_ves.pct,
            )
            if not dispara:
                continue

            if dedupe_ventana_segundos > 0 and db.existe_alerta_reciente(
                "INGRESO_VES_EXTERNO", sku, "", "VES", dedupe_ventana_segundos
            ):
                continue

            alerta = Alert(
                timestamp=ahora,
                alert_type="INGRESO_VES_EXTERNO",
                sku=sku,
                descripcion=desc,
                almacen_origen="",
                almacen_destino="VES",
                delta_stock_origen=0,
                delta_stock_destino=delta_reportado,
                predespacho_valor=0,
                stock_actual=curr_ves,
                umbral_usado=float(umbral_ves.absoluto),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Ingreso VES externo detectado: sku=%s almacen=VES residual=%d curr=%d umbral=%d",
                sku, delta_reportado, curr_ves, umbral_ves.absoluto,
            )

    # ── 3. Predespacho alto (cruce) y quiebre (cruce) por almacén ──
    for (sku, almacen), datos in stock_actual.items():
        umbral = umbrales_predespacho.get(almacen)
        if umbral is None:
            continue
        pred_curr = _valor(datos, "predespacho")
        stock_curr = _valor(datos, "stock")
        desc = datos.get("descripcion", "")

        prev_datos = _buscar_stock(stock_previo, sku, almacen)
        pred_prev = _valor(prev_datos, "predespacho")
        stock_prev = _valor(prev_datos, "stock")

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
                stock_actual=stock_curr,
                umbral_usado=float(umbral),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Predespacho alto (cruce): almacen=%s sku=%s pred=%d umbral=%d",
                almacen, sku, pred_curr, umbral,
            )

        # Quiebre: cruce curr_pred > curr_stock AND NOT (prev_pred > prev_stock).
        if pred_curr > stock_curr and not (pred_prev > stock_prev):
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
                stock_actual=stock_curr,
                umbral_usado=float(stock_curr),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Riesgo quiebre (cruce): almacen=%s sku=%s pred=%d stock=%d",
                almacen, sku, pred_curr, stock_curr,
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
        WatchPair(
            origen="VES",
            destino="121",
            nombre_origen="VES",
            nombre_destino="INSPECCION",
            alerta_tipo="ENVIO_VES_121",
            descripcion="Envío a inspección: VES → 121",
            umbral_abs_origen=getattr(settings, "umbral_envio_ves_121_abs", 30),
            umbral_pct_origen=getattr(settings, "umbral_envio_ves_121_pct", 0.15),
            umbral_abs_destino=getattr(settings, "umbral_envio_ves_121_abs", 30),
            umbral_pct_destino=getattr(settings, "umbral_envio_ves_121_pct", 0.15),
            correlacion_min=getattr(settings, "umbral_correlacion_min", 0.7),
            correlacion_max=getattr(settings, "umbral_correlacion_max", 1.3),
        ),
    ]


def _umbrales_ingreso_desde_settings(settings) -> dict[str, UmbralIngreso]:
    """Umbrales híbridos de ingresos desde Settings (defaults seguros)."""
    return {
        "ingreso_apt": UmbralIngreso(
            absoluto=getattr(settings, "umbral_ingreso_apt_abs", 100),
            pct=getattr(settings, "umbral_ingreso_apt_pct", 0.20),
        ),
        "ingreso_ves_externo": UmbralIngreso(
            absoluto=getattr(settings, "umbral_ingreso_ves_abs", 150),
            pct=getattr(settings, "umbral_ingreso_ves_pct", 0.20),
        ),
    }


def _umbrales_predespacho_desde_settings(settings) -> dict[str, int]:
    return {
        "VES": getattr(settings, "umbral_predespacho_ves", 150),
        "121": getattr(settings, "umbral_predespacho_inspeccion", 100),
        "40": getattr(settings, "umbral_predespacho_apt", 200),
    }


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
        umbrales_ingreso=_umbrales_ingreso_desde_settings(settings),
    )
