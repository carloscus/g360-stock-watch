"""Comportamiento de campos validos por almacen con disponible != stock.

Usa SOLO APIs preexistentes (sin importar campos_validos/valor_disponible/
columnas_* ni nada nuevo):
  src.database.Database, src.models.{Alert,StockItem,WatchPair},
  src.services.comparator.detectar, src.config.Settings, src.scheduler.Scheduler,
  stdlib + pytest (caplog).

Los fixtures usan disponible != stock para que fallen con la logica previa.
"""

from __future__ import annotations

from datetime import datetime

from src.config import Settings
from src.database import Database
from src.models import Alert, StockItem, WatchPair
from src.scheduler import Scheduler
from src.services.comparator import detectar


def _crear_db_tmp(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def _item(sku, almacen, stock, predespacho, disponible, descripcion="ITEM"):
    return StockItem(
        sku=sku,
        almacen=almacen,
        stock=stock,
        predespacho=predespacho,
        disponible=disponible,
        descripcion=descripcion,
        um="UND",
    )


def _datos(sku, almacen, stock, predespacho, disponible, descripcion="ITEM"):
    return {
        "sku": sku,
        "almacen": almacen,
        "stock": stock,
        "predespacho": predespacho,
        "disponible": disponible,
        "descripcion": descripcion,
    }


def _par() -> WatchPair:
    return WatchPair(
        origen="121",
        destino="VES",
        nombre_origen="INSPECCION",
        nombre_destino="VES",
        alerta_tipo="TRANSF_TEST",
        descripcion="Test",
        umbral_abs_origen=30,
        umbral_pct_origen=0.15,
        umbral_abs_destino=30,
        umbral_pct_destino=0.15,
        correlacion_min=0.7,
        correlacion_max=1.3,
    )


def test_transferencia_121_ves_por_disponible_stock_constante(tmp_path):
    """121→VES detectada por deltas de disponible con stock constante.

    Con la logica previa (stock) delta_o=0 -> sin alerta; con disponible
    delta_o=100 -> alerta. stock_actual = disponible actual origen y
    predespacho_valor == 0 (121 no tiene predespacho valido).
    """
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([
        _item("SKU001", "121", 200, 0, 200),
        _item("SKU001", "VES", 50, 0, 50),
    ], ahora)
    prev = {
        ("SKU001", "121"): _datos("SKU001", "121", 200, 0, 200),
        ("SKU001", "VES"): _datos("SKU001", "VES", 50, 0, 50),
    }
    stock_actual = {
        ("SKU001", "121"): _datos("SKU001", "121", 200, 0, 100),  # disp cambio 200->100
        ("SKU001", "VES"): _datos("SKU001", "VES", 50, 0, 150),   # disp cambio 50->150
    }
    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    transfer = [a for a in alertas if a.alert_type == "TRANSF_TEST"]
    assert len(transfer) == 1
    assert transfer[0].sku == "SKU001"
    assert transfer[0].almacen_origen == "121"
    assert transfer[0].almacen_destino == "VES"
    assert transfer[0].delta_stock_origen == 100  # delta disponible (200-100)
    assert transfer[0].stock_actual == 100  # disponible actual origen
    assert transfer[0].predespacho_valor == 0


def test_121_no_predespacho_alto_ni_quiebre(tmp_path):
    """121 con predespacho sobre umbral y sobre stock: NO emite
    PREDESPACHO_ALTO ni PRED_DESPACHO_QUEBRE (predespacho no es campo valido
    en 121), aunque se inyecte umbral para "121".

    Con la logica previa UMBRALES_PREDESPACHO traia "121":100 y no habia
    supresión -> emitia ambas.
    """
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([_item("SKU002", "121", 100, 0, 100)], ahora)
    prev = {("SKU002", "121"): _datos("SKU002", "121", 100, 0, 100)}
    stock_actual = {
        ("SKU002", "121"): _datos("SKU002", "121", 100, 200, 100)  # pred 200, disp 100, stock 100
    }
    alertas = detectar(
        db,
        stock_actual,
        prev,
        umbrales_predespacho={"121": 100, "VES": 150, "40": 200},
    )
    assert all(
        a.alert_type not in ("PREDESPACHO_ALTO", "PRED_DESPACHO_QUEBRE")
        for a in alertas
    )


def test_quiebre_ves_pred_entre_disponible_y_stock(tmp_path):
    """QUIEBRE en VES: pred(50) entre disponible(10) y stock(100).

    pred > disponible -> quiebre con stock_actual=disponible=10.
    La logica previa usaba stock (pred 50 no > stock 100) -> no emitia.
    """
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([_item("SKU003", "VES", 100, 0, 10)], ahora)
    prev = {("SKU003", "VES"): _datos("SKU003", "VES", 100, 0, 10)}
    stock_actual = {("SKU003", "VES"): _datos("SKU003", "VES", 100, 50, 10)}
    alertas = detectar(
        db, stock_actual, prev, umbrales_predespacho={"VES": 150, "40": 200}
    )
    quiebre = [a for a in alertas if a.alert_type == "PRED_DESPACHO_QUEBRE"]
    assert len(quiebre) == 1
    assert quiebre[0].sku == "SKU003"
    assert quiebre[0].stock_actual == 10  # disponible
    assert quiebre[0].predespacho_valor == 50


def test_ves_40_siguen_emitiendo_predespacho(tmp_path):
    """VES y 40 siguen emitiendo PREDESPACHO_ALTO y QUIEBRE (con disponible)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([
        _item("SKU004", "VES", 200, 0, 200),
        _item("SKU005", "40", 100, 0, 100),
    ], ahora)
    prev = {
        ("SKU004", "VES"): _datos("SKU004", "VES", 200, 0, 200),
        ("SKU005", "40"): _datos("SKU005", "40", 100, 0, 100),
    }
    stock_actual = {
        ("SKU004", "VES"): _datos("SKU004", "VES", 200, 300, 200),  # pred 300>umbral 150; quiebre 300>200
        ("SKU005", "40"): _datos("SKU005", "40", 100, 250, 100),   # pred 250>umbral 200; quiebre 250>100
    }
    alertas = detectar(
        db, stock_actual, prev, umbrales_predespacho={"VES": 150, "40": 200}
    )
    altos = [a for a in alertas if a.alert_type == "PREDESPACHO_ALTO"]
    quiebres = [a for a in alertas if a.alert_type == "PRED_DESPACHO_QUEBRE"]
    assert len(altos) == 2
    assert {a.sku for a in altos} == {"SKU004", "SKU005"}
    assert len(quiebres) == 2
    assert {a.stock_actual for a in quiebres} == {200, 100}  # disponibles


def test_scheduler_omite_121_sin_disponible(tmp_path, monkeypatch, caplog):
    """Item 121 sin "disponible": _check no lanza, loguea warning, el sku no
    va a snapshot/items; VES/40 se procesan normales."""
    db = _crear_db_tmp(tmp_path)

    erp_con_disp = {
        "121": {
            "SKU1": {
                "stock": 200,
                "predespacho": 0,
                "disponible": 200,
                "descripcion": "d",
                "um": "UND",
            }
        },
        "VES": {
            "SKU1": {
                "stock": 100,
                "predespacho": 0,
                "disponible": 100,
                "descripcion": "d",
                "um": "UND",
            }
        },
    }
    monkeypatch.setattr(
        "src.scheduler.ERPClient.descargar_ambas", lambda self: erp_con_disp
    )
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: {
            "total": len(alertas),
            "toasts": 0,
            "resumen": False,
        },
    )
    callback = []
    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    sched.on_check_callback = lambda a, s, r: callback.append((a, s, r))

    # Check 1: siembra (121 y VES con disponible).
    sched._check()
    assert callback == [([], True, {})]

    # Check 2: 121 SIN disponible -> se omite ese sku, no lanza, VES sigue.
    erp_sin_disp = {
        "121": {
            "SKU1": {
                "stock": 100,
                "predespacho": 0,
                "descripcion": "d",
                "um": "UND",
            }
        },
        "VES": {
            "SKU1": {
                "stock": 200,
                "predespacho": 0,
                "disponible": 200,
                "descripcion": "d",
                "um": "UND",
            }
        },
    }
    monkeypatch.setattr(
        "src.scheduler.ERPClient.descargar_ambas", lambda self: erp_sin_disp
    )
    callback.clear()
    with caplog.at_level("WARNING", logger="src.scheduler"):
        sched._check()
    assert any("disponible ausente/invalido" in r.getMessage() for r in caplog.records)
    # 121 no persiste en el snapshot de este ciclo.
    snaps = db.obtener_ultimo_snapshot()
    skus_121 = {s["sku"] for s in snaps if s["almacen"] == "121"}
    assert "SKU1" not in skus_121
    # VES sigue presente (se proceso normalmente).
    skus_ves = {s["sku"] for s in snaps if s["almacen"] == "VES"}
    assert "SKU1" in skus_ves
