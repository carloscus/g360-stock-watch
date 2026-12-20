"""Tests del módulo autostart con store inyectable.

No se toca el registro real de Windows.
"""
from __future__ import annotations

from pathlib import Path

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


# ── tests de sincronizar ─────────────────────────────────────────────


def test_sincronizar_deseado_true_inactivo_activa():
    """deseado=True + inactivo => activar (escribir_calls=1, esta_activo True)."""
    store = FakeStore(None)
    resultado = autostart.sincronizar(True, store=store)
    assert store.escribir_calls == 1
    assert store.borrar_calls == 0
    assert resultado is True


def test_sincronizar_deseado_false_activo_desactiva():
    """deseado=False + activo => desactivar (borrar_calls=1, esta_activo False)."""
    store = FakeStore(_comando_esperado())
    resultado = autostart.sincronizar(False, store=store)
    assert store.escribir_calls == 0
    assert store.borrar_calls == 1
    assert resultado is False


def test_sincronizar_deseado_true_ya_activo_no_reescribe():
    """deseado=True + ya activo => no reescribe (escribir_calls=0)."""
    store = FakeStore(_comando_esperado())
    resultado = autostart.sincronizar(True, store=store)
    assert store.escribir_calls == 0
    assert store.borrar_calls == 0
    assert resultado is True


def test_sincronizar_deseado_false_ya_inactivo_no_borra():
    """deseado=False + ya inactivo => no borra (borrar_calls=0)."""
    store = FakeStore(None)
    resultado = autostart.sincronizar(False, store=store)
    assert store.escribir_calls == 0
    assert store.borrar_calls == 0
    assert resultado is False


# ── tests estáticos de start.vbs / start.bat ─────────────────────────


def _raiz() -> Path:
    return Path(__file__).resolve().parents[1]


def test_start_vbs_referencia_venv_y_mantiene_fallback_uv():
    """start.vbs prefiere el Python local del venv y conserva el fallback uv."""
    vbs = (_raiz() / "start.vbs").read_text(encoding="utf-8")
    assert r".venv\Scripts\python.exe" in vbs
    assert "sync --extra dev" in vbs
    assert "run python main.py" in vbs
    assert "Chr(34)" in vbs, "start.vbs debe usar Chr(34) para evitar escapado ambiguo de comillas"
    assert '""""' not in vbs, "start.vbs no debe contener 4 comillas consecutivas (causa el error Unterminated string constant)"


def test_start_bat_prefiere_venv_y_mantiene_fallback_uv():
    """start.bat prefiere el Python local del venv y conserva el fallback uv."""
    bat = (_raiz() / "start.bat").read_text(encoding="utf-8")
    assert r".venv\Scripts\python.exe" in bat
    assert "uv sync --extra dev" in bat
    assert "uv run python main.py" in bat


def test_start_bat_prefiere_venv_y_mantiene_fallback_uv():
    """start.bat prefiere el Python local del venv y conserva el fallback uv."""
    bat = (_raiz() / "start.bat").read_text(encoding="utf-8")
    assert r".venv\Scripts\python.exe" in bat
    assert "uv sync --extra dev" in bat
    assert "uv run python main.py" in bat

