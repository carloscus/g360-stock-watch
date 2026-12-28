"""Tests de Q-041 (adaptados de Q-039): columnas de la tabla de alertas,
índices/anchos derivados de COLUMNAS_ALERTAS, valores de fila, helpers de
disponible/predespacho y botón de acción.

Offline, sin Tk real: helpers puros + instancias vía object.__new__ y fakes que
capturan kwargs de grid y de los widgets ctk (sin instanciar CTk reales).
"""

from __future__ import annotations

from types import SimpleNamespace

import src.ui.main_window as mw
import src.ui.menu_bar as mb_mod
from src.ui import tema
from src.ui.main_window import (
    COLUMNAS_ALERTAS,
    PADX_FILA_ALERTA,
    ANCHO_UTIL_ALERTAS,
    _COL_ACCION,
    _COL_DESCRIPCION,
    _COL_DISP_PRED,
    _almacen_alerta,
    _ancla_columna_alerta,
    _celda_disp_pred,
    _disponible_alerta,
    _indice_columna_alerta,
    _predespacho_alerta,
    _texto_boton_leida,
    _texto_umbral_alerta,
    _texto_variacion_alerta,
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
    monkeypatch.setattr(tema, "modo_actual", lambda: "dark")
    return view, fake_ctk


# ── 1: orden y presupuesto de columnas ─────────────────────────────────

def test_columnas_alertas_q041_orden_y_presupuesto():
    assert len(COLUMNAS_ALERTAS) == 9
    assert COLUMNAS_ALERTAS == [
        ("Hora", 64),
        ("Tipo", 104),
        ("SKU", 44),
        ("Descripción", 204),
        ("Almacén", 64),
        ("Variación O/D", 92),
        ("Disp. / Pred.", 112),
        ("Umbral", 54),
        ("", 46),
    ]
    total = sum(ancho for _, ancho in COLUMNAS_ALERTAS)
    assert total == 784
    assert total + 2 * PADX_FILA_ALERTA * len(COLUMNAS_ALERTAS) <= ANCHO_UTIL_ALERTAS
    assert total <= 850


# ── 2: valores de fila ──────────────────────────────────────────────────

def test_valores_fila_alerta_q041_ocho_celdas():
    valores = _valores_fila_alerta(_alerta())
    assert len(valores) == 8
    assert valores[0] == "24/10 14:30"
    assert valores[1] == "TRANSF. INSPEC→VES"
    assert valores[2] == "ABC123"
    assert valores[3] == mw._recortar("x" * 40, 22)
    # Almacén propio: origen en transferencias -> "VES" (código, no nombre).
    assert valores[4] == "VES"
    assert valores[5] == "12 / 5"
    # Celda compuesta "disp / pred": disponible VES=100, predespacho VES=40.
    assert valores[6] == "100 / 40"
    assert valores[7] == "30"


def test_valores_fila_alerta_almacen_destino_en_ingreso():
    # INGRESO_APT: almacén propio = destino (40).
    valores = _valores_fila_alerta(_alerta(alert_type="INGRESO_APT", almacen_origen="", almacen_destino="40"))
    assert valores[4] == "40"
    # INGRESO_VES_EXTERNO: almacén propio = destino (VES).
    valores = _valores_fila_alerta(_alerta(alert_type="INGRESO_VES_EXTERNO", almacen_origen="", almacen_destino="VES"))
    assert valores[4] == "VES"


# ── 3: helpers puros ────────────────────────────────────────────────────

def test_almacen_alerta_origen_en_transferencia():
    assert _almacen_alerta(_alerta(almacen_origen="121", almacen_destino="VES")) == "121"
    assert _almacen_alerta(_alerta(almacen_origen="40", almacen_destino="VES")) == "40"


def test_almacen_alerta_destino_en_ingreso():
    assert _almacen_alerta(_alerta(alert_type="INGRESO_APT", almacen_origen="", almacen_destino="40")) == "40"
    assert _almacen_alerta(_alerta(alert_type="INGRESO_VES_EXTERNO", almacen_origen="", almacen_destino="VES")) == "VES"


def test_almacen_alerta_sin_almacen_guion():
    assert _almacen_alerta(_alerta(almacen_origen="", almacen_destino="")) == "—"


def test_disponible_alerta_origen_en_transferencia():
    # En transferencias es el disponible del ORIGEN (stock_actual del origen).
    assert _disponible_alerta(_alerta(almacen_origen="40", almacen_destino="VES", stock_actual=300)) == 300
    # 121 tiene "disponible" válido -> devuelve stock_actual (100 del fixture).
    assert _disponible_alerta(_alerta(almacen_origen="121", almacen_destino="VES")) == 100
    # 129 tiene disponible válido.
    assert _disponible_alerta(_alerta(almacen_origen="129", almacen_destino="VES", stock_actual=80)) == 80


def test_disponible_alerta_sin_almacen_guion_none():
    assert _disponible_alerta(_alerta(almacen_origen="", almacen_destino="")) is None
    # Almacén desconocido: disponible no válido -> None.
    assert _disponible_alerta(_alerta(almacen_origen="999", almacen_destino="VES")) is None


def test_predespacho_alerta_ves_y_40():
    assert _predespacho_alerta(_alerta(almacen_origen="VES", predespacho_valor=40)) == 40
    assert _predespacho_alerta(_alerta(almacen_origen="40", predespacho_valor=7)) == 7


def test_predespacho_alerta_no_aplicable_none():
    assert _predespacho_alerta(_alerta(alert_type="INGRESO_APT")) is None
    assert _predespacho_alerta(_alerta(alert_type="INGRESO_VES_EXTERNO")) is None
    assert _predespacho_alerta(_alerta(almacen_origen="121")) is None
    assert _predespacho_alerta(_alerta(almacen_origen="129")) is None


def test_celda_disp_pred_colores_y_separador():
    disp_txt, disp_color, pred_txt, pred_color = _celda_disp_pred(
        _alerta(almacen_origen="VES", predespacho_valor=40, stock_actual=100)
    )
    assert disp_txt == "100"
    assert disp_color == tema.color("exito", "dark")
    assert pred_txt == "40"
    assert pred_color == tema.color("ambar", "dark")


def test_celda_disp_pred_guion_cuando_no_aplica():
    disp_txt, disp_color, pred_txt, pred_color = _celda_disp_pred(
        _alerta(alert_type="INGRESO_APT", almacen_origen="", almacen_destino="40")
    )
    # INGRESO_APT: disponible del destino 40 (válido) -> 250 del fixture por defecto.
    assert disp_txt == "100"
    # predespacho no aplica en ingresos -> "—".
    assert pred_txt == "—"
    assert pred_color == tema.color("texto_tenue", "dark")


def test_texto_variacion_alerta_cero_muestra_guion():
    assert _texto_variacion_alerta(_alerta(delta_stock_origen=0, delta_stock_destino=0)) == "—"
    assert _texto_variacion_alerta(_alerta(delta_stock_origen=12.0, delta_stock_destino=5)) == "12 / 5"
    assert _texto_variacion_alerta(_alerta(delta_stock_origen=None, delta_stock_destino=350)) == "— / 350"
    assert _texto_variacion_alerta(_alerta(delta_stock_origen=0, delta_stock_destino=350)) == "0 / 350"


def test_texto_umbral_alerta_cero_muestra_guion():
    assert _texto_umbral_alerta(_alerta(umbral_usado=0)) == "—"
    assert _texto_umbral_alerta(_alerta(umbral_usado=None)) == "—"
    assert _texto_umbral_alerta(_alerta(umbral_usado=30.0)) == "30"


def test_texto_boton_leida():
    assert _texto_boton_leida(1) == "✓"
    assert _texto_boton_leida(0) == "Leída"
    assert _texto_boton_leida(True) == "✓"
    assert _texto_boton_leida(False) == "Leída"


# ── 4: anclas e índices derivados ───────────────────────────────────────

def test_anclas_alertas_q041():
    anclas = [mw._ancla_columna_alerta(i) for i in range(9)]
    # Hora w, Tipo w, SKU w, Descripción w, Almacén w, Variación e, Disp/Pred e, Umbral e, acción e.
    assert anclas == ["w", "w", "w", "w", "w", "e", "e", "e", "e"]
    assert _indice_columna_alerta("Descripción") == _COL_DESCRIPCION == 3
    assert _indice_columna_alerta("Disp. / Pred.") == _COL_DISP_PRED == 6
    assert _COL_ACCION == 8


# ── 5: refrescar con filtro y límite ────────────────────────────────────

def test_refrescar_alertas_q041_filtra_limita_y_reordena(monkeypatch):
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

def test_marcar_leida_q041_con_filtro_remueve_fila(monkeypatch):
    view, _ = _instanciar_mw(monkeypatch)
    view._solo_no_leidas = True
    view._alertas = [{"id": 1, "leida": 0}]
    view.db.obtener_alertas = lambda **kw: [] if kw.get("solo_no_leidas") else [{"id": 1, "leida": 0}]
    refrescado = []
    view._refrescar_alertas = lambda: refrescado.append("refrescar")
    view._refrescar_header = lambda: None
    view.db.marcar_alerta_leida = lambda aid: None

    view._marcar_leida(1)
    assert refrescado == ["refrescar"]


# ── 7: marcar todas con filtro -> tabla vacía y badge global ────────────

def test_marcar_todas_q041_con_filtro_muestra_vacio_y_badge_global(monkeypatch):
    view, _ = _instanciar_mw(monkeypatch)
    view._solo_no_leidas = True
    view._alertas = []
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
    view._refrescar_alertas()
    assert pintado and pintado[-1] == []
    assert view.db.contar_alertas_no_leidas() == 3


# ── 8: pintar alertas: fila no leída acento/bold y botón distinto ───────

def test_pintar_alertas_q041_fila_no_leida_y_boton(monkeypatch):
    # No leída: fg_color acento, font bold, botón "Leída" habilitado con command.
    view, fake_ctk = _instanciar_mw(monkeypatch)
    view._pintar_alertas([_alerta(leida=0)])
    filas = [w for w in fake_ctk.widgets if w.kwargs.get("fg_color") == tema.color("fondo_no_leida", "dark")]
    assert filas, "no se creó fila con fondo de acento (no leída)"
    btns = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "Leída"]
    assert btns, "no se creó el botón Leída"
    btn = btns[-1]
    assert btn.kwargs.get("command") is not None
    assert btn.configure_calls[-1].get("state") == "normal"

    # Leída: fg_color neutro, font normal, botón "✓", deshabilitado, sin command.
    view2, fake_ctk2 = _instanciar_mw(monkeypatch)
    view2._pintar_alertas([_alerta(leida=1)])
    filas = [w for w in fake_ctk2.widgets if w.kwargs.get("fg_color") == tema.color("fondo_neutro", "dark")]
    assert filas, "no se creó fila con fondo neutro (leída)"
    btns = [w for w in fake_ctk2.widgets if w.kwargs.get("text") == "✓"]
    assert btns, "no se creó el botón ✓"
    btn = btns[-1]
    assert btn.configure_calls[-1].get("state") == "disabled"
    assert btn.configure_calls[-1].get("command") is None


# ── 9: construir ui: checkbox y layout derivado ─────────────────────────

def test_construir_ui_q041_checkbox_y_layout_derivado(monkeypatch):
    view, fake_ctk = _instanciar_mw(monkeypatch)
    view._construir_ui()
    # checkbox "Solo no leídas" en header, row=1, column=1
    checks = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "Solo no leídas"]
    assert checks, "no se creó el checkbox Solo no leídas"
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
    # descripcion con weight=1 (columna expansible) en tabla_container y filas
    assert any(
        tag == "columnconfigure"
        and args == (_COL_DESCRIPCION,)
        and kwargs.get("weight") == 1
        for tag, args, kwargs in [g for g in view.tabla_container.grid_calls if len(g) == 3]
    )
    assert len(COLUMNAS_ALERTAS) == 9
