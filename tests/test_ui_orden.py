"""Tests de ordenamiento por click en encabezados (offline, sin Tk real).

Ejercita los helpers puros de src/ui/orden_tabla y la logica de extraccion de
valores (valor_de) de cada vista, sin instanciar ventanas ni customtkinter.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import src.ui.existencias_view as ev
import src.ui.history_view as hv
import src.ui.main_window as mw
import src.ui.movimientos_view as mv
import src.ui.permanencia_view as pv
from src.ui.orden_tabla import (
    clave_ordenable,
    ordenar_filas,
    siguiente_orden,
    texto_encabezado,
)


# ── clave_ordenable ──────────────────────────────────────────────────────

def test_clave_ordenable_numeros_enteros_y_flotantes():
    assert clave_ordenable(5) < clave_ordenable(10)
    assert clave_ordenable(1.5) < clave_ordenable(2.5)
    assert clave_ordenable(-3) < clave_ordenable(0)


def test_clave_ordenable_strings_numericos():
    assert clave_ordenable("123") == clave_ordenable(123)
    assert clave_ordenable("45.5") == clave_ordenable(45.5)
    assert clave_ordenable("7") < clave_ordenable("80")  # 7 < 80, no "7" < "80"


def test_clave_ordenable_iso_datetime():
    a = datetime.fromisoformat("2026-01-01T10:00:00").timestamp()
    b = datetime.fromisoformat("2026-01-02T10:00:00").timestamp()
    assert clave_ordenable("2026-01-01T10:00:00") == (
        clave_ordenable("2026-01-01T10:00:00")
    )
    assert clave_ordenable("2026-01-01T10:00:00")[2] == a
    assert clave_ordenable("2026-01-02T10:00:00")[2] == b
    assert clave_ordenable("2026-01-01T10:00:00") < clave_ordenable("2026-01-02T10:00:00")


def test_clave_ordenable_texto_casefold():
    assert clave_ordenable("abc") < clave_ordenable("Abd")  # 'abc' < 'abd'
    assert clave_ordenable("Zeta") == clave_ordenable("zeta")


def test_clave_ordenable_none_y_vacio_al_final_asc():
    vacio = clave_ordenable(None)
    numero = clave_ordenable(5)
    texto = clave_ordenable("hola")
    # vacio es el MAYOR (tipo 4), por lo que en orden ascendente queda al final;
    # en descendente (reverse) sube al inicio.
    assert numero < texto < vacio


def test_clave_ordenable_vacio_al_final_orden_ascendente():
    filas = [{"x": 5}, {"x": None}, {"x": 1}, {"x": ""}]
    resultado = ordenar_filas(filas, lambda f: f["x"], inverso=False)
    assert [f["x"] for f in resultado] == [1, 5, None, ""]


def test_clave_ordenable_tipos_mixtos_no_lanzan_typerror():
    valores = [None, 5, "2026-01-01T00:00:00", "texto", "", 3.2]
    claves = [clave_ordenable(v) for v in valores]
    # Todas las claves deben ser comparables entre sí sin TypeError
    for i in range(len(claves)):
        for j in range(i + 1, len(claves)):
            _ = claves[i] < claves[j]


# ── ordenar_filas ────────────────────────────────────────────────────────

def test_ordenar_filas_ascendente_por_columna_numerica():
    filas = [{"x": 10}, {"x": 2}, {"x": 7}]
    resultado = ordenar_filas(filas, lambda f: f["x"], inverso=False)
    assert [f["x"] for f in resultado] == [2, 7, 10]


def test_ordenar_filas_descendente_por_columna_texto():
    filas = [{"x": "banana"}, {"x": "Apple"}, {"x": "cereza"}]
    resultado = ordenar_filas(filas, lambda f: f["x"], inverso=True)
    assert [f["x"] for f in resultado] == ["cereza", "banana", "Apple"]


def test_ordenar_filas_no_mutalista_original():
    filas = [{"x": 3}, {"x": 1}, {"x": 2}]
    original = list(filas)
    ordenar_filas(filas, lambda f: f["x"])
    assert filas == original


def test_ordenar_filas_por_fecha_iso():
    filas = [
        {"ts": "2026-03-01T00:00:00"},
        {"ts": "2026-01-01T00:00:00"},
        {"ts": "2026-02-01T00:00:00"},
    ]
    resultado = ordenar_filas(filas, lambda f: f["ts"], inverso=False)
    assert [f["ts"] for f in resultado] == [
        "2026-01-01T00:00:00",
        "2026-02-01T00:00:00",
        "2026-03-01T00:00:00",
    ]


def test_ordenar_filas_con_none_al_final_asc():
    filas = [{"x": 5}, {"x": None}, {"x": 1}]
    resultado = ordenar_filas(filas, lambda f: f["x"], inverso=False)
    assert [f["x"] for f in resultado] == [1, 5, None]


# ── siguiente_orden ─────────────────────────────────────────────────────

def test_siguiente_orden_nueva_columna_empieza_asc():
    col, asc = siguiente_orden(None, True, "sku")
    assert col == "sku" and asc is True


def test_siguiente_orden_misma_columna_alternar():
    col, asc = siguiente_orden("sku", True, "sku")
    assert col == "sku" and asc is False
    col, asc = siguiente_orden("sku", False, "sku")
    assert col == "sku" and asc is True


def test_siguiente_orden_cambio_de_columna_empieza_asc():
    col, asc = siguiente_orden("sku", False, "fecha")
    assert col == "fecha" and asc is True


# ── texto_encabezado ────────────────────────────────────────────────────

def test_texto_encabezado_inactivo_devuelve_base():
    assert texto_encabezado("SKU", False, True) == "SKU"
    assert texto_encabezado("SKU", False, False) == "SKU"


def test_texto_encabezado_activa_con_flechas():
    assert texto_encabezado("SKU", True, True) == "SKU ▲"
    assert texto_encabezado("SKU", True, False) == "SKU ▼"


# ── valor_de por vista (sin Tk) ────────────────────────────────────────

def _instanciar_vista_sin_tk(Clase):
    """Crea una instancia de la vista seteando solo atributos usados por valor_de/_ordenar_por."""
    view = Clase.__new__(Clase)
    view._orden_col = None
    view._orden_asc = True
    view._filas = []
    return view


def test_movimientos_valor_de_numerico_y_texto():
    view = _instanciar_vista_sin_tk(mv.MovimientosView)
    filas = [
        {"timestamp": "2026-01-02T00:00:00", "sku": "B", "delta_o": 10, "ratio": 2.0, "predespacho": 5,
         "origen": "40", "destino": "121", "descripcion": "x"},
        {"timestamp": "2026-01-01T00:00:00", "sku": "A", "delta_o": 2, "ratio": 1.0, "predespacho": 9,
         "origen": "121", "destino": "40", "descripcion": "y"},
    ]
    view._filas = filas
    # Numerico: delta_o asc -> A (2) antes que B (10)
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("delta_o"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]
    # Texto: sku asc -> A antes que B
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("sku"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]
    # Fecha ISO asc
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("hora"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]


def test_existencias_valor_de_numerico_y_texto():
    view = _instanciar_vista_sin_tk(ev.ExistenciasView)
    filas = [
        {"sku": "B", "descripcion": "z", "um": "u", "predespacho": 2, "disponible": 8},
        {"sku": "A", "descripcion": "y", "um": "u", "predespacho": 9, "disponible": 1},
    ]
    view._filas = filas
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("disponible"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("sku"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]


def test_history_valor_de_numerico_y_fecha():
    view = _instanciar_vista_sin_tk(hv.HistoryView)
    filas = [
        {"timestamp": "2026-03-01T00:00:00", "sku": "B", "almacen": "121",
         "predespacho": 2, "disponible": 8, "descripcion": "z", "um": "u", "linea": "l",
         "grupo": "g", "tipo": "t", "familia": "f"},
        {"timestamp": "2026-01-01T00:00:00", "sku": "A", "almacen": "40",
         "predespacho": 9, "disponible": 1, "descripcion": "y", "um": "u", "linea": "l",
         "grupo": "g", "tipo": "t", "familia": "f"},
    ]
    view._filas = filas
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("timestamp"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("disponible"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]
    # 121 no tiene predespacho valido -> la clave de orden es None (al final en asc).
    assert view._valor_por_columna("predespacho")(filas[0]) is None
    assert view._valor_por_columna("predespacho")(filas[1]) == 9


def test_permanencia_valor_de_duracion_y_fecha():
    view = _instanciar_vista_sin_tk(pv.PermanenciaView)
    filas = [
        {"sku": "B", "descripcion": "", "ingreso": "2026-03-01T00:00:00", "salida": None,
         "duracion": timedelta(hours=5), "texto": "5h", "estado": "En inspeccion"},
        {"sku": "A", "descripcion": "", "ingreso": "2026-01-01T00:00:00", "salida": "2026-01-01T02:00:00",
         "duracion": timedelta(hours=2), "texto": "2h", "estado": "Retornado"},
    ]
    view._filas = filas
    # duracion asc -> A (2h) antes que B (5h)
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("duracion"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]
    # ingreso ISO asc -> A (01-01) antes que B (03-01)
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("ingreso"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]
    # texto ordena por duracion real (misma que duracion)
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("texto"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["A", "B"]


def test_main_window_valor_alerta():
    view = _instanciar_vista_sin_tk(mw.MainWindow)
    alertas = [
        {"id": 1, "timestamp": "2026-01-02T00:00:00", "alert_type": "QUIEBRE", "sku": "B",
         "descripcion": "desc B", "almacen_origen": "40", "almacen_destino": "121",
         "delta_stock_origen": 10, "delta_stock_destino": 5, "predespacho_valor": 5,
         "stock_actual": 200, "umbral_usado": 3, "leida": 0},
        {"id": 2, "timestamp": "2026-01-01T00:00:00", "alert_type": "QUIEBRE", "sku": "A",
         "descripcion": "desc A", "almacen_origen": "40", "almacen_destino": "121",
         "delta_stock_origen": 2, "delta_stock_destino": 9, "predespacho_valor": 3,
         "stock_actual": 100, "umbral_usado": 7, "leida": 0},
    ]
    view._alertas = alertas
    # Fecha asc -> A antes que B
    ordenada = ordenar_filas(view._alertas, view._valor_alerta(0), inverso=False)
    assert [a["sku"] for a in ordenada] == ["A", "B"]
    # SKU asc -> A antes que B
    ordenada = ordenar_filas(view._alertas, view._valor_alerta(2), inverso=False)
    assert [a["sku"] for a in ordenada] == ["A", "B"]
    # Almacen asc: A en "40" antes que B en "VES" ("40" < "VES").
    alertas[0]["almacen_origen"] = "VES"
    alertas[1]["almacen_origen"] = "40"
    ordenada = ordenar_filas(view._alertas, view._valor_alerta(4), inverso=False)
    assert [a["sku"] for a in ordenada] == ["A", "B"]
    # Variación O/D asc por delta_stock_origen -> A (2) antes que B (10)
    ordenada = ordenar_filas(view._alertas, view._valor_alerta(5), inverso=False)
    assert [a["sku"] for a in ordenada] == ["A", "B"]
    # Disp. / Pred. desc por disponible -> B (200) antes que A (100)
    ordenada = ordenar_filas(view._alertas, view._valor_alerta(6), inverso=True)
    assert [a["sku"] for a in ordenada] == ["B", "A"]
    # Umbral asc -> B (3) antes que A (7)
    ordenada = ordenar_filas(view._alertas, view._valor_alerta(7), inverso=False)
    assert [a["sku"] for a in ordenada] == ["B", "A"]
    # Índice fuera de rango (8 = acción) -> "" estable: orden original [B, A].
    ordenada = ordenar_filas(view._alertas, view._valor_alerta(8), inverso=False)
    assert [a["sku"] for a in ordenada] == ["B", "A"]


# ── _columnas_para (para ExistenciasView) ────────────────────────────────────

def test_columnas_para_121_incluye_referencia_ves():
    """Para almacén 121, se incluyen columnas disponible_ves y predespacho_ves."""
    columnas, encabezados, anchos = ev._columnas_para("121")
    assert "disponible_ves" in columnas
    assert "predespacho_ves" in columnas
    assert encabezados["disponible_ves"] == "Disponible VES"
    assert encabezados["predespacho_ves"] == "Predesp. VES"
    # 121 no tiene stock ni predespacho propio como campo valido.
    assert "stock" not in columnas
    assert "predespacho" not in columnas


def test_columnas_para_sin_columna_stock_en_ningun_almacen():
    """'stock' no es campo valido de negocio: ninguna vista lo muestra."""
    for almacen in ["121", "VES", "40", "otro"]:
        columnas, _, _ = ev._columnas_para(almacen)
        assert "stock" not in columnas


def test_columnas_para_no_121_sin_referencia_ves():
    """Para almacenes distintos de 121, no se incluyen columnas VES."""
    for almacen in ["40", "VES", "otro", 121.5]:
        columnas, encabezados, anchos = ev._columnas_para(almacen)
        assert "disponible_ves" not in columnas
        assert "predespacho_ves" not in columnas


def test_columnas_para_anchos_totales_121_dentro_rango():
    """La suma de anchos total <= 1000 para pantalla cómoda (121 necesita más espacio)."""
    columnas, encabezados, anchos = ev._columnas_para("121")
    total = sum(anchos.values())
    assert total <= 1000
    # Verificar columnas y anchos coinciden
    assert len(columnas) == len(anchos)
    for col in columnas:
        assert col in encabezados
        assert col in anchos


def test_columnas_para_anchos_totales_no_121_dentro_rango():
    """La suma de anchos total <= 900 para pantalla cómoda (no 121)."""
    columnas, encabezados, anchos = ev._columnas_para("40")
    total = sum(anchos.values())
    assert total <= 900


# ── _valor_por_columna para nuevas columnas VES ────────────────────────────

def test_existencias_valor_por_columna_nueva_columnas_ves():
    """Las nuevas columnas disponible_ves y predespacho_ves son numéricas."""
    view = _instanciar_vista_sin_tk(ev.ExistenciasView)
    filas = [
        {"sku": "X", "disponible_ves": 500, "predespacho_ves": 300, "stock": 40, "predespacho": 0, "disponible": 40},
    ]
    view._filas = filas
    # Ver que las nuevas columnas son numéricas y ordenables
    valor_disponible_ves = view._valor_por_columna("disponible_ves")
    valor_predespacho_ves = view._valor_por_columna("predespacho_ves")
    assert valor_disponible_ves(filas[0]) == 500
    assert valor_predespacho_ves(filas[0]) == 300


def test_ui_orden_existencias_disponible_ves_none_va_al_final_asc():
    """Referencia VES ausente (None) ordena al final en asc; 0 real ordena como numero."""
    view = _instanciar_vista_sin_tk(ev.ExistenciasView)
    filas = [
        {"sku": "A", "disponible_ves": None},
        {"sku": "B", "disponible_ves": 0},
        {"sku": "C", "disponible_ves": 5},
    ]
    view._filas = filas
    ordenada = ordenar_filas(
        view._filas, view._valor_por_columna("disponible_ves"), inverso=False
    )
    assert [f["sku"] for f in ordenada] == ["B", "C", "A"]


def test_existencias_orden_por_disponible_ves_121():
    """Ordenar por disponible_ves funciona para vista 121."""
    view = _instanciar_vista_sin_tk(ev.ExistenciasView)
    view._filas = [
        {"sku": "A", "disponible_ves": 100, "predespacho_ves": 50},
        {"sku": "B", "disponible_ves": 300, "predespacho_ves": 0},
        {"sku": "C", "disponible_ves": 50, "predespacho_ves": 200},
    ]
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("disponible_ves"), inverso=False)
    assert [f["sku"] for f in ordenada] == ["C", "A", "B"]
    # Orden descendente
    ordenada = ordenar_filas(view._filas, view._valor_por_columna("disponible_ves"), inverso=True)
    assert [f["sku"] for f in ordenada] == ["B", "A", "C"]
