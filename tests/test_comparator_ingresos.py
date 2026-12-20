"""Tests del comparator: señales de ingreso (INGRESO_APT, INGRESO_VES_EXTERNO)
y ENVIO_VES_121, sin red, sin Tk."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from src.database import Database
from src.models import StockItem, Alert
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
            "stock": i.stock, "predespacho": i.predespacho,
            "disponible": i.disponible,
        }
        for i in items
    }


def _settings_simple() -> SimpleNamespace:
    """Settings mínimos (SimpleNamespace) para ejecutar_check."""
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


# ── INGRESO_APT ─────────────────────────────────────────────────────────

def test_ingreso_apt_dispara_por_intervalo(tmp_path):
    """INGRESO_APT: curr40 sube vs prev40 superando abs y pct de la base 40."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "40"): {"stock": 1250, "disponible": 250, "predespacho": 0, "descripcion": "PROD 1"},
    }

    alertas = detectar(db, stock_actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_APT"]
    assert len(ingresos) == 1
    assert ingresos[0].sku == "SKU1"
    assert ingresos[0].almacen_origen == ""
    assert ingresos[0].almacen_destino == "40"
    assert ingresos[0].delta_stock_origen == 0
    assert ingresos[0].delta_stock_destino == 150  # delta_int (250-100)
    assert ingresos[0].stock_actual == 250
    assert ingresos[0].umbral_usado == 100.0


def test_ingreso_apt_solo_pct_no_dispara(tmp_path):
    """Solo pct superado (delta entre abs y pct*ref) => no dispara."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "40"): {"stock": 1125, "disponible": 125, "predespacho": 0},  # delta=25 >= abs 100? NO
    }

    alertas = detectar(db, stock_actual, prev)
    assert [a for a in alertas if a.alert_type == "INGRESO_APT"] == []


def test_ingreso_apt_solo_abs_no_dispara(tmp_path):
    """Solo abs superado (delta >= abs pero < pct*ref con ref>0) => no dispara."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 1000, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "40"): {"stock": 2100, "disponible": 1100, "predespacho": 0},  # delta=100 >= abs 100; pct*ref=200, 100<200
    }

    alertas = detectar(db, stock_actual, prev)
    assert [a for a in alertas if a.alert_type == "INGRESO_APT"] == []


def test_ingreso_apt_sku_nuevo_en_prev_cero_dispara(tmp_path):
    """SKU nuevo en prev (prev=0) vs base con stock => dispara por acumulado."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = {("SKU1", "40"): {"stock": 1000, "disponible": 0, "predespacho": 0}}  # sin prev para este SKU → se trata como 0
    stock_actual = {
        ("SKU1", "40"): {"stock": 1250, "disponible": 250, "predespacho": 0, "descripcion": "PROD 1"},
    }

    alertas = detectar(db, stock_actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_APT"]
    assert len(ingresos) == 1
    # prev vacío → trata como 0 → dispara por intervalo (delta_int = 250-0 = 250).
    assert ingresos[0].delta_stock_destino == 250


def test_ingreso_apt_ref_cero_dispara(tmp_path):
    """ref_int=0 y ref_cum=0: dispara si delta > 0 y >= abs."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 0, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)  # prev40=0, base40=0
    stock_actual = {
        ("SKU1", "40"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "PROD 1"},
    }

    alertas = detectar(db, stock_actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_APT"]
    assert len(ingresos) == 1


def test_ingreso_apt_persistente_no_realerta(tmp_path):
    """Movimiento persistente (sig_cum_previo verdadero) => no re-alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)  # 40=100
    stock_actual = {
        ("SKU1", "40"): {"stock": 1250, "disponible": 250, "predespacho": 0, "descripcion": "PROD 1"},
    }

    a1 = detectar(db, stock_actual, prev)
    assert len([a for a in a1 if a.alert_type == "INGRESO_APT"]) == 1

    # Segunda ronda: prev = estado actual (persistente) → sin re-alerta.
    prev2 = dict(stock_actual)
    a2 = detectar(db, stock_actual, prev2)
    assert [a for a in a2 if a.alert_type == "INGRESO_APT"] == []


def test_ingreso_apt_nuevo_sobre_acumulado_sí_alerta(tmp_path):
    """Nuevo ingreso encima de uno persistente sí re-alerta (sig_int)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev_items = [_item("SKU1", "40", 250, 0)]
    prev = _prev(prev_items)
    stock_actual = {
        ("SKU1", "40"): {"stock": 1400, "disponible": 400, "predespacho": 0, "descripcion": "PROD 1"},
    }

    alertas = detectar(db, stock_actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_APT"]
    assert len(ingresos) == 1  # delta_int = 150 >= abs


def test_ingreso_apt_siembra_prev_vacio_devuelve_vacio(tmp_path):
    """stock_previo vacío/None => detectar devuelve [] (siembra)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_baseline([_item("SKU1", "40", 100, 0)], ahora)

    stock_actual = {
        ("SKU1", "40"): {"stock": 1250, "disponible": 250, "predespacho": 0},
    }

    assert detectar(db, stock_actual, None) == []
    assert detectar(db, stock_actual, {}) == []


def test_ingreso_apt_dedupe_ventana_activa(tmp_path, monkeypatch):
    """Con dedupe_ventana_segundos>0, segunda alerta igual dentro de ventana se salta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "40"): {"stock": 1250, "disponible": 250, "predespacho": 0, "descripcion": "PROD 1"},
    }

    # Primera detección: inserta la alerta.
    a1 = detectar(db, stock_actual, prev, dedupe_ventana_segundos=3600)
    assert len([a for a in a1 if a.alert_type == "INGRESO_APT"]) == 1

    # Segunda detección misma clave ("INGRESO_APT", sku, "", "40") dentro de ventana.
    a2 = detectar(db, stock_actual, prev, dedupe_ventana_segundos=3600)
    assert [a for a in a2 if a.alert_type == "INGRESO_APT"] == []


# ── INGRESO_VES_EXTERNO ─────────────────────────────────────────────────

def test_ingreso_ves_externo_100_explicado_por_caida_40_no_alerta(tmp_path):
    """VES sube 100 pero 40 cae 100 => residual 0 => no alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "40", 200, 0),
        _item("SKU1", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)  # 40=200, VES=100
    stock_actual = {
        ("SKU1", "40"): {"stock": 1100, "disponible": 100, "predespacho": 0},  # Δ40 = -100
        ("SKU1", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "PROD 1"},  # ΔVES = +100
    }

    alertas = detectar(db, stock_actual, prev)
    assert [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"] == []


def test_ingreso_ves_externo_residual_parcial_alerta(tmp_path):
    """VES sube 100, 40 cae 40 => residual 60... pero abs=150 => no dispara.
    Con VES sube 200 y 40 cae 40 => residual 160 >= 150 => alerta delta=160."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "40", 200, 0),
        _item("SKU1", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)  # 40=200, VES=100
    stock_actual = {
        ("SKU1", "40"): {"stock": 1160, "disponible": 160, "predespacho": 0},  # Δ40 = -40
        ("SKU1", "VES"): {"stock": 1300, "disponible": 300, "predespacho": 0, "descripcion": "PROD 1"},  # ΔVES = +200
    }

    alertas = detectar(db, stock_actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"]
    assert len(ingresos) == 1
    assert ingresos[0].sku == "SKU1"
    assert ingresos[0].almacen_destino == "VES"
    # res_int = 200 - max(0,-(-40)) - 0 = 200 - 40 = 160
    assert ingresos[0].delta_stock_destino == 160
    assert ingresos[0].stock_actual == 300
    assert ingresos[0].umbral_usado == 150.0


def test_ingreso_ves_externo_explicado_por_caida_121_no_alerta(tmp_path):
    """VES sube porque 121 cae (merma interna a inspección) => residual 0 => no alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "121", 200, 0),
        _item("SKU1", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)  # 121=200, VES=100
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0},  # Δ121 = -100
        ("SKU1", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "PROD 1"},  # ΔVES = +100
    }

    alertas = detectar(db, stock_actual, prev)
    assert [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"] == []


def test_ingreso_ves_externo_caida_simultanea_40_y_121(tmp_path):
    """Caída simultánea 40 y 121 explica el ingreso de VES => no alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "40", 100, 0),
        _item("SKU1", "121", 100, 0),
        _item("SKU1", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "40"): {"stock": 1050, "disponible": 50, "predespacho": 0},   # Δ40 = -50
        ("SKU1", "121"): {"stock": 1050, "disponible": 50, "predespacho": 0},  # Δ121 = -50
        ("SKU1", "VES"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "PROD 1"},  # ΔVES = +100
    }

    alertas = detectar(db, stock_actual, prev)
    assert [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"] == []


def test_ingreso_ves_externo_ves_baja_no_dispara(tmp_path):
    """VES baja (ventas) => no dispara (delta <= 0)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "VES", 200, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "VES"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "PROD 1"},
    }

    alertas = detectar(db, stock_actual, prev)
    assert [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"] == []


def test_ingreso_ves_externo_res_cum(tmp_path):
    """res_cum (contra baseline) NO dispara aunque el intervalo no supere."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "40", 200, 0),
        _item("SKU1", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    # prev: 40 ya bajó 40 (merma ya acumulada vs base), VES igual.
    prev_items = [
        _item("SKU1", "40", 160, 0),
        _item("SKU1", "VES", 100, 0),
    ]
    prev = _prev(prev_items)
    # curr: VES sube 140 (ΔVES=+140 vs prev), 40 igual que prev (Δ40=0).
    # res_int = 140 < 150 (no dispara por intervalo).
    # res_cum = (240-100) - max(0,-(160-200)) = 140 - 40 = 100 < 150 (no dispara por acumulado).
    stock_actual = {
        ("SKU1", "40"): {"stock": 1160, "disponible": 160, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1240, "disponible": 240, "predespacho": 0, "descripcion": "PROD 1"},
    }

    alertas = detectar(db, stock_actual, prev)
    # res_int = 60 - 0 - 0 = 60 < 150 no dispara; res_cum=100 <150 no dispara.
    assert [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"] == []


def test_ingreso_apt_dispara_cum_only(tmp_path):
    """INGRESO_APT: delta_int < umbral pero delta_cum ≥ umbral => dispara solo por acumulado.

    base40=100, prev40=180, curr40=220 → delta_int=40 (<100), delta_cum=120 (≥100),
    delta_cum_prev=80 (<100) => alerta INGRESO_APT con delta_stock_destino=120.
    """
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "40", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev_items = [_item("SKU1", "40", 180, 0)]
    prev = _prev(prev_items)
    stock_actual = {("SKU1", "40"): {"stock": 1220, "disponible": 220, "predespacho": 0}}

    alertas = detectar(db, stock_actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_APT"]
    assert len(ingresos) == 1
    alerta = ingresos[0]
    assert alerta.alert_type == "INGRESO_APT"
    assert alerta.sku == "SKU1"
    assert alerta.descripcion == ""
    assert alerta.almacen_origen == ""
    assert alerta.almacen_destino == "40"
    assert alerta.delta_stock_origen == 0
    assert alerta.delta_stock_destino == 120
    assert alerta.predespacho_valor == 0
    assert alerta.stock_actual == 220
    assert alerta.umbral_usado == float(100)


def test_ingreso_ves_externo_dispara_cum_only(tmp_path):
    """INGRESO_VES_EXTERNO: res_int < umbral y res_cum ≥ umbral con res_cum_prev < umbral
    => alerta INGRESO_VES_EXTERNO con delta_stock_destino=res_cum.

    Se construye stock/base/prev de VES/40/121 de modo que:
      - res_int < umbral (no dispara por intervalo)
      - res_cum ≥ umbral (dispara por acumulado)
      - res_cum_prev < umbral (la condición de "prev no explica" no se cumple)
    """
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()

    # Configuración: umbral 150 para VES externo
    # Queremos: res_int < 150, res_cum >= 150, res_cum_prev < 150
    # Usando _residual_ves(curr_ves, prev_ves, base_ves, curr_40, prev_40, base_40, curr_121, prev_121, base_121):
    #   res_int = ΔVES - max(0, -Δ40) - max(0, -Δ121)
    #   res_cum = cumVES - max(0, -cum40) - max(0, -cum121)
    #   res_cum_prev = (prevVES-baseVES) - max(0, -(prev40-base40)) - max(0, -(prev121-base121))

    # Diseño:
    # - 40: base=100, prev=120, curr=130 → Δ40=10 (no caída), cum40=30
    # - 121: base=50, prev=60, curr=70 → Δ121=10 (no caída), cum121=20
    # - VES: base=200, prev=250, curr=400 → ΔVES=150, cumVES=200
    #   res_int = 150 - max(0,-10) - max(0,-10) = 150 - 0 - 0 = 150 (no < 150, queda justo)
    # Ajustamos VES: prev=260, curr=400 → ΔVES=140
    #   res_int = 140 - 0 - 0 = 140 < 150 ✓
    #   cum_ves = 400-200 = 200, cum_40 = 130-100 = 30, cum_121 = 70-50 = 20
    #   res_cum = 200 - max(0,-30) - max(0,-20) = 200 - 0 - 0 = 200 ≥ 150 ✓
    #   prev_cum_ves = 260-200 = 60, prev_cum_40 = 120-100 = 20, prev_cum_121 = 60-50 = 10
    #   res_cum_prev = 60 - max(0,-20) - max(0,-10) = 60 - 0 - 0 = 60 < 150 ✓

    baseline = [
        _item("SKU1", "40", 100, 0),
        _item("SKU1", "VES", 200, 0),
        _item("SKU1", "121", 50, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev_items = [
        _item("SKU1", "40", 120, 0),
        _item("SKU1", "VES", 260, 0),
        _item("SKU1", "121", 60, 0),
    ]
    prev = _prev(prev_items)
    stock_actual = {
        ("SKU1", "40"): {"stock": 1130, "disponible": 130, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1400, "disponible": 400, "predespacho": 0, "descripcion": "PROD 1"},
        ("SKU1", "121"): {"stock": 1070, "disponible": 70, "predespacho": 0},
    }

    alertas = detectar(db, stock_actual, prev)
    ingresos = [a for a in alertas if a.alert_type == "INGRESO_VES_EXTERNO"]
    assert len(ingresos) == 1
    alerta = ingresos[0]
    assert alerta.alert_type == "INGRESO_VES_EXTERNO"
    assert alerta.sku == "SKU1"
    assert alerta.descripcion == "PROD 1"
    assert alerta.almacen_origen == ""
    assert alerta.almacen_destino == "VES"
    assert alerta.delta_stock_origen == 0
    assert alerta.delta_stock_destino == 200
    assert alerta.predespacho_valor == 0
    assert alerta.stock_actual == 400
    assert alerta.umbral_usado == float(150)


def test_ingreso_ves_externo_reversion_no_realerta(tmp_path):
    """Reversión (VES vuelve al nivel previo) => no re-alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "40", 200, 0),
        _item("SKU1", "VES", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "40"): {"stock": 1100, "disponible": 100, "predespacho": 0},
        ("SKU1", "VES"): {"stock": 1350, "disponible": 350, "predespacho": 0, "descripcion": "PROD 1"},  # ΔVES=250, caída40=100 → res_int=150
    }

    a1 = detectar(db, stock_actual, prev)
    assert len([a for a in a1 if a.alert_type == "INGRESO_VES_EXTERNO"]) == 1

    # Prev = estado actual (persistente) => no re-alerta.
    prev2 = dict(stock_actual)
    a2 = detectar(db, stock_actual, prev2)
    assert [a for a in a2 if a.alert_type == "INGRESO_VES_EXTERNO"] == []


def test_ingreso_ves_externo_dedupe_ventana_activa(tmp_path):
    """Dedupe para INGRESO_VES_EXTERNO con clave ("", "VES")."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [_item("SKU1", "VES", 100, 0)]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)
    stock_actual = {
        ("SKU1", "VES"): {"stock": 1300, "disponible": 300, "predespacho": 0, "descripcion": "PROD 1"},
    }

    a1 = detectar(db, stock_actual, prev, dedupe_ventana_segundos=3600)
    assert len([a for a in a1 if a.alert_type == "INGRESO_VES_EXTERNO"]) == 1

    a2 = detectar(db, stock_actual, prev, dedupe_ventana_segundos=3600)
    assert [a for a in a2 if a.alert_type == "INGRESO_VES_EXTERNO"] == []


# ── ENVIO_VES_121 ───────────────────────────────────────────────────────

def test_envio_ves_121_via_ejecutar_check(tmp_path):
    """ENVIO_VES_121: origen VES -> destino 121, alerta con origen VES destino 121."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline = [
        _item("SKU1", "VES", 200, 0),
        _item("SKU1", "121", 100, 0),
    ]
    db.guardar_baseline(baseline, ahora)

    prev = _prev(baseline)  # VES=200, 121=100
    stock_actual = {
        ("SKU1", "VES"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "PROD 1"},  # ΔVES=-100 (salida)
        ("SKU1", "121"): {"stock": 1200, "disponible": 200, "predespacho": 0, "descripcion": "PROD 1"},  # Δ121=+100 (entrada), ratio=1.0
    }

    settings = _settings_simple()
    alertas = ejecutar_check(db, stock_actual, prev, settings)
    envio = [a for a in alertas if a.alert_type == "ENVIO_VES_121"]
    assert len(envio) == 1
    assert envio[0].sku == "SKU1"
    assert envio[0].almacen_origen == "VES"
    assert envio[0].almacen_destino == "121"


def test_envio_ves_121_no_toastificado_por_notificar_lote(tmp_path, monkeypatch):
    """ENVIO_VES_121: notificar_lote no lo toastifica (0 toasts, 0 sonido)."""
    from src.services import notifier

    notif_log = []
    monkeypatch.setattr(
        notifier, "_intentar_plyer", lambda titulo, mensaje: notif_log.append(mensaje) or True
    )
    sonido_calls = []
    monkeypatch.setattr(notifier, "_reproducir_sonido", lambda: sonido_calls.append(1))

    from src.models import Alert

    ruta_log = tmp_path / "notificaciones.log"
    import src.rutas as rutas_mod
    monkeypatch.setattr(rutas_mod, "RUTA_NOTIFICACIONES", ruta_log)

    settings = SimpleNamespace(max_toasts_por_ciclo=5, notificar_predespacho_alto=False)

    alertas = [
        Alert(
            timestamp=datetime.now(),
            alert_type="ENVIO_VES_121",
            sku="SKU1",
            descripcion="desc",
            almacen_origen="VES",
            almacen_destino="121",
            delta_stock_origen=100,
            delta_stock_destino=100,
            predespacho_valor=0,
            stock_actual=100,
            umbral_usado=30.0,
        ),
        Alert(
            timestamp=datetime.now(),
            alert_type="INGRESO_APT",
            sku="SKU2",
            descripcion="desc",
            almacen_origen="",
            almacen_destino="40",
            delta_stock_origen=0,
            delta_stock_destino=150,
            predespacho_valor=0,
            stock_actual=250,
            umbral_usado=100.0,
        ),
    ]

    resumen = notifier.notificar_lote(alertas, settings)

    assert resumen["total"] == 2
    # Solo el ingreso APT se toastea (ENVIO_VES_121 no es toastable).
    assert resumen["toasts"] == 1
    assert resumen["resumen"] is False
    assert len(sonido_calls) == 1  # sonido por el ingreso APT (dentro del cap)
    lineas = ruta_log.read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 2  # las 2 se loguean
