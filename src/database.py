"""Capa de acceso a datos SQLite.

Tablas:
- snapshots: captura completa de stock por timestamp/sku/almacen.
- baselines: línea base por (sku, almacen) para detección de transferencias.
- alerts: alertas generadas por el comparator.

Transacciones: `Database.transaccion()` es un context manager con `RLock`; los
métodos de escritura usan `_commit()` que no commitea dentro de una transacción
activa (el context manager commitea al salir). Rollback ante excepción. La siembra
(baseline + snapshot) y los inserts de alertas + snapshot se envuelven en una
transacción. `cerrar()` corre bajo lock.
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

from src.models import Alert, StockItem

logger = logging.getLogger(__name__)


class Database:
    """Wrapper sobre sqlite3 con las tablas del dominio."""

    def __init__(self, db_path: str = "data/stock_watch.db") -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._en_transaccion = False

    # ── ciclo de vida ───────────────────────────────────────────────

    def inicializar(self) -> None:
        """Crea el directorio de datos, las tablas y pragma WAL + NORMAL."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS snapshots (
                    timestamp   TEXT NOT NULL,
                    sku         TEXT NOT NULL,
                    almacen     TEXT NOT NULL,
                    stock       INTEGER NOT NULL DEFAULT 0,
                    predespacho INTEGER NOT NULL DEFAULT 0,
                    disponible  INTEGER NOT NULL DEFAULT 0,
                    descripcion TEXT NOT NULL DEFAULT '',
                    um          TEXT NOT NULL DEFAULT '',
                    linea       TEXT NOT NULL DEFAULT '',
                    grupo       TEXT NOT NULL DEFAULT '',
                    tipo        TEXT NOT NULL DEFAULT '',
                    familia     TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (timestamp, sku, almacen)
                );

                CREATE TABLE IF NOT EXISTS baselines (
                    sku         TEXT NOT NULL,
                    almacen     TEXT NOT NULL,
                    stock       INTEGER NOT NULL DEFAULT 0,
                    predespacho INTEGER NOT NULL DEFAULT 0,
                    disponible  INTEGER NOT NULL DEFAULT 0,
                    descripcion TEXT NOT NULL DEFAULT '',
                    um          TEXT NOT NULL DEFAULT '',
                    linea       TEXT NOT NULL DEFAULT '',
                    grupo       TEXT NOT NULL DEFAULT '',
                    tipo        TEXT NOT NULL DEFAULT '',
                    familia     TEXT NOT NULL DEFAULT '',
                    updated_at  TEXT NOT NULL,
                    PRIMARY KEY (sku, almacen)
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp         TEXT NOT NULL,
                    alert_type        TEXT NOT NULL,
                    sku               TEXT NOT NULL,
                    descripcion       TEXT NOT NULL DEFAULT '',
                    almacen_origen    TEXT NOT NULL DEFAULT '',
                    almacen_destino   TEXT NOT NULL DEFAULT '',
                    delta_stock_origen INTEGER NOT NULL DEFAULT 0,
                    delta_stock_destino INTEGER NOT NULL DEFAULT 0,
                    predespacho_valor  INTEGER NOT NULL DEFAULT 0,
                    stock_actual      INTEGER NOT NULL DEFAULT 0,
                    umbral_usado      REAL NOT NULL DEFAULT 0,
                    leida             INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_alerts_timestamp
                    ON alerts(timestamp);
                CREATE INDEX IF NOT EXISTS idx_alerts_leida
                    ON alerts(leida);
                CREATE INDEX IF NOT EXISTS idx_alerts_dedupe
                    ON alerts(alert_type, sku, almacen_origen, almacen_destino, timestamp);
                CREATE INDEX IF NOT EXISTS idx_snapshots_timestamp
                    ON snapshots(timestamp);
                CREATE INDEX IF NOT EXISTS idx_baselines_sku_almacen
                    ON baselines(sku, almacen);
                """
            )
            self._conn.commit()

    @contextlib.contextmanager
    def transaccion(self) -> Iterator[None]:
        """Context manager de transacción con RLock. Commitea al salir, rollback ante excepción."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            if self._en_transaccion:
                yield
                return
            self._en_transaccion = True
            try:
                yield
                self._conn.commit()
            except Exception:
                try:
                    self._conn.rollback()
                except sqlite3.Error:  # noqa: BLE001
                    pass
                raise
            finally:
                self._en_transaccion = False

    def _commit(self) -> None:
        """Commitea solo si no estamos dentro de una transacción activa."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            if not self._en_transaccion:
                self._conn.commit()

    def cerrar(self) -> None:
        """Cierra la conexión bajo lock (idempotente)."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:  # noqa: BLE001
                    pass
                self._conn = None
                self._en_transaccion = False

    # ── snapshots ────────────────────────────────────────────────────

    def guardar_snapshot(self, timestamp: datetime, items: Iterable[StockItem]) -> None:
        """Guarda una captura completa de stock. Reemplaza el timestamp."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            ts = timestamp.isoformat()
            self._conn.execute("DELETE FROM snapshots WHERE timestamp = ?", (ts,))
            filas = [
                (
                    ts,
                    it.sku,
                    it.almacen,
                    it.stock,
                    it.predespacho,
                    it.disponible,
                    it.descripcion,
                    it.um,
                    it.linea,
                    it.grupo,
                    it.tipo,
                    it.familia,
                )
                for it in items
            ]
            self._conn.executemany(
                """
                INSERT INTO snapshots
                (timestamp, sku, almacen, stock, predespacho, disponible,
                 descripcion, um, linea, grupo, tipo, familia)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                filas,
            )
            self._commit()

    def obtener_ultimo_snapshot(self) -> list[dict]:
        """Devuelve los ítems del snapshot más reciente."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            cur = self._conn.execute(
                """
                SELECT sku, almacen, stock, predespacho, disponible, descripcion,
                       um, linea, grupo, tipo, familia
                FROM snapshots
                WHERE timestamp = (SELECT MAX(timestamp) FROM snapshots)
                """
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, fila)) for fila in cur.fetchall()]

    def obtener_ultimo_timestamp(self) -> str | None:
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            cur = self._conn.execute("SELECT MAX(timestamp) FROM snapshots")
            row = cur.fetchone()
            return row[0] if row and row[0] else None

    def purgar_snapshots(self, dias: int) -> int:
        """Borra snapshots antiguos (conserva siempre el último).

        Si dias <= 0 es no-op. Retorna la cantidad de filas borradas.
        """
        if dias <= 0:
            return 0
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            from datetime import datetime, timedelta

            cutoff = (datetime.now() - timedelta(days=dias)).isoformat()
            cur = self._conn.execute(
                """
                DELETE FROM snapshots
                WHERE timestamp < ?
                  AND timestamp < (SELECT MAX(timestamp) FROM snapshots)
                """,
                (cutoff,),
            )
            borradas = cur.rowcount
            self._commit()
            logger.info("Purga de snapshots: %d filas borradas (dias=%d)", borradas, dias)
            return borradas

    # ── baselines ────────────────────────────────────────────────────

    def cargar_baselines(self) -> dict[tuple[str, str], dict]:
        """Devuelve {(sku, almacen): {campo: valor, ...}}."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            cur = self._conn.execute(
                """
                SELECT sku, almacen, stock, predespacho, disponible, descripcion,
                       um, linea, grupo, tipo, familia, updated_at
                FROM baselines
                """
            )
            cols = [d[0] for d in cur.description]
            resultado: dict[tuple[str, str], dict] = {}
            for fila in cur.fetchall():
                d = dict(zip(cols, fila))
                resultado[(d["sku"], d["almacen"])] = d
            return resultado

    def guardar_baseline(self, items: Iterable[StockItem], timestamp: datetime) -> None:
        """Upsert del baseline por (sku, almacen). Reemplaza todo el baseline."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            ts = timestamp.isoformat()
            filas = [
                (
                    it.sku,
                    it.almacen,
                    it.stock,
                    it.predespacho,
                    it.disponible,
                    it.descripcion,
                    it.um,
                    it.linea,
                    it.grupo,
                    it.tipo,
                    it.familia,
                    ts,
                )
                for it in items
            ]
            self._conn.execute("DELETE FROM baselines")
            self._conn.executemany(
                """
                INSERT INTO baselines
                (sku, almacen, stock, predespacho, disponible, descripcion,
                 um, linea, grupo, tipo, familia, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                filas,
            )
            self._commit()

    def borrar_baseline(self) -> None:
        """Borra todas las baselines (usado por 'Reset baseline')."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            self._conn.execute("DELETE FROM baselines")
            self._commit()

    # ── alerts ───────────────────────────────────────────────────────

    def insertar_alerta(self, alerta: Alert) -> int:
        """Inserta una alerta y devuelve su id asignado."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            ts = alerta.timestamp.isoformat() if alerta.timestamp else datetime.now().isoformat()
            cur = self._conn.execute(
                """
                INSERT INTO alerts
                (timestamp, alert_type, sku, descripcion, almacen_origen,
                 almacen_destino, delta_stock_origen, delta_stock_destino,
                 predespacho_valor, stock_actual, umbral_usado, leida)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    alerta.alert_type,
                    alerta.sku,
                    alerta.descripcion,
                    alerta.almacen_origen,
                    alerta.almacen_destino,
                    alerta.delta_stock_origen,
                    alerta.delta_stock_destino,
                    alerta.predespacho_valor,
                    alerta.stock_actual,
                    alerta.umbral_usado,
                    1 if alerta.leida else 0,
                ),
            )
            self._commit()
            return cur.lastrowid

    def existe_alerta_reciente(
        self,
        alert_type: str,
        sku: str,
        almacen_origen: str,
        almacen_destino: str,
        ventana_segundos: int,
    ) -> bool:
        """True si existe una alerta igual dentro de la ventana (segundos)."""
        if ventana_segundos <= 0:
            return False
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            from datetime import datetime, timedelta

            cutoff = (datetime.now() - timedelta(seconds=ventana_segundos)).isoformat()
            cur = self._conn.execute(
                """
                SELECT 1 FROM alerts
                WHERE alert_type = ?
                  AND sku = ?
                  AND almacen_origen = ?
                  AND almacen_destino = ?
                  AND timestamp >= ?
                LIMIT 1
                """,
                (alert_type, sku, almacen_origen, almacen_destino, cutoff),
            )
            return cur.fetchone() is not None

    def obtener_alertas(
        self,
        solo_no_leidas: bool = False,
        limit: int | None = None,
        tipos: Iterable[str] | None = None,
        desde: str | None = None,
    ) -> list[dict]:
        """Devuelve alertas ordenadas por timestamp descendente.

        Soporta filtro por leídas, límite, tipos y fecha desde (ISO). Todo
        parametrizado.
        """
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            sql = """
                SELECT id, timestamp, alert_type, sku, descripcion,
                       almacen_origen, almacen_destino, delta_stock_origen,
                       delta_stock_destino, predespacho_valor, stock_actual,
                       umbral_usado, leida
                FROM alerts
                WHERE 1 = 1
            """
            params: list = []
            if solo_no_leidas:
                sql += " AND leida = 0"
            if tipos:
                tipos_lista = list(tipos)
                if tipos_lista:
                    placeholders = ",".join("?" for _ in tipos_lista)
                    sql += f" AND alert_type IN ({placeholders})"
                    params.extend(tipos_lista)
            if desde:
                sql += " AND timestamp >= ?"
                params.append(desde)
            sql += " ORDER BY timestamp DESC"
            if limit is not None:
                sql += " LIMIT ?"
                params.append(limit)
            cur = self._conn.execute(sql, params)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, fila)) for fila in cur.fetchall()]

    def marcar_alerta_leida(self, alerta_id: int) -> None:
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            self._conn.execute("UPDATE alerts SET leida = 1 WHERE id = ?", (alerta_id,))
            self._commit()

    def marcar_todas_leidas(self) -> int:
        """Marca todas las alertas como leídas. Retorna filas afectadas."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            cur = self._conn.execute("UPDATE alerts SET leida = 1")
            self._commit()
            return cur.rowcount

    def contar_alertas_no_leidas(self) -> int:
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            cur = self._conn.execute("SELECT COUNT(*) FROM alerts WHERE leida = 0")
            return cur.fetchone()[0]

    def obtener_historico(
        self,
        fecha_desde: str | None = None,
        sku: str | None = None,
        almacen: str | None = None,
        limit: int = 500,
    ) -> list[dict]:
        """Devuelve filas del histórico de snapshots con filtros opcionales."""
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Base de datos no inicializada")
            sql = """
                SELECT timestamp, sku, almacen, stock, predespacho, disponible,
                       descripcion, um, linea, grupo, tipo, familia
                FROM snapshots
                WHERE 1 = 1
            """
            params: list = []
            if fecha_desde:
                sql += " AND timestamp >= ?"
                params.append(fecha_desde)
            if sku:
                sql += " AND sku = ?"
                params.append(sku)
            if almacen:
                sql += " AND almacen = ?"
                params.append(almacen)
            sql += " ORDER BY timestamp DESC LIMIT ?"
            params.append(limit)
            cur = self._conn.execute(sql, params)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, fila)) for fila in cur.fetchall()]
