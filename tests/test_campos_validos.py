"""Tests del contrato 'campos validos por almacen' (Q-010).

Cubren:
- tabla declarativa CAMPOS_VALIDOS_POR_ALMACEN y comportamiento conservador;
- senales de transferencia / ingreso sobre DISPONIBLE (no stock);
- supresion de PREDESPACHO_ALTO/QUIEBRE derivada de la tabla (121);
- quiebre por D == 0 y P > 0 (incluye borde P == S) y su cruce/persistencia;
- comportamiento aceptado (riesgo E): P movil genera senales falsas;
- UI: columnas por almacen, "—" vs 0 vs None en referencias VES;
- persistencia de alertas segun el mapeo del contrato;
- parseo: derivacion unica post-acumulacion y warning ruidoso en 121.

Todos los fixtures usan disponible != stock cuando el caso lo requiere.
"""

from __future__ import annotations

import logging
from datetime import datetime
from types import SimpleNamespace

from src.database import Database
from src.models import StockItem
from src.services import consultas, parsers
from src.services.comparator import detectar, ejecutar_check

import src.ui.existencias_view as ev


def _crear_db_tmp(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def _item(sku, almacen, stock, disponible, predespacho=0, descripcion="ITEM") -> StockItem:
    return StockItem(
        sku=sku,
        almacen=almacen,
        stock=stock,
        predespacho=predespacho,
        disponible=disponible,
        descripcion=descripcion,
        um="UND",
    )


def _reg(stock, disponible, predespacho=0, descripcion="ITEM") -> dict:
    return {
        "stock": stock,
        "disponible": disponible,
        "predespacho": predespacho,
        "descripcion": descripcion,
    }


def _settings_simple() -> SimpleNamespace:
    return SimpleNamespace(
        umbral_ingreso_apt_abs=100,
        umbral_ingreso_apt_pct=0.20,
        umbral_ingreso_ves_abs=150,
        umbral_ingreso_ves_pct=0.20,
        umbral_envio_ves_121_abs=30,
        umbral_envio_ves_121_pct=0.15,
        umbral_correlacion_min=0.7,
        umbral_correlacion_max=1.3,
        dedupe_ventana_segundos=0,
        max_toasts_por_ciclo=5,
        notificar_predespacho_alto=False,
        umbral_predespacho_ves=150,
        umbral_predespacho_inspeccion=100,
        umbral_predespacho_apt=200,
        umbral_abs_inspeccion_ves=30,
        umbral_pct_inspeccion_ves=0.15,
        umbral_abs_apt_ves=100,
        umbral_pct_apt_ves=0.20,
    )


def _par(origen="121", destino="VES", abs_o=30, pct_o=0.15, abs_d=30, pct_d=0.15,
         corr_min=0.7, corr_max=1.3):
    from src.models import WatchPair

    return WatchPair(
        origen=origen,
        destino=destino,
        nombre_origen=origen,
        nombre_destino=destino,
        alerta_tipo="TRANSFER_TEST",
        descripcion="Test",
        umbral_abs_origen=abs_o,
        umbral_pct_origen=pct_o,
        umbral_abs_destino=abs_d,
        umbral_pct_destino=pct_d,
        correlacion_min=corr_min,
        correlacion_max=corr_max,
    )


# ── Tabla declarativa ────────────────────────────────────────────────────


def test_tabla_campos_validos_por_almacen():
    from src.models import CAMPOS_VALIDOS_POR_ALMACEN, campo_valido

    assert CAMPOS_VALIDOS_POR_ALMACEN == {
        "121": ("disponible",),
        "VES": ("disponible", "predespacho"),
        "40": ("disponible", "predespacho"),
        "129": ("disponible",),
    }
    for almacen in ("121", "VES", "40", "129"):
        assert not campo_valido(almacen, "stock")
    assert not campo_valido("121", "predespacho")
    assert not campo_valido("129", "predespacho")
    # Almacen desconocido: conservador (sin campos de negocio).
    assert not campo_valido("999", "disponible")
    assert not campo_valido("999", "predespacho")


# ── 1-5: transferencias sobre DISPONIBLE ─────────────────────────────────


def test_transferencia_121_ves_por_disponible_con_stock_constante(tmp_path):
    """121->VES: stock constante, disponible cambia => alerta por intervalo."""
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "121", 500, 200), _item("SKU1", "VES", 500, 100)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "121"): _reg(500, 200),
        ("SKU1", "VES"): _reg(500, 100),
    }
    actual = {
        ("SKU1", "121"): _reg(500, 100),
        ("SKU1", "VES"): _reg(500, 200),
    }
    alertas = detectar(db, actual, prev)
    trans = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    assert len(trans) == 1
    assert trans[0].delta_stock_origen == 100
    assert trans[0].delta_stock_destino == 100


def test_transferencia_40_ves_por_disponible_con_stock_constante(tmp_path):
    """40->VES: stock constante, disponible cambia => alerta por intervalo."""
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "40", 1000, 500), _item("SKU1", "VES", 1000, 500)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "40"): _reg(1000, 500),
        ("SKU1", "VES"): _reg(1000, 500),
    }
    actual = {
        ("SKU1", "40"): _reg(1000, 300),
        ("SKU1", "VES"): _reg(1000, 700),
    }
    alertas = detectar(db, actual, prev)
    trans = [a for a in alertas if a.alert_type == "TRANSFERENCIA_APT_VES"]
    assert len(trans) == 1
    assert trans[0].delta_stock_origen == 200
    assert trans[0].delta_stock_destino == 200


def test_envio_ves_121_por_disponible_con_stock_constante(tmp_path):
    """VES->121 (ENVIO_VES_121): stock constante, disponible cambia => alerta."""
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "VES", 1000, 500), _item("SKU1", "121", 1000, 200)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "VES"): _reg(1000, 500),
        ("SKU1", "121"): _reg(1000, 200),
    }
    actual = {
        ("SKU1", "VES"): _reg(1000, 300),
        ("SKU1", "121"): _reg(1000, 400),
    }
    alertas = ejecutar_check(db, actual, prev, _settings_simple())
    envio = [a for a in alertas if a.alert_type == "ENVIO_VES_121"]
    assert len(envio) == 1
    assert envio[0].almacen_origen == "VES"
    assert envio[0].almacen_destino == "121"


def test_control_negativo_stock_cambia_disponible_constante_no_alerta(tmp_path):
    """Si solo cambia stock y disponible no => NO debe alertar transferencia."""
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "121", 500, 200), _item("SKU1", "VES", 500, 100)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "121"): _reg(500, 200),
        ("SKU1", "VES"): _reg(500, 100),
    }
    actual = {
        ("SKU1", "121"): _reg(400, 200),
        ("SKU1", "VES"): _reg(600, 100),
    }
    alertas = detectar(db, actual, prev)
    assert [a for a in alertas if a.alert_type.startswith("TRANSFERENCIA")] == []


def test_umbral_porcentual_usa_referencia_disponible(tmp_path):
    """pct se evalua contra disponible previo (no contra stock previo)."""
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "121", 1000, 100), _item("SKU1", "VES", 1000, 100)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "121"): _reg(1000, 100),
        ("SKU1", "VES"): _reg(1000, 100),
    }
    actual = {
        ("SKU1", "121"): _reg(1000, 50),
        ("SKU1", "VES"): _reg(1000, 150),
    }
    par = _par(abs_o=10, pct_o=0.5, abs_d=10, pct_d=0.5)
    alertas = detectar(db, actual, prev, watch_pairs=[par])
    trans = [a for a in alertas if a.alert_type == "TRANSFER_TEST"]
    assert len(trans) == 1
    assert trans[0].delta_stock_origen == 50


# ── 6-8: ingresos sobre DISPONIBLE ───────────────────────────────────────


def test_ingreso_apt_por_disponible_con_stock_constante(tmp_path):
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "40", 500, 100)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {("SKU1", "40"): _reg(500, 100)}
    actual = {("SKU1", "40"): _reg(500, 250)}
    alertas = detectar(db, actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_APT"]
    assert len(ingresos) == 1
    assert ingresos[0].delta_stock_destino == 150
    assert ingresos[0].stock_actual == 250


def test_ingreso_ves_externo_residual_sobre_disponible(tmp_path):
    db = _crear_db_tmp(tmp_path)
    baseline = [
        _item("SKU1", "40", 500, 200),
        _item("SKU1", "121", 500, 200),
        _item("SKU1", "VES", 500, 100),
    ]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "40"): _reg(500, 200),
        ("SKU1", "121"): _reg(500, 200),
        ("SKU1", "VES"): _reg(500, 100),
    }
    actual = {
        ("SKU1", "40"): _reg(500, 100),
        ("SKU1", "121"): _reg(500, 200),
        ("SKU1", "VES"): _reg(500, 400),
    }
    alertas = detectar(db, actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"]
    assert len(ingresos) == 1
    # res_int = dVES(300) - max(0, -d40(100)) - 0 = 200
    assert ingresos[0].delta_stock_destino == 200
    assert ingresos[0].stock_actual == 400


def test_residual_caida_stock_sin_caida_disponible_no_explica_ingreso(tmp_path):
    """Caida de stock en 40 con disponible constante NO explica ingreso en VES."""
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "40", 500, 200), _item("SKU1", "VES", 500, 100)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "40"): _reg(500, 200),
        ("SKU1", "VES"): _reg(500, 100),
    }
    actual = {
        ("SKU1", "40"): _reg(300, 200),
        ("SKU1", "VES"): _reg(500, 350),
    }
    alertas = detectar(db, actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"]
    assert len(ingresos) == 1
    assert ingresos[0].delta_stock_destino == 250


# ── 9-10: supresion de predespacho en 121 ────────────────────────────────


def test_121_predespacho_sobre_umbral_suprimido_aunque_se_inyecte_umbral(tmp_path):
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "121", 100, 100, 0)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {("SKU1", "121"): _reg(100, 100, 0)}
    actual = {("SKU1", "121"): _reg(100, 100, 500)}
    alertas = detectar(
        db, actual, prev,
        umbrales_predespacho={"121": 100, "VES": 150, "40": 200},
    )
    assert [a for a in alertas if a.alert_type == "PREDESPACHO_ALTO"] == []
    assert [a for a in alertas if a.alert_type == "PRED_DESPACHO_QUEBRE"] == []


def test_121_predespacho_mayor_que_stock_suprimido_aunque_se_inyecte_umbral(tmp_path):
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "121", 100, 100, 0)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {("SKU1", "121"): _reg(100, 100, 0)}
    actual = {("SKU1", "121"): _reg(100, 0, 200)}
    alertas = detectar(
        db, actual, prev,
        umbrales_predespacho={"121": 100, "VES": 150, "40": 200},
    )
    assert [a for a in alertas if a.alert_type == "PREDESPACHO_ALTO"] == []
    assert [a for a in alertas if a.alert_type == "PRED_DESPACHO_QUEBRE"] == []


def test_almacen_desconocido_conservador_sin_senales(tmp_path):
    """Almacen fuera de la tabla: sin transferencias ni predespacho."""
    db = _crear_db_tmp(tmp_path)
    baseline = [
        _item("SKU1", "999", 200, 200),
        _item("SKU1", "VES", 100, 100),
    ]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "999"): _reg(200, 200, 0),
        ("SKU1", "VES"): _reg(100, 100, 0),
    }
    actual = {
        ("SKU1", "999"): _reg(100, 100, 500),
        ("SKU1", "VES"): _reg(200, 200, 0),
    }
    alertas = detectar(
        db, actual, prev,
        watch_pairs=[_par(origen="999", destino="VES")],
        umbrales_predespacho={"999": 100},
    )
    assert alertas == []


# ── 11-13: quiebre (D == 0 y P > 0) ──────────────────────────────────────


def test_quiebre_ves_40_con_disponible_cero_incluye_borde_p_igual_s(tmp_path):
    """Quiebre: D == 0 y P > 0; incluye P == S (todo comprometido)."""
    db = _crear_db_tmp(tmp_path)
    baseline = [
        _item("SKU1", "VES", 100, 100, 0),
        _item("SKU2", "40", 100, 100, 0),
    ]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "VES"): _reg(100, 100, 0),
        ("SKU2", "40"): _reg(100, 100, 0),
    }
    actual = {
        ("SKU1", "VES"): _reg(100, 0, 100),  # P == S
        ("SKU2", "40"): _reg(100, 0, 150),   # P > S
    }
    alertas = detectar(db, actual, prev)
    quiebres = [a for a in alertas if a.alert_type == "PRED_DESPACHO_QUEBRE"]
    assert len(quiebres) == 2
    por_sku = {a.sku: a for a in quiebres}
    assert por_sku["SKU1"].stock_actual == 0
    assert por_sku["SKU1"].predespacho_valor == 100
    assert por_sku["SKU2"].predespacho_valor == 150


def test_control_quiebre_s_cero_p_cero_y_d_positivo_no_alerta(tmp_path):
    db = _crear_db_tmp(tmp_path)
    baseline = [
        _item("SKU0", "VES", 0, 0, 0),
        _item("SKU1", "40", 100, 100, 0),
    ]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU0", "VES"): _reg(0, 0, 0),
        ("SKU1", "40"): _reg(100, 100, 0),
    }
    actual = {
        ("SKU0", "VES"): _reg(0, 0, 0),
        # Identidad S = D + P: 150 = 100 + 50; D > 0 => no hay quiebre.
        ("SKU1", "40"): _reg(150, 100, 50),
    }
    alertas = detectar(db, actual, prev)
    assert [a for a in alertas if a.alert_type == "PRED_DESPACHO_QUEBRE"] == []


def test_quiebre_cruce_persistencia_y_requiebre(tmp_path):
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "VES", 100, 100, 0)]
    db.guardar_baseline(baseline, datetime.now())

    prev0 = {("SKU1", "VES"): _reg(100, 100, 0)}
    curr1 = {("SKU1", "VES"): _reg(100, 0, 50)}
    a1 = detectar(db, curr1, prev0)
    assert len([a for a in a1 if a.alert_type == "PRED_DESPACHO_QUEBRE"]) == 1

    # Persiste: prev ya estaba en quiebre => no re-alerta.
    curr2 = {("SKU1", "VES"): _reg(100, 0, 55)}
    a2 = detectar(db, curr2, curr1)
    assert [a for a in a2 if a.alert_type == "PRED_DESPACHO_QUEBRE"] == []

    # Recuperacion: D vuelve a > 0 => sin alerta.
    curr3 = {("SKU1", "VES"): _reg(100, 100, 0)}
    a3 = detectar(db, curr3, curr2)
    assert [a for a in a3 if a.alert_type == "PRED_DESPACHO_QUEBRE"] == []

    # Re-cruce: D vuelve a 0 y P > 0 => nueva alerta.
    curr4 = {("SKU1", "VES"): _reg(100, 0, 60)}
    a4 = detectar(db, curr4, curr3)
    assert len([a for a in a4 if a.alert_type == "PRED_DESPACHO_QUEBRE"]) == 1


# ── 14: comportamiento aceptado (riesgo E: P movil) ──────────────────────


def test_riesgo_aceptado_transferencia_falsa_por_predespacho_movil(tmp_path):
    """P: 121 0->300 y VES 300->0 con stock constante => transferencia falsa."""
    db = _crear_db_tmp(tmp_path)
    baseline = [
        _item("SKU1", "121", 300, 300, 0),
        _item("SKU1", "VES", 300, 0, 300),
    ]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "121"): _reg(300, 300, 0),
        ("SKU1", "VES"): _reg(300, 0, 300),
    }
    actual = {
        ("SKU1", "121"): _reg(300, 0, 300),
        ("SKU1", "VES"): _reg(300, 300, 0),
    }
    alertas = detectar(db, actual, prev)
    trans = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    assert len(trans) == 1  # comportamiento aceptado: senal falsa documentada
    assert trans[0].delta_stock_origen == 300
    assert trans[0].delta_stock_destino == 300


def test_riesgo_aceptado_ingreso_apt_falso_por_liberacion_predespacho(tmp_path):
    """40: P 300->0 con stock constante => disponible sube => INGRESO_APT falso."""
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "40", 500, 200, 300)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {("SKU1", "40"): _reg(500, 200, 300)}
    actual = {("SKU1", "40"): _reg(500, 500, 0)}
    alertas = detectar(db, actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_APT"]
    assert len(ingresos) == 1  # comportamiento aceptado: senal falsa documentada


def test_riesgo_aceptado_quiebre_por_incremento_predespacho_sin_stock_out(tmp_path):
    """P sube con stock constante hasta D == 0 => quiebre sin salida fisica."""
    db = _crear_db_tmp(tmp_path)
    baseline = [_item("SKU1", "VES", 100, 100, 0)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {("SKU1", "VES"): _reg(100, 100, 0)}
    actual = {("SKU1", "VES"): _reg(100, 0, 100)}
    alertas = detectar(db, actual, prev)
    assert len([a for a in alertas if a.alert_type == "PRED_DESPACHO_QUEBRE"]) == 1


def test_riesgo_aceptado_ingreso_ves_falso_por_liberacion_predespacho(tmp_path):
    """VES: P 300->0 con stock constante => disponible sube 300 => INGRESO_VES_EXTERNO falso."""
    db = _crear_db_tmp(tmp_path)
    # Identidad S = D + P: 500 = 200 + 300 (prev) y 500 = 500 + 0 (actual).
    baseline = [_item("SKU1", "VES", 500, 200, 300)]
    db.guardar_baseline(baseline, datetime.now())
    prev = {("SKU1", "VES"): _reg(500, 200, 300)}
    actual = {("SKU1", "VES"): _reg(500, 500, 0)}
    alertas = detectar(db, actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"]
    assert len(ingresos) == 1  # comportamiento aceptado: senal falsa documentada
    assert ingresos[0].delta_stock_destino == 300
    assert ingresos[0].stock_actual == 500


def test_riesgo_aceptado_residual_ves_enmascarado_por_predespacho_40(tmp_path):
    """Ingreso fisico real a VES (+300) queda enmascarado si 40 P:0->300 a la vez.

    dD_40 = -300 explica el +300 de VES => res_int = 0 => el ingreso real no alerta.
    Comportamiento aceptado (riesgo E): se documenta, sin guard.
    """
    db = _crear_db_tmp(tmp_path)
    baseline = [
        _item("SKU1", "40", 500, 500, 0),
        _item("SKU1", "VES", 500, 500, 0),
    ]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "40"): _reg(500, 500, 0),
        ("SKU1", "VES"): _reg(500, 500, 0),
    }
    actual = {
        # 40: P 0->300 con stock constante => D 500->200 (dD=-300).
        ("SKU1", "40"): _reg(500, 200, 300),
        # VES: ingreso fisico real +300 (D 500->800, stock 500->800).
        ("SKU1", "VES"): _reg(800, 800, 0),
    }
    alertas = detectar(db, actual, prev)
    # residual = 300 - max(0, -(-300)) = 0: el ingreso real no se alerta
    assert [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"] == []
    # Se interpreta como transferencia 40->VES (senal distinta, igualmente espuria)
    assert len([a for a in alertas if a.alert_type == "TRANSFERENCIA_APT_VES"]) == 1


# ── 15: UI existencias y referencias VES ─────────────────────────────────


def test_ui_existencias_columnas_exactas_por_almacen():
    import src.ui.existencias_view as ev

    columnas_121, headers_121, _ = ev._columnas_para("121")
    assert columnas_121 == (
        "sku", "descripcion", "um", "disponible",
        "disponible_ves", "predespacho_ves",
    )
    assert "stock" not in columnas_121
    assert "predespacho" not in columnas_121
    assert headers_121["disponible_ves"] == "Disponible VES"
    assert headers_121["predespacho_ves"] == "Predesp. VES"

    for almacen in ("VES", "40"):
        columnas, headers, _ = ev._columnas_para(almacen)
        assert columnas == ("sku", "descripcion", "um", "disponible", "predespacho")
        assert "stock" not in columnas
        assert headers["disponible"] == "Disponible"

    # "—" es campo invalido/ausente; 0 es un cero real.
    assert ev.formatear_celda(None) == "—"
    assert ev.formatear_celda(0) == 0


def test_ui_referencia_ves_none_vs_cero_real(tmp_path):
    db = _crear_db_tmp(tmp_path)
    db.guardar_snapshot(
        datetime.now(),
        [
            _item("SKU_X", "121", 40, 40, 0, "Producto X"),
            _item("SKU_X", "VES", 500, 0, 0, "Producto X"),  # existe con cero real
            _item("SKU_Y", "121", 25, 25, 0, "Producto Y"),  # no existe en VES
        ],
    )
    _, filas = consultas.obtener_existencias(db, almacen="121", incluir_referencia_ves=True)
    por_sku = {f["sku"]: f for f in filas}
    assert por_sku["SKU_X"]["disponible_ves"] == 0
    assert por_sku["SKU_X"]["predespacho_ves"] == 0
    assert por_sku["SKU_Y"]["disponible_ves"] is None
    assert por_sku["SKU_Y"]["predespacho_ves"] is None


# ── 16: historico y movimientos mixtos con "—" ───────────────────────────


def test_ui_historico_sin_stock_y_predespacho_guion_en_121():
    import src.ui.history_view as hv

    assert "stock" not in hv.COLUMNAS
    assert "disponible" in hv.COLUMNAS
    assert "predespacho" in hv.COLUMNAS
    fila_121 = {"almacen": "121", "predespacho": 5, "disponible": 10}
    fila_ves = {"almacen": "VES", "predespacho": 5, "disponible": 10}
    assert hv._valor_celda(fila_121, "predespacho") == "—"
    assert hv._valor_celda(fila_ves, "predespacho") == 5
    assert hv._valor_celda(fila_121, "disponible") == 10


def test_ui_movimientos_predespacho_guion_en_origen_121_y_encabezado_generico(tmp_path):
    import src.ui.main_window as mw
    import src.ui.movimientos_view as mv
    from src.models import Alert

    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    for origen, destino, pred in (("121", "VES", 50), ("40", "VES", 7)):
        db.insertar_alerta(
            Alert(
                timestamp=ahora,
                alert_type="TRANSFERENCIA_INSPECCION_VES" if origen == "121" else "TRANSFERENCIA_APT_VES",
                sku=f"SKU_{origen}",
                descripcion="d",
                almacen_origen=origen,
                almacen_destino=destino,
                delta_stock_origen=100,
                delta_stock_destino=100,
                predespacho_valor=pred,
                stock_actual=100,
                umbral_usado=30.0,
            )
        )
    filas = consultas.obtener_movimientos(db, periodo="todo", limit=100)
    por_origen = {f["origen"]: f for f in filas}
    assert por_origen["121"]["predespacho"] is None
    assert por_origen["40"]["predespacho"] == 7

    assert mv.formatear_celda(None) == "—"
    # Encabezados de deltas genericos (no rotulan "Disponible" por filas historicas).
    for col in ("delta_o", "delta_d"):
        encabezado = mv.ENCABEZADOS_MOVIMIENTOS[col]
        assert "Variación" in encabezado
        assert "Disponible" not in encabezado
    encabezado_alertas = [t for t, _ in mw.COLUMNAS_ALERTAS][5]
    assert "Variación" in encabezado_alertas
    assert "Disponible" not in encabezado_alertas


# ── 17: round-trip de persistencia de alertas ────────────────────────────


def test_roundtrip_alertas_stock_actual_disponible_y_predespacho_valor(tmp_path):
    db = _crear_db_tmp(tmp_path)
    baseline = [
        _item("SKU1", "121", 500, 200, 50),
        _item("SKU1", "VES", 500, 100, 0),
        _item("SKU2", "40", 500, 100, 30),
        _item("SKU3", "40", 1000, 500, 40),
        _item("SKU3", "VES", 1000, 500, 0),
    ]
    db.guardar_baseline(baseline, datetime.now())
    prev = {
        ("SKU1", "121"): _reg(500, 200, 50),
        ("SKU1", "VES"): _reg(500, 100, 0),
        ("SKU2", "40"): _reg(500, 100, 30),
        ("SKU3", "40"): _reg(1000, 500, 40),
        ("SKU3", "VES"): _reg(1000, 500, 0),
    }
    actual = {
        ("SKU1", "121"): _reg(500, 100, 50),
        ("SKU1", "VES"): _reg(500, 200, 0),
        ("SKU2", "40"): _reg(500, 250, 30),
        ("SKU3", "40"): _reg(1000, 300, 40),
        ("SKU3", "VES"): _reg(1000, 700, 0),
    }
    detectar(db, actual, prev)
    alertas = db.obtener_alertas(limit=100)

    trans_121 = [a for a in alertas if a["alert_type"] == "TRANSFERENCIA_INSPECCION_VES"]
    assert len(trans_121) == 1
    assert trans_121[0]["stock_actual"] == 100  # D del origen 121
    assert trans_121[0]["predespacho_valor"] == 0  # 121 no tiene predespacho valido

    trans_40 = [a for a in alertas if a["alert_type"] == "TRANSFERENCIA_APT_VES"]
    assert len(trans_40) == 1
    assert trans_40[0]["stock_actual"] == 300  # D del origen 40
    assert trans_40[0]["predespacho_valor"] == 40  # P del origen valido

    ingreso = [a for a in alertas if a["alert_type"] == "INGRESO_APT"]
    assert len(ingreso) == 1
    assert ingreso[0]["stock_actual"] == 250  # D del destino
    assert ingreso[0]["predespacho_valor"] == 0  # ingresos no persisten P


# ── 18: parseo (derivacion unica post-acumulacion + warning 121) ─────────


def _reporte_parseo(filas_datos: list[tuple], con_disponible: bool) -> list[list]:
    filas = [[""] * 20 for _ in range(9)]
    cabecera = [""] * 20
    cabecera[2] = "ARTICULO"
    cabecera[9] = "ALMACEN"
    cabecera[12] = "UM"
    cabecera[13] = "STOCK"
    cabecera[16] = "PREDESPACHO"
    if con_disponible:
        cabecera[18] = "DISPONIBLE"
    filas.append(cabecera)
    for sku, desc, almacen, stock, pred, disp in filas_datos:
        fila = [""] * 20
        fila[1] = sku
        fila[2] = desc
        fila[9] = almacen
        fila[12] = "UND"
        fila[13] = stock
        fila[16] = pred
        if con_disponible:
            fila[18] = disp
        filas.append(fila)
    total = [""] * 20
    total[1] = "TOTAL"
    filas.append(total)
    return filas


def _parsear_con_monkeypatch(monkeypatch, filas) -> dict:
    monkeypatch.setattr(parsers, "leer_xls", lambda ruta: filas)
    return parsers.parsear_stock_desde_xls("sintetico.xls")


def test_parseo_derivacion_unica_post_acumulacion_datos_mixtos(monkeypatch):
    datos = [
        ("016763", "PELOTA", "VES", 5, 2, 100),
        ("016763", "PELOTA", "VES", 5, 2, ""),
    ]
    mixto = _parsear_con_monkeypatch(monkeypatch, _reporte_parseo(datos, con_disponible=True))
    sin_col = _parsear_con_monkeypatch(
        monkeypatch,
        _reporte_parseo(
            [("016763", "PELOTA", "VES", 5, 2, None), ("016763", "PELOTA", "VES", 5, 2, None)],
            con_disponible=False,
        ),
    )
    # Regla F: una fila sin DISPONIBLE usable => derivar max(0, sumS - sumP) una sola vez.
    assert mixto["VES"]["016763"]["disponible"] == 6
    assert sin_col["VES"]["016763"]["disponible"] == 6


def test_parseo_warning_ruidoso_en_121_sin_omitir_sku(monkeypatch, caplog):
    datos = [
        ("016764", "PELOTA 121", "121", 10, 2, ""),
        ("016765", "PELOTA 121 OK", "121", 20, 1, 19),
    ]
    with caplog.at_level(logging.WARNING, logger="src.services.parsers"):
        resultado = _parsear_con_monkeypatch(
            monkeypatch, _reporte_parseo(datos, con_disponible=True)
        )
    assert "016764" in resultado["121"]  # no se omite el SKU
    assert resultado["121"]["016764"]["disponible"] == 8
    assert resultado["121"]["016765"]["disponible"] == 19
    avisos = [
        r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
    ]
    assert any("121" in m and "016764" in m for m in avisos)


# ── 19: almacén 129 en Existencias (solo presentación) ────────────────────


def test_129_campos_validos_solo_disponible():
    """129 tiene disponible como único campo válido."""
    from src.models import campo_valido, campos_validos

    assert campos_validos("129") == ("disponible",)
    assert campo_valido("129", "disponible")
    assert not campo_valido("129", "predespacho")
    assert not campo_valido("129", "stock")


def test_129_no_stock_campo_valido():
    """stock no es campo válido en 129 (como en cualquier almacén)."""
    from src.models import campo_valido

    assert not campo_valido("129", "stock")


def test_columnas_para_129_exacto_sin_refs_ves():
    """_columnas_para("129") = (sku, descripcion, um, disponible), sin refs VES."""
    columnas, encabezados, _ = ev._columnas_para("129")
    assert columnas == ("sku", "descripcion", "um", "disponible")
    assert "disponible_ves" not in columnas
    assert "predespacho_ves" not in columnas
    assert "predespacho" not in columnas
    assert "stock" not in columnas


def test_columnas_para_129_encabezados():
    """Encabezados de 129: SKU, Descripción, UM, Disponible."""
    _, encabezados, _ = ev._columnas_para("129")
    assert encabezados == {
        "sku": "SKU",
        "descripcion": "Descripción",
        "um": "UM",
        "disponible": "Disponible",
    }


def test_columnas_para_129_anchos():
    """Anchos de columnas de 129."""
    _, _, anchos = ev._columnas_para("129")
    assert anchos == {
        "sku": 100,
        "descripcion": 300,
        "um": 60,
        "disponible": 100,
    }


def test_normalizacion_almacen_129_0_a_129(monkeypatch):
    """ALMACEN '129.0' se normaliza a '129' en el parseo."""
    datos = [
        ("016766", "ITEM 129", "129.0", 10, 2, 8),
    ]
    resultado = _parsear_con_monkeypatch(
        monkeypatch, _reporte_parseo(datos, con_disponible=True)
    )
    assert "129" in resultado
    assert "016766" in resultado["129"]
    assert resultado["129"]["016766"]["disponible"] == 8


def test_normalizacion_almacen_129_str_a_129(monkeypatch):
    """ALMACEN '129' se normaliza a '129' (sin cambios)."""
    datos = [
        ("016767", "ITEM 129 str", "129", 20, 3, 17),
    ]
    resultado = _parsear_con_monkeypatch(
        monkeypatch, _reporte_parseo(datos, con_disponible=True)
    )
    assert "129" in resultado
    assert resultado["129"]["016767"]["disponible"] == 17


def test_normalizacion_almacen_129_int_a_129(monkeypatch):
    """ALMACEN 129 (int) se normaliza a '129'."""
    datos = [
        ("016768", "ITEM 129 int", 129, 30, 5, 25),
    ]
    resultado = _parsear_con_monkeypatch(
        monkeypatch, _reporte_parseo(datos, con_disponible=True)
    )
    assert "129" in resultado
    assert resultado["129"]["016768"]["disponible"] == 25


def test_normalizacion_almacen_129_5_no_trunca(monkeypatch):
    """ALMACEN '129.5' NO se trunca a '129' (solo '.0' exacto de 129)."""
    datos = [
        ("016769", "ITEM 129.5", "129.5", 40, 0, 40),
    ]
    resultado = _parsear_con_monkeypatch(
        monkeypatch, _reporte_parseo(datos, con_disponible=True)
    )
    assert "129.5" in resultado
    assert "129" not in resultado


def test_texto_vacio_129_exacto():
    """Texto vacío exacto para 129 sin filas."""
    assert ev._texto_vacio("129") == "Sin datos para el almacén 129."


def test_129_sin_filas_texto_vacio():
    """129 sin filas muestra texto vacío exacto (sin predespacho)."""
    assert ev._texto_vacio("129") == "Sin datos para el almacén 129."
    assert "predespacho" not in ev._texto_vacio("129")


def test_129_mostrar_referencia_ves_regla_derivada_no_hardcodea_121():
    """_mostrar_referencia_ves no se hardcodea en 121; 129 cumple la regla
    derivada pero _columnas_para excluye sus refs VES (solo presentación)."""
    from src.models import campo_valido

    assert campo_valido("VES", "disponible")
    assert campo_valido("VES", "predespacho")
    # 129 es origen vigilado en WATCH_PAIRS, pero sin predespacho propio y sin
    # ambos campos válidos de VES... en realidad 129 no es origen en WATCH_PAIRS.
    # WATCH_PAIRS solo tiene 121 y 40 como origen => 129 es False.
    assert ev._mostrar_referencia_ves("129", ev.campos_validos("129")) is False
    # 121 sí es origen vigilado y tiene disponible sin predespacho propio => True.
    assert ev._mostrar_referencia_ves("121", ev.campos_validos("121")) is True
    columnas, _, _ = ev._columnas_para("129")
    assert "disponible_ves" not in columnas
    assert "predespacho_ves" not in columnas


def test_parseo_129_derivacion_sin_columna_disponible(monkeypatch):
    """129 sin columna DISPONIBLE: derivar max(0, stock - predespacho) una vez."""
    datos = [
        ("016770", "ITEM 129 deriv", "129", 100, 30, None),
    ]
    resultado = _parsear_con_monkeypatch(
        monkeypatch, _reporte_parseo(datos, con_disponible=False)
    )
    assert "129" in resultado
    assert resultado["129"]["016770"]["disponible"] == 70
    assert resultado["129"]["016770"]["stock"] == 100
    assert resultado["129"]["016770"]["predespacho"] == 30
