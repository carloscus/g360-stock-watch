"""Tests de Q-048: tokens semánticos de color (src/ui/tema.py).

Headless: no se instancian tk.Tk ni ctk.CTk reales.
"""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ui import tema

# Ruta del archivo de tema (usada solo para el test de pureza de import-time).
RAIZ = Path(__file__).resolve().parents[1]
TEMA_PATH = RAIZ / "src" / "ui" / "tema.py"


# ── tokens esperados (literales independientes, NO leídos de tema.TOKENS) ──
ESPERADOS_DARK: dict[str, str] = {
    "fondo_neutro": "#2b2b2b",
    "fondo_encabezado": "#1f1f1f",
    "fondo_no_leida": "#243447",
    "texto_primario": "#ffffff",
    "texto_secundario": "#aaaaaa",
    "texto_tenue": "#888888",
    "texto_ayuda": "#666666",
    "exito": "#00cc66",
    "error": "#ff4444",
    "naranja_estado": "#ff8800",
    "ambar": "#ffaa00",
    "amarillo_aviso": "#ffcc00",
    "seleccion": "#0078d7",
    "badge_fondo": "#d32f2f",
}

ESPERADOS_LIGHT: dict[str, str] = {
    "fondo_neutro": "#eeeeee",
    "fondo_encabezado": "#d9d9d9",
    "fondo_no_leida": "#d6e6f7",
    "texto_primario": "#1a1a1a",
    "texto_secundario": "#4d4d4d",
    "texto_tenue": "#595959",
    "texto_ayuda": "#525252",
    "exito": "#0e7a3e",
    "error": "#c62828",
    "naranja_estado": "#a34d00",
    "ambar": "#8a5a00",
    "amarillo_aviso": "#7d6200",
    "seleccion": "#0067b8",
    "badge_fondo": "#d32f2f",
}

RX_HEX = re.compile(r"^#[0-9a-f]{6}$")


# ── 1: equivalencia dark y forma de TOKENS ───────────────────────────────

def test_tokens_forma_y_equivalencia_dark():
    assert set(tema.TOKENS) == set(ESPERADOS_DARK)
    assert len(tema.TOKENS) == 14
    for token, hex_esperado in ESPERADOS_DARK.items():
        assert tema.color(token, "dark") == hex_esperado, token
        assert tema.color(token, "Dark") == hex_esperado, token
        assert tema.color(token, " dark ") == hex_esperado, token
        assert RX_HEX.match(tema.TOKENS[token][1]) is not None, token
    # dark distintos entre sí y light distintos entre sí
    oscuros = [par[1] for par in tema.TOKENS.values()]
    claros = [par[0] for par in tema.TOKENS.values()]
    assert len(set(oscuros)) == 14
    assert len(set(claros)) == 14
    # cada valor matchea # + 6 hex minúsculas
    for par in tema.TOKENS.values():
        assert RX_HEX.match(par[0]) is not None
        assert RX_HEX.match(par[1]) is not None


# ── 2: guardarraíl anti-hex en src/ui (salvo tema.py) y src/tray.py ──────

def test_guardarrail_sin_hex_en_ui_y_tray():
    targets = [p for p in sorted((RAIZ / "src" / "ui").glob("*.py")) if p.name != "tema.py"]
    targets.append(RAIZ / "src" / "tray.py")
    assert len(targets) >= 10
    nombres = {p.name for p in targets}
    for nombre in (
        "main_window.py",
        "existencias_view.py",
        "movimientos_view.py",
        "permanencia_view.py",
        "history_view.py",
        "mini_panel.py",
        "config_dialog.py",
        "tray.py",
    ):
        assert nombre in nombres, nombre
    rx = re.compile(r"#[0-9a-fA-F]{6,8}\b")
    for target in targets:
        matches = rx.findall(target.read_text(encoding="utf-8"))
        assert not matches, f"{target}:{matches}"
    # Control positivo del patrón (en strings sueltos, no en los targets).
    assert rx.search("#00cc66") is not None
    assert rx.search("#00cc661") is not None
    assert rx.search("#00cc6688") is not None
    assert rx.search("# rojo") is None
    assert rx.search("issue #123") is None
    assert rx.search("permanencia_ambar") is None


# ── 3: color puro y modo ─────────────────────────────────────────────────

def test_color_light_y_dark_x14():
    for token in ESPERADOS_DARK:
        assert tema.color(token, "light") == ESPERADOS_LIGHT[token], token
        assert tema.color(token, "dark") == ESPERADOS_DARK[token], token


def test_color_none_respeta_modo_actual(monkeypatch):
    monkeypatch.setattr(tema, "modo_actual", lambda: "light")
    for token in ESPERADOS_DARK:
        assert tema.color(token, None) == ESPERADOS_LIGHT[token], token
    monkeypatch.setattr(tema, "modo_actual", lambda: "dark")
    for token in ESPERADOS_DARK:
        assert tema.color(token, None) == ESPERADOS_DARK[token], token


def test_color_modos_no_light_devuelven_dark():
    for token in ESPERADOS_DARK:
        assert tema.color(token, "system") == ESPERADOS_DARK[token]
        assert tema.color(token, "") == ESPERADOS_DARK[token]
        assert tema.color(token, 123) == ESPERADOS_DARK[token]


def test_color_token_inexistente_lanza_keyerror():
    with pytest.raises(KeyError) as exc:
        tema.color("no_existe", "dark")
    assert "no_existe" in str(exc.value)
    with pytest.raises(KeyError) as exc:
        tema.color("no_existe", "light")
    assert "no_existe" in str(exc.value)


def test_color_puro_no_llama_ctk(monkeypatch):
    def _estalla():
        raise AssertionError("_modulo_ctk no debe llamarse con modo explícito")

    monkeypatch.setattr(tema, "_modulo_ctk", _estalla)
    for token in ESPERADOS_DARK:
        assert tema.color(token, "dark") == ESPERADOS_DARK[token]
        assert tema.color(token, "light") == ESPERADOS_LIGHT[token]


def test_tema_import_time_sin_customtkinter_ni_tkinter():
    """Importar tema.py por ruta (nombre de modulo unico) no trae tkinter ni
    customtkinter a sys.modules (import-time puro, solo stdlib)."""
    fuente = TEMA_PATH.read_text(encoding="utf-8")
    arbol = ast.parse(fuente)
    for nodo in arbol.body:
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                assert alias.name not in ("customtkinter", "tkinter")
                assert not alias.name.startswith("src.")
        elif isinstance(nodo, ast.ImportFrom):
            assert nodo.module not in ("customtkinter", "tkinter")
            assert not (nodo.module or "").startswith("src.")
    # Ejecucion aislada en nombre de modulo que NO colisiona con sys.modules.
    before = set(sys.modules)
    spec = importlib.util.spec_from_file_location("_tema_aislado_pureza", TEMA_PATH)
    mod_aislado = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod_aislado)
    delta = set(sys.modules) - before
    assert "customtkinter" not in delta
    assert "tkinter" not in delta
    assert mod_aislado.color("exito", "dark") == "#00cc66"


# ── 4: modo_actual con fakes ─────────────────────────────────────────────

def _fake_ctk_con_getter(valor):
    fake = SimpleNamespace()
    fake.get_appearance_mode = lambda: valor
    return fake


@pytest.mark.parametrize(
    "fake,esperado",
    [
        (None, "dark"),
        (SimpleNamespace(), "dark"),
        (_fake_ctk_con_getter("Light"), "light"),
        (_fake_ctk_con_getter("light"), "light"),
        (_fake_ctk_con_getter("Dark"), "dark"),
        (_fake_ctk_con_getter("System"), "dark"),
        (_fake_ctk_con_getter(None), "dark"),
        (_fake_ctk_con_getter(123), "dark"),
        (
            SimpleNamespace(
                get_appearance_mode=lambda: (_ for _ in ()).throw(RuntimeError("boom"))
            ),
            "dark",
        ),
    ],
)
def test_modo_actual_con_fakes(monkeypatch, fake, esperado):
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: fake)
    assert tema.modo_actual() == esperado


def test_modo_actual_ctk_ausente_devuelve_dark(monkeypatch):
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: None)
    assert tema.modo_actual() == "dark"


def test_color_none_bajo_fakes_devuelve_par_correspondiente(monkeypatch):
    # _modulo_ctk -> None: modo_actual -> dark -> par oscuro
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: None)
    assert tema.color("texto_primario", None) == ESPERADOS_DARK["texto_primario"]

    # _modulo_ctk con get_appearance_mode == "light": modo_actual -> light
    fake = SimpleNamespace()
    fake.get_appearance_mode = lambda: "light"
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: fake)
    assert tema.color("texto_primario", None) == ESPERADOS_LIGHT["texto_primario"]


# ── 5: color_ctk con fakes ───────────────────────────────────────────────

class _FakeThemeManager:
    def __init__(self, theme):
        self.theme = theme


class _FakeCtk:
    def __init__(self, theme_manager):
        self.ThemeManager = theme_manager


def _color_ctk_con(theme):
    tm = _FakeThemeManager(theme)
    fake_ctk = _FakeCtk(tm)
    monkeypatch_placeholder = None  # se inyecta por el llamante
    return fake_ctk


def test_color_ctk_par_light_dark(monkeypatch):
    tema_ctk = {"CTkFrame": {"fg_color": ["gray86", "gray17"]}}
    fake_ctk = _FakeCtk(_FakeThemeManager(tema_ctk))
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: fake_ctk)

    assert tema.color_ctk("CTkFrame", "fg_color", "light") == "gray86"
    assert tema.color_ctk("CTkFrame", "fg_color", "dark") == "gray17"
    monkeypatch.setattr(tema, "modo_actual", lambda: "light")
    assert tema.color_ctk("CTkFrame", "fg_color") == "gray86"
    monkeypatch.setattr(tema, "modo_actual", lambda: "dark")
    assert tema.color_ctk("CTkFrame", "fg_color") == "gray17"
    assert tema.color_ctk("CTkFrame", "fg_color", "Dark") == "gray17"
    assert tema.color_ctk("CTkFrame", "fg_color", "Light") == "gray86"


def test_color_ctk_valor_directo_string(monkeypatch):
    tema_ctk = {"CTkFrame": {"fg_color": "transparent"}}
    fake_ctk = _FakeCtk(_FakeThemeManager(tema_ctk))
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: fake_ctk)
    assert tema.color_ctk("CTkFrame", "fg_color") == "transparent"


def test_color_ctk_devuelve_fallback_sin_lanzar(monkeypatch):
    casos = (
        {},  # theme vacío -> widget inexistente
        {"CTkFrame": {}},  # subclave inexistente
        {"Otro": {"fg_color": ["gray86", "gray17"]}},  # widget inexistente
        {"CTkFrame": {"fg_color": ["gray86"]}},  # lista len 1
        {"CTkFrame": {"fg_color": ["gray86", "gray17", "gray90"]}},  # lista len 3
        {"CTkFrame": {"fg_color": 123}},  # valor int
    )
    for theme in casos:
        fake_ctk = _FakeCtk(_FakeThemeManager(theme))
        monkeypatch.setattr(tema, "_modulo_ctk", lambda: fake_ctk)
        assert tema.color_ctk("CTkFrame", "fg_color") is None
        assert tema.color_ctk("CTkFrame", "fg_color", fallback="#000001") == "#000001"


def test_color_ctk_theme_manager_ausente_o_no_dict(monkeypatch):
    fake_sin_tm = SimpleNamespace()
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: fake_sin_tm)
    assert tema.color_ctk("CTkFrame", "fg_color") is None

    fake_tema_no_dict = _FakeCtk(_FakeThemeManager("no es dict"))
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: fake_tema_no_dict)
    assert tema.color_ctk("CTkFrame", "fg_color") is None

    fake_ctk_none = _FakeCtk(None)
    monkeypatch.setattr(tema, "_modulo_ctk", lambda: fake_ctk_none)
    assert tema.color_ctk("CTkFrame", "fg_color") is None


def test_color_ctk_respeta_sysmodules_customtkinter(monkeypatch):
    """_modulo_ctk() real respeta sys.modules (customtkinter falseo inyectado)."""
    fake_ctk = _FakeCtk(_FakeThemeManager({"CTkFrame": {"fg_color": ["gray86", "gray17"]}}))
    monkeypatch.setitem(sys.modules, "customtkinter", fake_ctk)
    # _modulo_ctk real (no moqueado) -> importa customtkinter desde sys.modules
    assert tema.color_ctk("CTkFrame", "fg_color", "dark") == "gray17"
    assert tema.color_ctk("CTkFrame", "fg_color", "light") == "gray86"


# ── 6: contraste WCAG light (>= 4.5) ─────────────────────────────────────

def _componente_lineal(c: int) -> float:
    s = c / 255.0
    if s <= 0.03928:
        return s / 12.92
    return ((s + 0.055) / 1.055) ** 2.4


def _luminancia_relativa(hex_color: str) -> float:
    r = int(hex_color[1:3], 16)
    g = int(hex_color[3:5], 16)
    b = int(hex_color[5:7], 16)
    return 0.2126 * _componente_lineal(r) + 0.7152 * _componente_lineal(g) + 0.0722 * _componente_lineal(b)


def _contraste(hex_claro: str, hex_oscuro: str) -> float:
    l1 = _luminancia_relativa(hex_claro)
    l2 = _luminancia_relativa(hex_oscuro)
    claro = max(l1, l2)
    oscuro = min(l1, l2)
    return (claro + 0.05) / (oscuro + 0.05)


def test_contraste_wcag_light_sobre_blanco_y_gris():
    tokens_texto = (
        "texto_primario",
        "texto_secundario",
        "texto_tenue",
        "texto_ayuda",
        "exito",
        "error",
        "naranja_estado",
        "ambar",
        "amarillo_aviso",
    )
    fondos = ("#ffffff", "#eeeeee")
    for token in tokens_texto:
        color_light = tema.color(token, "light")
        for fondo in fondos:
            ratio = _contraste(fondo, color_light)
            assert ratio >= 4.5, f"{token} sobre {fondo}: {ratio}"
    # texto_primario sobre fondo_no_leida light (#d6e6f7)
    ratio = _contraste(ESPERADOS_LIGHT["fondo_no_leida"], tema.color("texto_primario", "light"))
    assert ratio >= 4.5, f"texto_primario sobre fondo_no_leida: {ratio}"


# ── 7: _aplicar_estilo de las 3 vistas Treeview ──────────────────────────

class _FakeStyle:
    def __init__(self, *args, **kwargs):
        self.theme_calls = []
        self.configure_calls = []
        self.map_calls = []

    def theme_use(self, *a, **k):
        self.theme_calls.append((a, dict(k)))

    def configure(self, *a, **k):
        self.configure_calls.append((a, dict(k)))

    def map(self, *a, **k):
        self.map_calls.append((a, dict(k)))


class _FakeTree:
    def __init__(self):
        self.tag_configure_calls = []
        self.configure_calls = []

    def tag_configure(self, *a, **k):
        self.tag_configure_calls.append((a, dict(k)))

    def configure(self, *a, **k):
        self.configure_calls.append((a, dict(k)))


def _instanciar_view_y_fake_style(mod, view_clase):
    view = object.__new__(view_clase)
    view.tree = _FakeTree()
    fake_style = _FakeStyle()
    monkeypatch_placeholder = None
    return view, fake_style


def test_aplicar_estilo_existencias(monkeypatch):
    import src.ui.existencias_view as mod

    assert mod.tema is tema

    view, fake_style = _instanciar_view_y_fake_style(mod, mod.ExistenciasView)
    monkeypatch.setattr(mod.ttk, "Style", _FakeStyle, raising=False)
    # Forzar que ttk.Style(self) devuelva nuestro fake.
    orig_style = mod.ttk.Style

    def _fake_style_constructor(*args, **kwargs):
        return fake_style

    monkeypatch.setattr(mod.ttk, "Style", _fake_style_constructor, raising=False)
    monkeypatch.setattr(tema, "modo_actual", lambda: "dark")
    # Si modo_actual NO estuviera mockeado, _modulo_ctk devolveria Light; como
    # modo_actual esta parcheado a "dark", el parche manda y se resuelve dark.
    monkeypatch.setattr(
        tema, "_modulo_ctk", lambda: SimpleNamespace(get_appearance_mode=lambda: "Light")
    )
    view._aplicar_estilo()
    # Buscar los configure de Treeview y Treeview.Heading y el map de seleccion.
    configs = {args[0]: kwargs for args, kwargs in fake_style.configure_calls}
    maps = {args[0]: kwargs for args, kwargs in fake_style.map_calls}
    assert configs["Treeview"]["background"] == tema.color("fondo_neutro", "dark")
    assert configs["Treeview"]["fieldbackground"] == tema.color("fondo_neutro", "dark")
    assert configs["Treeview"]["foreground"] == tema.color("texto_primario", "dark")
    assert configs["Treeview.Heading"]["background"] == tema.color("fondo_encabezado", "dark")
    assert configs["Treeview.Heading"]["foreground"] == tema.color("texto_primario", "dark")
    assert maps["Treeview"]["background"][0][1] == tema.color("seleccion", "dark")


def test_aplicar_estilo_movimientos(monkeypatch):
    import src.ui.movimientos_view as mod

    assert mod.tema is tema

    view, fake_style = _instanciar_view_y_fake_style(mod, mod.MovimientosView)
    monkeypatch.setattr(mod.ttk, "Style", _FakeStyle, raising=False)

    def _fake_style_constructor(*args, **kwargs):
        return fake_style

    monkeypatch.setattr(mod.ttk, "Style", _fake_style_constructor, raising=False)
    monkeypatch.setattr(tema, "modo_actual", lambda: "dark")
    view._aplicar_estilo()
    configs = {args[0]: kwargs for args, kwargs in fake_style.configure_calls}
    maps = {args[0]: kwargs for args, kwargs in fake_style.map_calls}
    assert configs["Treeview"]["background"] == tema.color("fondo_neutro", "dark")
    assert configs["Treeview"]["foreground"] == tema.color("texto_primario", "dark")
    assert configs["Treeview.Heading"]["background"] == tema.color("fondo_encabezado", "dark")
    assert configs["Treeview.Heading"]["foreground"] == tema.color("texto_primario", "dark")
    assert maps["Treeview"]["background"][0][1] == tema.color("seleccion", "dark")


def test_aplicar_estilo_permanencia_tags(monkeypatch):
    import src.ui.permanencia_view as mod

    assert mod.tema is tema

    view = object.__new__(mod.PermanenciaView)
    view.tree = _FakeTree()
    fake_style = _FakeStyle()

    def _fake_style_constructor(*args, **kwargs):
        return fake_style

    monkeypatch.setattr(mod.ttk, "Style", _fake_style_constructor, raising=False)
    monkeypatch.setattr(tema, "modo_actual", lambda: "dark")
    view._aplicar_estilo()
    configs = {args[0]: kwargs for args, kwargs in fake_style.configure_calls}
    assert configs["Treeview"]["background"] == tema.color("fondo_neutro", "dark")
    assert configs["Treeview.Heading"]["background"] == tema.color("fondo_encabezado", "dark")
    maps_seleccion = {args[0]: kwargs for args, kwargs in fake_style.map_calls}
    assert maps_seleccion["Treeview"]["background"][0][1] == tema.color("seleccion", "dark")
    tags = {args[0] if args else kwargs.get("tag"): kwargs for args, kwargs in view.tree.tag_configure_calls}
    assert "permanencia_ambar" in tags
    assert "permanencia_rojo" in tags
    assert tags["permanencia_ambar"]["foreground"] == tema.color("ambar", "dark")
    assert tags["permanencia_rojo"]["foreground"] == tema.color("error", "dark")


# ── 8: helpers con modo ──────────────────────────────────────────────────

import src.ui.main_window as mw_mod  # noqa: E402
import src.ui.mini_panel as mini_panel_mod  # noqa: E402


def test_celda_disp_pred_con_modo_light_y_default_dark():
    a = {
        "alert_type": "TRANSFERENCIA_INSPECCION_VES",
        "almacen_origen": "VES",
        "almacen_destino": "VES",
        "stock_actual": 100,
        "predespacho_valor": 40,
    }
    # default (sin modo) -> dark exacto, sin llamar CTk.
    disp_txt, disp_color, pred_txt, pred_color = mw_mod._celda_disp_pred(a)
    assert disp_txt == "100"
    assert disp_color == ESPERADOS_DARK["exito"]
    assert pred_txt == "40"
    assert pred_color == ESPERADOS_DARK["ambar"]

    # modo="light" -> pares claros.
    disp_txt, disp_color, pred_txt, pred_color = mw_mod._celda_disp_pred(a, modo="light")
    assert disp_color == ESPERADOS_LIGHT["exito"]
    assert pred_color == ESPERADOS_LIGHT["ambar"]

    # sin almacén -> guion con texto_tenue.
    a_vacio = {"alert_type": "TRANSFERENCIA_INSPECCION_VES", "almacen_origen": "", "almacen_destino": ""}
    _, disp_color, _, pred_color = mw_mod._celda_disp_pred(a_vacio)
    assert disp_color == ESPERADOS_DARK["texto_tenue"]
    assert pred_color == ESPERADOS_DARK["texto_tenue"]


def test_estado_scheduler_con_modo_light_y_default_dark(monkeypatch):
    view = object.__new__(mini_panel_mod.MiniPanel)
    view.tray = SimpleNamespace(
        scheduler=SimpleNamespace(ultimo_error=None, ultimo_exito=True)
    )
    # default -> dark exacto.
    texto, color_estado = view._estado_scheduler()
    assert texto == "● Activo"
    assert color_estado == ESPERADOS_DARK["exito"]
    # modo="light" -> par claro.
    texto, color_estado = view._estado_scheduler(modo="light")
    assert texto == "● Activo"
    assert color_estado == ESPERADOS_LIGHT["exito"]
    # error.
    view.tray.scheduler.ultimo_error = "falló"
    view.tray.scheduler.ultimo_exito = None
    texto, color_estado = view._estado_scheduler()
    assert texto == "● Error"
    assert color_estado == ESPERADOS_DARK["error"]
    # sin scheduler -> iniciando naranja.
    view.tray.scheduler = None
    texto, color_estado = view._estado_scheduler()
    assert texto == "● Iniciando"
    assert color_estado == ESPERADOS_DARK["naranja_estado"]
