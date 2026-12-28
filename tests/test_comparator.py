"""Tests del comparator: transferencias y predespacho, sin red."""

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


def test_sin_prev_no_alerta(tmp_path):
    """Con stock_previo None o vacío, detectar devuelve []. """
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 50, 0),
    ], ahora)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "ITEM"},
    }

    assert detectar(db, stock_actual, None) == []
    assert detectar(db, stock_actual, {}) == []


def test_detecta_transferencia_inspeccion_ves(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)

    prev = _prev(baseline_items)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "ITEM"},
    }

    alertas = detectar(db, stock_actual, prev)
    transfer = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    assert len(transfer) == 1
    assert transfer[0].sku == "SKU001"
    assert transfer[0].almacen_origen == "121"
    assert transfer[0].almacen_destino == "VES"


def test_no_detecta_transferencia_sin_correlacion(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)

    prev = _prev(baseline_items)

    # Origen bajó mucho pero destino no subió (ratio bajo)
    stock_actual = {
        ("SKU001", "121"): {"stock": 1050, "disponible": 50, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1055, "disponible": 55, "predespacho": 0, "descripcion": "ITEM"},
    }

    alertas = detectar(db, stock_actual, prev)
    transfer = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    # 121 cae 150, VES sube 5 => res_int=145 => SALIDA_NO_EXPLICADA dispara
    # (comportamiento correcto de Q-042; esta prueba solo verifica que no haya
    # transferencia sin correlación).
    assert len(transfer) == 0


def test_no_detecta_transferencia_umbral_origen_bajo(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU001", "121", 10, 0),  # debajo del umbral 30
        _item("SKU001", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)

    prev = _prev(baseline_items)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1005, "disponible": 5, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1060, "disponible": 60, "predespacho": 0, "descripcion": "ITEM"},
    }

    alertas = detectar(db, stock_actual, prev)
    transfer = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    salida = [a for a in alertas if a.alert_type == "SALIDA_NO_EXPLICADA"]
    assert len(transfer) == 0
    assert len(salida) == 0


def test_detecta_predespacho_alto_ves(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([
        _item("SKU002", "VES", 200, 0),
    ], ahora)
    stock_actual = {
        ("SKU002", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 300, "descripcion": "ITEM"},
    }
    prev = {("SKU002", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0}}
    alertas = detectar(db, stock_actual, prev)
    alto = [a for a in alertas if a.alert_type == "PREDESPACHO_ALTO"]
    assert len(alto) == 1
    assert alto[0].almacen_origen == "VES"
    assert alto[0].predespacho_valor == 300


def test_detecta_predespacho_alto_apt(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([
        _item("SKU003", "40", 100, 0),
    ], ahora)
    stock_actual = {
        ("SKU003", "40"): {"stock": 1100, "disponible": 100, "predespacho": 250, "descripcion": "ITEM"},
    }
    prev = {("SKU003", "40"): {"stock": 1100, "disponible": 100, "predespacho": 0}}
    alertas = detectar(db, stock_actual, prev)
    alto = [a for a in alertas if a.alert_type == "PREDESPACHO_ALTO"]
    assert len(alto) == 1
    assert alto[0].almacen_origen == "40"


def test_detecta_predespacho_quebrestock(tmp_path):
    """Quiebre = (D == 0 AND P > 0) en cruce (nuevo contrato; no P > S)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([
        _item("SKU004", "VES", 10, 0),
    ], ahora)
    # disponible cae a 0 y predespacho sube a 50 → riesgo quiebre
    stock_actual = {
        ("SKU004", "VES"): {"stock": 10, "disponible": 0, "predespacho": 50, "descripcion": "ITEM"},
    }
    prev = {("SKU004", "VES"): {"stock": 1010, "disponible": 10, "predespacho": 0}}
    alertas = detectar(db, stock_actual, prev)
    quiebre = [a for a in alertas if a.alert_type == "PRED_DESPACHO_QUEBRE"]
    assert len(quiebre) == 1
    assert quiebre[0].stock_actual == 0  # stock_actual = disponible actual
    assert quiebre[0].predespacho_valor == 50


def test_no_duplica_alerta_en_ventana(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "ITEM"},
    }
    prev = _prev(baseline_items)

    a1 = detectar(db, stock_actual, prev)
    # Segunda llamada con prev = estado ya movido (estado actual) → sin re-alerta.
    prev2 = dict(stock_actual)
    a2 = detectar(db, stock_actual, prev2)
    assert len(a1) >= 1
    assert len(a2) == 0  # duplicado evitado por ventana de 1 hora


def test_insertar_y_obtener_alerta(tmp_path):
    db = _crear_db_tmp(tmp_path)
    alerta = Alert(
        timestamp=datetime.now(),
        alert_type="TEST",
        sku="SKU001",
        descripcion="desc",
        almacen_origen="121",
        almacen_destino="VES",
        delta_stock_origen=10,
        delta_stock_destino=10,
        predespacho_valor=5,
        stock_actual=100,
        umbral_usado=30.0,
    )
    alerta.id = db.insertar_alerta(alerta)
    assert alerta.id is not None

    todas = db.obtener_alertas()
    assert len(todas) == 1
    assert todas[0]["sku"] == "SKU001"
    assert todas[0]["leida"] == 0

    db.marcar_alerta_leida(alerta.id)
    todas = db.obtener_alertas()
    assert todas[0]["leida"] == 1

    no_leidas = db.obtener_alertas(solo_no_leidas=True)
    assert len(no_leidas) == 0
    assert db.contar_alertas_no_leidas() == 0


def test_movimiento_persistente_no_realerta(tmp_path):
    """Un movimiento ya reportado no re-alerta cuando el estado persiste."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)

    prev = _prev(baseline_items)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "ITEM"},
    }

    # Primera detección: 1 alerta (transferencia).
    a1 = detectar(db, stock_actual, prev)
    transfer1 = [a for a in a1 if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    salida1 = [a for a in a1 if a.alert_type == "SALIDA_NO_EXPLICADA"]
    assert len(transfer1) == 1
    assert len(salida1) == 0

    # Segunda ronda: prev = estado ya movido, curr igual → sin re-alerta.
    prev2 = dict(stock_actual)
    a2 = detectar(db, stock_actual, prev2)
    transfer2 = [a for a in a2 if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    salida2 = [a for a in a2 if a.alert_type == "SALIDA_NO_EXPLICADA"]
    assert len(transfer2) == 0
    assert len(salida2) == 0


def test_movimiento_nuevo_encima_alerta(tmp_path):
    """Un nuevo movimiento encima de uno persistente sí re-alerta (sig_int)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU001", "121", 200, 0),
        _item("SKU001", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)

    prev_items = [
        _item("SKU001", "121", 100, 0),
        _item("SKU001", "VES", 150, 0),
    ]
    prev = _prev(prev_items)

    # curr: origen bajó de 100 a 50 (delta_o=50), destino subió de 150 a 200 (delta_d=50).
    stock_actual = {
        ("SKU001", "121"): {"stock": 1050, "disponible": 50, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "ITEM"},
    }

    alertas = detectar(db, stock_actual, prev)
    transfer = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    assert len(transfer) == 1


def test_sku_nuevo_solo_destino_no_transferencia(tmp_path):
    """SKU nuevo solo en destino (sin delta_o > 0) no dispara transferencia."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU001", "121", 200, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)

    prev = _prev(baseline_items)

    stock_actual = {
        ("SKU001", "121"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
    }

    alertas = detectar(db, stock_actual, prev)
    transfer = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    salida = [a for a in alertas if a.alert_type == "SALIDA_NO_EXPLICADA"]
    assert len(transfer) == 0
    assert len(salida) == 0


def test_ratio_limites(tmp_path):
    """Límites del ratio de correlación: 0.70 y 1.30 dentro, 0.65 y 1.31 fuera."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU001", "121", 200, 100),
        _item("SKU001", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)

    par = WatchPair(
        origen="121",
        destino="VES",
        nombre_origen="INSPECCION",
        nombre_destino="VES",
        alerta_tipo="TRANSFER_TEST",
        descripcion="Test",
        umbral_abs_origen=30,
        umbral_pct_origen=0.15,
        umbral_abs_destino=30,
        umbral_pct_destino=0.15,
        correlacion_min=0.7,
        correlacion_max=1.3,
    )

    prev = _prev(baseline_items)

    # curr 100/170: delta_o=100, delta_d=70, ratio=0.70 -> dentro -> alerta.
    #   (121 cae 100, VES sube 70 => res_int=30 => también SALIDA_NO_EXPLICADA;
    #    contamos solo transferencias para no acoplar al conteo total).
    stock_actual = {
        ("SKU001", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU001", "VES"): {"stock": 1170, "disponible": 170, "predespacho": 0, "descripcion": "ITEM"},
    }
    al = detectar(db, stock_actual, prev, watch_pairs=[par])
    assert len([a for a in al if a.alert_type == "TRANSFER_TEST"]) == 1

    # curr 100/230: delta_o=100, delta_d=130, ratio=1.30 -> dentro -> alerta.
    stock_actual[("SKU001", "VES")]["disponible"] = 230
    al = detectar(db, stock_actual, prev, watch_pairs=[par])
    assert len([a for a in al if a.alert_type == "TRANSFER_TEST"]) == 1

    # curr 100/165: delta_o=100, delta_d=65, ratio=0.65 -> fuera -> sin alerta.
    #   (121 cae 100, VES sube 65 => res_int=35 => SALIDA_NO_EXPLICADA, pero
    #    transferencia no; contamos solo transferencias).
    stock_actual[("SKU001", "VES")]["disponible"] = 165
    al = detectar(db, stock_actual, prev, watch_pairs=[par])
    assert len([a for a in al if a.alert_type == "TRANSFER_TEST"]) == 0

    # curr 100/231: delta_o=100, delta_d=131, ratio=1.31 -> fuera -> sin alerta.
    stock_actual[("SKU001", "VES")]["disponible"] = 231
    al = detectar(db, stock_actual, prev, watch_pairs=[par])
    assert len([a for a in al if a.alert_type == "TRANSFER_TEST"]) == 0
