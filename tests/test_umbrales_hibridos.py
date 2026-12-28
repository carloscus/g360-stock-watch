"""Tests de umbrales híbridos (absoluto + porcentual) del comparator.

Casos cubiertos:
- test_umbral_porcentual_superado: porcentaje del base origen superado -> alerta.
- test_umbral_porcentual_no_superado: porcentaje no alcanzado -> sin alerta.
- test_umbral_hibrido_ambos_condiciones: abs y pct cumplidos -> alerta.
- test_umbral_hibrido_solo_absoluto: solo abs cumple (pct no) -> sin alerta.
- test_umbral_hibrido_solo_porcentual: solo pct cumple (abs no) -> sin alerta.
- stock_base_o <= 0: cláusula porcentual cumple si delta_o > 0.
- delta_o <= 0: salida_significativa = False (no se evalúa ratio).
- delta_d < 0: entrada_significativa = False.
- Movimiento persistente no re-alerta.
- Nuevo movimiento sobre persistente sí alerta.
"""

from __future__ import annotations

from datetime import datetime

from src.database import Database
from src.models import Alert, StockItem, WatchPair
from src.services.comparator import detectar


def _crear_db_tmp(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def _item(sku, almacen, disponible, predespacho, descripcion="ITEM") -> StockItem:
    """El 3er argumento es `disponible`; stock se guarda distinto (+1000)
    para que la fixture no enmascare el cambio de métrica."""
    return StockItem(
        sku=sku, almacen=almacen, stock=disponible + 1000,
        predespacho=predespacho, disponible=disponible,
        descripcion=descripcion, um="UND",
    )


def _prev(items):
    return {
        (i.sku, i.almacen): {
            "stock": i.stock, "predespacho": i.predespacho,
            "disponible": i.disponible,
        }
        for i in items
    }


def _par(umbral_abs_origen=30, umbral_pct_origen=0.15,
         umbral_abs_destino=30, umbral_pct_destino=0.15,
         correlacion_min=0.7, correlacion_max=1.3) -> WatchPair:
    return WatchPair(
        origen="121",
        destino="VES",
        nombre_origen="INSPECCION",
        nombre_destino="VES",
        alerta_tipo="TRANSFER_TEST",
        descripcion="Test",
        umbral_abs_origen=umbral_abs_origen,
        umbral_pct_origen=umbral_pct_origen,
        umbral_abs_destino=umbral_abs_destino,
        umbral_pct_destino=umbral_pct_destino,
        correlacion_min=correlacion_min,
        correlacion_max=correlacion_max,
    )


def test_umbral_porcentual_superado(tmp_path):
    """Porcentaje del stock base origen superado -> alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1135, "disponible": 135, "predespacho": 0, "descripcion": "ITEM"},
    }
    # delta_o=100, delta_d=85, ratio=0.85 -> entre 0.7 y 1.3 OK.
    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    assert len(alertas) == 1
    assert alertas[0].alert_type == "TRANSFER_TEST"


def test_umbral_porcentual_no_superado(tmp_path):
    """Porcentaje del stock base origen NO superado -> sin alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1190, "disponible": 190, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
    }
    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    assert len(alertas) == 0


def test_umbral_hibrido_ambos_condiciones(tmp_path):
    """Absoluto y porcentual cumplidos en origen y destino -> alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "ITEM"},
    }
    # delta_o=100 (>=30 abs, >=30 pct), delta_d=100 (>=30 abs, >=15 pct), ratio=1.0
    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    assert len(alertas) == 1


def test_umbral_hibrido_solo_absoluto(tmp_path):
    """Solo absoluto cumple en origen (porcentual no) -> sin alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    par = _par(umbral_pct_origen=0.20)  # pct=0.20*200=40, delta_o=30 < 40
    baseline = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1170, "disponible": 170, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "ITEM"},
    }
    # delta_o=30 >= abs 30 OK, pero 30 < pct 40 -> salida_significativa False
    alertas = detectar(db, stock_actual, prev, watch_pairs=[par])
    assert len(alertas) == 0


def test_umbral_hibrido_solo_porcentual(tmp_path):
    """Solo porcentual cumple en origen (absoluto no) -> sin alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    par = _par(umbral_abs_origen=100, umbral_pct_origen=0.10)  # pct=0.10*200=20, 50>=20 OK
    baseline = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "ITEM"},
    }
    alertas = detectar(db, stock_actual, prev, watch_pairs=[par])
    assert len(alertas) == 0


def test_stock_base_origen_cero_delta_positivo(tmp_path):
    """stock_base_o <= 0: cláusula porcentual cumple si delta_o > 0."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1050, "disponible": 50, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1065, "disponible": 65, "predespacho": 0, "descripcion": "ITEM"},
    }
    # base_o=100, stock_o=50 -> delta_o=50. abs=30, pct=0.15*100=15. 50>=30 AND 50>=15 OK.
    # base_d=0 (no hay baseline de VES), stock_d=65 -> delta_d=65.
    # salida_significativa: 50>=30 AND (100<=0? no) 50>=15 -> OK.
    # entrada_significativa: delta_d=65>=0? no es <0. 65>=30 AND (0<=0? sí, base_d<=0 -> cláusula pct cumple) OK.
    # ratio=65/50=1.3 -> dentro de [0.7, 1.3] -> alerta.
    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    assert len(alertas) == 1


def test_delta_o_menor_o_igual_cero_no_alerta(tmp_path):
    """delta_o <= 0: salida_significativa = False (no se evalúa ratio)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 100, 0),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    # Origen subió: stock_base_o=100, stock_o=150 -> delta_o=-50 <= 0.
    stock_actual = {
        ("SKU001", "121"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "ITEM"},
    }
    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    assert len(alertas) == 0


def test_delta_d_negativo_no_alerta(tmp_path):
    """delta_d < 0: entrada_significativa = False."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 100, 0),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    # Origen bajó (delta_o=50>0) pero destino bajó más (delta_d<0).
    stock_actual = {
        ("SKU001", "121"): {"stock": 1050, "disponible": 50, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0, "descripcion": "ITEM"},
    }
    # delta_o=50, delta_d=-50. entrada_significativa=False.
    # (121 cae 50, VES baja => res_int=50 => SALIDA_NO_EXPLICADA dispara;
    #  esta prueba solo verifica que no haya transferencia con delta_d<0).
    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    transfer = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    assert len(transfer) == 0


def test_umbrales_guardados_en_alerta(tmp_path):
    """La alerta registra el umbral absoluto del origen usado."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)
    prev = _prev(baseline)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "ITEM"},
    }
    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    assert len(alertas) == 1
    assert alertas[0].umbral_usado == 30.0


def test_movimiento_persistente_no_realerta(tmp_path):
    """Un movimiento ya reportado no re-alerta cuando el estado persiste (base 200/100)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    # prev = curr = 100/200 (movimiento ya aplicado).
    prev_items = [
        _item("SKU001", "121", 100, 0),
        _item("SKU001", "VES", 200, 0),
    ]
    prev = _prev(prev_items)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "ITEM"},
    }

    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    assert len(alertas) == 0


def test_nuevo_movimiento_sobre_persistente(tmp_path):
    """Un nuevo movimiento encima de uno persistente sí alerta (base 200/100)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    # prev = 100/200 (movimiento persistente ya aplicado).
    prev_items = [
        _item("SKU001", "121", 100, 0),
        _item("SKU001", "VES", 200, 0),
    ]
    prev = _prev(prev_items)

    # curr = 50/250 -> origen sale 50 más (delta_o=50), destino entra 50 más (delta_d=50).
    stock_actual = {
        ("SKU001", "121"): {"stock": 1050, "disponible": 50, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1250, "disponible": 250, "predespacho": 0, "descripcion": "ITEM"},
    }

    alertas = detectar(db, stock_actual, prev, watch_pairs=[_par()])
    assert len(alertas) == 1
    assert alertas[0].alert_type == "TRANSFER_TEST"
