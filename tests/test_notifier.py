"""Tests del notificador: toasts, sonido, log, prioridad y truncado."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.models import Alert
from src.services import notifier
from src import rutas


def _alerta(tipo: str, sku: str, desc: str) -> Alert:
    return Alert(
        timestamp=datetime.now(),
        alert_type=tipo,
        sku=sku,
        descripcion=desc,
        almacen_origen="",
        almacen_destino="",
        delta_stock_origen=0,
        delta_stock_destino=0,
        predespacho_valor=0,
        stock_actual=0,
        umbral_usado=0.0,
    )


def test_5_toastables_devuelve_2_toasts_1_resumen_sonido_1_log_5(tmp_path, monkeypatch):
    """5 toastables => 2 toasts, 1 resumen, sonido 1, 5 líneas de log."""
    notif_log = []
    monkeypatch.setattr(
        notifier, "_intentar_plyer", lambda titulo, mensaje: notif_log.append(mensaje)
    )
    sonido_calls = []
    monkeypatch.setattr(notifier, "_reproducir_sonido", lambda: sonido_calls.append(1))

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = type(
        "S", (), {"max_toasts_por_ciclo": 2, "notificar_predespacho_alto": False}
    )()

    alertas = [
        _alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc 1"),
        _alerta("TRANSFERENCIA_APT_VES", "SKU2", "desc 2"),
        _alerta("PRED_DESPACHO_QUEBRE", "SKU3", "desc 3"),
        _alerta("TRANSFERENCIA_INSPECCION_VES", "SKU4", "desc 4"),
        _alerta("TRANSFERENCIA_APT_VES", "SKU5", "desc 5"),
    ]

    resumen = notifier.notificar_lote(alertas, settings)

    assert resumen["total"] == 5
    assert resumen["toasts"] == 2
    assert resumen["resumen"] is True
    assert len(sonido_calls) == 1  # sonido 1 vez
    assert len(notif_log) == 3  # 2 toasts + 1 resumen
    lineas = ruta_log.read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 5  # todas las alertas se loguean


def test_predespacho_no_toast_por_defecto(tmp_path, monkeypatch):
    """Predespacho sin setting => 1 toast (transferencia), 3 líneas de log."""
    notif_log = []
    monkeypatch.setattr(
        notifier, "_intentar_plyer", lambda titulo, mensaje: notif_log.append(mensaje)
    )
    sonido_calls = []
    monkeypatch.setattr(notifier, "_reproducir_sonido", lambda: sonido_calls.append(1))

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = type(
        "S", (), {"max_toasts_por_ciclo": 5, "notificar_predespacho_alto": False}
    )()

    alertas = [
        _alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc 1"),
        _alerta("PREDESPACHO_ALTO", "SKU2", "desc 2"),
        _alerta("PREDESPACHO_ALTO", "SKU3", "desc 3"),
    ]

    resumen = notifier.notificar_lote(alertas, settings)

    assert resumen["total"] == 3
    assert resumen["toasts"] == 1  # solo la transferencia
    assert resumen["resumen"] is False
    lineas = ruta_log.read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 3  # las 3 se loguean


def test_predespacho_toast_si_setting_true(tmp_path, monkeypatch):
    """Con notificar_predespacho_alto=True, el predespacho sí hace toast."""
    notif_log = []
    monkeypatch.setattr(
        notifier, "_intentar_plyer", lambda titulo, mensaje: notif_log.append(mensaje)
    )
    sonido_calls = []
    monkeypatch.setattr(notifier, "_reproducir_sonido", lambda: sonido_calls.append(1))

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = type(
        "S", (), {"max_toasts_por_ciclo": 5, "notificar_predespacho_alto": True}
    )()

    alertas = [
        _alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc 1"),
        _alerta("PREDESPACHO_ALTO", "SKU2", "desc 2"),
    ]

    resumen = notifier.notificar_lote(alertas, settings)

    assert resumen["toasts"] == 2  # transferencia + predespacho


def test_max_toasts_0_sin_toasts(tmp_path, monkeypatch):
    """max_toasts_por_ciclo=0 => sin toasts ni resumen."""
    notif_log = []
    monkeypatch.setattr(
        notifier, "_intentar_plyer", lambda titulo, mensaje: notif_log.append(mensaje)
    )
    sonido_calls = []
    monkeypatch.setattr(notifier, "_reproducir_sonido", lambda: sonido_calls.append(1))

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = type(
        "S", (), {"max_toasts_por_ciclo": 0, "notificar_predespacho_alto": True}
    )()

    alertas = [
        _alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc 1"),
        _alerta("PREDESPACHO_ALTO", "SKU2", "desc 2"),
    ]

    resumen = notifier.notificar_lote(alertas, settings)

    assert resumen["toasts"] == 0
    assert resumen["resumen"] is False
    assert len(notif_log) == 0
    assert len(sonido_calls) == 0


def test_mensaje_truncado_a_200(tmp_path, monkeypatch):
    """Mensajes de alerta largos se truncan a <= 200 caracteres."""
    capturado = []
    monkeypatch.setattr(
        notifier,
        "_intentar_plyer",
        lambda titulo, mensaje: capturado.append(mensaje),
    )
    monkeypatch.setattr(notifier, "_reproducir_sonido", lambda: None)

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = type(
        "S", (), {"max_toasts_por_ciclo": 1, "notificar_predespacho_alto": False}
    )()

    desc_larga = "A" * 500
    alertas = [_alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", desc_larga)]

    notifier.notificar_lote(alertas, settings)

    assert len(capturado[0]) <= 200


def test_log_a_ruta_invalida_no_lanza(tmp_path, monkeypatch):
    """Log a ruta inválida no lanza excepción (se ignora y continúa)."""
    notif_log = []
    monkeypatch.setattr(
        notifier, "_intentar_plyer", lambda titulo, mensaje: notif_log.append(mensaje)
    )
    monkeypatch.setattr(notifier, "_reproducir_sonido", lambda: None)

    # Ruta invalida: dentro de un archivo inexistente (no se puede crear)
    ruta_invalida = tmp_path / "no_existe" / "sub" / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_invalida.parent / "inexistente.log")

    settings = type(
        "S", (), {"max_toasts_por_ciclo": 1, "notificar_predespacho_alto": False}
    )()

    alertas = [_alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc")]

    # No debe lanzar
    resumen = notifier.notificar_lote(alertas, settings)
    assert resumen["toasts"] == 1


def test_prioridad_quiebre_antes_que_transferencia(tmp_path, monkeypatch):
    """Prioridad: quiebre antes que transferencia (orden de toasts)."""
    orden = []
    monkeypatch.setattr(
        notifier,
        "_intentar_plyer",
        lambda titulo, mensaje: orden.append(mensaje),
    )
    monkeypatch.setattr(notifier, "_reproducir_sonido", lambda: None)

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = type(
        "S", (), {"max_toasts_por_ciclo": 5, "notificar_predespacho_alto": False}
    )()

    alertas = [
        _alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "transferencia"),
        _alerta("PRED_DESPACHO_QUEBRE", "SKU2", "quiebre"),
    ]

    notifier.notificar_lote(alertas, settings)

    # El quiebre (prioridad 0) va antes que la transferencia (prioridad 1)
    assert "[PRED_DESPACHO_QUEBRE]" in orden[0]
    assert "[TRANSFERENCIA_INSPECCION_VES]" in orden[1]
