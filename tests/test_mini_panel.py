"""Tests de MiniPanel y del ítem "Mini panel" en el menú del tray.

- helpers `_formatear_alerta` (válido e inválido) y `_posicion_ventana`.
- ítem "Mini panel" en el menú del tray con fake pystray/dummy_root:
  su acción programa `root.after`.
- reuso del panel (winfo_exists True -> deiconify/lift sin recrear).
- `refrescar_mini_panel()` no-op sin panel y ejecuta refresh con fake.
- si el panel fue destruido se recrea.

Todo offline, sin Tk real (customtkinter fakeado vía monkeypatch).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.tray as tray_mod
import src.ui.mini_panel as mini_panel_mod
from src.config import Settings
from src.database import Database


# ── helpers puros ───────────────────────────────────────────────────────

def test_formatear_alerta_valido():
    fila = {
        "timestamp": "2026-10-24T14:30:00",
        "alert_type": "TRANSFERENCIA_INSPECCION_VES",
        "sku": "ABC123",
    }
    assert mini_panel_mod._formatear_alerta(fila) == "24/10 14:30 · TRANSFERENCIA_INSPECCION_VES · ABC123"


def test_formatear_alerta_timestamp_invalido_no_lanza():
    fila = {"timestamp": "no-es-una-fecha", "alert_type": "QUIEBRE", "sku": "X1"}
    assert mini_panel_mod._formatear_alerta(fila) == "no-es-una-fecha · QUIEBRE · X1"


def test_formatear_alerta_sin_timestamp():
    fila = {"alert_type": "PRED_DESPACHO_QUEBRE", "sku": "Y9"}
    assert mini_panel_mod._formatear_alerta(fila) == " · PRED_DESPACHO_QUEBRE · Y9"


def test_posicion_ventana_esquina_inferior_derecha():
    x, y = mini_panel_mod._posicion_ventana(1920, 1080)
    assert x == 1920 - 400 - 24   # 1496
    assert y == 1080 - 300 - 24   # 756


# ── fixtures locales ────────────────────────────────────────────────────

@pytest.fixture
def dummy_root():
    """Root ligero sin customtkinter real: registra llamadas a after."""
    root = SimpleNamespace()
    root.calls = []

    def after(delay, cb):
        root.calls.append(("after", delay, cb))
        return None

    root.after = after
    root.deiconify = lambda: root.calls.append(("deiconify",))
    root.lift = lambda: root.calls.append(("lift",))
    root.destroy = lambda: root.calls.append(("destroy",))
    root.protocol = lambda *a, **k: None
    root.withdraw = lambda: root.calls.append(("withdraw",))
    return root


@pytest.fixture
def dummy_db(tmp_path):
    db = Database(str(tmp_path / "mini_panel_test.db"))
    db.inicializar()
    return db


@pytest.fixture
def dummy_scheduler(dummy_db):
    sched = SimpleNamespace()
    sched.iniciar = lambda: None
    sched.detener = lambda: None
    sched.reset_calls = []
    sched.ultimo_error = None
    sched.ultimo_exito = None

    def solicitar_reset_baseline():
        sched.reset_calls.append(True)
        dummy_db.borrar_baseline()

    sched.solicitar_reset_baseline = solicitar_reset_baseline
    return sched


# ── fakes para TrayApp + MiniPanel ─────────────────────────────────────

class _FakeMenuItem:
    def __init__(self, text, action, **kwargs):
        self.text = text
        self.action = action
        self.checked = kwargs.get("checked")
        self.default = kwargs.get("default")


class _FakeMenu:
    SEPARATOR = "SEPARATOR"

    def __init__(self, *items):
        self.items = items


class _FakeIcon:
    def __init__(self, name, icon, title, menu, default_action=None):
        self.name = name
        self.icon = icon
        self.title = title
        self.menu = menu
        self.default_action = default_action
        self.stopped = False

    def run(self):
        pass

    def stop(self):
        self.stopped = True


class _FakeImageModule:
    def new(self, mode, size, color=None):
        return SimpleNamespace(mode=mode, size=size, color=color)

    def open(self, path):
        return SimpleNamespace(mode="RGBA", size=(64, 64), color="#0078d7")


class _FakeMiniPanelReuso:
    """Fake de MiniPanel para test de reuso (winfo_exists True -> deiconify/lift)."""

    def __init__(self, root, db, settings, tray, creados=None):
        self.root = root
        self.destroyed = False
        if creados is not None:
            creados.append(1)

    def winfo_exists(self):
        return not self.destroyed

    def deiconify(self):
        self.root.calls.append(("panel.deiconify",))

    def lift(self):
        self.root.calls.append(("panel.lift",))

    def withdraw(self):
        pass

    def destroy(self):
        self.destroyed = True

    def refrescar(self):
        pass

    def protocol(self, *a, **k):
        pass


class _FakePystray:
    def __init__(self):
        self.created = None
        self.Menu = _FakeMenu
        self.MenuItem = _FakeMenuItem
        self.SEPARATOR = _FakeMenu.SEPARATOR

    def Icon(self, name, icon, title, menu):
        self.created = SimpleNamespace(name=name, icon=icon, title=title, menu=menu)
        return _FakeIcon(name, icon, title, menu)


def _instalar_tray_con_mini_panel(monkeypatch, root, settings, db, scheduler, fake_mini_panel_cls):
    """Inyecta pystray falso, PIL falso y MiniPanel falso; instancia TrayApp."""
    fake_pystray = _FakePystray()
    fake_image_module = _FakeImageModule()

    monkeypatch.setattr(
        tray_mod,
        "_importar_pystray",
        lambda self: (fake_pystray, fake_image_module),
        raising=False,
    )

    # Inyectar MiniPanel falso para que _abrir_mini_panel (import perezoso)
    # lo use al ejecutarse dentro del hilo de Tk.
    monkeypatch.setattr(mini_panel_mod, "MiniPanel", fake_mini_panel_cls, raising=False)

    tray = tray_mod.TrayApp(settings, db, scheduler, root)
    tray._pystray = (fake_pystray, fake_image_module)
    tray.iniciar()
    return tray, fake_pystray


def _ejecutar_afters(root):
    pendientes = [c for c in root.calls if c[0] == "after"]
    root.calls[:] = [c for c in root.calls if c[0] != "after"]
    for c in pendientes:
        c[2]()


# ── tests ──────────────────────────────────────────────────────────────

def test_item_mini_panel_en_menu_y_programa_after(
    tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler
):
    """El ítem 'Mini panel' existe en el menú y su acción programa root.after."""
    settings = Settings()
    # Sobreescribir almacen para evitar dependencia de .env
    settings.almacen_vista_defecto = "121"
    settings.toast_nativo = False

    creados = []

    class _FakeMiniPanelCaptura:
        def __init__(self, root, db, settings, tray):
            creados.append((root, db, settings, tray))
            self.root = root
            self.destroyed = False

        def winfo_exists(self):
            return not self.destroyed

        def deiconify(self):
            pass

        def lift(self):
            pass

        def withdraw(self):
            pass

        def destroy(self):
            self.destroyed = True

        def refrescar(self):
            pass

        def protocol(self, *a, **k):
            pass

    tray, fake_pystray = _instalar_tray_con_mini_panel(
        monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler, _FakeMiniPanelCaptura
    )

    menu_items = fake_pystray.created.menu.items
    textos = [it.text for it in menu_items if isinstance(it, _FakeMenuItem)]
    assert "Mini panel" in textos

    item = next(it for it in menu_items if isinstance(it, _FakeMenuItem) and it.text == "Mini panel")
    item.action()
    # La acción programa un after (que crea el panel dentro del hilo de Tk).
    assert any(c[0] == "after" for c in dummy_root.calls)
    _ejecutar_afters(dummy_root)
    assert len(creados) == 1


def test_reuso_panel_winfo_exists_deiconify_lift_sin_recrear(
    tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler
):
    """Si el panel existe y winfo_exists es True -> deiconify/lift, no se recrea."""
    creados = []

    settings = Settings()
    settings.almacen_vista_defecto = "121"
    settings.toast_nativo = False
    tray, fake_pystray = _instalar_tray_con_mini_panel(
        monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler,
        lambda root, db, settings, tray: _FakeMiniPanelReuso(
            root, db, settings, tray, creados=creados
        ),
    )

    # Abrir por primera vez.
    item = next(it for it in fake_pystray.created.menu.items
                if isinstance(it, _FakeMenuItem) and it.text == "Mini panel")
    item.action()
    _ejecutar_afters(dummy_root)
    _ejecutar_afters(dummy_root)
    assert len(creados) == 1
    panel = tray._mini_panel

    # Abrir de nuevo: debe reusar (deiconify/lift) sin crear otro.
    item.action()
    _ejecutar_afters(dummy_root)
    _ejecutar_afters(dummy_root)
    assert len(creados) == 1  # no se creó otro
    assert tray._mini_panel is panel
    assert ("panel.deiconify",) in dummy_root.calls
    assert ("panel.lift",) in dummy_root.calls


def test_refrescar_mini_panel_no_op_sin_panel(
    tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler
):
    """refrescar_mini_panel() sin panel es no-op real (no programa after)."""
    settings = Settings()
    settings.almacen_vista_defecto = "121"
    settings.toast_nativo = False
    tray, _ = _instalar_tray_con_mini_panel(
        monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler, _FakeMiniPanelReuso
    )
    tray._mini_panel = None
    antes = list(dummy_root.calls)
    tray.refrescar_mini_panel()
    _ejecutar_afters(dummy_root)
    # No se programó ningún after nuevo.
    assert dummy_root.calls == antes


def test_refrescar_mini_panel_ejecuta_refrescar_con_fake(
    tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler
):
    """refrescar_mini_panel() llama a panel.refrescar si existe."""

    class _FakeMiniPanelConRefrescar:
        def __init__(self, root, db, settings, tray):
            self.root = root
            self.refrescar_calls = []

        def winfo_exists(self):
            return True

        def deiconify(self):
            pass

        def lift(self):
            pass

        def withdraw(self):
            pass

        def destroy(self):
            pass

        def refrescar(self):
            self.refrescar_calls.append(True)

        def protocol(self, *a, **k):
            pass

    settings = Settings()
    settings.almacen_vista_defecto = "121"
    settings.toast_nativo = False
    tray, _ = _instalar_tray_con_mini_panel(
        monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler, _FakeMiniPanelConRefrescar
    )
    panel = _FakeMiniPanelConRefrescar(dummy_root, dummy_db, settings, tray)
    tray._mini_panel = panel

    tray.refrescar_mini_panel()
    _ejecutar_afters(dummy_root)
    assert panel.refrescar_calls == [True]


def test_panel_destruido_se_recrea(
    tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler
):
    """Si el panel fue destruido (winfo_exists False), se recrea."""
    creados = []

    class _FakeMiniPanelDestruible:
        def __init__(self, root, db, settings, tray):
            creados.append(1)
            self.root = root
            self.destroyed = False

        def winfo_exists(self):
            return not self.destroyed

        def deiconify(self):
            self.root.calls.append(("panel.deiconify",))

        def lift(self):
            self.root.calls.append(("panel.lift",))

        def withdraw(self):
            pass

        def destroy(self):
            self.destroyed = True

        def refrescar(self):
            pass

        def protocol(self, *a, **k):
            pass

    settings = Settings()
    settings.almacen_vista_defecto = "121"
    settings.toast_nativo = False
    tray, fake_pystray = _instalar_tray_con_mini_panel(
        monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler, _FakeMiniPanelDestruible
    )

    # Crear panel y destruirlo externamente.
    item = next(it for it in fake_pystray.created.menu.items
                if isinstance(it, _FakeMenuItem) and it.text == "Mini panel")
    item.action()
    _ejecutar_afters(dummy_root)
    _ejecutar_afters(dummy_root)
    assert len(creados) == 1
    panel = tray._mini_panel
    panel.destroy()  # destruido externamente

    # Abrir de nuevo: debe recrear (winfo_exists False -> recrear).
    item.action()
    _ejecutar_afters(dummy_root)
    _ejecutar_afters(dummy_root)
    assert len(creados) == 2  # se recreó
    assert tray._mini_panel is not panel
