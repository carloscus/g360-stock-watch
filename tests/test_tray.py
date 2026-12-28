"""Tests de system tray con mocks de pystray (no se crean iconos reales).

Tests exactos solicitados:
- test_tray_icon_creation: verifica que se crea el icono con título/tooltip.
- test_tray_menu_actions: verifica acciones del menú (abrir movimientos, existencias,
  autostart, resetear baseline, configuración, salir).
- test_renderizar_badge: renderiza badge con contador 0/3/12.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from src.config import Settings
from src.database import Database
from src.models import StockItem
from src.scheduler import Scheduler
from src.tray import TrayApp, TOOLTIP, renderizar_badge


class _FakeMenuItem:
    def __init__(self, text, action, **kwargs):
        self.text = text
        self.action = action
        self.checked = kwargs.get("checked")
        self.default = kwargs.get("default")
        self.radio = kwargs.get("radio")
        self.visible = kwargs.get("visible")
        self.enabled = kwargs.get("enabled")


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
        self.updated_menu = False

    def run(self):
        pass

    def stop(self):
        self.stopped = True

    def update_menu(self):
        self.updated_menu = True


class _FakeImage:
    def __init__(self, mode, size, color=None):
        self.mode = mode
        self.size = size
        self.color = color


class _FakeImageModule:
    def new(self, mode, size, color=None):
        return _FakeImage(mode, size, color)

    def open(self, path):
        return _FakeImage("RGBA", (64, 64), color="#0078d7")


class _FakePystray:
    def __init__(self):
        self.created = None
        self.Menu = _FakeMenu
        self.MenuItem = _FakeMenuItem
        self.SEPARATOR = _FakeMenu.SEPARATOR

    def Icon(self, name, icon, title, menu):
        self.created = SimpleNamespace(name=name, icon=icon, title=title, menu=menu)
        return _FakeIcon(name, icon, title, menu)


@pytest.fixture
def dummy_root():
    """Root Tk ligero sin customtkinter real: registra llamadas a after."""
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
    root.grid_columnconfigure = lambda *a, **k: None
    root.grid_rowconfigure = lambda *a, **k: None
    root.geometry = lambda *a, **k: None
    root.title = lambda *a, **k: None
    root.withdraw = lambda: root.calls.append(("withdraw",))
    return root


@pytest.fixture
def dummy_db(tmp_path):
    db = Database(str(tmp_path / "tray_test.db"))
    db.inicializar()
    return db


@pytest.fixture
def dummy_scheduler(dummy_db):
    sched = SimpleNamespace()
    sched.iniciar = lambda: None
    sched.detener = lambda: None
    sched.reset_calls = []

    def solicitar_reset_baseline():
        sched.reset_calls.append(True)
        dummy_db.borrar_baseline()

    sched.solicitar_reset_baseline = solicitar_reset_baseline
    return sched


def _instalar_tray(monkeypatch, root, settings, db, scheduler):
    """Inyecta pystray falso y PIL falso, e instancia TrayApp."""
    import src.tray as tray_mod

    fake_pystray = _FakePystray()
    fake_image_module = _FakeImageModule()

    monkeypatch.setattr(
        tray_mod,
        "_importar_pystray",
        lambda self: (fake_pystray, fake_image_module),
        raising=False,
    )

    tray = TrayApp(settings, db, scheduler, root)
    tray._pystray = (fake_pystray, fake_image_module)
    return tray, fake_pystray


def _ejecutar_afters(root):
    pendientes = [c for c in root.calls if c[0] == "after"]
    root.calls[:] = [c for c in root.calls if c[0] != "after"]
    for c in pendientes:
        c[2]()


def test_tray_icon_creation(tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler):
    """Se crea el icono de bandeja con título y tooltip esperados."""
    settings = Settings()
    tray, fake_pystray = _instalar_tray(monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler)
    tray.iniciar()

    assert tray._disponible is True
    assert tray._icon is not None
    assert fake_pystray.created is not None
    assert fake_pystray.created.title == TOOLTIP


def test_tray_menu_actions(tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler):
    """Las acciones del menú se marshalean al hilo principal y ejecutan su callback."""
    settings = Settings()
    tray, fake_pystray = _instalar_tray(monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler)
    tray.iniciar()

    import src.ui.movimientos_view as movimientos_mod
    import src.ui.existencias_view as existencias_mod
    import src.ui.config_dialog as config_dialog_mod

    # Fakes de vistas UI (no heredan de tk real).
    class _FakeMovimientosView:
        def __init__(self, parent, db, settings):
            self.parent = parent
            self.db = db
            self.settings = settings
            self.destroyed = False

        def deiconify(self):
            pass

        def lift(self):
            pass

        def winfo_exists(self):
            return True

        def destroy(self):
            self.destroyed = True

        def protocol(self, *a, **k):
            pass

    class _FakeExistenciasView:
        def __init__(self, parent, db, settings):
            self.parent = parent
            self.db = db
            self.settings = settings
            self.destroyed = False

        def deiconify(self):
            pass

        def lift(self):
            pass

        def winfo_exists(self):
            return True

        def destroy(self):
            self.destroyed = True

        def protocol(self, *a, **k):
            pass

    class _FakeConfigDialog:
        def __init__(self, parent, settings):
            self.parent = parent
            self.settings = settings

    monkeypatch.setattr(movimientos_mod, "MovimientosView", _FakeMovimientosView, raising=False)
    monkeypatch.setattr(existencias_mod, "ExistenciasView", _FakeExistenciasView, raising=False)
    monkeypatch.setattr(config_dialog_mod, "ConfigDialog", _FakeConfigDialog, raising=False)

    import src.tray as tray_mod

    menu_items = fake_pystray.created.menu.items
    acciones_top = [it.text for it in menu_items if isinstance(it, _FakeMenuItem)]
    assert "Ver movimientos significativos" in acciones_top
    assert f"Ver existencias en almacén {settings.almacen_vista_defecto}" in acciones_top
    assert "Activar con Windows" in acciones_top
    assert "Más" in acciones_top
    assert "Salir" in acciones_top

    # Submenú "Más".
    mas = next(it for it in menu_items if isinstance(it, _FakeMenuItem) and it.text == "Más")
    assert isinstance(mas.action, _FakeMenu)
    sub_items = mas.action.items
    sub_textos = [it.text for it in sub_items if isinstance(it, _FakeMenuItem)]
    assert "Configuración…" in sub_textos
    assert "Resetear baseline" in sub_textos
    assert "Ver alertas" in sub_textos
    assert "Histórico" in sub_textos

    # Referencias a items del submenú para usarlos más abajo.
    reset = next(it for it in sub_items if isinstance(it, _FakeMenuItem) and it.text == "Resetear baseline")
    config = next(it for it in sub_items if isinstance(it, _FakeMenuItem) and it.text == "Configuración…")
    salir = next(it for it in menu_items if isinstance(it, _FakeMenuItem) and it.text == "Salir")

    # --- Ver movimientos significativos -> se construye MovimientosView ---
    ver_mov = next(it for it in menu_items if isinstance(it, _FakeMenuItem)
                   and it.text == "Ver movimientos significativos")
    ver_mov.action()
    _ejecutar_afters(dummy_root)
    # Se construyó una instancia (el fake sustituyó la clase).
    assert isinstance(tray._movimientos_view, _FakeMovimientosView)

    # --- Ver existencias en almacén -> se construye ExistenciasView ---
    ver_exist = next(it for it in menu_items if isinstance(it, _FakeMenuItem)
                     and it.text == f"Ver existencias en almacén {settings.almacen_vista_defecto}")
    ver_exist.action()
    _ejecutar_afters(dummy_root)
    assert isinstance(tray._existencias_view, _FakeExistenciasView)

    # --- Activar con Windows: esta_activo False -> activar registrado ---
    autostart_calls = []
    monkeypatch.setattr(tray_mod.autostart, "esta_activo", lambda: False, raising=False)
    monkeypatch.setattr(tray_mod.autostart, "activar", lambda: autostart_calls.append("activar"), raising=False)
    monkeypatch.setattr(tray_mod.autostart, "desactivar", lambda: autostart_calls.append("desactivar"), raising=False)

    toggle = next(it for it in menu_items if isinstance(it, _FakeMenuItem) and it.text == "Activar con Windows")
    toggle.action()
    _ejecutar_afters(dummy_root)
    assert autostart_calls == ["activar"]

    # Ahora esta_activo True -> desactivar.
    monkeypatch.setattr(tray_mod.autostart, "esta_activo", lambda: True, raising=False)
    toggle.action()
    _ejecutar_afters(dummy_root)
    assert autostart_calls == ["activar", "desactivar"]

    # --- Resetear baseline -> scheduler.solicitar_reset_baseline llamado y baseline vacía ---
    dummy_db.guardar_baseline(
        [StockItem(sku="S1", almacen="121", stock=100, predespacho=0, disponible=100, descripcion="x", um="UND")],
        datetime.now(),
    )
    assert len(dummy_db.cargar_baselines()) == 1

    reset.action()
    _ejecutar_afters(dummy_root)
    assert dummy_scheduler.reset_calls == [True]
    assert len(dummy_db.cargar_baselines()) == 0

    # --- Configuración -> se programa un after ---
    config.action()
    assert any(c[0] == "after" for c in dummy_root.calls)

    # --- Salir -> orden scheduler.detener → tray.detener → root.destroy → db.cerrar ---
    log = []

    def _detener_sched():
        log.append("scheduler.detener")

    def _detener_tray():
        log.append("tray.detener")

    def _destroy_root():
        log.append("root.destroy")

    def _cerrar_db():
        log.append("db.cerrar")

    dummy_scheduler.detener = _detener_sched
    tray.detener = _detener_tray
    dummy_root.destroy = _destroy_root
    dummy_db.cerrar = _cerrar_db

    salir.action()
    _ejecutar_afters(dummy_root)
    assert log == ["scheduler.detener", "tray.detener", "root.destroy", "db.cerrar"]


def test_renderizar_badge(tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler):
    """renderizar_badge(0/3/12) devuelve imagen 64x64 y no lanza (Pillow real)."""
    for contador in (0, 3, 12):
        img = renderizar_badge(contador)
        assert img.size == (64, 64)


# ── Permanencia en 121 (menú + _abrir_permanencia + detener) ───────────

def _instalar_permanencia_fake(monkeypatch):
    """Reemplaza PermanenciaView por un fake que cuenta construcciones."""
    import src.ui.permanencia_view as permanencia_mod

    construidos = []

    class _FakePermanenciaView:
        def __init__(self, parent, db, settings=None):
            construidos.append(True)
            self.parent = parent
            self.db = db
            self.settings = settings
            self.destroyed = False
            self.deiconified = 0
            self.lifted = 0

        def deiconify(self):
            self.deiconified += 1

        def lift(self):
            self.lifted += 1

        def winfo_exists(self):
            return True

        def destroy(self):
            self.destroyed = True

        def protocol(self, *a, **k):
            pass

    monkeypatch.setattr(permanencia_mod, "PermanenciaView", _FakePermanenciaView, raising=False)
    return construidos, _FakePermanenciaView


def test_tray_menu_contiene_permanencia_121(tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler):
    """El menú 'Más' contiene el ítem 'Permanencia en 121'."""
    settings = Settings()
    tray, fake_pystray = _instalar_tray(monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler)
    tray.iniciar()

    menu_items = fake_pystray.created.menu.items
    mas = next(it for it in menu_items if isinstance(it, _FakeMenuItem) and it.text == "Más")
    sub_textos = [it.text for it in mas.action.items if isinstance(it, _FakeMenuItem)]
    assert "Permanencia en 121" in sub_textos


def test_abrir_permanencia_programa_after_y_reusa(tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler):
    """_abrir_permanencia programa after, crea el view y lo reusa (deiconify/lift)."""
    settings = Settings()
    tray, fake_pystray = _instalar_tray(monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler)
    construidos, FakeView = _instalar_permanencia_fake(monkeypatch)

    tray.iniciar()
    menu_items = fake_pystray.created.menu.items
    mas = next(it for it in menu_items if isinstance(it, _FakeMenuItem) and it.text == "Más")
    perm = next(it for it in mas.action.items if isinstance(it, _FakeMenuItem) and it.text == "Permanencia en 121")
    perm.action()
    _ejecutar_afters(dummy_root)

    # Se creó una instancia y se la guardó. Al crear NO se llama deiconify/lift
    # (solo al reusar).
    assert len(construidos) == 1
    assert isinstance(tray._permanencia_view, FakeView)
    view = tray._permanencia_view
    assert view.deiconified == 0
    assert view.lifted == 0

    # Segunda llamada: reusa la misma instancia (deiconify/lift de nuevo, sin construir).
    perm.action()
    _ejecutar_afters(dummy_root)
    assert len(construidos) == 1  # no construyó de nuevo
    assert tray._permanencia_view is view  # misma instancia
    assert view.deiconified == 1
    assert view.lifted == 1


def test_detener_destruye_permanencia_view(tmp_path, monkeypatch, dummy_root, dummy_db, dummy_scheduler):
    """detener() destruye _permanencia_view sin lanzar."""
    settings = Settings()
    tray, fake_pystray = _instalar_tray(monkeypatch, dummy_root, settings, dummy_db, dummy_scheduler)
    _instalar_permanencia_fake(monkeypatch)

    tray.iniciar()
    menu_items = fake_pystray.created.menu.items
    mas = next(it for it in menu_items if isinstance(it, _FakeMenuItem) and it.text == "Más")
    perm = next(it for it in mas.action.items if isinstance(it, _FakeMenuItem) and it.text == "Permanencia en 121")
    perm.action()
    _ejecutar_afters(dummy_root)
    view = tray._permanencia_view

    tray.detener()
    assert view.destroyed
    assert tray._permanencia_view is None


def fake_pystray_created_menu_items(monkeypatch, tray, settings, dummy_db, dummy_scheduler):
    """Devuelve los items del menú tras iniciar el tray (re-inicia para tener created)."""
    return tray._icon.menu.items


def test_badge_colores_usan_tokens_tema():
    """BADGE_COLOR/BADGE_BORDER resuelven en los tokens dark de tema.py."""
    from src.tray import BADGE_COLOR, BADGE_BORDER
    from src.ui import tema

    assert BADGE_COLOR == tema.color("badge_fondo", "dark")
    assert BADGE_BORDER == tema.color("texto_primario", "dark")
    assert isinstance(BADGE_COLOR, str)
    assert isinstance(BADGE_BORDER, str)
    assert BADGE_COLOR == "#d32f2f"
    assert BADGE_BORDER == "#ffffff"

