"""API de campos validos por almacen: tabla, helpers, consultas y parser."""

from __future__ import annotations

from datetime import datetime

import tkinter as tk

from src.config import Settings
from src.database import Database
from src.models import (
    Alert,
    CAMPOS_VALIDOS_POR_ALMACEN,
    CAMPOS_VALIDOS_POR_DEFECTO,
    StockItem,
    WatchPair,
    campo_valido,
    campos_validos,
    valor_disponible,
    UMBRALES_PREDESPACHO,
)
from src.services import consultas, notifier, parsers
from src.services.comparator import _umbrales_predespacho_desde_settings
from src.services.notifier import _mensaje_alerta
from src.ui.existencias_view import ExistenciasView
from src.ui.movimientos_view import MovimientosView


# ── Tabla declarativa y copias ──────────────────────────────────────────


def test_tabla_campos_validos_exacta():
    assert CAMPOS_VALIDOS_POR_ALMACEN == {
        "121": ("disponible",),
        "VES": ("disponible", "predespacho"),
        "40": ("disponible", "predespacho"),
    }
    # Copias: devuelve tupla independiente (mutar el retorno no afecta la tabla).
    c121 = campos_validos("121")
    assert isinstance(c121, tuple) and c121 == ("disponible",)
    c121_list = list(c121)
    c121_list.append("stock")
    assert CAMPOS_VALIDOS_POR_ALMACEN["121"] == ("disponible",)
    assert "stock" not in campos_validos("121")


def test_campos_validos_por_defecto():
    assert CAMPOS_VALIDOS_POR_DEFECTO == ("stock", "predespacho", "disponible")


# ── campos_validos / campo_valido ───────────────────────────────────────


def test_campos_validos_conocidos_y_desconocido():
    assert campos_validos("121") == ("disponible",)
    assert campos_validos("VES") == ("disponible", "predespacho")
    assert campos_validos("40") == ("disponible", "predespacho")
    assert campos_validos("999") == ("stock", "predespacho", "disponible")
    assert campos_validos("") == ("stock", "predespacho", "disponible")


def test_campo_valido_pertenencia_exacta():
    assert campo_valido("121", "disponible") is True
    assert campo_valido("121", "stock") is False
    assert campo_valido("121", "predespacho") is False
    assert campo_valido("VES", "disponible") is True
    assert campo_valido("VES", "predespacho") is True
    assert campo_valido("VES", "stock") is False
    assert campo_valido("40", "predespacho") is True
    assert campo_valido("999", "stock") is True
    assert campo_valido("999", "disponible") is True


# ── valor_disponible ────────────────────────────────────────────────────


def test_valor_disponible_normal():
    assert valor_disponible({"disponible": 42}, "VES", "SKU1") == 42
    assert valor_disponible({"disponible": "7"}, "40", "SKU1") == 7
    assert valor_disponible({"disponible": 3.5}, "121", "SKU1") == 3


def test_valor_disponible_ves_40_fallback():
    # VES/40 sin disponible: fallback max(0, stock - predespacho).
    assert valor_disponible({"stock": 100, "predespacho": 30}, "VES", "SKU1") == 70
    assert valor_disponible({"stock": 10, "predespacho": 50}, "40", "SKU1") == 0
    assert valor_disponible({}, "VES", "SKU1") == 0


def test_valor_disponible_desconocido_fallback():
    assert valor_disponible({"stock": 100, "predespacho": 30}, "999", "SKU1") == 70


def test_valor_disponible_121_ausente_valor_error():
    try:
        valor_disponible({"stock": 100, "predespacho": 0}, "121", "SKU1")
    except ValueError as exc:
        assert "121" in str(exc) and "SKU1" in str(exc)
    else:
        raise AssertionError("esperaba ValueError para 121 sin disponible")


def test_valor_disponible_no_numerico_valor_error():
    # VES/40 con disponible ausente/vacio/None -> fallback (no raise).
    assert valor_disponible({"disponible": None}, "VES", "SKU1") == 0
    assert valor_disponible({"disponible": ""}, "VES", "SKU1") == 0
    assert valor_disponible({}, "VES", "SKU1") == 0
    # disponible presente pero no numerico -> raise (nunca 0 silencioso).
    try:
        valor_disponible({"disponible": "abc"}, "VES", "SKU1")
    except ValueError:
        pass
    else:
        raise AssertionError("esperaba ValueError para disponible no numerico")
    # 121 sin disponible valido -> raise siempre.
    try:
        valor_disponible({"stock": 100, "predespacho": 0}, "121", "SKU1")
    except ValueError as exc:
        assert "121" in str(exc) and "SKU1" in str(exc)
    else:
        raise AssertionError("esperaba ValueError para 121 sin disponible")


# ── UMBRALES_PREDESPACHO ────────────────────────────────────────────────


def test_umbrales_predespacho_sin_121():
    assert "121" not in UMBRALES_PREDESPACHO
    assert UMBRALES_PREDESPACHO == {"VES": 150, "40": 200}


# ── _umbrales_predespacho_desde_settings ────────────────────────────────


class _Settings:
    umbral_predespacho_ves = 150
    umbral_predespacho_apt = 200
    umbral_predespacho_inspeccion = 999  # NO se debe evaluar


def test_umbrales_desde_settings_ignora_inspeccion():
    umbrales = _umbrales_predespacho_desde_settings(_Settings())
    assert umbrales == {"VES": 150, "40": 200}
    assert "121" not in umbrales
    assert 999 not in umbrales.values()


# ── columnas_existencias ────────────────────────────────────────────────


def test_columnas_existencias_por_almacen():
    assert consultas.columnas_existencias("121") == (
        "sku", "descripcion", "um", "disponible",
    )
    assert consultas.columnas_existencias("VES") == (
        "sku", "descripcion", "um", "disponible", "predespacho",
    )
    assert consultas.columnas_existencias("40") == (
        "sku", "descripcion", "um", "disponible", "predespacho",
    )
    assert consultas.columnas_existencias("999") == (
        "sku", "descripcion", "um", "stock", "predespacho", "disponible",
    )


# ── columnas_movimientos ────────────────────────────────────────────────


def test_columnas_movimientos():
    base = ("hora", "sku", "descripcion", "origen_destino", "delta_o", "delta_d", "ratio")
    assert consultas.columnas_movimientos([]) == base
    assert consultas.columnas_movimientos(["121"]) == base
    assert consultas.columnas_movimientos(["40"]) == base + ("predespacho",)
    assert consultas.columnas_movimientos(["121", "40"]) == base + ("predespacho",)
    assert consultas.columnas_movimientos(["VES"]) == base + ("predespacho",)


# ── obtener_existencias: proyeccion ─────────────────────────────────────


def _crear_db_tmp(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def test_obtener_existencias_proyecta_121_sin_stock_nor_predespacho(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_snapshot(
        ahora,
        [
            StockItem("SKU1", "121", 200, 0, 50, "P1", "UND"),
            StockItem("SKU2", "121", 100, 10, 90, "P2", "UND"),
        ],
    )
    ts, filas = consultas.obtener_existencias(db, almacen="121", limit=500)
    assert ts == ahora.isoformat()
    assert {f["sku"] for f in filas} == {"SKU1", "SKU2"}
    for f in filas:
        assert set(f.keys()) == {"sku", "descripcion", "um", "disponible"}
        assert "stock" not in f
        assert "predespacho" not in f
    assert filas[0]["disponible"] == 50


def test_obtener_existencias_ves_sin_stock(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_snapshot(
        ahora,
        [StockItem("SKU1", "VES", 200, 30, 170, "P1", "UND")],
    )
    _, filas = consultas.obtener_existencias(db, almacen="VES", limit=500)
    assert set(filas[0].keys()) == {"sku", "descripcion", "um", "disponible", "predespacho"}
    assert "stock" not in filas[0]
    assert filas[0]["disponible"] == 170


def test_obtener_existencias_desconocido_legado(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_snapshot(
        ahora,
        [StockItem("SKU1", "999", 200, 30, 170, "P1", "UND")],
    )
    _, filas = consultas.obtener_existencias(db, almacen="999", limit=500)
    assert set(filas[0].keys()) == {"sku", "descripcion", "um", "stock", "predespacho", "disponible"}
    assert filas[0]["stock"] == 200


# ── obtener_movimientos: predespacho segun origen ───────────────────────


def _insertar_alerta(db, alert_type, sku, timestamp, origen, destino, predespacho):
    from src.models import Alert

    a = Alert(
        timestamp=timestamp,
        alert_type=alert_type,
        sku=sku,
        descripcion="desc",
        almacen_origen=origen,
        almacen_destino=destino,
        delta_stock_origen=50,
        delta_stock_destino=50,
        predespacho_valor=predespacho,
        stock_actual=100,
        umbral_usado=30.0,
    )
    db.insertar_alerta(a)


def test_obtener_movimientos_omite_predespacho_origen_121(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    _insertar_alerta(db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", ahora, "121", "VES", 777)
    movs = consultas.obtener_movimientos(db, periodo="24h", limit=2000)
    fila = [m for m in movs if m["sku"] == "SKU1"][0]
    assert "predespacho" not in fila


def test_obtener_movimientos_incluye_predespacho_origen_40(tmp_path):
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    _insertar_alerta(db, "TRANSFERENCIA_APT_VES", "SKU1", ahora, "40", "VES", 777)
    movs = consultas.obtener_movimientos(db, periodo="24h", limit=2000)
    fila = [m for m in movs if m["sku"] == "SKU1"][0]
    assert fila["predespacho"] == 777


# ── parser: 121 estricto vs VES/40 fallback / desconocido legado ─────────


def _reporte_121(con_disp=True):
    filas = [[""] * 20 for _ in range(10)]
    cab = filas[9]
    cab[2] = "ARTICULO"
    cab[9] = "ALMACEN"
    cab[12] = "UM"
    cab[13] = "STOCK"
    cab[16] = "PREDESPACHO"
    if con_disp:
        cab[18] = "DISPONIBLE"
    for sku, almacen, stock, pred, disp in (
        ("00001", "121", 100, 0, 50),
        ("00002", "121", 80, 0, 40),
    ):
        f = [""] * 20
        filas.append(f)
        f[1] = sku
        f[2] = "DESC"
        f[9] = almacen
        f[12] = "UND"
        f[13] = stock
        f[16] = pred
        if con_disp:
            f[18] = disp
    filas.append(["TOTAL"] + [""] * 19)
    return filas


def test_parser_121_con_disponible_real_usa_valor(monkeypatch):
    import src.services.parsers as mod

    original = mod.leer_xls
    mod.leer_xls = lambda ruta: _reporte_121(con_disp=True)
    try:
        resultado = parsers.parsear_stock_desde_xls("sintetico.xls")
    finally:
        mod.leer_xls = original

    assert resultado["121"]["00001"]["disponible"] == 50
    assert resultado["121"]["00002"]["disponible"] == 40


def test_parser_121_sin_disponible_real_no_pone_clave(monkeypatch):
    """121 sin columna DISPONIBLE (o celdas vacias): no clave 'disponible'."""
    import src.services.parsers as mod

    filas = [[""] * 20 for _ in range(10)]
    cab = filas[9]
    cab[2] = "ARTICULO"
    cab[9] = "ALMACEN"
    cab[12] = "UM"
    cab[13] = "STOCK"
    cab[16] = "PREDESPACHO"
    # sin DISPONIBLE
    f = [""] * 20
    filas.append(f)
    f[1] = "00001"
    f[2] = "DESC"
    f[9] = "121"
    f[12] = "UND"
    f[13] = "100"
    f[16] = "0"
    filas.append(["TOTAL"] + [""] * 19)

    original = mod.leer_xls
    mod.leer_xls = lambda ruta: filas
    try:
        resultado = parsers.parsear_stock_desde_xls("sintetico.xls")
    finally:
        mod.leer_xls = original

    assert "disponible" not in resultado["121"]["00001"]


def test_parser_ves_mantiene_fallback(monkeypatch):
    """VES sin columna DISPONIBLE: disponible = max(0, stock - predespacho)."""
    import src.services.parsers as mod

    filas = [[""] * 20 for _ in range(10)]
    cab = filas[9]
    cab[2] = "ARTICULO"
    cab[9] = "ALMACEN"
    cab[12] = "UM"
    cab[13] = "STOCK"
    cab[16] = "PREDESPACHO"
    f = [""] * 20
    filas.append(f)
    f[1] = "00001"
    f[2] = "DESC"
    f[9] = "VES"
    f[12] = "UND"
    f[13] = "100"
    f[16] = "30"
    filas.append(["TOTAL"] + [""] * 19)

    original = mod.leer_xls
    mod.leer_xls = lambda ruta: filas
    try:
        resultado = parsers.parsear_stock_desde_xls("sintetico.xls")
    finally:
        mod.leer_xls = original

    assert resultado["VES"]["00001"]["disponible"] == 70  # max(0, 100 - 30)


def test_parser_desconocido_legado(monkeypatch):
    """Almacen desconocido: fallback max(0, stock - predespacho)."""
    import src.services.parsers as mod

    filas = [[""] * 20 for _ in range(10)]
    cab = filas[9]
    cab[2] = "ARTICULO"
    cab[9] = "ALMACEN"
    cab[12] = "UM"
    cab[13] = "STOCK"
    cab[16] = "PREDESPACHO"
    f = [""] * 20
    filas.append(f)
    f[1] = "00001"
    f[2] = "DESC"
    f[9] = "999"
    f[12] = "UND"
    f[13] = "100"
    f[16] = "30"
    filas.append(["TOTAL"] + [""] * 19)

    original = mod.leer_xls
    mod.leer_xls = lambda ruta: filas
    try:
        resultado = parsers.parsear_stock_desde_xls("sintetico.xls")
    finally:
        mod.leer_xls = original

    assert resultado["999"]["00001"]["disponible"] == 70  # max(0, 100 - 30)


def test_notifier_mensaje_disponible_no_stock():
    a = Alert(
        timestamp=datetime.now(),
        alert_type="PRED_DESPACHO_QUEBRE",
        sku="SKU1",
        descripcion="d",
        almacen_origen="VES",
        almacen_destino="",
        delta_stock_origen=0,
        delta_stock_destino=0,
        predespacho_valor=50,
        stock_actual=7,
        umbral_usado=7.0,
    )
    msg = _mensaje_alerta(a)
    assert "Disponible: 7" in msg
    assert "Stock:" not in msg


def test_parser_121_mezclado_fila_sin_disp_pop_clave(monkeypatch):
    """121: una fila con DISPONIBLE real y otra vacia -> clave 'disponible' se quita."""
    import src.services.parsers as mod

    filas = [[""] * 20 for _ in range(10)]
    cab = filas[9]
    cab[2] = "ARTICULO"
    cab[9] = "ALMACEN"
    cab[12] = "UM"
    cab[13] = "STOCK"
    cab[16] = "PREDESPACHO"
    cab[18] = "DISPONIBLE"
    for sku, stock, pred, disp in (
        ("00001", 100, 0, 50),
        ("00001", 80, 0, ""),
    ):
        f = [""] * 20
        filas.append(f)
        f[1] = sku
        f[2] = "DESC"
        f[9] = "121"
        f[12] = "UND"
        f[13] = stock
        f[16] = pred
        f[18] = disp
    filas.append(["TOTAL"] + [""] * 19)
    original = mod.leer_xls
    mod.leer_xls = lambda ruta: filas
    try:
        resultado = parsers.parsear_stock_desde_xls("sintetico.xls")
    finally:
        mod.leer_xls = original
    assert "disponible" not in resultado["121"]["00001"]


def test_parser_121_todas_reales_suma(monkeypatch):
    """121: todas las filas con DISPONIBLE real -> se suman."""
    import src.services.parsers as mod

    filas = [[""] * 20 for _ in range(10)]
    cab = filas[9]
    cab[2] = "ARTICULO"
    cab[9] = "ALMACEN"
    cab[12] = "UM"
    cab[13] = "STOCK"
    cab[16] = "PREDESPACHO"
    cab[18] = "DISPONIBLE"
    for sku, stock, pred, disp in (
        ("00001", 100, 0, 50),
        ("00001", 80, 0, 30),
    ):
        f = [""] * 20
        filas.append(f)
        f[1] = sku
        f[2] = "DESC"
        f[9] = "121"
        f[12] = "UND"
        f[13] = stock
        f[16] = pred
        f[18] = disp
    filas.append(["TOTAL"] + [""] * 19)
    original = mod.leer_xls
    mod.leer_xls = lambda ruta: filas
    try:
        resultado = parsers.parsear_stock_desde_xls("sintetico.xls")
    finally:
        mod.leer_xls = original
    assert resultado["121"]["00001"]["disponible"] == 80  # 50 + 30


def _crear_db_tmp_vistas(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def _alerta_mov(db, ts, origen, destino, sku="SKU1", pred=777):
    from src.models import Alert

    alert_type = (
        "TRANSFERENCIA_APT_VES" if origen == "40" else "TRANSFERENCIA_INSPECCION_VES"
    )
    a = Alert(
        timestamp=ts,
        alert_type=alert_type,
        sku=sku,
        descripcion="d",
        almacen_origen=origen,
        almacen_destino=destino,
        delta_stock_origen=50,
        delta_stock_destino=50,
        predespacho_valor=pred,
        stock_actual=100,
        umbral_usado=30.0,
    )
    db.insertar_alerta(a)


def test_smoke_existencias_view_121_y_ves(tmp_path):
    root = tk.Tk()
    root.withdraw()
    try:
        db = _crear_db_tmp_vistas(tmp_path)
        ahora = datetime.now()
        db.guardar_snapshot(
            ahora,
            [
                StockItem("SKU1", "121", 200, 0, 50, "P1", "UND"),
                StockItem("SKU2", "VES", 100, 10, 90, "P2", "UND"),
            ],
        )
        settings = Settings(_env_file=None, almacen_vista_defecto="121")
        view = ExistenciasView(root, db, settings)
        assert tuple(view.tree["columns"]) == (
            "sku",
            "descripcion",
            "um",
            "disponible",
        )
        assert "stock" not in view.tree["columns"]
        assert "predespacho" not in view.tree["columns"]
        valores = {
            view.tree.item(i)["values"][0]: view.tree.item(i)["values"]
            for i in view.tree.get_children()
        }
        assert valores["SKU1"][3] == 50  # disponible

        settings.almacen_vista_defecto = "VES"
        view2 = ExistenciasView(root, db, settings)
        assert tuple(view2.tree["columns"]) == (
            "sku",
            "descripcion",
            "um",
            "disponible",
            "predespacho",
        )
        assert "stock" not in view2.tree["columns"]
    finally:
        root.destroy()


def test_smoke_movimientos_view_predespacho_segun_origen(tmp_path):
    root = tk.Tk()
    root.withdraw()
    try:
        db = _crear_db_tmp_vistas(tmp_path)
        ahora = datetime.now()
        _alerta_mov(db, ahora, "40", "VES", pred=777)
        _alerta_mov(db, ahora, "121", "VES", pred=999)
        settings = Settings(_env_file=None)
        view = MovimientosView(root, db, settings)
        assert "predespacho" in tuple(view.tree["columns"])

        db2 = Database(str(tmp_path / "stock_watch_test2.db"))
        db2.inicializar()
        _alerta_mov(db2, ahora, "121", "VES", pred=999)
        view2 = MovimientosView(root, db2, settings)
        assert "predespacho" not in tuple(view2.tree["columns"])
    finally:
        root.destroy()
