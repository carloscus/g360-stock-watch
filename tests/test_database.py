"""Tests de la base de datos SQLite."""

from __future__ import annotations

from datetime import datetime

from src.database import Database
from src.models import Alert, StockItem


def _crear_db(tmp_path) -> Database:
    db = Database(str(tmp_path / "test.db"))
    db.inicializar()
    return db


def _alerta(tipo, sku="SKU001", almacen_origen="121", almacen_destino="VES") -> Alert:
    return Alert(
        timestamp=datetime.now(),
        alert_type=tipo,
        sku=sku,
        descripcion="desc",
        almacen_origen=almacen_origen,
        almacen_destino=almacen_destino,
        delta_stock_origen=10,
        delta_stock_destino=10,
        predespacho_valor=5,
        stock_actual=100,
        umbral_usado=30.0,
    )


def test_guardar_y_obtener_ultimo_snapshot(tmp_path):
    db = _crear_db(tmp_path)
    ahora = datetime.now()
    items = [
        StockItem(sku="A001", almacen="VES", stock=10, predespacho=2, disponible=8, descripcion="Prod A", um="UND"),
        StockItem(sku="A001", almacen="40", stock=5, predespacho=0, disponible=5, descripcion="Prod A", um="UND"),
    ]
    db.guardar_snapshot(ahora, items)
    snapshot = db.obtener_ultimo_snapshot()
    assert len(snapshot) == 2
    claves = {(s["sku"], s["almacen"]) for s in snapshot}
    assert ("A001", "VES") in claves
    assert ("A001", "40") in claves


def test_guardar_baseline_y_cargar(tmp_path):
    db = _crear_db(tmp_path)
    ahora = datetime.now()
    items = [
        StockItem(sku="B001", almacen="VES", stock=100, predespacho=10, disponible=90, descripcion="Prod B", um="UND"),
    ]
    db.guardar_baseline(items, ahora)
    baselines = db.cargar_baselines()
    assert ("B001", "VES") in baselines
    assert baselines[("B001", "VES")]["stock"] == 100


def test_borrar_baseline(tmp_path):
    db = _crear_db(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([
        StockItem(sku="C001", almacen="VES", stock=1, predespacho=0, disponible=1, descripcion="x", um="UND"),
    ], ahora)
    db.borrar_baseline()
    assert db.cargar_baselines() == {}


def test_contar_alertas_no_leidas(tmp_path):
    db = _crear_db(tmp_path)
    assert db.contar_alertas_no_leidas() == 0


def test_existe_alerta_reciente(tmp_path):
    db = _crear_db(tmp_path)
    # Insertar una alerta ahora mismo.
    alerta = _alerta("TRANSFER_TEST")
    db.insertar_alerta(alerta)

    # Ventana 0 -> siempre False.
    assert db.existe_alerta_reciente("TRANSFER_TEST", "SKU001", "121", "VES", 0) is False

    # Ventana 3600 -> True.
    assert db.existe_alerta_reciente("TRANSFER_TEST", "SKU001", "121", "VES", 3600) is True

    # Otro tipo -> False.
    assert db.existe_alerta_reciente("OTRO_TIPO", "SKU001", "121", "VES", 3600) is False


def test_obtener_alertas_limit_y_tipos(tmp_path):
    db = _crear_db(tmp_path)
    db.insertar_alerta(_alerta("TRANSFER_TEST", sku="S1"))
    db.insertar_alerta(_alerta("TRANSFER_TEST", sku="S2"))
    db.insertar_alerta(_alerta("OTRO_TIPO", sku="S3"))

    todas = db.obtener_alertas()
    assert len(todas) == 3

    limitada = db.obtener_alertas(limit=2)
    assert len(limitada) == 2

    solo_tipo = db.obtener_alertas(tipos=["TRANSFER_TEST"])
    assert len(solo_tipo) == 2
    assert all(a["alert_type"] == "TRANSFER_TEST" for a in solo_tipo)


def test_marcar_todas_leidas(tmp_path):
    db = _crear_db(tmp_path)
    db.insertar_alerta(_alerta("T1", sku="S1"))
    db.insertar_alerta(_alerta("T2", sku="S2"))

    assert db.contar_alertas_no_leidas() == 2
    afectadas = db.marcar_todas_leidas()
    assert afectadas == 2
    assert db.contar_alertas_no_leidas() == 0


def test_purgar_snapshots_conserva_ultimo(tmp_path):
    db = _crear_db(tmp_path)
    viejo = datetime(2020, 1, 1)
    ahora = datetime.now()
    items = [
        StockItem(sku="P001", almacen="VES", stock=1, predespacho=0, disponible=1, descripcion="x", um="UND"),
    ]
    db.guardar_snapshot(viejo, items)
    db.guardar_snapshot(ahora, items)

    # purgar 7 dias borra el snapshot de 2020 (conserva el último).
    borradas = db.purgar_snapshots(7)
    assert borradas >= 1
    snap = db.obtener_ultimo_snapshot()
    assert len(snap) == 1

    # dias=0 es no-op.
    borradas2 = db.purgar_snapshots(0)
    assert borradas2 == 0


def test_transaccion_rollback(tmp_path):
    db = _crear_db(tmp_path)
    try:
        with db.transaccion():
            db.insertar_alerta(_alerta("ROLLBACK", sku="RB1"))
            raise RuntimeError("fuerzo rollback")
    except RuntimeError:
        pass

    todas = db.obtener_alertas()
    assert len(todas) == 0
    assert "RB1" not in {a["sku"] for a in todas}
