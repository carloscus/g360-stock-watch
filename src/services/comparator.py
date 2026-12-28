"""Comparator: detecta transferencias, ingresos y alertas de predespacho.

Contrato (cerrado):

    def detectar(db, stock_actual, stock_previo, watch_pairs=None, umbrales_predespacho=None) -> list[Alert]
    def ejecutar_check(db, stock_actual, stock_previo, settings) -> list[Alert]

- `stock_actual` y `stock_previo`: dict[(sku, almacen)] -> {"stock": int, "predespacho": int, "disponible": int, ...}.
- `stock_previo` lo construye el scheduler desde `db.obtener_ultimo_snapshot()` ANTES de guardar
  el snapshot actual. Si es None o vacío, `detectar` devuelve [] y loguea warning (el scheduler siembra).
- Si un (sku, almacen) falta en prev: prev disponible/pred = 0.
- El baseline se carga dentro de `detectar`; si está vacío, devuelve [] y loguea warning.

Campos válidos por almacén (fuente única: `models.CAMPOS_VALIDOS_POR_ALMACEN`):
- 121: ("disponible",) ; VES: ("disponible", "predespacho") ;
  40: ("disponible", "predespacho") ; desconocido: conservador (sin señales
  ni campos de negocio).
- `stock` NO es campo válido en ningún almacén: solo se persiste para
  derivación/trazabilidad. TODAS las señales se calculan sobre `disponible` (D).
- PREDESPACHO_ALTO y PRED_DESPACHO_QUEBRE se evalúan solo si "predespacho" es
  campo válido en el almacén (se suprimen en 121 aunque se inyecte umbral;
  la supresión deriva de la tabla, nunca de un hardcode "121").

Señales (D = disponible; registro ausente D=0):
- Transferencias por par o→d (pares: 121→VES, 40→VES, VES→121):
  Δo_int = D_prev,o − D_curr,o ; Δd_int = D_curr,d − D_prev,d ;
  refs = D_prev de cada extremo; acumulados y sig_cum_previo contra baseline
  igual que antes.
  sig(Δo,Δd,ref_o,ref_d,abs_o,pct_o,abs_d,pct_d,corr_min,corr_max) =
      Δo>0 AND Δo>=abs_o AND (ref_o<=0 OR Δo>=pct_o*ref_o)
      AND Δd>=0 AND Δd>=abs_d AND (ref_d<=0 OR Δd>=pct_d*ref_d)
      AND corr_min <= Δd/Δo <= corr_max.
  transferencia = sig_int OR (sig_cum_ahora AND NOT sig_cum_previo).
  Deltas reportados: los del intervalo si dispara sig_int; si no los acumulados.
- Ingresos: g(d, ref, abs_u, pct_u) = d>0 AND d>=abs_u AND (ref<=0 OR d>=pct_u*ref).
  _firma_ingreso dispara = g(delta_int,ref_int) OR (g(delta_cum,ref_cum) AND
  NOT g(delta_cum_previo,ref_cum)); delta_reportado = delta_int si dispara_int,
  sino delta_cum. INGRESO_APT sobre D de 40. INGRESO_VES_EXTERNO: _residual_ves
  sobre D de VES/40/121; referencias D_prev,VES y D_base,VES.
- Predespacho alto (cruce): P_curr > umbral AND NOT (P_prev > umbral).
- Quiebre (cruce): (D_curr == 0 AND P_curr > 0) AND NOT (D_prev == 0 AND P_prev > 0).
  CAMBIO SEMÁNTICO respecto de la vieja P > S: incluye P == S (todo
  comprometido, disponible en 0 sin déficit). No son fórmulas equivalentes por
  el clamp de D; el caso S=0,P=0 no alerta.
- SKU nuevo SOLO en destino NO dispara transferencia (no hay Δo > 0).
- SKU ausente del actual: no se itera, sin alerta. SKU ausente de prev: prev=0.
- Movimiento que persiste: sig_cum_previo verdadero → no re-alerta.
- SALIDA_NO_EXPLICADA (Q-042): caída de D en A ∈ {"121","40"} no compensada por
  suba en VES. Para cada A (orden fijo "121","40") y cada SKU en A:
    caida_int  = max(0, D_prev,A − D_curr,A)
    suba_ves   = max(0, D_curr,VES − D_prev,VES)
    res_int    = caida_int − suba_ves
    cum_caida  = max(0, D_base,A − D_curr,A)
    cum_suba   = max(0, D_curr,VES − D_base,VES)
    res_cum    = cum_caida − cum_suba
    res_cum_prev = max(0, D_base,A − D_prev,A) − max(0, D_prev,VES − D_base,VES)
  Disparo reusa _firma_ingreso(res_int, res_cum, res_cum_prev, prev_a, base_a,
  abs_a, pct_a) (exige d>0, d>=abs y d>=pct*ref con ref<=0 solo abs). delta de
  salida es POSITIVO (magnitud de la caída, consistente con transferencias).
  SKU nuevo en A (no en prev) → se salta (no evalúa). SKU nuevo en baseline →
  se pasa base_a=prev_a, por lo que res_cum ≡ res_int y res_cum_prev = 0, lo que
  no aporta un disparo de acumulado nuevo (el disparo, si corresponde, sale por
  la rama del intervalo). VES y 129 nunca son A. Sin toast (no está en
  TIPOS_TOAST ni PRIORIDAD). ΔVES es NETO de ventas (limitación aceptada:
  véase RIESGOS ACEPTADOS / SALIDA_NO_EXPLICADA más abajo).
  Mapeo de campos: delta_stock_origen = magnitud positiva de la caída;
  delta_stock_destino = 0; almacen_origen = A; almacen_destino = "";
  predespacho_valor = _predespacho_valido(datos_a, A) (0 en 121, predespacho en
  40 si aplica); stock_actual = D_curr,A; umbral_usado = float(abs_a).

Mapeo de campos de Alert (nombres de columna legacy, ver Alert):
  | Tipo                              | stock_actual | predespacho_valor              | deltas            |
  | Transferencias (3 pares)          | D origen     | P origen si válido allí, 0 si no | delta de D       |
  | INGRESO_APT / INGRESO_VES_EXTERNO | D destino    | 0 siempre                     | delta de D        |
  | PREDESPACHO_ALTO / QUEBRE         | D almacén    | P del almacén                 | 0                 |
  umbral_usado: umbral absoluto; en quiebre, D actual (contrato existente).

RIESGO ACEPTADO (decisión explícita del usuario): al calcular señales sobre
disponible, un cambio de predespacho SIN movimiento físico puede disparar
señales falsas (ej. 121 P:0→300 y VES P:300→0 con stock constante ⇒
transferencia falsa con ratio 1.0; cancelación de compromiso en 40 ⇒ ingreso
APT falso) o enmascarar reales (residual VES). Se acepta sin guard; los tests
lo documentan explícitamente.

RIESGOS ACEPTADOS — SALIDA_NO_EXPLICADA (Q-042):
(a) ΔVES neto de ventas: un tránsito A→VES consumido en el mismo ciclo puede
    figurar como salida no explicada (falso positivo).
(b) una entrada concurrente en VES (producción/reposición) puede compensar
    una salida real (falso negativo).
(c) consumo/venta en VES puede enmascarar una salida real (falso negativo).
(d) la compensación es neta entre snapshots y no prueba causalidad.
(e) la rama acumulada reporta residual vs baseline (no delta del intervalo),
    igual que ingresos.
(f) VES excluido porque su caída es consumo/venta normal; 129 excluido por
    alcance.
"""

from __future__ import annotations

import logging
from datetime import datetime

from src.database import Database
from src.services import consultas
from src.models import (
    Alert,
    UmbralIngreso,
    UMBRALES_INGRESO,
    WatchPair,
    UMBRALES_PREDESPACHO,
    WATCH_PAIRS,
    campo_valido,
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


def _predespacho_valido(datos: dict, almacen: str) -> int:
    """Predespacho del registro solo si es campo válido del almacén; si no 0."""
    if not campo_valido(almacen, "predespacho"):
        return 0
    return _valor(datos, "predespacho")


def _disponible_registro(
    stock: dict[tuple[str, str], dict] | None, sku: str, almacen: str
) -> int:
    """D de un registro de `stock` (0 si falta o si 'disponible' no es válido)."""
    if not campo_valido(almacen, "disponible"):
        return 0
    return _valor(_buscar_stock(stock, sku, almacen), "disponible")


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

    Los argumentos son DISPONIBLE (D) de cada almacén.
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


def _residual_salida(
    curr_a: int,
    prev_a: int,
    base_a: int,
    curr_ves: int,
    prev_ves: int,
    base_ves: int,
) -> tuple[int, int, int]:
    """Residual de salida no explicada de A contra VES.

    Con ΔX = curr−prev y cumX = curr−base:
      caida_int  = max(0, prev_a − curr_a)
      suba_ves   = max(0, curr_ves − prev_ves)
      res_int    = caida_int − suba_ves
      cum_caida  = max(0, base_a − curr_a)
      cum_suba   = max(0, curr_ves − base_ves)
      res_cum    = cum_caida − cum_suba
      res_cum_prev = max(0, base_a − prev_a) − max(0, prev_ves − base_ves)

    Todos los argumentos son DISPONIBLE (D) de cada almacén.
    ΔVES es NETO de ventas (limitación aceptada: véase docstring del módulo,
    sección RIESGOS ACEPTADOS / señal SALIDA_NO_EXPLICADA).
    Devuelve (res_int, res_cum, res_cum_prev).
    """
    caida_int = max(0, prev_a - curr_a)
    suba_ves_int = max(0, curr_ves - prev_ves)
    res_int = caida_int - suba_ves_int

    cum_caida = max(0, base_a - curr_a)
    cum_suba = max(0, curr_ves - base_ves)
    res_cum = cum_caida - cum_suba

    res_cum_prev = max(0, base_a - prev_a) - max(0, prev_ves - base_ves)

    return res_int, res_cum, res_cum_prev


def _alertas_salida_no_explicada(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict],
    baselines: dict[tuple[str, str], dict],
    skus_actual_por_alm: dict[str, set[str]],
    umbrales: dict[str, tuple[int, float]],
    ahora: datetime,
    dedupe_ventana_segundos: int,
) -> list[Alert]:
    """SALIDA_NO_EXPLICADA: caída de D en A ∈ {"121","40"} no compensada por suba en VES.

    Umbrales híbridos por almacén A: {"121": (abs, pct), "40": (abs, pct)}.
    Se reusa _firma_ingreso TAL CUAL con (res_int, res_cum, res_cum_prev,
    prev_a, base_a, abs_a, pct_a). Sin toast.
    """
    nuevas: list[Alert] = []
    for almacen in ("121", "40"):
        umbral = umbrales.get(almacen)
        if umbral is None:
            continue
        abs_a, pct_a = umbral
        for sku in sorted(skus_actual_por_alm.get(almacen, set())):
            # Guarda de SKU nuevo: si no estaba en prev, no se evalúa.
            if (sku, almacen) not in stock_previo:
                continue

            datos_a = _buscar_stock(stock_actual, sku, almacen)
            curr_a = _disponible_registro(stock_actual, sku, almacen)
            prev_a = _disponible_registro(stock_previo, sku, almacen)
            base_a = _disponible_registro(baselines, sku, almacen)

            curr_ves = _disponible_registro(stock_actual, sku, "VES")
            prev_ves = _disponible_registro(stock_previo, sku, "VES")
            base_ves = _disponible_registro(baselines, sku, "VES")

            # VES ausente en cualquiera de los tres → D=0 (disponible_registro
            # ya devuelve 0 si falta el registro).

            if (sku, almacen) not in baselines:
                # SKU nuevo en baseline: forzar acumulados a 0 para no disparar
                # por acumulado; base_a puede pasarse como prev_a.
                res_int, res_cum, res_cum_prev = _residual_salida(
                    curr_a, prev_a, prev_a, curr_ves, prev_ves, prev_ves,
                )
            else:
                res_int, res_cum, res_cum_prev = _residual_salida(
                    curr_a, prev_a, base_a, curr_ves, prev_ves, base_ves,
                )

            dispara, delta_reportado = _firma_ingreso(
                res_int, res_cum, res_cum_prev, prev_a, base_a, abs_a, pct_a,
            )
            if not dispara:
                continue

            if dedupe_ventana_segundos > 0 and db.existe_alerta_reciente(
                "SALIDA_NO_EXPLICADA", sku, almacen, "", dedupe_ventana_segundos
            ):
                continue

            alerta = Alert(
                timestamp=ahora,
                alert_type="SALIDA_NO_EXPLICADA",
                sku=sku,
                descripcion=datos_a.get("descripcion", ""),
                almacen_origen=almacen,
                almacen_destino="",
                delta_stock_origen=delta_reportado,
                delta_stock_destino=0,
                predespacho_valor=_predespacho_valido(datos_a, almacen),
                stock_actual=curr_a,
                umbral_usado=float(abs_a),
            )
            alerta.id = db.insertar_alerta(alerta)
            nuevas.append(alerta)
            logger.info(
                "Salida no explicada detectada: sku=%s almacen=%s delta=%d curr=%d umbral=%d",
                sku, almacen, delta_reportado, curr_a, abs_a,
            )
    return nuevas


def _alertas_transferencias(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict],
    baselines: dict[tuple[str, str], dict],
    watch_pairs: list[WatchPair],
    skus_actual_por_alm: dict[str, set[str]],
    ahora: datetime,
    dedupe_ventana_segundos: int,
) -> list[Alert]:
    """Transferencias por par vigilado sobre DISPONIBLE (D)."""
    nuevas: list[Alert] = []
    for par in watch_pairs:
        # Almacén desconocido (o sin disponible válido): conservador, sin señales.
        if not (
            campo_valido(par.origen, "disponible")
            and campo_valido(par.destino, "disponible")
        ):
            continue
        skus = skus_actual_por_alm.get(par.origen, set()) | skus_actual_por_alm.get(
            par.destino, set()
        )
        for sku in sorted(skus):
            alerta = _evaluar_par(
                db, par, sku, stock_actual, stock_previo, baselines,
                ahora, dedupe_ventana_segundos,
            )
            if alerta is not None:
                nuevas.append(alerta)
    return nuevas


def _evaluar_par(
    db: Database,
    par: WatchPair,
    sku: str,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict],
    baselines: dict[tuple[str, str], dict],
    ahora: datetime,
    dedupe_ventana_segundos: int,
) -> Alert | None:
    """Evalúa un SKU para un par origen→destino y devuelve Alert o None."""
    datos_o = _buscar_stock(stock_actual, sku, par.origen)
    datos_d = _buscar_stock(stock_actual, sku, par.destino)
    prev_o = _buscar_stock(stock_previo, sku, par.origen)
    prev_d = _buscar_stock(stock_previo, sku, par.destino)

    d_o = _disponible_registro(stock_actual, sku, par.origen)
    d_d = _disponible_registro(stock_actual, sku, par.destino)
    d_prev_o = _disponible_registro(stock_previo, sku, par.origen)
    d_prev_d = _disponible_registro(stock_previo, sku, par.destino)
    d_base_o = _disponible_registro(baselines, sku, par.origen)
    d_base_d = _disponible_registro(baselines, sku, par.destino)

    delta_o_int = d_prev_o - d_o
    delta_d_int = d_d - d_prev_d
    delta_o_cum = d_base_o - d_o
    delta_d_cum = d_d - d_base_d

    sig_int = _sig(
        delta_o_int, delta_d_int, d_prev_o, d_prev_d,
        par.umbral_abs_origen, par.umbral_pct_origen,
        par.umbral_abs_destino, par.umbral_pct_destino,
        par.correlacion_min, par.correlacion_max,
    )
    sig_cum_ahora = _sig(
        delta_o_cum, delta_d_cum, d_base_o, d_base_d,
        par.umbral_abs_origen, par.umbral_pct_origen,
        par.umbral_abs_destino, par.umbral_pct_destino,
        par.correlacion_min, par.correlacion_max,
    )
    sig_cum_previo = _sig(
        d_base_o - d_prev_o, d_prev_d - d_base_d, d_base_o, d_base_d,
        par.umbral_abs_origen, par.umbral_pct_origen,
        par.umbral_abs_destino, par.umbral_pct_destino,
        par.correlacion_min, par.correlacion_max,
    )
    if not (sig_int or (sig_cum_ahora and not sig_cum_previo)):
        return None
    if dedupe_ventana_segundos > 0 and db.existe_alerta_reciente(
        par.alerta_tipo, sku, par.origen, par.destino, dedupe_ventana_segundos
    ):
        return None

    if sig_int:  # deltas del intervalo si dispara sig_int; si no los acumulados
        delta_o_alerta, delta_d_alerta = delta_o_int, delta_d_int
    else:
        delta_o_alerta, delta_d_alerta = delta_o_cum, delta_d_cum

    desc = datos_o.get("descripcion") or datos_d.get("descripcion", "")
    alerta = Alert(
        timestamp=ahora,
        alert_type=par.alerta_tipo,
        sku=sku,
        descripcion=desc,
        almacen_origen=par.origen,
        almacen_destino=par.destino,
        delta_stock_origen=delta_o_alerta,
        delta_stock_destino=delta_d_alerta,
        predespacho_valor=_predespacho_valido(datos_o, par.origen),
        stock_actual=d_o,
        umbral_usado=float(par.umbral_abs_origen),
    )
    alerta.id = db.insertar_alerta(alerta)
    logger.info(
        "Transferencia detectada: %s %s→%s sku=%s delta_o=%d delta_d=%d",
        par.alerta_tipo, par.origen, par.destino, sku,
        delta_o_alerta, delta_d_alerta,
    )
    return alerta


def _alertas_ingreso_apt(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict],
    baselines: dict[tuple[str, str], dict],
    skus_actual_por_alm: dict[str, set[str]],
    umbral: UmbralIngreso,
    ahora: datetime,
    dedupe_ventana_segundos: int,
) -> list[Alert]:
    """INGRESO_APT sobre DISPONIBLE del almacén 40."""
    if not campo_valido("40", "disponible"):
        return []
    nuevas: list[Alert] = []
    for sku in sorted(skus_actual_por_alm.get("40", set())):
        datos40 = _buscar_stock(stock_actual, sku, "40")
        curr40 = _disponible_registro(stock_actual, sku, "40")
        prev40 = _disponible_registro(stock_previo, sku, "40")
        base40 = _disponible_registro(baselines, sku, "40")

        dispara, delta_reportado = _firma_ingreso(
            curr40 - prev40, curr40 - base40, prev40 - base40,
            prev40, base40, umbral.absoluto, umbral.pct,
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
            descripcion=datos40.get("descripcion", ""),
            almacen_origen="",
            almacen_destino="40",
            delta_stock_origen=0,
            delta_stock_destino=delta_reportado,
            predespacho_valor=0,
            stock_actual=curr40,
            umbral_usado=float(umbral.absoluto),
        )
        alerta.id = db.insertar_alerta(alerta)
        nuevas.append(alerta)
        logger.info(
            "Ingreso APT detectado: sku=%s almacen=40 delta=%d curr=%d umbral=%d",
            sku, delta_reportado, curr40, umbral.absoluto,
        )
    return nuevas


def _alertas_ingreso_ves(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict],
    baselines: dict[tuple[str, str], dict],
    skus_actual_por_alm: dict[str, set[str]],
    umbral: UmbralIngreso,
    ahora: datetime,
    dedupe_ventana_segundos: int,
) -> list[Alert]:
    """INGRESO_VES_EXTERNO: residual de DISPONIBLE de VES vs caídas 40/121."""
    if not campo_valido("VES", "disponible"):
        return []
    nuevas: list[Alert] = []
    for sku in sorted(skus_actual_por_alm.get("VES", set())):
        datos_ves = _buscar_stock(stock_actual, sku, "VES")
        curr_ves = _disponible_registro(stock_actual, sku, "VES")
        prev_ves = _disponible_registro(stock_previo, sku, "VES")
        base_ves = _disponible_registro(baselines, sku, "VES")

        curr_40 = _disponible_registro(stock_actual, sku, "40")
        prev_40 = _disponible_registro(stock_previo, sku, "40")
        base_40 = _disponible_registro(baselines, sku, "40")
        curr_121 = _disponible_registro(stock_actual, sku, "121")
        prev_121 = _disponible_registro(stock_previo, sku, "121")
        base_121 = _disponible_registro(baselines, sku, "121")

        res_int, res_cum, res_cum_prev = _residual_ves(
            curr_ves, prev_ves, base_ves,
            curr_40, prev_40, base_40,
            curr_121, prev_121, base_121,
        )
        dispara, delta_reportado = _firma_ingreso(
            res_int, res_cum, res_cum_prev,
            prev_ves, base_ves, umbral.absoluto, umbral.pct,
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
            descripcion=datos_ves.get("descripcion", ""),
            almacen_origen="",
            almacen_destino="VES",
            delta_stock_origen=0,
            delta_stock_destino=delta_reportado,
            predespacho_valor=0,
            stock_actual=curr_ves,
            umbral_usado=float(umbral.absoluto),
        )
        alerta.id = db.insertar_alerta(alerta)
        nuevas.append(alerta)
        logger.info(
            "Ingreso VES externo detectado: sku=%s almacen=VES residual=%d curr=%d umbral=%d",
            sku, delta_reportado, curr_ves, umbral.absoluto,
        )
    return nuevas


def _alertas_predespacho(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict],
    umbrales_predespacho: dict[str, int],
    ahora: datetime,
    dedupe_ventana_segundos: int,
) -> list[Alert]:
    """PREDESPACHO_ALTO y PRED_DESPACHO_QUEBRE, solo donde predespacho es válido."""
    nuevas: list[Alert] = []
    for (sku, almacen), datos in stock_actual.items():
        if not campo_valido(almacen, "predespacho"):
            continue
        umbral = umbrales_predespacho.get(almacen)
        if umbral is None:
            continue
        d_curr = _valor(datos, "disponible")
        p_curr = _valor(datos, "predespacho")
        desc = datos.get("descripcion", "")
        prev_datos = _buscar_stock(stock_previo, sku, almacen)
        d_prev = _valor(prev_datos, "disponible")
        p_prev = _valor(prev_datos, "predespacho")

        if p_curr > umbral and not (p_prev > umbral):
            if not _dedupe(db, "PREDESPACHO_ALTO", sku, almacen, dedupe_ventana_segundos):
                nuevas.append(_crear_alerta_predespacho(
                    db, ahora, "PREDESPACHO_ALTO", sku, desc, almacen,
                    d_curr, p_curr, float(umbral),
                    "Predespacho alto (cruce):", umbral,
                ))
        # Cambio semántico: D == 0 y P > 0 (incluye P == S); S=0,P=0 no alerta.
        if (d_curr == 0 and p_curr > 0) and not (d_prev == 0 and p_prev > 0):
            if not _dedupe(db, "PRED_DESPACHO_QUEBRE", sku, almacen, dedupe_ventana_segundos):
                nuevas.append(_crear_alerta_predespacho(
                    db, ahora, "PRED_DESPACHO_QUEBRE", sku, desc, almacen,
                    d_curr, p_curr, float(d_curr),
                    "Riesgo quiebre (cruce):", d_curr,
                ))
    return nuevas


def _dedupe(
    db: Database, alert_type: str, sku: str, almacen: str, ventana: int
) -> bool:
    if ventana <= 0:
        return False
    return db.existe_alerta_reciente(alert_type, sku, almacen, "", ventana)


def _crear_alerta_predespacho(
    db: Database,
    ahora: datetime,
    alert_type: str,
    sku: str,
    desc: str,
    almacen: str,
    disponible: int,
    predespacho: int,
    umbral_usado: float,
    etiqueta_log: str,
    valor_log: int,
) -> Alert:
    alerta = Alert(
        timestamp=ahora,
        alert_type=alert_type,
        sku=sku,
        descripcion=desc,
        almacen_origen=almacen,
        almacen_destino="",
        delta_stock_origen=0,
        delta_stock_destino=0,
        predespacho_valor=predespacho,
        stock_actual=disponible,
        umbral_usado=umbral_usado,
    )
    alerta.id = db.insertar_alerta(alerta)
    logger.info(
        "%s almacen=%s sku=%s pred=%d disponible=%d ref=%d",
        etiqueta_log, almacen, sku, predespacho, disponible, valor_log,
    )
    return alerta


def evaluar_permanencia_121(
    db: Database,
    settings,
    stock_actual: dict[tuple[str, str], dict],
    ahora: datetime | None = None,
) -> list[Alert]:
    """PERMANENCIA_121_EXCEDIDA: ciclo abierto en 121 que supera N días.

    Lee las permanencias abiertas en 121 (`obtener_permanencias_121`) y emite
    una alerta por SKU cuyo ciclo abierto exceda el umbral base (ámbar) o el
    crítico (rojo).

    Niveles:
      - seg >= critico * 86400  → umbral_usado = float(critico) (rojo)
      - base <= seg < critico*86400 → umbral_usado = float(base) (ámbar)
      - si no → se salta (no alerta).

    Dedupe FIJO: ventana de 86400 s (24 h) por (sku, "121", ""), usando
    `db.existe_alerta_reciente` con el reloj real (no `settings.dedupe_ventana_segundos`).
    Si el SKU ya fue alertado recientemente, no se re-alerta aunque el nivel
    haya escalado (7→14): el escalado queda suprimido hasta vencer la ventana
    de 24 h (documentado).

    `ahora` es inyectable (default datetime.now()). No emite toast.
    """
    ahora = ahora or datetime.now()
    base = getattr(settings, "umbral_permanencia_121_dias", 7)
    critico = getattr(settings, "umbral_permanencia_121_dias_critico", 14)
    permanencias = consultas.obtener_permanencias_121(db, ahora=ahora)
    nuevas: list[Alert] = []
    for f in permanencias:
        if f.get("estado") != "En inspección":
            continue
        duracion = f.get("duracion")
        if duracion is None:
            continue
        seg = duracion.total_seconds()
        if seg < 0:
            continue
        if seg >= critico * 86400:
            umbral = float(critico)
        elif seg >= base * 86400:
            umbral = float(base)
        else:
            continue
        sku = f.get("sku", "")
        desc = f.get("descripcion", "")
        # Dedupe fijo 86400 s (NO settings.dedupe_ventana_segundos).
        if db.existe_alerta_reciente("PERMANENCIA_121_EXCEDIDA", sku, "121", "", 86400):
            continue
        alerta = Alert(
            timestamp=ahora,
            alert_type="PERMANENCIA_121_EXCEDIDA",
            sku=sku,
            descripcion=desc,
            almacen_origen="121",
            almacen_destino="",
            delta_stock_origen=0,
            delta_stock_destino=0,
            predespacho_valor=0,
            stock_actual=_disponible_registro(stock_actual, sku, "121"),
            umbral_usado=umbral,
        )
        alerta.id = db.insertar_alerta(alerta)
        nuevas.append(alerta)
        logger.info(
            "Permanencia 121 excedida: sku=%s duracion=%.0fs umbral=%.0f dias",  # noqa: E501
            sku, seg, umbral,
        )
    return nuevas


def detectar(
    db: Database,
    stock_actual: dict[tuple[str, str], dict],
    stock_previo: dict[tuple[str, str], dict] | None = None,
    watch_pairs: list[WatchPair] | None = None,
    umbrales_predespacho: dict[str, int] | None = None,
    dedupe_ventana_segundos: int = 0,
    umbrales_ingreso: dict[str, UmbralIngreso] | None = None,
    umbrales_salida_no_explicada: dict[str, tuple[int, float]] | None = None,
) -> list[Alert]:
    """Ejecuta la detección sobre stock_actual vs stock_previo y baseline.

    Contrato detallado en el docstring del módulo. Secciones (en orden):
      1. Transferencias por par vigilado (TRANSFERENCIA_*, ENVIO_VES_121).
      2. SALIDA_NO_EXPLICADA (Q-042): caída de D en 121/40 no compensada por VES.
      3. Ingresos (INGRESO_APT, INGRESO_VES_EXTERNO).
      4. Predespacho alto (PREDESPACHO_ALTO) y quiebre (PRED_DESPACHO_QUEBRE),
         solo en almacenes donde "predespacho" es campo válido.

    `umbrales_salida_no_explicada`:
      - None  → defaults {"121": (30, 0.15), "40": (100, 0.20)}
      - {}    → señal desactivada (no se llama al evaluador)
      - dict  → umbrales efectivos por almacén.

    Retorna la lista de alertas nuevas insertadas en la DB.
    """
    watch_pairs = watch_pairs or WATCH_PAIRS
    umbrales_predespacho = umbrales_predespacho or UMBRALES_PREDESPACHO
    umbrales_ingreso = umbrales_ingreso or UMBRALES_INGRESO
    # Semántica explícita con is None: None => defaults, {} => desactivado.
    if umbrales_salida_no_explicada is None:
        umbrales_salida_no_explicada = {
            "121": (30, 0.15),
            "40": (100, 0.20),
        }
    ahora = datetime.now()
    nuevas: list[Alert] = []

    if not stock_previo:
        logger.warning("detectar: stock_previo vacío o None; sin detección (siembra).")
        return nuevas

    baselines = db.cargar_baselines()
    if not baselines:
        logger.warning("detectar: baseline vacío; sin detección (siembra).")
        return nuevas

    skus_actual_por_alm: dict[str, set[str]] = {}
    for (sku, almacen) in stock_actual:
        skus_actual_por_alm.setdefault(almacen, set()).add(sku)

    nuevas.extend(_alertas_transferencias(
        db, stock_actual, stock_previo, baselines, watch_pairs,
        skus_actual_por_alm, ahora, dedupe_ventana_segundos,
    ))

    # SALIDA_NO_EXPLICADA (después de transferencias, antes de ingresos).
    if umbrales_salida_no_explicada:  # {} desactiva la señal
        nuevas.extend(_alertas_salida_no_explicada(
            db, stock_actual, stock_previo, baselines, skus_actual_por_alm,
            umbrales_salida_no_explicada, ahora, dedupe_ventana_segundos,
        ))

    umbral_apt = umbrales_ingreso.get("ingreso_apt")
    if umbral_apt is not None:
        nuevas.extend(_alertas_ingreso_apt(
            db, stock_actual, stock_previo, baselines, skus_actual_por_alm,
            umbral_apt, ahora, dedupe_ventana_segundos,
        ))

    umbral_ves = umbrales_ingreso.get("ingreso_ves_externo")
    if umbral_ves is not None:
        nuevas.extend(_alertas_ingreso_ves(
            db, stock_actual, stock_previo, baselines, skus_actual_por_alm,
            umbral_ves, ahora, dedupe_ventana_segundos,
        ))

    nuevas.extend(_alertas_predespacho(
        db, stock_actual, stock_previo, umbrales_predespacho,
        ahora, dedupe_ventana_segundos,
    ))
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


def _umbrales_salida_no_explicada_desde_settings(settings=None) -> dict[str, tuple[int, float]]:
    """Umbrales híbridos de SALIDA_NO_EXPLICADA desde Settings (defaults seguros).

    Devuelve {"121": (abs, pct), "40": (abs, pct)}.
    """
    return {
        "121": (
            getattr(settings, "umbral_salida_121_abs", 30),
            getattr(settings, "umbral_salida_121_pct", 0.15),
        ),
        "40": (
            getattr(settings, "umbral_salida_40_abs", 100),
            getattr(settings, "umbral_salida_40_pct", 0.20),
        ),
    }


def _umbrales_predespacho_desde_settings(settings) -> dict[str, int]:
    # 121 omitido a propósito: predespacho no es campo válido allí y la
    # supresión deriva de CAMPOS_VALIDOS_POR_ALMACEN. El setting
    # `umbral_predespacho_inspeccion` se conserva por compatibilidad pero es inerte.
    return {
        "VES": getattr(settings, "umbral_predespacho_ves", 150),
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
        umbrales_salida_no_explicada=_umbrales_salida_no_explicada_desde_settings(settings),
    )
