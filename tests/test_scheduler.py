"""Tests del scheduler: siembra, detección, reinicio, reset de baseline, stop_event, callback.

Usa temp DB + monkeypatch de ERPClient.descargar_ambas y notificar_lote.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.database import Database
from src.models import StockItem
from src.scheduler import Scheduler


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


def _erp_dict_sin_disponible() -> dict:
    """Dict mutable con disponible != stock (para no enmascarar el cambio)."""
    return {
        "121": {
            "SKU1": {
                "stock": 500,
                "predespacho": 0,
                "disponible": 200,
                "descripcion": "SKU1 desc",
            }
        },
        "VES": {
            "SKU1": {
                "stock": 500,
                "predespacho": 0,
                "disponible": 100,
                "descripcion": "SKU1 VES desc",
            }
        },
    }


def _erp_dict_cambio() -> dict:
    """Segundo check: disponible 121=100, VES=200 (movimiento: transferencia)."""
    return {
        "121": {
            "SKU1": {
                "stock": 400,
                "predespacho": 0,
                "disponible": 100,
                "descripcion": "SKU1 desc",
            }
        },
        "VES": {
            "SKU1": {
                "stock": 600,
                "predespacho": 0,
                "disponible": 200,
                "descripcion": "SKU1 VES desc",
            }
        },
    }


def _erp_dict_sin_cambios() -> dict:
    """Tercer check: mismo estado que el segundo (sin cambios)."""
    return _erp_dict_cambio()


def test_primer_check_siembra_0_alertas_baseline_snapshot(tmp_path, monkeypatch):
    """Primer check siembra baseline + snapshot, 0 alertas, callback sembrado=True."""
    db = _crear_db_tmp(tmp_path)
    erp_dict = _erp_dict_sin_disponible()
    monkeypatch.setattr("src.scheduler.ERPClient.descargar_ambas", lambda self: erp_dict)

    llamadas = []
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: llamadas.append(alertas) or {"total": 0, "toasts": 0, "resumen": False},
    )

    callback_recibido = []
    from src.config import Settings

    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    sched.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )

    sched._check()

    # Siembra: 0 alertas
    assert callback_recibido == [([], True, {})]
    assert len(db.obtener_ultimo_snapshot()) == 2  # 121 + VES
    baselines = db.cargar_baselines()
    assert baselines[("SKU1", "121")]["stock"] == 500
    assert baselines[("SKU1", "VES")]["stock"] == 500
    assert baselines[("SKU1", "121")]["disponible"] == 200
    assert baselines[("SKU1", "VES")]["disponible"] == 100


def test_segundo_check_con_movimiento_1_alerta(tmp_path, monkeypatch):
    """Segundo check con movimiento (121=100, VES=200) => 1 alerta de transferencia."""
    db = _crear_db_tmp(tmp_path)
    erp_dict = _erp_dict_sin_disponible()
    monkeypatch.setattr("src.scheduler.ERPClient.descargar_ambas", lambda self: erp_dict)

    llamadas = []
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: llamadas.append(alertas)
        or {"total": len(alertas), "toasts": 0, "resumen": False},
    )

    callback_recibido = []
    from src.config import Settings

    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    sched.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )

    # Check 1: siembra
    sched._check()
    assert callback_recibido == [([], True, {})]

    # Check 2: movimiento
    erp_dict.clear()
    erp_dict.update(_erp_dict_cambio())
    sched._check()

    alertas_check2 = [c for c in callback_recibido if not c[1]][-1]
    assert alertas_check2[1] is False  # no sembrado
    assert len(alertas_check2[0]) == 1  # 1 alerta
    assert alertas_check2[0][0].alert_type == "TRANSFERENCIA_INSPECCION_VES"
    assert alertas_check2[0][0].sku == "SKU1"


def test_tercer_check_sin_cambios_0_nuevas(tmp_path, monkeypatch):
    """Tercer check sin cambios => 0 nuevas alertas."""
    db = _crear_db_tmp(tmp_path)
    erp_dict = _erp_dict_sin_disponible()
    monkeypatch.setattr("src.scheduler.ERPClient.descargar_ambas", lambda self: erp_dict)

    llamadas = []
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: llamadas.append(alertas)
        or {"total": len(alertas), "toasts": 0, "resumen": False},
    )

    callback_recibido = []
    from src.config import Settings

    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    sched.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )

    sched._check()  # siembra
    erp_dict.clear()
    erp_dict.update(_erp_dict_cambio())
    sched._check()  # movimiento
    erp_dict.clear()
    erp_dict.update(_erp_dict_sin_cambios())
    sched._check()  # sin cambios

    checks_no_sembrado = [c for c in callback_recibido if not c[1]]
    # check 2: 1 alerta, check 3: 0 alertas
    assert len(checks_no_sembrado) == 2
    assert len(checks_no_sembrado[0][0]) == 1
    assert len(checks_no_sembrado[1][0]) == 0


def test_reinicio_no_re_siembra_misma_db(tmp_path, monkeypatch):
    """Nuevo Scheduler, misma DB: NO re-siembre (baseline 121 sigue 200, no 100)."""
    db = _crear_db_tmp(tmp_path)
    erp_dict = _erp_dict_sin_disponible()
    monkeypatch.setattr("src.scheduler.ERPClient.descargar_ambas", lambda self: erp_dict)

    llamadas = []
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: llamadas.append(alertas)
        or {"total": len(alertas), "toasts": 0, "resumen": False},
    )

    callback_recibido = []
    from src.config import Settings

    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched1 = Scheduler(settings, db)
    sched1.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )
    sched1._check()  # siembra: baseline 121=200

    # Nuevo scheduler sobre la misma DB: no debe re-siembre
    sched2 = Scheduler(settings, db)
    sched2.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )
    callback_recibido.clear()
    erp_dict.clear()
    erp_dict.update(_erp_dict_cambio())
    sched2._check()  # detecta movimiento contra baseline 121=200

    checks = [c for c in callback_recibido if not c[1]]
    assert len(checks) == 1  # detectó, no sembró
    assert len(checks[0][0]) == 1  # 1 alerta de transferencia

    # Baseline se mantiene: 121 sigue en 200
    baselines = db.cargar_baselines()
    assert baselines[("SKU1", "121")]["stock"] == 500
    assert baselines[("SKU1", "121")]["disponible"] == 200


def test_reset_baseline_re_siembra_y_0_alertas(tmp_path, monkeypatch):
    """solicitar_reset_baseline() + _check re-siembra y devuelve 0 alertas."""
    db = _crear_db_tmp(tmp_path)
    erp_dict = _erp_dict_sin_disponible()
    monkeypatch.setattr("src.scheduler.ERPClient.descargar_ambas", lambda self: erp_dict)

    llamadas = []
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: llamadas.append(alertas)
        or {"total": len(alertas), "toasts": 0, "resumen": False},
    )

    callback_recibido = []
    from src.config import Settings

    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    sched.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )

    sched._check()  # siembra inicial
    # Cambia el ERP a valores distintos
    erp_dict.clear()
    erp_dict.update(_erp_dict_cambio())
    sched._check()  # detecta transferencia
    assert len([c for c in callback_recibido if not c[1]][-1][0]) == 1

    # Reset de baseline + check: re-siembra, 0 alertas
    sched.solicitar_reset_baseline()
    callback_recibido.clear()
    sched._check()
    assert callback_recibido == [([], True, {})]
    baselines = db.cargar_baselines()
    assert baselines[("SKU1", "121")]["stock"] == 400  # nuevo baseline
    assert baselines[("SKU1", "121")]["disponible"] == 100


def test_stop_event_set_antes_de_check_no_escribe_snapshot(tmp_path, monkeypatch):
    """_stop_event.set() antes de _check: no escribe snapshot, retorna temprano."""
    db = _crear_db_tmp(tmp_path)
    erp_dict = _erp_dict_sin_disponible()
    monkeypatch.setattr("src.scheduler.ERPClient.descargar_ambas", lambda self: erp_dict)

    llamadas = []
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: llamadas.append(alertas)
        or {"total": len(alertas), "toasts": 0, "resumen": False},
    )

    callback_recibido = []
    from src.config import Settings

    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    sched.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )

    sched._stop_event.set()
    sched._check()

    # No escribió nada: sin snapshot, sin callback
    assert callback_recibido == []
    assert db.obtener_ultimo_timestamp() is None
