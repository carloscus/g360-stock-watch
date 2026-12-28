"""Vista de existencias por almacén para g360-stock-watch.

Toplevel que muestra el último snapshot del almacén configurado, con búsqueda
case-insensitive por SKU/descripción. Consume `src.services.consultas.obtener_existencias`.

Para almacén 121, incluye columnas de referencia VES: Disponible VES y Predespacho VES.
Para almacén 129, muestra SKU, Descripción, UM y Disponible (sin referencias VES, sin predespacho).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from src.database import Database
from src.services import consultas
from src.config import Settings
from src.models import campo_valido, campos_validos, WATCH_PAIRS
from src.ui.orden_tabla import (
    formatear_celda,
    formatear_fecha,
    ordenar_filas,
    siguiente_orden,
    texto_encabezado,
)
from src.ui import tema

_ENCABEZADOS_EXISTENCIAS = {
    "sku": "SKU",
    "descripcion": "Descripción",
    "um": "UM",
    "disponible": "Disponible",
    "predespacho": "Predespacho",
    "disponible_ves": "Disponible VES",
    "predespacho_ves": "Predesp. VES",
}

_ANCHOS_EXISTENCIAS = {
    "sku": 100, "descripcion": 300, "um": 60,
    "disponible": 100, "predespacho": 100,
    "disponible_ves": 100, "predespacho_ves": 100,
}

# Columnas numéricas (lista explícita): alineación derecha.
COLUMNAS_NUMERICAS_EXISTENCIAS = (
    "disponible", "predespacho", "disponible_ves", "predespacho_ves",
)


def _ancla_columna(col: str) -> str:
    """Ancla de celda: "e" en columnas numéricas, "w" en texto."""
    return "e" if col in COLUMNAS_NUMERICAS_EXISTENCIAS else "w"


def _texto_ultimo_snapshot(timestamp) -> str:
    """Texto del header de snapshot con fecha canónica dd/mm HH:MM."""
    return f"Último snapshot: {formatear_fecha(timestamp) or '—'}"


def _texto_vacio(almacen) -> str:
    """Literal único de estado vacío de existencias."""
    return f"Sin datos para el almacén {almacen}."


def _mostrar_referencia_ves(almacen: str, campos: tuple[str, ...]) -> bool:
    """Referencias VES solo si el almacén es origen de un par vigilado
    (derivado de WATCH_PAIRS), no tiene predespacho propio y VES sí tiene
    ambos campos válidos. Nada de hardcodear "121" ni "129"."""
    return (
        bool(campos)
        and str(almacen) in {p.origen for p in WATCH_PAIRS}
        and "predespacho" not in campos
        and campo_valido("VES", "disponible")
        and campo_valido("VES", "predespacho")
    )


def _columnas_para(almacen: str) -> tuple[tuple[str, ...], dict[str, str], dict[str, int]]:
    """Devuelve (columnas, encabezados, anchos) según campos válidos del almacén.

    Base SKU/Descripción/UM + campos de negocio válidos según
    CAMPOS_VALIDOS_POR_ALMACEN (sin Stock: no es campo válido). Para 121
    agrega referencias VES (campos válidos de VES). 129 no muestra
    referencias VES (solo presentación: sku, descripcion, um, disponible).
    """
    campos = campos_validos(str(almacen))
    columnas = ["sku", "descripcion", "um"]
    if "disponible" in campos:
        columnas.append("disponible")
    if "predespacho" in campos:
        columnas.append("predespacho")
    # Referencias VES solo si el almacén es origen vigilado (derivado de
    # WATCH_PAIRS) y cumple _mostrar_referencia_ves. Nada de hardcodear "129".
    if _mostrar_referencia_ves(str(almacen), campos):
        columnas.extend(["disponible_ves", "predespacho_ves"])
    columnas_t = tuple(columnas)
    encabezados = {c: _ENCABEZADOS_EXISTENCIAS[c] for c in columnas_t}
    anchos = {c: _ANCHOS_EXISTENCIAS[c] for c in columnas_t}
    return columnas_t, encabezados, anchos


class ExistenciasView(tk.Toplevel):
    """Ventana de existencias de un almacén."""

    def __init__(self, parent, db: Database, settings: Settings) -> None:
        super().__init__(parent)
        self.db = db
        self.settings = settings
        self.title(f"Existencias — almacén {settings.almacen_vista_defecto}")
        self.geometry("900x520")
        self._filas: list[dict] = []
        self._orden_col: str | None = None
        self._orden_asc: bool = True
        self._construir_ui()
        self._aplicar_estilo()
        self._cargar()

    def _construir_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # Barra superior: timestamp y búsqueda
        top = tk.Frame(self)
        top.grid(row=0, column=0, padx=8, pady=6, sticky="ew")
        top.grid_columnconfigure(1, weight=1)

        self.lbl_ts = tk.Label(top, text="Último snapshot: —", anchor="w")
        self.lbl_ts.grid(row=0, column=0, padx=(0, 8), sticky="w")

        tk.Label(top, text="Buscar:").grid(row=0, column=2, padx=(8, 4), sticky="e")
        self.ent_buscar = tk.Entry(top, width=24)
        self.ent_buscar.grid(row=0, column=3, sticky="e")
        # Enter en la búsqueda ejecuta la misma acción que "Actualizar".
        self.ent_buscar.bind("<Return>", lambda _e: self._cargar())

        # Solo un botón de carga: se quitó el "Buscar" duplicado (H5).
        btn_actualizar = tk.Button(top, text="Actualizar", command=self._cargar)
        btn_actualizar.grid(row=0, column=4, padx=(6, 0))

        # Tabla (columnas/anchos/encabezados en atributos de instancia para
        # que _pintar y _ordenar_por los usen).
        self._columnas, self._encabezados, self._anchos = _columnas_para(self.settings.almacen_vista_defecto)
        self.tree = ttk.Treeview(self, columns=self._columnas, show="headings")
        for col in self._columnas:
            self.tree.heading(
                col,
                text=self._encabezados[col],
                command=lambda c=col: self._ordenar_por(c),
            )
            self.tree.column(col, width=self._anchos[col], anchor=_ancla_columna(col))

        self.tree.grid(row=2, column=0, padx=8, pady=6, sticky="nsew")

        scroll = tk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        hscroll = tk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        hscroll.grid(row=3, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=scroll.set, xscrollcommand=hscroll.set)

        self.lbl_vacio = tk.Label(self, text="", fg=tema.color("texto_secundario"), bg=tema.color("fondo_neutro"))
        self.lbl_vacio.grid(row=4, column=0, columnspan=2, pady=4)

        self.grid_rowconfigure(2, weight=1)

    def _valor_por_columna(self, col: str):
        """Devuelve una función que extrae el valor ordenable de una fila para `col`.

        Columnas numéricas (None si la referencia no existe -> al final en asc);
        sku, descripcion, um -> texto.
        """
        if col in ("predespacho", "disponible", "disponible_ves", "predespacho_ves"):
            return lambda f: f.get(col)
        return lambda f: f.get(col, "")

    def _pintar(self, filas: list[dict] | None = None) -> None:
        """Limpia el tree e inserta `filas` (o self._filas si no se pasa).

        Re-aplica los textos de encabezado con la flecha de orden activo.
        """
        if filas is None:
            filas = self._filas

        for item in self.tree.get_children():
            self.tree.delete(item)

        for col in self._columnas:
            activa = col == self._orden_col
            self.tree.heading(
                col,
                text=texto_encabezado(self._encabezados[col], activa, self._orden_asc),
            )

        if filas:
            self.lbl_vacio.grid_remove()
            for f in filas:
                # "—" para None (campo inválido/ausente); 0 real se conserva.
                valores = tuple(
                    formatear_celda(f.get(col)) for col in self._columnas
                )
                self.tree.insert("", "end", values=valores)
        else:
            self.lbl_vacio.configure(
                text=_texto_vacio(self.settings.almacen_vista_defecto)
            )
            self.lbl_vacio.grid()

    def _ordenar_por(self, col: str) -> None:
        """Ordena las filas por `col` y re-pinta el tree."""
        self._orden_col, self._orden_asc = siguiente_orden(
            self._orden_col, self._orden_asc, col
        )
        valor_de = self._valor_por_columna(col)
        self._filas = ordenar_filas(self._filas, valor_de, inverso=not self._orden_asc)
        self._pintar()

    def _aplicar_estilo(self) -> None:
        estilo = ttk.Style(self)
        try:
            estilo.theme_use("clam")
        except tk.TclError:
            pass
        fondo = tema.color("fondo_neutro")
        estilo.configure(
            "Treeview",
            background=fondo,
            fieldbackground=fondo,
            foreground=tema.color("texto_primario"),
            rowheight=22,
        )
        estilo.configure(
            "Treeview.Heading",
            background=tema.color("fondo_encabezado"),
            foreground=tema.color("texto_primario"),
            font=("Segoe UI", 10, "bold"),
        )
        estilo.map("Treeview", background=[("selected", tema.color("seleccion"))])

    def _cargar(self) -> None:
        busqueda = self.ent_buscar.get().strip() or None
        almacen = self.settings.almacen_vista_defecto
        timestamp, filas = consultas.obtener_existencias(
            self.db, almacen, busqueda=busqueda, limit=500,
            incluir_referencia_ves="disponible_ves" in self._columnas,
        )

        self.lbl_ts.configure(text=_texto_ultimo_snapshot(timestamp))
        self._filas = filas

        # Re-aplicar el orden activo si lo hay; si no, mantener el orden de la consulta.
        if self._orden_col is not None:
            valor_de = self._valor_por_columna(self._orden_col)
            self._filas = ordenar_filas(
                self._filas, valor_de, inverso=not self._orden_asc
            )

        self._pintar()
