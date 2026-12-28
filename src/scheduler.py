"""Scheduler: loop de chequeo cada N segundos en un thread daemon.

Flujo por chequeo (_check):
1. Descarga general + sucursales (secuencial) → merge → stock_actual.
2. Construye stock_previo desde db.obtener_ultimo_snapshot() ANTES de guardar.
3. Si siembra (reset_solicitado o sin baseline o sin prev_snapshot):
   - si no baseline o reset: guardar_baseline(items, ahora).
   - guardar_snapshot(ahora, items), NO detectar, reset_solicitado=False,
     callback con sembrado=True, return.
4. Si hay baseline pero no prev: conservar baseline, guardar snapshot, saltar
   detección una vez.
5. Si hay baseline + prev: detectar de inmediato (NO re-siembre).
6. Insertar alertas + guardar_snapshot en una transacción; notificar DESPUÉS
   del commit. Callback con resumen.

Siembra y reinicio (crítico): el primer arranque solo siembra, 0 alertas y 0
toasts. Un reinicio normal (baseline + prev existentes) detecta de inmediato.

XLS vacío (0 filas parseadas, falla transitoria del ERP): NO se guarda snapshot
ni se siembra; se conserva el último snapshot bueno + baseline y se expone
`sin_datos_desde` (aviso ruidoso en log y estado visible en la UI). Al volver
los datos se limpia el estado y se compara contra el último snapshot bueno.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from src.config import Settings
from src.database import Database
from src.models import StockItem
from src.services.comparator import ejecutar_check, evaluar_permanencia_121
from src.services.erp_client import ERPClient
from src.services.notifier import notificar_lote

logger = logging.getLogger(__name__)


def _tiene_datos(stock_dict: dict | None) -> bool:
    """True si el dict parseado trae al menos un SKU (XLS con datos)."""
    if not stock_dict:
        return False
    return any(skus for skus in stock_dict.values())


def _armar_stock(stock_dict: dict) -> tuple[dict[tuple[str, str], dict], list[StockItem]]:
    """Normaliza {almacen: {sku: datos}} a stock_actual + lista de StockItem."""
    stock_actual: dict[tuple[str, str], dict] = {}
    items: list[StockItem] = []
    for almacen, skus in stock_dict.items():
        for sku, datos in skus.items():
            stock_actual[(sku, almacen)] = datos
            items.append(
                StockItem(
                    sku=sku,
                    almacen=almacen,
                    stock=int(datos.get("stock", 0)),
                    predespacho=int(datos.get("predespacho", 0)),
                    disponible=int(datos.get("disponible", 0)),
                    descripcion=datos.get("descripcion", ""),
                    um=datos.get("um", ""),
                    linea=datos.get("linea", ""),
                    grupo=datos.get("grupo", ""),
                    tipo=datos.get("tipo", ""),
                    familia=datos.get("familia", ""),
                )
            )
    return stock_actual, items


class Scheduler:
    """Ejecuta chequeos periódicos en segundo plano."""

    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._erp = ERPClient(settings)
        self._reset_solicitado = False
        self._check_lock = threading.Lock()
        self._fallos_consecutivos = 0
        self._max_fallos = 3
        self._backoff_base = 10
        self._ultimo_error: str | None = None
        self._ultimo_exito: datetime | None = None
        self._ultima_purga: datetime | None = None
        # Primer ciclo con XLS vacío (None si hay datos frescos).
        self._sin_datos_desde: datetime | None = None
        # Callback(alertas, sembrado, resumen) invocado tras cada check.
        self.on_check_callback = None

    # ── ciclo de vida ───────────────────────────────────────────────

    def iniciar(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="stock-watch-scheduler"
        )
        self._thread.start()

    def detener(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._erp.cerrar()

    def solicitar_reset_baseline(self) -> None:
        """Borra el baseline y marca que el próximo check debe re-sembrar."""
        self.db.borrar_baseline()
        self._reset_solicitado = True
        logger.info("Reset de baseline solicitado; próximo check re-siembre.")

    # ── loop ────────────────────────────────────────────────────────

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._check()
                self._fallos_consecutivos = 0
                self._ultimo_error = None
                self._ultimo_exito = datetime.now()
            except Exception as exc:  # noqa: BLE001 - el loop no debe morir
                # Si se pidió detener, no loguear como error y salir limpiamente.
                if self._stop_event.is_set():
                    self._notificar_callback(
                        [], sembrado=False, resumen={"error": str(exc)}
                    )
                    break
                self._fallos_consecutivos += 1
                self._ultimo_error = str(exc)
                logger.exception("Error en chequeo programado: %s", exc)
                # Notificar a la UI el error para que lo muestre en el estado.
                self._notificar_callback(
                    [], sembrado=False, resumen={"error": str(exc)}
                )
                if self._fallos_consecutivos >= self._max_fallos:
                    espera = self.settings.check_interval_seconds * (
                        2 ** (self._fallos_consecutivos - self._max_fallos)
                    )
                    espera = min(espera, 3600)
                    logger.warning(
                        "Circuit breaker: %d fallos consecutivos, esperando %ds",
                        self._fallos_consecutivos, espera,
                    )
                    self._stop_event.wait(espera)
                    continue
            # Espera fraccionada para responder rápido a detener().
            self._stop_event.wait(self.settings.check_interval_seconds)

    # ── chequeo ─────────────────────────────────────────────────────

    def _check(self) -> None:
        with self._check_lock:
            if self._stop_event.is_set():
                return
            ahora = datetime.now()

            # Retención: 1 vez por día, en el hilo del scheduler.
            self._quizas_purgar(ahora)

            # 1. Descargar ambas fuentes (secuencial) y mergear.
            if self._stop_event.is_set():
                return
            stock_dict = self._erp.descargar_ambas()

            if self._stop_event.is_set():
                return

            # XLS vacío: conservar el último snapshot bueno (no persistir vacío
            # ni re-sembrar) y avisar de forma ruidosa + visible.
            if not _tiene_datos(stock_dict):
                self._registrar_sin_datos(ahora)
                return
            # Los datos volvieron: se compara contra el último snapshot bueno.
            self._sin_datos_desde = None

            # Normalizar a clave (sku, almacen) -> datos.
            stock_actual, items = _armar_stock(stock_dict)

            # 2. stock_previo desde el último snapshot (ANTES de guardar).
            prev_rows = self.db.obtener_ultimo_snapshot()
            stock_previo: dict[tuple[str, str], dict] = {}
            for fila in prev_rows:
                stock_previo[(fila["sku"], fila["almacen"])] = {
                    "stock": fila["stock"],
                    "predespacho": fila["predespacho"],
                    "disponible": fila["disponible"],
                    "descripcion": fila["descripcion"],
                }

            baselines = self.db.cargar_baselines()
            sembrar = self._reset_solicitado or not baselines or not stock_previo

            # 3. Siembra.
            if sembrar:
                with self.db.transaccion():
                    alertas_perm: list = []
                    if not baselines or self._reset_solicitado:
                        self.db.guardar_baseline(items, ahora)
                    # Evaluar permanencia en 121 durante la siembra (ciclos
                    # abiertos ya pueden exceder el umbral). No llamar
                    # notificar_lote en siembra.
                    alertas_perm = evaluar_permanencia_121(
                        self.db, self.settings, stock_actual, ahora=ahora
                    )
                    self.db.guardar_snapshot(ahora, items)
                self._reset_solicitado = False
                self._notificar_callback(alertas_perm, sembrado=True)
                logger.info(
                    "Siembra completada: baseline + snapshot, %d alertas de permanencia.",
                    len(alertas_perm),
                )
                return

            # 5. Baseline + prev existentes: detectar de inmediato.
            # La detección + inserción de alertas + snapshot van en una misma
            # transacción para no perder el movimiento si falla algo.
            alertas: list = []
            with self.db.transaccion():
                alertas = ejecutar_check(self.db, stock_actual, stock_previo, self.settings)
                alertas += evaluar_permanencia_121(
                    self.db, self.settings, stock_actual, ahora=ahora
                )
                self.db.guardar_snapshot(ahora, items)

            resumen = notificar_lote(alertas, self.settings)
            self._notificar_callback(alertas, sembrado=False, resumen=resumen)
            logger.info(
                "Chequeo completo: %d alertas, toasts=%d, resumen=%s",
                len(alertas), resumen.get("toasts", 0), resumen.get("resumen", False),
            )

    def _registrar_sin_datos(self, ahora: datetime) -> None:
        """Marca el estado de XLS vacío sin tocar snapshot ni baseline.

        Loguea warning en cada ciclo (aviso ruidoso) y conserva el timestamp
        del primer ciclo vacío para mostrar "Sin datos desde HH:MM".
        """
        if self._sin_datos_desde is None:
            self._sin_datos_desde = ahora
        desde_iso = self._sin_datos_desde.isoformat(timespec="seconds")
        logger.warning(
            "XLS vacío: 0 filas de datos (posible falla transitoria del ERP); "
            "se conserva el último snapshot bueno. Sin datos desde %s",
            desde_iso,
        )
        self._notificar_callback(
            [], sembrado=False, resumen={"sin_datos_desde": desde_iso}
        )

    def _quizas_purgar(self, ahora: datetime) -> None:
        """Ejecuta la purga de snapshots 1 vez al día si corresponde."""
        dias = self.settings.retencion_dias
        if dias <= 0:
            return
        if self._ultima_purga is not None and self._ultima_purga.date() == ahora.date():
            return
        try:
            borradas = self.db.purgar_snapshots(dias)
            logger.info("Purga programada: %d snapshots borrados", borradas)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Error en purga programada: %s", exc)
        finally:
            self._ultima_purga = ahora

    # ── callback ────────────────────────────────────────────────────

    def _notificar_callback(self, alertas, sembrado: bool, resumen: dict | None = None) -> None:
        if self.on_check_callback is None:
            return
        try:
            self.on_check_callback(alertas, sembrado, resumen or {})
        except Exception as exc:  # noqa: BLE001 - callback no debe matar el scheduler
            logger.warning("Error en callback on_check: %s", exc)

    # ── estado público para la UI ───────────────────────────────────

    @property
    def ultimo_error(self) -> str | None:
        return self._ultimo_error

    @property
    def ultimo_exito(self):
        return self._ultimo_exito

    @property
    def sin_datos_desde(self) -> datetime | None:
        """Primer ciclo con XLS vacío; None si hay datos frescos."""
        return self._sin_datos_desde

    @property
    def fallos_consecutivos(self) -> int:
        return self._fallos_consecutivos
