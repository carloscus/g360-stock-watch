"""Tests del módulo instancia (garantía de instancia única).

Se usa un FakeBackend inyectable; no se toca el mutex real ni el registro.
"""
from __future__ import annotations

import src.instancia as instancia


class FakeBackend:
    """Backend falso que registra llamadas a adquirir/liberar."""

    def __init__(self, resultado_adquirir: bool = True) -> None:
        self.resultado_adquirir = resultado_adquirir
        self.adquirir_calls = 0
        self.liberar_calls = 0

    def adquirir(self) -> bool:
        self.adquirir_calls += 1
        return self.resultado_adquirir

    def liberar(self) -> None:
        self.liberar_calls += 1


def _limpiar_backend_activo(monkeypatch):
    """Limpia el backend activo a nivel de módulo entre tests."""
    instancia._backend_activo = None


def test_adquirir_true_con_backend_disponible(monkeypatch):
    """adquirir() retorna True cuando el backend lo permite."""
    _limpiar_backend_activo(monkeypatch)
    backend = FakeBackend(True)
    assert instancia.adquirir(backend=backend) is True
    assert backend.adquirir_calls == 1


def test_adquirir_false_when_ya_esta_adquirido(monkeypatch):
    """adquirir() retorna False cuando el backend indica instancia existente."""
    _limpiar_backend_activo(monkeypatch)
    backend = FakeBackend(False)
    assert instancia.adquirir(backend=backend) is False
    assert backend.adquirir_calls == 1


def test_liberar_sin_backend_usa_el_activo(monkeypatch):
    """liberar() sin backend libera el backend activo guardado a nivel de módulo."""
    _limpiar_backend_activo(monkeypatch)
    backend = FakeBackend(True)
    instancia.adquirir(backend=backend)  # guarda _backend_activo
    instancia.liberar()
    assert backend.liberar_calls == 1
    assert instancia._backend_activo is None
