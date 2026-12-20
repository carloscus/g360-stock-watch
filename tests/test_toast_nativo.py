"""Tests de src/services/toast_nativo.py (offline, sin toasts reales, sin Tk).

- No configurado -> mostrar_toast devuelve False.
- Fake backend vía monkeypatch de _importar_windows_toasts (devuelve tupla
  (WindowsToaster, Toast)); captura mensaje y callback; invocar el callback
  guardado (incluido desde otro hilo) ejecuta el callback configurado 1 vez.
- Backend que lanza -> False sin propagar.
- Import ausente -> no configurado.
- Idempotente: configurar dos veces actualiza el callback.
"""

from __future__ import annotations

import threading

import pytest

import src.services.toast_nativo as tn


class _FakeToast:
    def __init__(self, text_fields, on_activated):
        self.text_fields = text_fields
        self.on_activated = on_activated


class _FakeToaster:
    def __init__(self, app_name):
        self.app_name = app_name
        self.mostrados = []

    def show_toast(self, toast):
        self.mostrados.append(toast)


def _reset_estado(monkeypatch):
    """Deja el módulo en estado 'no configurado' para cada test."""
    tn._backend = None
    tn._toast_cls = None
    tn._configurado = False
    tn._on_activado = None


@pytest.fixture(autouse=True)
def _restaurar_globales(monkeypatch):
    """Restaura los 4 globales del módulo tras cada test para no contaminar
    otros archivos de tests que comparten el mismo proceso."""
    yield
    tn._backend = None
    tn._toast_cls = None
    tn._configurado = False
    tn._on_activado = None


def test_no_configurado_devuelve_false(monkeypatch):
    _reset_estado(monkeypatch)
    assert tn.esta_configurado() is False
    assert tn.mostrar_toast("hola") is False


def test_fake_backend_captura_mensaje_y_callback(monkeypatch):
    _reset_estado(monkeypatch)

    toaster = _FakeToaster("Stock Watch")
    capturado = []

    def fake_importar():
        return (lambda app_name: toaster, _FakeToast)

    monkeypatch.setattr(tn, "_importar_windows_toasts", fake_importar, raising=False)

    cb_calls = []

    def mi_callback():
        cb_calls.append(1)

    tn.configurar(mi_callback)
    assert tn.esta_configurado() is True
    assert tn.mostrar_toast("mensaje de prueba") is True

    assert len(toaster.mostrados) == 1
    toast = toaster.mostrados[0]
    assert toast.text_fields == ["mensaje de prueba"]
    assert toast.on_activated is not None

    # Invocar el callback guardado (simula click en el cuerpo del toast).
    toast.on_activated(evento=object())
    assert cb_calls == [1]


def test_callback_desde_otro_hilo_ejecutado_una_vez_por_hilo(monkeypatch):
    _reset_estado(monkeypatch)

    toaster = _FakeToaster("Stock Watch")

    def fake_importar():
        return (lambda app_name: toaster, _FakeToast)

    monkeypatch.setattr(tn, "_importar_windows_toasts", fake_importar, raising=False)

    cb_calls = []
    lock = threading.Lock()

    def mi_callback():
        with lock:
            cb_calls.append(1)

    tn.configurar(mi_callback)
    tn.mostrar_toast("msg")

    toast = toaster.mostrados[0]
    # Disparar desde varios hilos concurrentes.
    hilos = [threading.Thread(target=toast.on_activated, args=(object(),)) for _ in range(5)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert len(cb_calls) == 5


def test_backend_que_lanza_devuelve_false_sin_propagar(monkeypatch):
    _reset_estado(monkeypatch)

    class _ToasterQueLanza:
        def show_toast(self, toast):
            raise RuntimeError("boom del toaster")

    def fake_importar():
        return (lambda app_name: _ToasterQueLanza(), _FakeToast)

    monkeypatch.setattr(tn, "_importar_windows_toasts", fake_importar, raising=False)

    cb_ejecutado = []

    def mi_callback():
        cb_ejecutado.append(1)

    tn.configurar(mi_callback)
    assert tn.mostrar_toast("msg") is False
    assert cb_ejecutado == []  # el callback no se ejecutó (no se mostró el toast)


def test_import_ausente_no_configurado(monkeypatch):
    _reset_estado(monkeypatch)

    def fake_importar():
        return (None, None)

    monkeypatch.setattr(tn, "_importar_windows_toasts", fake_importar, raising=False)

    cb_ejecutado = []

    def mi_callback():
        cb_ejecutado.append(1)

    tn.configurar(mi_callback)
    assert tn.esta_configurado() is False
    assert tn.mostrar_toast("msg") is False
    assert cb_ejecutado == []


def test_configurar_idempotente_actualiza_callback(monkeypatch):
    _reset_estado(monkeypatch)

    toaster = _FakeToaster("Stock Watch")

    def fake_importar():
        return (lambda app_name: toaster, _FakeToast)

    monkeypatch.setattr(tn, "_importar_windows_toasts", fake_importar, raising=False)

    llamadas = []

    def cb1():
        llamadas.append(1)

    def cb2():
        llamadas.append(2)

    tn.configurar(cb1)
    tn.configurar(cb2)  # actualiza el callback
    tn.mostrar_toast("msg")
    toaster.mostrados[0].on_activated(evento=object())
    assert llamadas == [2]
