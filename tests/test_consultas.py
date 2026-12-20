"""Tests de src.services.consultas: movimientos y existencias sobre temp DB."""
from __future__ import annotations

from datetime import datetime, timedelta

from src.database import Database
from src.models import StockItem
from src.services import consultas


def _crear_db_tmp(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def _item(sku, almacen, stock, predespacho=0, descripcion="ITEM") -> StockItem:
    return StockItem(
        sku=sku,
        almacen=almacen,
        stock=stock,
        predespacho=predespacho,
        disponible=stock,
        descripcion=descripcion,
        um="UND",
    )


def _insertar_alerta(db, alert_type, sku, timestamp, origen="121", destino="VES", predespacho=0, stock_actual=0):
    from src.models import Alert

    a = Alert(
        timestamp=timestamp,
        alert_type=alert_type,
        sku=sku,
        descripcion=f"desc {sku}",
        almacen_origen=origen,
        almacen_destino=destino,
        delta_stock_origen=50,
        delta_stock_destino=50,
        predespacho_valor=predespacho,
        stock_actual=stock_actual,
        umbral_usado=30.0,
    )
    db.insertar_alerta(a)


def test_movimientos_24h_solo_reciente(tmp_path):
    """Movimientos 24h: solo incluye la transferencia reciente."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    reciente = ahora - timedelta(hours=1)
    vieja = ahora - timedelta(hours=48)

    _insertar_alerta(db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", reciente)
    _insertar_alerta(db, "TRANSFERENCIA_APT_VES", "SKU2", vieja)

    movs = consultas.obtener_movimientos(db, periodo="24h", limit=2000)
    skus = {m["sku"] for m in movs}
    assert "SKU1" in skus
    assert "SKU2" not in skus


def test_movimientos_todo_incluye_vieja(tmp_path):
    """Movimientos 'todo': incluye reciente y vieja."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    reciente = ahora - timedelta(hours=1)
    vieja = ahora - timedelta(days=2)

    _insertar_alerta(db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", reciente)
    _insertar_alerta(db, "TRANSFERENCIA_APT_VES", "SKU2", vieja)

    movs = consultas.obtener_movimientos(db, periodo="todo", limit=2000)
    skus = {m["sku"] for m in movs}
    assert "SKU1" in skus
    assert "SKU2" in skus


def test_existencias_filtra_almacen_y_busqueda_case_insensitive(tmp_path):
    """Existencias filtra por almacén y busca por SKU/descripción case-insensitive."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_snapshot(
        ahora,
        [
            _item("SKU1", "VES", 100, 0, "Producto Uno"),
            _item("sku2", "VES", 50, 0, "Producto Dos"),
            _item("SKU3", "121", 200, 0, "Producto Tres"),
        ],
    )

    ts, filas = consultas.obtener_existencias(db, almacen="VES", limit=500)
    assert ts == ahora.isoformat()
    skus = {f["sku"] for f in filas}
    assert skus == {"SKU1", "sku2"}

    # Búsqueda case-insensitive por SKU
    _, filas_sku = consultas.obtener_existencias(db, almacen="VES", busqueda="sku2", limit=500)
    assert len(filas_sku) == 1
    assert filas_sku[0]["sku"] == "sku2"

    # Búsqueda case-insensitive por descripción
    _, filas_desc = consultas.obtener_existencias(db, almacen="VES", busqueda="UNO", limit=500)
    assert len(filas_desc) == 1
    assert filas_desc[0]["sku"] == "SKU1"

    # No coincide almacen 121
    _, filas_121 = consultas.obtener_existencias(db, almacen="121", limit=500)
    assert len(filas_121) == 1
    assert filas_121[0]["sku"] == "SKU3"


def test_timestamp_devuelto_es_el_ultimo(tmp_path):
    """El timestamp devuelto es el último (MAX) de los snapshots."""
    db = _crear_db_tmp(tmp_path)
    t1 = datetime.now() - timedelta(days=1)
    t2 = datetime.now()

    db.guardar_snapshot(t1, [_item("SKU1", "VES", 10, 0, "A")])
    db.guardar_snapshot(t2, [_item("SKU1", "VES", 20, 0, "B")])

    ts, filas = consultas.obtener_existencias(db, almacen="VES", limit=500)
    assert ts == t2.isoformat()
    assert filas[0]["disponible"] == 20
