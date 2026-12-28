"""Tests de los fixes Q-011b (existencias, movimientos, histórico,
permanencias y mini panel).

Offline, sin Tk real: helpers puros, instancias vía __new__ y fakes que
registran los argumentos recibidos (labels, anclas, binds, botones, textos).
"""

from __future__ import annotations

from types import SimpleNamespace

import src.ui.existencias_view as ev
import src.ui.history_view as hv
import src.ui.mini_panel as mp
import src.ui.movimientos_view as mv
import src.ui.permanencia_view as pv


class _RecLabel:
    """Label falso que registra configure/grid."""

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs
        self.configured = []
        self.grid_calls = []
        self.grid_removed = 0

    def configure(self, **kwargs):
        self.configured.append(kwargs)

    def grid(self, *args, **kwargs):
        self.grid_calls.append((args, kwargs))

    def grid_remove(self):
        self.grid_removed += 1


class _FakeTree:
    """Treeview falso: registra headings, columnas y filas insertadas."""

    def __init__(self, *args, **kwargs):
        self.headings = {}
        self.columns = {}
        self.rows = []
        self.grid_calls = 0

    def heading(self, col, **kwargs):
        self.headings[col] = kwargs

    def column(self, col, **kwargs):
        self.columns[col] = kwargs

    def grid(self, *args, **kwargs):
        self.grid_calls += 1

    def configure(self, **kwargs):
        pass

    def yview(self, *args):
        pass

    def xview(self, *args):
        pass

    def get_children(self):
        return ()

    def delete(self, item):
        pass

    def insert(self, parent, index, values=None, tags=None):
        self.rows.append((values, tags))


# ── existencias (B1, B2, H5, H9/B8) ────────────────────────────────────

def test_existencias_texto_ultimo_snapshot_canonico():
    assert ev._texto_ultimo_snapshot("2026-10-24T14:30:00") == (
        "Último snapshot: 24/10 14:30"
    )
    assert ev._texto_ultimo_snapshot(None) == "Último snapshot: —"
    assert ev._texto_ultimo_snapshot("basura") == "Último snapshot: basura"


def test_existencias_texto_vacio_literal():
    assert ev._texto_vacio("121") == "Sin datos para el almacén 121."
    assert ev._texto_vacio("40") == "Sin datos para el almacén 40."


def test_existencias_anclas_solo_columnas_numericas_derecha():
    for col in ("disponible", "predespacho", "disponible_ves", "predespacho_ves"):
        assert ev._ancla_columna(col) == "e"
    for col in ("sku", "descripcion", "um"):
        assert ev._ancla_columna(col) == "w"


def _fake_tk_existencias():
    created = {"labels": [], "entries": [], "buttons": [], "trees": []}

    class Frame:
        def __init__(self, *args, **kwargs):
            pass

        def grid(self, *args, **kwargs):
            pass

        def grid_columnconfigure(self, *args, **kwargs):
            pass

    class Label:
        def __init__(self, *args, **kwargs):
            created["labels"].append(kwargs)

        def grid(self, *args, **kwargs):
            pass

    class Entry(_RecLabel):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created["entries"].append(self)

        def bind(self, sequence=None, func=None, **kwargs):
            self.bindings = getattr(self, "bindings", [])
            self.bindings.append((sequence, func))

        def get(self):
            return ""

    class Button:
        def __init__(self, *args, **kwargs):
            created["buttons"].append(kwargs)

        def grid(self, *args, **kwargs):
            pass

    class Scrollbar:
        def __init__(self, *args, **kwargs):
            pass

        def grid(self, *args, **kwargs):
            pass

        def set(self, *args, **kwargs):
            pass

    class Treeview(_FakeTree):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created["trees"].append(self)

    fake_tk = SimpleNamespace(
        Frame=Frame, Label=Label, Entry=Entry, Button=Button,
        Scrollbar=Scrollbar, END="end", TclError=Exception,
    )
    fake_ttk = SimpleNamespace(Treeview=Treeview)
    return fake_tk, fake_ttk, created


def test_existencias_ui_un_solo_boton_y_return_en_busqueda(monkeypatch):
    fake_tk, fake_ttk, created = _fake_tk_existencias()
    monkeypatch.setattr(ev, "tk", fake_tk)
    monkeypatch.setattr(ev, "ttk", fake_ttk)

    view = ev.ExistenciasView.__new__(ev.ExistenciasView)
    view.settings = SimpleNamespace(almacen_vista_defecto="121")
    view.db = SimpleNamespace()
    view._filas = []
    view._orden_col = None
    view._orden_asc = True
    view.grid_columnconfigure = lambda *a, **k: None
    view.grid_rowconfigure = lambda *a, **k: None
    cargas = []
    view._cargar = lambda: cargas.append(True)

    view._construir_ui()

    # Etiqueta "Buscar:" se conserva; solo queda el botón "Actualizar".
    assert any(lbl.get("text") == "Buscar:" for lbl in created["labels"])
    assert [b["text"] for b in created["buttons"]] == ["Actualizar"]
    assert all(b["text"] != "Buscar" for b in created["buttons"])

    # <Return> en la entrada ejecuta la misma acción que el botón.
    entry = created["entries"][0]
    assert [seq for seq, _fn in entry.bindings] == ["<Return>"]
    entry.bindings[0][1](None)
    created["buttons"][0]["command"]()
    assert cargas == [True, True]

    # Anclas: numéricas a la derecha; texto a la izquierda (121).
    tree = created["trees"][0]
    anchos = ev._columnas_para("121")[0]
    for col in anchos:
        esperado = "e" if col in (
            "disponible", "disponible_ves", "predespacho_ves"
        ) else "w"
        assert tree.columns[col]["anchor"] == esperado
    assert tree.headings["disponible_ves"]["text"] == "Disponible VES"
    assert tree.headings["predespacho_ves"]["text"] == "Predesp. VES"


def test_existencias_pintar_vacio_y_valores():
    view = ev.ExistenciasView.__new__(ev.ExistenciasView)
    view.settings = SimpleNamespace(almacen_vista_defecto="40")
    (
        view._columnas,
        view._encabezados,
        view._anchos,
    ) = ev._columnas_para("40")
    view._orden_col = None
    view._orden_asc = True
    view.tree = _FakeTree()
    view.lbl_vacio = _RecLabel()

    view._pintar([])
    assert view.lbl_vacio.configured[-1]["text"] == "Sin datos para el almacén 40."
    assert len(view.lbl_vacio.grid_calls) == 1

    view._pintar([
        {"sku": "A", "descripcion": "d", "um": "u",
         "disponible": 10, "predespacho": None},
    ])
    assert view.tree.rows == [(("A", "d", "u", 10, "—"), None)]
    assert view.lbl_vacio.grid_removed == 1


# ── movimientos (B3, H12; B8/H9) ──────────────────────────────────────

def test_movimientos_anclas_solo_columnas_numericas_derecha():
    for col in ("delta_o", "delta_d", "ratio", "predespacho"):
        assert mv._ancla_columna(col) == "e"
    for col in ("hora", "sku", "descripcion", "origen_destino"):
        assert mv._ancla_columna(col) == "w"


def test_movimientos_texto_vacio_literal():
    assert mv._texto_vacio("24h") == "Sin movimientos en el periodo (24h)."
    assert mv._texto_vacio("7d") == "Sin movimientos en el periodo (7d)."
    assert mv._texto_vacio("todo") == "Sin movimientos en el periodo (todo)."


def test_movimientos_actualizar_lbl_periodo_usa_helper():
    for periodo, esperado in (
        ("24h", "Últimas 24 horas"),
        ("7d", "Últimos 7 días"),
        ("todo", "Todo"),
    ):
        view = mv.MovimientosView.__new__(mv.MovimientosView)
        view.combo_periodo = SimpleNamespace(get=lambda p=periodo: p)
        view.lbl_periodo = _RecLabel()
        view._actualizar_lbl_periodo()
        assert view.lbl_periodo.configured[-1]["text"] == esperado


def _vista_movimientos_sin_tk(periodo: str, filas: list[dict]):
    view = mv.MovimientosView.__new__(mv.MovimientosView)
    view.db = SimpleNamespace()
    view.combo_periodo = SimpleNamespace(get=lambda: periodo)
    view.lbl_periodo = _RecLabel()
    view.lbl_vacio = _RecLabel()
    view.tree = _FakeTree()
    view._columnas = (
        "hora", "sku", "descripcion", "origen_destino",
        "delta_o", "delta_d", "ratio", "predespacho",
    )
    view._encabezados = mv.ENCABEZADOS_MOVIMIENTOS
    view._anchos = mv.ANCHOS_MOVIMIENTOS
    view._orden_col = None
    view._orden_asc = True
    view._filas = []
    return view


def test_movimientos_cargar_actualiza_etiqueta_y_vacio(monkeypatch):
    consultas = []
    monkeypatch.setattr(
        mv.consultas,
        "obtener_movimientos",
        lambda db, periodo=None, limit=None: consultas.append((periodo, limit)) or [],
    )
    view = _vista_movimientos_sin_tk("7d", [])

    view._cargar()

    assert consultas == [("7d", 2000)]
    assert view.lbl_periodo.configured[-1]["text"] == "Últimos 7 días"
    assert view.lbl_vacio.configured[-1]["text"] == (
        "Sin movimientos en el periodo (7d)."
    )
    assert view.tree.rows == []


def test_movimientos_fmt_ts_y_fila_canonica():
    assert mv.MovimientosView._fmt_ts("2026-10-24T14:30:00") == "24/10 14:30"
    assert mv.MovimientosView._fmt_ts("basura") == "basura"
    assert mv.MovimientosView._fmt_ts("") == ""
    assert mv.MovimientosView._fmt_ts(None) == ""


# ── histórico (B4, B5; B8/H9) ─────────────────────────────────────────

def test_history_fecha_canonica_y_guion_121():
    assert hv._valor_celda(
        {"timestamp": "2026-10-24T14:30:00"}, "timestamp"
    ) == "24/10 14:30"
    assert hv._valor_celda({"timestamp": "basura"}, "timestamp") == "basura"
    assert hv._valor_celda({"timestamp": None}, "timestamp") == "—"
    fila_121 = {"almacen": "121", "predespacho": 5, "disponible": 10}
    assert hv._valor_celda(fila_121, "predespacho") == "—"
    assert hv._valor_celda(fila_121, "disponible") == 10


def test_history_anclas_solo_columnas_numericas_derecha():
    assert hv._ancla_columna("predespacho") == "e"
    assert hv._ancla_columna("disponible") == "e"
    for col in ("timestamp", "sku", "almacen", "descripcion", "um",
                "linea", "grupo", "tipo", "familia"):
        assert hv._ancla_columna(col) == "w"


def test_history_texto_vacio_literal():
    assert hv._texto_vacio() == "Sin datos para los filtros aplicados."


def _vista_history_sin_tk():
    view = hv.HistoryView.__new__(hv.HistoryView)
    view._columnas = hv.COLUMNAS
    view._encabezados = {
        col: col for col in hv.COLUMNAS
    }
    view._anchos = {col: 80 for col in hv.COLUMNAS}
    view._orden_col = None
    view._orden_asc = True
    view.tree = _FakeTree()
    view.lbl_vacio = _RecLabel()
    return view


def test_history_pintar_vacio_y_fila_con_fecha():
    view = _vista_history_sin_tk()
    view._pintar([])
    assert view.lbl_vacio.configured[-1]["text"] == (
        "Sin datos para los filtros aplicados."
    )
    assert len(view.lbl_vacio.grid_calls) == 1

    fila = {
        "timestamp": "2026-10-24T14:30:00", "sku": "A", "almacen": "121",
        "predespacho": 5, "disponible": 10, "descripcion": "d", "um": "u",
        "linea": "l", "grupo": "g", "tipo": "t", "familia": "f",
    }
    view._pintar([fila])
    assert view.tree.rows == [
        (("24/10 14:30", "A", "121", "—", 10, "d", "u", "l", "g", "t", "f"), None)
    ]
    assert view.lbl_vacio.grid_removed == 1


# ── permanencias (B6, H12; B8 no aplica) ──────────────────────────────

def test_permanencia_texto_vacio_literal():
    assert pv._texto_vacio("todo") == "Sin permanencias en el periodo (todo)."
    assert pv._texto_vacio("24h") == "Sin permanencias en el periodo (24h)."


def test_permanencia_actualizar_lbl_periodo_delega_en_helper():
    for periodo, esperado in (
        ("24h", "Últimas 24 horas"),
        ("7d", "Últimos 7 días"),
        ("todo", "Todo"),
    ):
        view = pv.PermanenciaView.__new__(pv.PermanenciaView)
        view.combo_periodo = SimpleNamespace(get=lambda p=periodo: p)
        view.lbl_periodo = _RecLabel()
        view._actualizar_lbl_periodo()
        assert view.lbl_periodo.configured[-1]["text"] == esperado


def test_permanencia_fmt_ts_acepta_none_y_basura():
    assert pv.PermanenciaView._fmt_ts("2026-10-24T14:30:00") == "24/10 14:30"
    assert pv.PermanenciaView._fmt_ts("basura") == "basura"
    assert pv.PermanenciaView._fmt_ts(None) == ""
    assert pv.PermanenciaView._fmt_ts("") == ""


def _vista_permanencia_sin_tk(periodo: str):
    view = pv.PermanenciaView.__new__(pv.PermanenciaView)
    view.combo_periodo = SimpleNamespace(get=lambda: periodo)
    view._columnas = ("sku", "descripcion", "ingreso", "salida", "duracion", "estado")
    view._encabezados = {
        "sku": "SKU", "descripcion": "Descripción", "ingreso": "Ingreso",
        "salida": "Salida", "duracion": "Duración", "estado": "Estado",
    }
    view._orden_col = None
    view._orden_asc = True
    view.tree = _FakeTree()
    view.lbl_vacio = _RecLabel()
    return view


def test_permanencia_pintar_vacio_y_fila():
    view = _vista_permanencia_sin_tk("todo")
    view._pintar([])
    assert view.lbl_vacio.configured[-1]["text"] == (
        "Sin permanencias en el periodo (todo)."
    )
    assert len(view.lbl_vacio.grid_calls) == 1

    fila = {
        "sku": "A", "descripcion": "d", "ingreso": "2026-10-24T14:30:00",
        "salida": None, "texto": "2h", "estado": "En inspeccion",
    }
    view._pintar([fila])
    assert view.tree.rows == [
        (("A", "d", "24/10 14:30", "—", "2h", "En inspeccion"), ())
    ]
    assert view.lbl_vacio.grid_removed == 1


def test_permanencia_no_tiene_columnas_numericas_b8():
    """H9: permanencia no tiene columnas numéricas -> B8 no aplica ahi."""
    assert not hasattr(pv, "COLUMNAS_NUMERICAS_PERMANENCIA")
    assert not hasattr(pv, "_ancla_columna")


# ── mini panel (B7, H1, H2, H3, H4) ───────────────────────────────────

def test_mini_panel_formatear_alerta_etiqueta_legible():
    fila = {
        "timestamp": "2026-10-24T14:30:00",
        "alert_type": "INGRESO_APT",
        "sku": "Z1",
    }
    assert mp._formatear_alerta(fila) == "24/10 14:30 · INGRESO APT(40) · Z1"


def test_mini_panel_formatear_alerta_fecha_invalida_y_vacia():
    invalida = {"timestamp": "basura", "alert_type": "ENVIO_VES_121", "sku": "S"}
    assert mp._formatear_alerta(invalida) == "basura · ENVÍO VES→121 · S"
    sin_ts = {"alert_type": "PREDESPACHO_ALTO", "sku": "Q"}
    assert mp._formatear_alerta(sin_ts) == " · PREDESPACHO ALTO · Q"
    none_ts = {"timestamp": None, "alert_type": "QUIEBRE", "sku": "K"}
    assert mp._formatear_alerta(none_ts) == " · QUIEBRE · K"


def test_mini_panel_constantes_dimension_y_margen():
    assert mp.ANCHO == 400
    assert mp.ALTO == 300
    assert mp.MARGEN == 24
    assert mp.TITULO == "Stock Watch — Panel rápido"


def _fake_ctk_mini():
    created = {"labels": [], "buttons": [], "frames": []}

    class CTkLabel(_RecLabel):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created["labels"].append(self)

    class CTkFrame(_RecLabel):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created["frames"].append(self)

        def grid_columnconfigure(self, *args, **kwargs):
            pass

    class CTkScrollableFrame(CTkFrame):
        pass

    class CTkButton(_RecLabel):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created["buttons"].append(self)

    fake = SimpleNamespace(
        CTkLabel=CTkLabel, CTkFrame=CTkFrame,
        CTkScrollableFrame=CTkScrollableFrame, CTkButton=CTkButton,
    )
    return fake, created


class _FakeFrameAlertas:
    def __init__(self):
        self.children = []
        self.winfo_children_calls = 0

    def winfo_children(self):
        self.winfo_children_calls += 1
        return []


def test_mini_panel_ui_botones_y_labels(monkeypatch):
    fake_ctk, created = _fake_ctk_mini()
    monkeypatch.setattr(mp, "ctk", fake_ctk)

    panel = mp.MiniPanel.__new__(mp.MiniPanel)
    panel.grid_columnconfigure = lambda *a, **k: None
    panel.grid_rowconfigure = lambda *a, **k: None
    llamadas = []
    panel.tray = SimpleNamespace(
        abrir_alertas=lambda: llamadas.append("alertas"),
        abrir_movimientos=lambda: llamadas.append("movimientos"),
        abrir_existencias=lambda: llamadas.append("existencias"),
    )

    panel._construir_ui()

    textos_botones = [b.kwargs.get("text") for b in created["buttons"]]
    assert textos_botones == ["Ver alertas", "Movimientos", "Existencias"]
    for boton in created["buttons"]:
        boton.kwargs["command"]()
    assert llamadas == ["alertas", "movimientos", "existencias"]
    textos_labels = [lbl.kwargs.get("text") for lbl in created["labels"]]
    assert "Últimas alertas" in textos_labels


def test_mini_panel_refrescar_lista_limita_a_5_y_formatea(monkeypatch):
    fake_ctk, created = _fake_ctk_mini()
    monkeypatch.setattr(mp, "ctk", fake_ctk)

    alertas = [
        {"timestamp": "2026-10-24T14:3%d:00" % i,
         "alert_type": "TRANSFERENCIA_INSPECCION_VES", "sku": f"S{i}"}
        for i in range(5)
    ]
    limites = []
    panel = mp.MiniPanel.__new__(mp.MiniPanel)
    panel.frame_alertas = _FakeFrameAlertas()
    panel.db = SimpleNamespace(
        obtener_alertas=lambda limit=None: limites.append(limit) or alertas
    )
    panel.tray = SimpleNamespace()

    panel._refrescar_lista_alertas()

    assert limites == [5]
    assert [lbl.kwargs["text"] for lbl in created["labels"]] == [
        mp._formatear_alerta(a) for a in alertas
    ]
    assert all(lbl.grid_calls for lbl in created["labels"])


def test_mini_panel_vacio_y_error_muestran_sin_alertas_punto(monkeypatch):
    fake_ctk, created = _fake_ctk_mini()
    monkeypatch.setattr(mp, "ctk", fake_ctk)

    panel = mp.MiniPanel.__new__(mp.MiniPanel)
    panel.frame_alertas = _FakeFrameAlertas()
    panel.db = SimpleNamespace(obtener_alertas=lambda limit=None: [])
    panel.tray = SimpleNamespace()
    panel._refrescar_lista_alertas()
    assert [lbl.kwargs["text"] for lbl in created["labels"]] == ["Sin alertas."]

    created["labels"].clear()

    def _explota(limit=None):
        raise RuntimeError("DB no lista")

    panel.db = SimpleNamespace(obtener_alertas=_explota)
    panel._refrescar_lista_alertas()
    assert [lbl.kwargs["text"] for lbl in created["labels"]] == ["Sin alertas."]


def test_mini_panel_refrescar_usa_fecha_canonica_en_header(monkeypatch):
    fake_ctk, _created = _fake_ctk_mini()
    monkeypatch.setattr(mp, "ctk", fake_ctk)

    panel = mp.MiniPanel.__new__(mp.MiniPanel)
    panel.winfo_exists = lambda: True
    panel.db = SimpleNamespace(
        contar_alertas_no_leidas=lambda: 3,
        obtener_ultimo_timestamp=lambda: "2026-10-24T14:30:00",
        obtener_alertas=lambda limit=None: [],
    )
    panel.tray = SimpleNamespace(scheduler=None)
    panel.lbl_estado = _RecLabel()
    panel.lbl_no_leidas = _RecLabel()
    panel.lbl_ultima = _RecLabel()
    panel.frame_alertas = _FakeFrameAlertas()

    panel.refrescar()

    assert panel.lbl_ultima.configured[-1]["text"] == (
        "Última actualización: 24/10 14:30"
    )
    assert panel.lbl_no_leidas.configured[-1]["text"] == "3 no leídas"
    assert panel.lbl_estado.configured[-1]["text"] == "● Iniciando"
