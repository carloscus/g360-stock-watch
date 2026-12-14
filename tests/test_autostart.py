"""Tests del módulo autostart con store inyectable.

No se toca el registro real de Windows.
"""
from __future__ import annotations

from src import autostart


class FakeStore:
    """Store de registro falso para tests."""

    def __init__(self, valor: str | None = None) -> None:
        self._valor = valor
        self.escribir_calls = 0
        self.borrar_calls = 0

    def leer(self) -> str | None:
        return self._valor

    def escribir(self, comando: str) -> None:
        self._valor = comando
        self.escribir_calls += 1

    def borrar(self) -> None:
        self._valor = None
        self.borrar_calls += 1


def _comando_esperado() -> str:
    return autostart._comando_esperado()


def test_esta_activo_vacio_retorna_false():
    """Store vacío (None) => autostart inactivo."""
    assert autostart.esta_activo(store=FakeStore(None)) is False


def test_activar_escribe_comando_con_wscript_y_start_vbs():
    """activar() escribe el comando esperado con wscript.exe y start.vbs."""
    store = FakeStore(None)
    autostart.activar(store=store)
    assert store.escribir_calls == 1
    comando = store._valor
    assert "wscript.exe" in comando
    assert "start.vbs" in comando


def test_esta_activo_tras_activar_retorna_true():
    """Tras activar(), esta_activo() retorna True."""
    store = FakeStore(None)
    autostart.activar(store=store)
    assert autostart.esta_activo(store=store) is True


def test_comando_distinto_retorna_false():
    """Un comando almacenado distinto al esperado => False."""
    store = FakeStore("otro_comando.exe")
    assert autostart.esta_activo(store=store) is False


def test_desactivar_borra_valor():
    """desactivar() borra el valor del store."""
    store = FakeStore(_comando_esperado())
    autostart.desactivar(store=store)
    assert store.borrar_calls == 1
    assert store.leer() is None
