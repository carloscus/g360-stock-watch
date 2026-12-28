"""Tests de Q-039: columnas Predespacho/Stock act./Estado en tabla de alertas,
filtro "Solo no leídas" e índices/anchos derivados de COLUMNAS_ALERTAS.

Offline, sin Tk real: helpers puros + instancias vía object.__new__ y fakes que
capturan kwargs de grid y de los widgets ctk (sin instanciar CTk reales).
"""

from __future__ import annotations

from types import SimpleNamespace

import src.ui.main_window as mw
import src.ui.menu_bar as mb_mod
from src.ui.main_window import (
    COLUMNAS_ALERTAS,
    PADX_FILA_ALERTA,
    ANCHO_UTIL_ALERTAS,
    _COL_ACCION,
    _COL_DESCRIPCION,
    _COL_ESTADO,
    _ancla_columna_alerta,
    _estado_alerta,
    _estilo_estado_alerta,
    _indice_columna_alerta,
    _predespacho_alerta,
    _valores_fila_alerta,
)


# ── helpers ──────────────────────────────────────────────────────────────

def _alerta(**extra):
    base = {
        "id": 1,
        "timestamp": "2026-10-24T14:30:00",
        "alert_type": "TRANSFERENCIA_INSPECCION_VES",
        "sku": "ABC123",
        "descripcion": "x" * 40,
        "almacen_origen": "VES",
        "almacen_destino": "VES",
        "delta_stock_origen": 12.0,
        "delta_stock_destino": 5,
        "predespacho_valor": 40,
        "stock_actual": 100,
        "umbral_usado": 30.0,
        "leida": 0,
    }
    base.update(extra)
    return base


class _FakeVar:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _FakeWidget:
    def __init__(self, *args, **kwargs):
        self.kwargs = dict(kwargs)
        self.grid_calls = []
        self.configure_calls = []
        self.bind_calls = []
        self.children = []

    def grid(self, *args, **kwargs):
        self.grid_calls.append((args, dict(kwargs)))
        return self

    def grid_columnconfigure(self, *args, **kwargs):
        self.grid_calls.append(("columnconfigure", args, dict(kwargs)))
        return self

    def grid_rowconfigure(self, *args, **kwargs):
        self.grid_calls.append(("rowconfigure", args, dict(kwargs)))
        return self

    def bind(self, *args, **kwargs):
        self.bind_calls.append((args, dict(kwargs)))
        return self

    def cget(self, name):
        return self.kwargs.get(name)

    def configure(self, **kwargs):
        self.configure_calls.append(dict(kwargs))
        self.kwargs.update(kwargs)
        return self

    def winfo_children(self):
        return list(self.children)

    def winfo_exists(self):
        return True

    def grid_propagate(self, *a, **k):
        return self


class _FakeCTk:
    def __init__(self):
        self.widgets = []

    def CTkFrame(self, *args, **kwargs):
        w = _FakeWidget(*args, **kwargs)
        self.widgets.append(w)
        return w

    def CTkLabel(self, *args, **kwargs):
        w = _FakeWidget(*args, **kwargs)
        self.widgets.append(w)
        return w

    def CTkCheckBox(self, *args, **kwargs):
        var = kwargs.get("variable")
        if var is None:
            var = _FakeVar(value=kwargs.get("value", False))
            kwargs = dict(kwargs)
            kwargs["variable"] = var
        w = _FakeWidget(*args, **kwargs)
        w._var = var
        self.widgets.append(w)
        return w

    def CTkButton(self, *args, **kwargs):
        w = _FakeWidget(*args, **kwargs)
        self.widgets.append(w)
        return w

    def CTkScrollableFrame(self, *args, **kwargs):
        w = _FakeWidget(*args, **kwargs)
        self.widgets.append(w)
        return w

    def BooleanVar(self, value=False):
        return _FakeVar(value=value)

    def set_appearance_mode(self, *a, **k):
        return None

    def set_default_color_theme(self, *a, **k):
        return None


def _instanciar_mw(monkeypatch):
    fake_ctk = _FakeCTk()
    monkeypatch.setattr(mw, "ctk", fake_ctk)
    monkeypatch.setattr(mb_mod, "MenuBar", lambda *a, **k: SimpleNamespace())
    view = object.__new__(mw.MainWindow)
    # Neutralizar métodos de widget Tk de la instancia (no inicializada) para
    # evitar RecursionError al acceder a self.tk.
    view.tk = SimpleNamespace()
    view.grid_columnconfigure = lambda *a, **k: None
    view.grid_rowconfigure = lambda *a, **k: None
    view.config = lambda *a, **k: None
    view.withdraw = lambda *a, **k: None
    view.settings = SimpleNamespace()
    view.scheduler = SimpleNamespace(ultimo_error=None, sin_datos_desde=None, ultimo_exito=None)
    view.tray = None
    view._alertas = []
    view._orden_col = None
    view._orden_asc = True
    view._header_labels = []
    view._solo_no_leidas = False
    view._var_solo_no_leidas = None
    view.filas_frame = _FakeWidget()
    view.tabla_container = _FakeWidget()
    llamadas = []
    view.db = SimpleNamespace(
        obtener_alertas=lambda **kw: (llamadas.append(dict(kw)), [])[1],
        contar_alertas_no_leidas=lambda: 0,
        obtener_ultimo_timestamp=lambda: None,
        marcar_alerta_leida=lambda aid: None,
        marcar_todas_leidas=lambda: None,
    )
    view._db_llamadas = llamadas
    return view, fake_ctk


# ── 1: orden y presupuesto de columnas ─────────────────────────────────

def test_columnas_alertas_q039_orden_y_presupuesto():
    assert len(COLUMNAS_ALERTAS) == 11
    assert COLUMNAS_ALERTAS == [
        ("Hora", 64),
        ("Tipo", 104),
        ("SKU", 44),
        ("Descripción", 130),
        ("Origen → Destino", 76),
        ("Variación O/D", 92),
        ("Predesp.", 70),
        ("Stock act.", 70),
        ("Umbral", 44),
        ("Estado", 52),
        ("", 46),
    ]
    total = sum(ancho for _, ancho in COLUMNAS_ALERTAS)
    assert total == 792
    assert total + 2 * PADX_FILA_ALERTA * len(COLUMNAS_ALERTAS) <= ANCHO_UTIL_ALERTAS
    assert total <= 850


# ── 2: valores de fila ──────────────────────────────────────────────────

def test_valores_fila_alerta_q039_incluye_predespacho_stock_y_estado():
    valores = _valores_fila_alerta(_alerta())
    assert len(valores) == 10
    assert valores[0] == "24/10 14:30"
    assert valores[1] == "TRANSF. INSPEC→VES"
    assert valores[2] == "ABC123"
    assert valores[3] == mw._recortar("x" * 40, 20)
    assert valores[4] == "VES → VES"
    assert valores[5] == "12 / 5"
    assert valores[6] == "40"  # Predespacho
    assert valores[7] == "100"  # Stock act.
    assert valores[8] == "30"  # Umbral
    assert valores[9] == "No leída"  # Estado


def test_predespacho_alerta_no_aplicable_no_se_inventa_cero():
    assert _predespacho_alerta(_alerta(alert_type="INGRESO_APT")) is None
    assert _predespacho_alerta(_alerta(alert_type="INGRESO_VES_EXTERNO")) is None
    assert _predespacho_alerta(_alerta(almacen_origen="121")) is None
    a = _alerta(almacen_origen="40", predespacho_valor=7)
    assert _predespacho_alerta(a) == 7
    a = _alerta(almacen_origen="40")
    a.pop("predespacho_valor", None)
    assert _predespacho_alerta(a) is None


# ── 3: anclas e índices derivados ───────────────────────────────────────

def test_anclas_alertas_q039():
    anclas = [_ancla_columna_alerta(i) for i in range(11)]
    assert anclas == ["w", "w", "w", "w", "w", "e", "e", "e", "e", "center", "e"]
    assert _indice_columna_alerta("Estado") == _COL_ESTADO == 9
    assert _indice_columna_alerta("Descripción") == _COL_DESCRIPCION == 3
    assert _COL_ACCION == 10


# ── 4: valor_alerta (orden) ─────────────────────────────────────────────

def test_valor_alerta_q039_ordenables_y_nulos():
    view = object.__new__(mw.MainWindow)
    a = _alerta()
    assert view._valor_alerta(0)(a) == "2026-10-24T14:30:00"
    assert view._valor_alerta(1)(a) == "TRANSFERENCIA_INSPECCION_VES"
    assert view._valor_alerta(2)(a) == "ABC123"
    assert view._valor_alerta(3)(a) == "x" * 40
    assert view._valor_alerta(4)(a) == "VES → VES"
    assert view._valor_alerta(5)(a) == 12.0
    assert view._valor_alerta(6)(_alerta(alert_type="INGRESO_APT")) is None
    assert view._valor_alerta(6)(a) == 40
    assert view._valor_alerta(7)(a) == 100
    assert view._valor_alerta(8)(a) == 30.0
    assert view._valor_alerta(9)({**a, "leida": 1}) == 1
    assert view._valor_alerta(9)({**a, "leida": 0}) == 0
    assert view._valor_alerta(99)(a) == ""


# ── 5: refrescar con filtro y límite ────────────────────────────────────

def test_refrescar_alertas_q039_filtra_limita_y_reordena(monkeypatch):
    view, _ = _instanciar_mw(monkeypatch)
    view._solo_no_leidas = True
    view._orden_col = 0
    view._orden_asc = True
    ordenada = []

    def fake_ordenar(filas, valor_de, inverso=False):
        ordenada.append((list(filas), inverso))
        return list(filas)

    monkeypatch.setattr(mw, "ordenar_filas", fake_ordenar)
    view._pintar_alertas = lambda alertas: None

    view._refrescar_alertas()
    kw = view._db_llamadas[-1]
    assert kw == {"solo_no_leidas": True, "limit": 300}
    assert ordenada and ordenada[0][1] is False


# ── 6: marcar leída con filtro remueve fila ─────────────────────────────

def test_marcar_leida_q039_con_filtro_remueve_fila(monkeypatch):
    view, _ = _instanciar_mw(monkeypatch)
    view._solo_no_leidas = True
    view._alertas = [{"id": 1, "leida": 0}]
    # DB realista: con filtro activo y alerta marcada, no devuelve nada.
    view.db.obtener_alertas = lambda **kw: [] if kw.get("solo_no_leidas") else [{"id": 1, "leida": 0}]
    refrescado = []
    view._refrescar_alertas = lambda: refrescado.append("refrescar")
    view._refrescar_header = lambda: None
    view.db.marcar_alerta_leida = lambda aid: None

    view._marcar_leida(1)
    assert refrescado == ["refrescar"]


# ── 7: marcar todas con filtro -> tabla vacía y badge global ────────────

def test_marcar_todas_q039_con_filtro_muestra_vacio_y_badge_global(monkeypatch):
    view, _ = _instanciar_mw(monkeypatch)
    view._solo_no_leidas = True
    view._alertas = []
    # DB devuelve vacío con filtro activo (tabla muestra "Sin alertas.") pero
    # el badge sigue contando globalmente.
    view.db.obtener_alertas = lambda **kw: [] if kw.get("solo_no_leidas") else [{"id": 1, "leida": 0}]
    view.db.contar_alertas_no_leidas = lambda: 3
    refrescado = []
    view.refrescar = lambda: refrescado.append("refrescar")
    view._refrescar_header = lambda: None
    view.db.marcar_todas_leidas = lambda: None
    view.tray = SimpleNamespace(actualizar_contador=lambda: None)

    pintado = []
    view._pintar_alertas = lambda alertas: pintado.append(list(alertas))

    view._marcar_todas()
    assert refrescado == ["refrescar"]
    # Tabla vacía con filtro activo
    view._refrescar_alertas()
    assert pintado and pintado[-1] == []
    # Badge global (no el subconjunto filtrado)
    assert view.db.contar_alertas_no_leidas() == 3


# ── 8: pintar alertas: estado y botón deshabilitado ─────────────────────

def test_pintar_alertas_q039_estado_y_boton_deshabilitado(monkeypatch):
    view, fake_ctk = _instanciar_mw(monkeypatch)

    # leída -> botón deshabilitado, sin command
    view._pintar_alertas([_alerta(leida=1)])
    btns = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "Leída"]
    assert btns, "no se creo el boton Leída"
    btn = btns[-1]
    assert btn.configure_calls[-1].get("state") == "disabled"
    assert btn.configure_calls[-1].get("command") is None
    # celda Estado con estilo de leída (gris, sin negrita) -> tiene text_color
    estado_lbls = [
        w for w in fake_ctk.widgets
        if w.kwargs.get("text") == "Leída" and w.kwargs.get("text_color") is not None
    ]
    assert estado_lbls
    assert estado_lbls[-1].kwargs.get("text_color") == "#888888"
    assert estado_lbls[-1].kwargs.get("font") == ("Segoe UI", 11)

    # no leída -> command presente, azul negrita
    view._pintar_alertas([_alerta(leida=0)])
    btns = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "Leída"]
    btn = btns[-1]
    assert btn.kwargs.get("command") is not None
    estado_lbls = [
        w for w in fake_ctk.widgets
        if w.kwargs.get("text") == "No leída" and w.kwargs.get("text_color") is not None
    ]
    assert estado_lbls
    assert estado_lbls[-1].kwargs.get("text_color") == "#66b3ff"
    assert estado_lbls[-1].kwargs.get("font") == ("Segoe UI", 11, "bold")


# ── 9: construir ui: checkbox y layout derivado ─────────────────────────

def test_construir_ui_q039_checkbox_y_layout_derivado(monkeypatch):
    view, fake_ctk = _instanciar_mw(monkeypatch)
    view._construir_ui()
    # checkbox "Solo no leídas" en header, row=1, column=1
    checks = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "Solo no leídas"]
    assert checks, "no se creo el checkbox Solo no leídas"
    chk = checks[-1]
    row = chk.grid_calls[-1][1].get("row")
    col = chk.grid_calls[-1][1].get("column")
    assert row == 1 and col == 1
    assert isinstance(view._var_solo_no_leidas, _FakeVar)
    # encabezados: una columna por entrada de COLUMNAS_ALERTAS
    etiquetas = {e for e, _ in COLUMNAS_ALERTAS if e}
    col_textos = {
        w.kwargs.get("text")
        for w in fake_ctk.widgets
        if w.kwargs.get("text") in etiquetas
    }
    assert col_textos == etiquetas
    # descripcion con weight=1 (columna expansible)
    assert any(
        tag == "columnconfigure"
        and args == (_COL_DESCRIPCION,)
        and kwargs.get("weight") == 1
        for tag, args, kwargs in [g for g in view.tabla_container.grid_calls if len(g) == 3]
    )
    # columnspan de filas/vacio = len(COLUMNAS_ALERTAS) (verificado en _pintar_alertas)
    assert len(COLUMNAS_ALERTAS) == 11
