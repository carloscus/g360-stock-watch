"""Tests de integración notificador + toast nativo (offline, sin toasts reales).

- nativo OK -> plyer NO se llama.
- nativo False -> plyer sí.
- nativo no configurado -> plyer.
- max_toasts=0 -> ni nativo ni plyer.
- truncado 200 llega al backend.
- contrato de resumen intacto ({"total","toasts","resumen"}).
"""

from __future__ import annotations

from datetime import datetime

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


def _ajustar_settings(**sobreescritura):
    base = {
        "max_toasts_por_ciclo": 5,
        "notificar_predespacho_alto": False,
    }
    base.update(sobreescritura)
    return type("S", (), base)()


def test_nativo_ok_no_llama_plyer(tmp_path, monkeypatch):
    """Si toast nativo está configurado y responde True, plyer no se llama."""
    plyer_llamado = []
    monkeypatch.setattr(notifier, "_intentar_plyer", lambda t, m: plyer_llamado.append(m) or True, raising=False)

    monkeypatch.setattr(notifier.toast_nativo, "esta_configurado", lambda: True, raising=False)
    monkeypatch.setattr(notifier.toast_nativo, "mostrar_toast", lambda m: True, raising=False)

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = _ajustar_settings(max_toasts_por_ciclo=2)
    alertas = [_alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc 1")]

    resumen = notifier.notificar_lote(alertas, settings)

    assert resumen["toasts"] == 1
    assert plyer_llamado == []  # plyer no se llamó


def test_nativo_false_usa_plyer(tmp_path, monkeypatch):
    """Si nativo está configurado pero devuelve False, se usa plyer."""
    plyer_llamado = []
    monkeypatch.setattr(notifier, "_intentar_plyer", lambda t, m: plyer_llamado.append(m) or True, raising=False)

    monkeypatch.setattr(notifier.toast_nativo, "esta_configurado", lambda: True, raising=False)
    monkeypatch.setattr(notifier.toast_nativo, "mostrar_toast", lambda m: False, raising=False)

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = _ajustar_settings(max_toasts_por_ciclo=2)
    alertas = [_alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc 1")]

    notifier.notificar_lote(alertas, settings)
    assert plyer_llamado == ["[TRANSFERENCIA_INSPECCION_VES] SKU: SKU1 | Desc: desc 1"]  # plyer sí se llamó


def test_nativo_no_configurado_usa_plyer(tmp_path, monkeypatch):
    """Si toast_nativo no está configurado, se usa plyer directamente."""
    plyer_llamado = []
    monkeypatch.setattr(notifier, "_intentar_plyer", lambda t, m: plyer_llamado.append(m) or True, raising=False)

    monkeypatch.setattr(notifier.toast_nativo, "esta_configurado", lambda: False, raising=False)

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = _ajustar_settings(max_toasts_por_ciclo=2)
    alertas = [_alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc 1")]

    notifier.notificar_lote(alertas, settings)
    assert plyer_llamado == ["[TRANSFERENCIA_INSPECCION_VES] SKU: SKU1 | Desc: desc 1"]


def test_max_toasts_0_ni_nativo_ni_plyer(tmp_path, monkeypatch):
    """max_toasts_por_ciclo=0 => ni nativo ni plyer se llaman."""
    nativo_llamado = []
    plyer_llamado = []
    monkeypatch.setattr(notifier.toast_nativo, "esta_configurado", lambda: True, raising=False)
    monkeypatch.setattr(
        notifier.toast_nativo, "mostrar_toast", lambda m: nativo_llamado.append(m) or True, raising=False
    )
    monkeypatch.setattr(notifier, "_intentar_plyer", lambda t, m: plyer_llamado.append(m) or True, raising=False)

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = _ajustar_settings(max_toasts_por_ciclo=0)
    alertas = [_alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "desc 1")]

    resumen = notifier.notificar_lote(alertas, settings)

    assert resumen["toasts"] == 0
    assert resumen["resumen"] is False
    assert nativo_llamado == []
    assert plyer_llamado == []


def test_truncado_200_llega_al_backend(tmp_path, monkeypatch):
    """El mensaje truncado a 200 llega al backend (nativo o plyer)."""
    capturado = []
    monkeypatch.setattr(notifier.toast_nativo, "esta_configurado", lambda: True, raising=False)
    monkeypatch.setattr(
        notifier.toast_nativo, "mostrar_toast", lambda m: capturado.append(m) or True, raising=False
    )
    monkeypatch.setattr(notifier, "_intentar_plyer", lambda t, m: None, raising=False)

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = _ajustar_settings(max_toasts_por_ciclo=1)
    desc_larga = "A" * 500
    alertas = [_alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", desc_larga)]

    notifier.notificar_lote(alertas, settings)

    assert len(capturado) == 1
    assert len(capturado[0]) <= 200


def test_contrato_resumen_intacto(tmp_path, monkeypatch):
    """El resumen conserva exactamente {"total","toasts","resumen"}."""
    monkeypatch.setattr(notifier.toast_nativo, "esta_configurado", lambda: False, raising=False)
    capturado = []
    monkeypatch.setattr(
        notifier, "_intentar_plyer", lambda t, m: capturado.append(m) or True, raising=False
    )

    ruta_log = tmp_path / "notificaciones.log"
    monkeypatch.setattr(rutas, "RUTA_NOTIFICACIONES", ruta_log)

    settings = _ajustar_settings(max_toasts_por_ciclo=5)
    alertas = [
        _alerta("TRANSFERENCIA_INSPECCION_VES", "SKU1", "d1"),
        _alerta("TRANSFERENCIA_APT_VES", "SKU2", "d2"),
        _alerta("PRED_DESPACHO_QUEBRE", "SKU3", "d3"),
    ]

    resumen = notifier.notificar_lote(alertas, settings)

    assert set(resumen.keys()) == {"total", "toasts", "resumen"}
    assert resumen["total"] == 3
    assert resumen["toasts"] == 3
    assert resumen["resumen"] is False
