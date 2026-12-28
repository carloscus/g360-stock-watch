"""Tests de Q-041: render de tabla de alertas (main_window) sin Tk real.

Todos los tests son headless: usan helpers puros, instancias vía
`object.__new__` y fakes que capturan kwargs de grid/widgets (sin instanciar
CTk real). Ejercitan el contrato cerrado de Q-041.
"""

from __future__ import annotations

from types import SimpleNamespace

import src.ui.main_window as mw
import src.ui.menu_bar as mb_mod
from src.ui import tema


# ── helpers ──────────────────────────────────────────────────────────────

def _alerta(**extra):
    base = {
        "id": 1,
        "timestamp": "2026-10-24T14:30:00",
        "alert_type": "TRANSFERENCIA_INSPECCION_VES",
        "sku": "ABC123",
        "descripcion": "Descripción de prueba para la alerta",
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


# ── 1: columnas, orden, presupuesto y anclas ───────────────────────────

def test_columnas_q041_orden_presupuesto_y_anclas():
    assert len(mw.COLUMNAS_ALERTAS) == 9
    assert mw.COLUMNAS_ALERTAS == [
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
    total = sum(ancho for _, ancho in mw.COLUMNAS_ALERTAS)
    assert total == 784
    assert total + 2 * mw.PADX_FILA_ALERTA * len(mw.COLUMNAS_ALERTAS) <= mw.ANCHO_UTIL_ALERTAS
    assert mw.ANCHO_UTIL_ALERTAS == 839
    assert mw.PADX_FILA_ALERTA == 2
    # Anclas: w w w w w e e e e
    anclas = [mw._ancla_columna_alerta(i) for i in range(9)]
    assert anclas == ["w", "w", "w", "w", "w", "e", "e", "e", "e"]
    assert mw._COL_ACCION == 8
    assert mw._COL_DESCRIPCION == 3
    assert mw._COL_DISP_PRED == 6


# ── 2: almacén y disponible no rotulan destino en transferencia ─────────

def test_almacen_y_disponible_no_rotulan_destino_en_transferencia():
    # En transferencia el almacén propio es el ORIGEN y el disponible es el del origen.
    a = _alerta(almacen_origen="40", almacen_destino="VES", stock_actual=300)
    assert mw._almacen_alerta(a) == "40"
    assert mw._disponible_alerta(a) == 300
    # No rotula el destino (VES) ni el nombre del almacén.


# ── 3: Disp./Pred. VES colores y separador ──────────────────────────────

def test_disp_pred_ves_colores_y_separador():
    a = _alerta(almacen_origen="VES", predespacho_valor=40, stock_actual=100)
    disp_txt, disp_color, pred_txt, pred_color = mw._celda_disp_pred(a)
    assert disp_txt == "100"
    assert disp_color == tema.color("exito", "dark")
    assert pred_txt == "40"
    assert pred_color == tema.color("ambar", "dark")
    # Forma canónica con separador " / ".
    valores = mw._valores_fila_alerta(a)
    assert valores[6] == "100 / 40"


# ── 4: almacén 129 sin predespacho -> disp / — ──────────────────────────

def test_disp_pred_129_predespacho_guion():
    a = _alerta(almacen_origen="129", almacen_destino="VES", stock_actual=80, predespacho_valor=0)
    assert mw._almacen_alerta(a) == "129"
    # 129 tiene disponible válido.
    assert mw._disponible_alerta(a) == 80
    # 129 no tiene predespacho válido -> None.
    assert mw._predespacho_alerta(a) is None
    disp_txt, _disp_color, pred_txt, pred_color = mw._celda_disp_pred(a)
    assert disp_txt == "80"
    assert pred_txt == "—"
    assert pred_color == tema.color("texto_tenue", "dark")
    assert mw._valores_fila_alerta(a)[6] == "80 / —"


# ── 5: ingresos -> disponible destino y pred guion ──────────────────────

def test_ingresos_disp_disponible_y_pred_guion():
    # INGRESO_APT: almacén propio = destino (40), disponible del destino, pred "—".
    a = _alerta(alert_type="INGRESO_APT", almacen_origen="", almacen_destino="40", stock_actual=250)
    assert mw._almacen_alerta(a) == "40"
    assert mw._disponible_alerta(a) == 250
    assert mw._predespacho_alerta(a) is None
    assert mw._valores_fila_alerta(a)[6] == "250 / —"

    # INGRESO_VES_EXTERNO: almacén propio = destino (VES).
    a = _alerta(alert_type="INGRESO_VES_EXTERNO", almacen_origen="", almacen_destino="VES", stock_actual=500)
    assert mw._almacen_alerta(a) == "VES"
    assert mw._disponible_alerta(a) == 500
    assert mw._predespacho_alerta(a) is None
    assert mw._valores_fila_alerta(a)[6] == "500 / —"


# ── 6: sin almacén propio -> disp / — ───────────────────────────────────

def test_sin_almacen_propio_disp_pred_guion():
    a = _alerta(almacen_origen="", almacen_destino="")
    assert mw._almacen_alerta(a) == "—"
    assert mw._disponible_alerta(a) is None
    assert mw._predespacho_alerta(a) is None
    disp_txt, disp_color, pred_txt, pred_color = mw._celda_disp_pred(a)
    assert disp_txt == "—"
    assert disp_color == tema.color("texto_tenue", "dark")
    assert pred_txt == "—"
    assert pred_color == tema.color("texto_tenue", "dark")
    assert mw._valores_fila_alerta(a)[6] == "— / —"


# ── 7: variación y umbral cero muestran guion ───────────────────────────

def test_variacion_y_umbral_cero_muestran_guion():
    a = _alerta(delta_stock_origen=0, delta_stock_destino=0, umbral_usado=0)
    assert mw._texto_variacion_alerta(a) == "—"
    assert mw._texto_umbral_alerta(a) == "—"
    a = _alerta(delta_stock_origen=None, delta_stock_destino=None, umbral_usado=None)
    assert mw._texto_variacion_alerta(a) == "—"
    assert mw._texto_umbral_alerta(a) == "—"


# ── 8: descripción recorta a 22 ─────────────────────────────────────────

def test_descripcion_recorta_a_22():
    a = _alerta(descripcion="x" * 40)
    assert mw._valores_fila_alerta(a)[3] == mw._recortar("x" * 40, 22)
    assert len(mw._valores_fila_alerta(a)[3]) == 22


# ── 9: celda compuesta headless: anchos y colores ───────────────────────

def test_celda_compuesta_headless_anchos_y_colores(monkeypatch):
    view, fake_ctk = _instanciar_mw(monkeypatch)
    a = _alerta(almacen_origen="VES", predespacho_valor=40, stock_actual=100)
    view._pintar_alertas([a])

    # Buscar el frame de la celda compuesta (columna 6).
    frames = [w for w in fake_ctk.widgets if isinstance(w, _FakeWidget) and w.kwargs.get("width") == 112]
    assert frames, "no se creó el frame de la celda compuesta Disp. / Pred."
    frame = frames[-1]
    assert frame.kwargs.get("height") == 24
    assert frame.kwargs.get("fg_color") == "transparent"
    # El frame va en columna 6 con sticky="w".
    grid_kw = frame.grid_calls[-1][1]
    assert grid_kw.get("column") == 6
    assert grid_kw.get("sticky") == "w"
    # Dentro del frame hay 3 labels: disp (50,e), "/" (12,center), pred (50,w).
    labels_disp = [w for w in fake_ctk.widgets if w.kwargs.get("width") == 50 and w.kwargs.get("anchor") == "e"]
    assert len(labels_disp) >= 1
    assert labels_disp[-1].kwargs.get("text") == "100"
    assert labels_disp[-1].kwargs.get("text_color") == tema.color("exito", "dark")
    labels_div = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "/" and w.kwargs.get("anchor") == "center"]
    assert labels_div, "no se creó el separador '/'"
    assert labels_div[-1].kwargs.get("width") == 12
    assert labels_div[-1].kwargs.get("text_color") == tema.color("texto_tenue", "dark")
    labels_pred = [w for w in fake_ctk.widgets if w.kwargs.get("width") == 50 and w.kwargs.get("anchor") == "w"]
    assert len(labels_pred) >= 1
    assert labels_pred[-1].kwargs.get("text") == "40"
    assert labels_pred[-1].kwargs.get("text_color") == tema.color("ambar", "dark")


# ── 10: fila no leída: acento y botón ───────────────────────────────────

def test_fila_no_leida_acento_y_boton(monkeypatch):
    # No leída: fondo acento #243447, font bold, botón "Leída" habilitado con command.
    view, fake_ctk = _instanciar_mw(monkeypatch)
    view._pintar_alertas([_alerta(leida=0)])
    filas = [w for w in fake_ctk.widgets if w.kwargs.get("fg_color") == tema.color("fondo_no_leida", "dark")]
    assert filas, "no se creó fila con fondo de acento"
    labels_negrita = [w for w in fake_ctk.widgets if w.kwargs.get("font") == ("Segoe UI", 11, "bold")]
    assert labels_negrita, "no hay labels en negrita para fila no leída"
    btns = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "Leída"]
    assert btns, "no se creó el botón Leída"
    btn = btns[-1]
    assert btn.kwargs.get("command") is not None
    assert btn.configure_calls[-1].get("state") == "normal"

    # Leída: fondo neutro #2b2b2b, font normal, botón "✓" deshabilitado sin command.
    view2, fake_ctk2 = _instanciar_mw(monkeypatch)
    view2._pintar_alertas([_alerta(leida=1)])
    filas = [w for w in fake_ctk2.widgets if w.kwargs.get("fg_color") == tema.color("fondo_neutro", "dark")]
    assert filas, "no se creó fila con fondo neutro"
    labels_normal = [w for w in fake_ctk2.widgets if w.kwargs.get("font") == ("Segoe UI", 11)]
    assert labels_normal, "no hay labels normales para fila leída"
    btns = [w for w in fake_ctk2.widgets if w.kwargs.get("text") == "✓"]
    assert btns, "no se creó el botón ✓"
    btn = btns[-1]
    assert btn.configure_calls[-1].get("state") == "disabled"
    assert btn.configure_calls[-1].get("command") is None


# ── 11: header: altura filas y checkbox ─────────────────────────────────

def test_header_q041_altura_filas_y_checkbox(monkeypatch):
    view, fake_ctk = _instanciar_mw(monkeypatch)
    view._construir_ui()
    # Header altura 84.
    assert view.header.kwargs.get("height") == 84
    # Dos filas de 36 con peso.
    row_calls = [g for g in view.header.grid_calls if g[0] == "rowconfigure"]
    assert any(args == (0,) and kwargs.get("minsize") == 36 and kwargs.get("weight") == 1 for _tag, args, kwargs in row_calls)
    assert any(args == (1,) and kwargs.get("minsize") == 36 and kwargs.get("weight") == 1 for _tag, args, kwargs in row_calls)
    # Checkbox "Solo no leídas" en row=1, col=1, pady=(0,4).
    checks = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "Solo no leídas"]
    assert checks
    chk = checks[-1]
    grid_kw = chk.grid_calls[-1][1]
    assert grid_kw.get("row") == 1
    assert grid_kw.get("column") == 1
    assert grid_kw.get("pady") == (0, 4)
    # lbl_estado pady=(8,0), lbl_ultima pady=(0,8).
    estado = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "● Iniciando"]
    assert estado
    assert estado[-1].grid_calls[-1][1].get("pady") == (8, 0)
    ultima = [w for w in fake_ctk.widgets if w.kwargs.get("text") == "Última actualización: —"]
    assert ultima
    assert ultima[-1].grid_calls[-1][1].get("pady") == (0, 8)


# ── 12: orden: índices de claves y nulos al final ───────────────────────

def test_orden_q041_indices_claves_y_nulos_al_final():
    view = object.__new__(mw.MainWindow)
    a_con_disp = {"id": 1, "stock_actual": 100, "almacen_origen": "40", "almacen_destino": "VES"}
    a_sin_disp = {"id": 2, "stock_actual": None, "almacen_origen": "121", "almacen_destino": "VES"}

    # Índice 6 = disponible: 100 antes que None (nulos al final en asc).
    ordenada = mw.ordenar_filas([a_sin_disp, a_con_disp], view._valor_alerta(6), inverso=False)
    assert [a["id"] for a in ordenada] == [1, 2]
    # Índice 6 desc: None sube al inicio.
    ordenada = mw.ordenar_filas([a_con_disp, a_sin_disp], view._valor_alerta(6), inverso=True)
    assert [a["id"] for a in ordenada] == [2, 1]
    # Índice 4 = almacén (texto).
    ordenada = mw.ordenar_filas(
        [{"id": 3, "almacen_origen": "VES", "almacen_destino": ""},
         {"id": 4, "almacen_origen": "121", "almacen_destino": ""}],
        view._valor_alerta(4), inverso=False,
    )
    assert [a["id"] for a in ordenada] == [4, 3]  # "121" < "VES"
