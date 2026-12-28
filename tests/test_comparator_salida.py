"""Tests del comparator: señal SALIDA_NO_EXPLICADA (Q-042), sin red, sin Tk.

Patrón de test_comparator_ingresos.py: DB temporal, fixtures locales y
asserts por alert_type (no por len total) para no acoplarse a otras señales.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from src.database import Database
from src.models import StockItem
from src.services import notifier
from src.services.comparator import detectar, ejecutar_check


def _crear_db_tmp(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def _item(sku, almacen, disponible, predespacho=0, descripcion="ITEM") -> StockItem:
    """El 3er argumento es `disponible`; stock se guarda distinto (+1000)
    para que la fixture no enmascare el cambio de métrica."""
    return StockItem(
        sku=sku,
        almacen=almacen,
        stock=disponible + 1000,
        predespacho=predespacho,
        disponible=disponible,
        descripcion=descripcion,
        um="UND",
    )


def _prev(items):
    return {
        (i.sku, i.almacen): {
            "stock": i.stock,
            "predespacho": i.predespacho,
            "disponible": i.disponible,
        }
        for i in items
    }


def _settings_salida() -> SimpleNamespace:
    """Settings con umbrales custom de salida no explicada (121_abs=5 => dispara
    fácilmente; 40_abs=9999 => no dispara). Usado para validar la inyección vía
    ejecutar_check."""
    return SimpleNamespace(
        umbral_salida_121_abs=5,
        umbral_salida_121_pct=0.0,
        umbral_salida_40_abs=9999,
        umbral_salida_40_pct=0.0,
        dedupe_ventana_segundos=0,
    )


def _settings_sin_campos_salida() -> SimpleNamespace:
    """Settings SimpleNamespace SIN los 4 campos nuevos (deben aplicar defaults)."""
    return SimpleNamespace(
        dedupe_ventana_segundos=0,
    )


def _salidas(alertas):
    return [a for a in alertas if a.alert_type == "SALIDA_NO_EXPLICADA"]


# ── Q-042: SALIDA_NO_EXPLICADA ───────────────────────────────────────────

def test_salida_121_cae_sin_suba_ves_dispara_mapeo_exacto(tmp_path):
    """121 cae 200→100 sin suba VES => res_int=100, dispara con mapeo exacto."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 50, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "PROD 1"},
        ("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
    }

    alertas = detectar(db, stock_actual, prev)
    salidas = _salidas(alertas)
    assert len(salidas) == 1
    s = salidas[0]
    assert s.sku == "SKU1"
    assert s.almacen_origen == "121"
    assert s.almacen_destino == ""
    # delta_stock_origen = magnitud POSITIVA de la caída (consistente con transferencias)
    assert s.delta_stock_origen == 100
    assert s.delta_stock_destino == 0
    assert s.stock_actual == 100
    assert s.umbral_usado == 30.0
    assert s.predespacho_valor == 0  # 121 no tiene predespacho válido


def test_salida_121_cae_con_suba_ves_equivalente_no_dispara(tmp_path):
    """121 cae 100 y VES sube 100 => res_int=0 => no dispara."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 50, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1150, "disponible": 150, "predespacho": 0},  # suba 100
    }

    alertas = detectar(db, stock_actual, prev)
    assert _salidas(alertas) == []


def test_salida_suba_ves_parcial_reduce_residual(tmp_path):
    """121 cae 100, VES sube 40 => res_int=60. abs=30, pct*ref=30 => dispara (60>=30).
    Con VES sube 80 => res_int=20 => no dispara (20<30)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 50, 0)]
    db.guardar_baseline(baseline, ahora)

    # VES sube 40 => res_int = 100-40 = 60 => dispara.
    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1090, "disponible": 90, "predespacho": 0},  # suba 40
    }
    alertas = detectar(db, stock_actual, prev)
    assert len(_salidas(alertas)) == 1
    assert _salidas(alertas)[0].delta_stock_origen == 60

    # VES sube 80 => res_int = 100-80 = 20 => no dispara.
    stock_actual[("SKU1", "VES")]["disponible"] = 130  # suba 80
    alertas = detectar(db, stock_actual, prev)
    assert _salidas(alertas) == []


def test_salida_40_dispara_y_no_dispara(tmp_path):
    """40 cae 200→50 sin suba VES => res_int=150, abs=100, pct*ref=30 => dispara.
    40 cae 200→120 (caída 80) con suba VES 30 => res_int = 80-30 = 50 < abs 100 => no dispara."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 200, 0), _item("SKU1", "VES", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "40"): {"stock": 1050, "disponible": 50, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1100, "disponible": 100, "predespacho": 0},
    }
    alertas = detectar(db, stock_actual, prev)
    salidas = _salidas(alertas)
    assert len(salidas) == 1
    assert salidas[0].almacen_origen == "40"
    assert salidas[0].delta_stock_origen == 150
    assert salidas[0].umbral_usado == 100.0

    # 40 cae poco y VES sube => residual negativo => no dispara.
    stock_actual[("SKU1", "40")]["disponible"] = 120  # caída 80
    stock_actual[("SKU1", "VES")]["disponible"] = 130  # suba 30
    alertas = detectar(db, stock_actual, prev)
    assert _salidas(alertas) == []


def test_salida_pct_exige_mas_que_abs_cuando_ref_grande(tmp_path):
    """ref grande (121=1000): pct*ref=150 > abs=30, caída 100 no dispara por pct."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 1000, 0), _item("SKU1", "VES", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1900, "disponible": 900, "predespacho": 0},  # caída 100
        ("SKU1", "VES"): {"stock": 1100, "disponible": 100, "predespacho": 0},
    }
    alertas = detectar(db, stock_actual, prev)
    # res_int=100, abs=30 OK, pero pct*ref=0.15*1000=150, 100<150 => no dispara.
    assert _salidas(alertas) == []


def test_salida_sku_nuevo_en_prev_no_dispara(tmp_path):
    """SKU nuevo en A (no estaba en prev) => se salta, no dispara."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 50, 0)]
    db.guardar_baseline(baseline, ahora)

    # prev SIN el SKU en 121 (nuevo en prev => prev=0, pero guarda de SKU nuevo salta).
    prev = {("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0}}
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 50, "predespacho": 0},  # caída vs base 200
        ("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
    }

    alertas = detectar(db, stock_actual, prev)
    assert _salidas(alertas) == []


def test_salida_transito_aves_consumido_res_40_dispara_falso_positivo(tmp_path):
    """Tránsito A→VES consumido: 121 cae 40 y VES cae 40 => res_int = 40-0 = 40.
    Documenta el falso positivo aceptado: con abs=30 dispara."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1160, "disponible": 160, "predespacho": 0},  # caída 40
        ("SKU1", "VES"): {"stock": 1060, "disponible": 60, "predespacho": 0},   # VES cae 40 (consumido)
    }
    alertas = detectar(db, stock_actual, prev)
    salidas = _salidas(alertas)
    assert len(salidas) == 1
    assert salidas[0].delta_stock_origen == 40  # res_int = 40 (falso positivo aceptado)


def test_salida_ves_como_almacen_no_se_evalua_y_129_tampoco(tmp_path):
    """Caída de VES sola no genera SALIDA_NO_EXPLICADA; 129 no es A."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "VES", 200, 0), _item("SKU1", "129", 200, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "VES"): {"stock": 1100, "disponible": 100, "predespacho": 0},  # VES cae 100
        ("SKU1", "129"): {"stock": 1100, "disponible": 100, "predespacho": 0},  # 129 cae 100
    }
    alertas = detectar(db, stock_actual, prev)
    # Ni VES ni 129 son A => no hay SALIDA_NO_EXPLICADA.
    assert _salidas(alertas) == []


def test_salida_dedupe_ventana_bloquea_segunda_y_ventana_cero_repite(tmp_path):
    """Dedupe: ventana>0 bloquea 2da ejecución; ventana 0 permite repetir."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 50, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
    }

    a1 = detectar(db, stock_actual, prev, dedupe_ventana_segundos=3600)
    assert len(_salidas(a1)) == 1

    a2 = detectar(db, stock_actual, prev, dedupe_ventana_segundos=3600)
    assert _salidas(a2) == []  # bloqueada por dedupe

    a3 = detectar(db, stock_actual, prev, dedupe_ventana_segundos=0)
    assert len(_salidas(a3)) == 1  # ventana 0 => permite repetir


def test_salida_persistencia_sin_caida_nueva_no_realerta(tmp_path):
    """Sin caída nueva no re-alerta; nuevo movimiento significativo sí."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 50, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
    }

    a1 = detectar(db, stock_actual, prev)
    assert len(_salidas(a1)) == 1

    # Segunda ronda: persiste => no re-alerta.
    prev2 = dict(stock_actual)
    a2 = detectar(db, stock_actual, prev2)
    assert _salidas(a2) == []

    # Nuevo movimiento significativo (caída adicional 60 => 100→40) sí re-alerta por intervalo.
    stock_actual2 = {
        ("SKU1", "121"): {"stock": 1040, "disponible": 40, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
    }
    a3 = detectar(db, stock_actual2, prev2)
    salidas3 = _salidas(a3)
    assert len(salidas3) == 1
    assert salidas3[0].delta_stock_origen == 60  # caída 100->40


def test_salida_detectar_umbrales_vacio_desactiva_none_defaults(tmp_path):
    """detectar con umbrales_salida_no_explicada={} desactiva; None => defaults."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 50, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
    }

    # None => defaults => dispara.
    a_none = detectar(db, stock_actual, prev, umbrales_salida_no_explicada=None)
    assert len(_salidas(a_none)) == 1

    # {} => desactivado => no dispara.
    a_vacio = detectar(db, stock_actual, prev, umbrales_salida_no_explicada={})
    assert _salidas(a_vacio) == []


def test_salida_detectar_umbrales_custom_inyectados(tmp_path):
    """umbrales_salida_no_explicada custom inyectados en detectar: 121 dispara
    (abs=5) y 40 no (abs=9999), validando la inyección del dict."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "121", 200, 0),
        _item("SKU1", "VES", 50, 0),
        _item("SKU2", "40", 200, 0),
        _item("SKU2", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0},  # caída 100
        ("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
        ("SKU2", "40"): {"stock": 1100, "disponible": 100, "predespacho": 0},   # caída 100
        ("SKU2", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
    }

    umbrales = {"121": (5, 0.0), "40": (9999, 0.0)}
    alertas = detectar(db, stock_actual, prev, umbrales_salida_no_explicada=umbrales)
    salidas = _salidas(alertas)
    assert len(salidas) == 1
    assert salidas[0].sku == "SKU1"
    assert salidas[0].almacen_origen == "121"
    assert salidas[0].umbral_usado == 5.0


def test_salida_ejecutar_check_settings_y_simple_namespace_defaults(tmp_path):
    """ejecutar_check con Settings (custom) y con SimpleNamespace sin campos nuevos (defaults)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "121", 200, 0), _item("SKU1", "VES", 50, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1050, "disponible": 50, "predespacho": 0},
    }

    # Con Settings custom: 121_abs=5 => dispara; 40_abs=9999 no aplica (no hay 40).
    settings = _settings_salida()
    a1 = ejecutar_check(db, stock_actual, prev, settings)
    assert len(_salidas(a1)) == 1
    assert _salidas(a1)[0].umbral_usado == 5.0

    # Con SimpleNamespace sin los 4 campos => defaults aplicados por getattr (30/100).
    settings2 = _settings_sin_campos_salida()
    a2 = ejecutar_check(db, stock_actual, prev, settings2)
    assert len(_salidas(a2)) == 1
    assert _salidas(a2)[0].umbral_usado == 30.0


def test_salida_no_toastificado(tmp_path):
    """SALIDA_NO_EXPLICADA no está en TIPOS_TOAST ni en PRIORIDAD."""
    assert "SALIDA_NO_EXPLICADA" not in notifier.TIPOS_TOAST
    assert "SALIDA_NO_EXPLICADA" not in notifier.PRIORIDAD


def test_salida_regresion_otros_tipos_conservados(tmp_path):
    """Regresión: transferencias/ingresos/predespacho conservan tipos y campos."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "121", 200, 0),
        _item("SKU1", "VES", 50, 0),
        _item("SKU2", "40", 100, 0),
        _item("SKU2", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        # Transferencia 121→VES (caída 100, suba 100, ratio 1.0).
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "T"},
        ("SKU1", "VES"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "T"},
        # Ingreso APT en 40 (suba 150).
        ("SKU2", "40"): {"stock": 1250, "disponible": 250, "predespacho": 0, "descripcion": "I"},
        ("SKU2", "VES"): {"stock": 1100, "disponible": 100, "predespacho": 0},
    }

    alertas = detectar(db, stock_actual, prev)
    transfer = [a for a in alertas if a.alert_type == "TRANSFERENCIA_INSPECCION_VES"]
    ingreso = [a for a in alertas if a.alert_type == "INGRESO_APT"]
    assert len(transfer) == 1
    assert transfer[0].sku == "SKU1"
    assert transfer[0].almacen_origen == "121"
    assert transfer[0].almacen_destino == "VES"
    assert len(ingreso) == 1
    assert ingreso[0].sku == "SKU2"
    assert ingreso[0].almacen_destino == "40"
    # SALIDA_NO_EXPLICADA para SKU1: 121 cae 100, VES sube 100 => res=0 => no dispara.
    assert _salidas(alertas) == []
