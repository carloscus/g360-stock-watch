"""Ventana modal de histórico: tabla filtrable de snapshots de stock."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from src.database import Database
from src.models import campo_valido
from src.ui.orden_tabla import (
    formatear_celda,
    formatear_fecha,
    ordenar_filas,
    siguiente_orden,
    texto_encabezado,
)
from src.ui import tema

# Sin columna Stock: no es campo válido de negocio en ningún almacén.
COLUMNAS = (
    "timestamp", "sku", "almacen", "predespacho", "disponible",
    "descripcion", "um", "linea", "grupo", "tipo", "familia",
)

# Columnas numéricas (lista explícita): alineación derecha.
COLUMNAS_NUMERICAS_HISTORIAL = ("predespacho", "disponible")


def _ancla_columna(col: str) -> str:
    """Ancla de celda: "e" en columnas numéricas, "w" en texto/fechas."""
    return "e" if col in COLUMNAS_NUMERICAS_HISTORIAL else "w"


def _texto_vacio() -> str:
    """Literal único de estado vacío del histórico."""
    return "Sin datos para los filtros aplicados."


def _valor_celda(fila: dict, col: str):
    """Valor a mostrar en la celda `col` de una fila histórica.

    Predespacho muestra "—" cuando el almacén de la fila no lo tiene como
    campo válido (ej. filas 121); nunca se inventa 0. La fecha/hora usa el
    formato canónico dd/mm HH:MM.
    """
    if col == "timestamp":
        ts = fila.get("timestamp")
        return "—" if ts is None else formatear_fecha(ts)
    if col == "predespacho" and not campo_valido(fila.get("almacen", ""), "predespacho"):
        return "—"
    return formatear_celda(fila.get(col))


class HistoryView(tk.Toplevel):
    def __init__(self, parent, db: Database) -> None:
        super().__init__(parent)
        self.db = db
        self.title("Histórico de stock")
        self.geometry("900x500")

        self._filas: list[dict] = []
        self._orden_col: str | None = None
        self._orden_asc: bool = True

        self._construir_ui()
        self._cargar()

    def _construir_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # Filtros
        frame_filtros = tk.Frame(self)
        frame_filtros.grid(row=0, column=0, padx=8, pady=6, sticky="ew")

        tk.Label(frame_filtros, text="SKU:").grid(row=0, column=0, padx=2)
        self.ent_sku = tk.Entry(frame_filtros, width=12)
        self.ent_sku.grid(row=0, column=1, padx=2)

        tk.Label(frame_filtros, text="Almacén:").grid(row=0, column=2, padx=2)
        self.ent_alm = tk.Entry(frame_filtros, width=10)
        self.ent_alm.grid(row=0, column=3, padx=2)

        tk.Label(frame_filtros, text="Desde (YYYY-MM-DD):").grid(row=0, column=4, padx=2)
        self.ent_desde = tk.Entry(frame_filtros, width=14)
        self.ent_desde.grid(row=0, column=5, padx=2)

        btn_buscar = tk.Button(frame_filtros, text="Buscar", command=self._cargar)
        btn_buscar.grid(row=0, column=6, padx=6)
        btn_limpiar = tk.Button(frame_filtros, text="Limpiar", command=self._limpiar)
        btn_limpiar.grid(row=0, column=7, padx=2)

        # Tabla (columnas/anchos/encabezados en atributos de instancia para
        # que _pintar y _ordenar_por los usen).
        self._columnas = COLUMNAS
        self.tree = ttk.Treeview(self, columns=self._columnas, show="headings")
        self._encabezados = {
            "timestamp": "Fecha/Hora",
            "sku": "SKU",
            "almacen": "Almacén",
            "predespacho": "Predespacho",
            "disponible": "Disponible",
            "descripcion": "Descripción",
            "um": "UM",
            "linea": "Línea",
            "grupo": "Grupo",
            "tipo": "Tipo",
            "familia": "Familia",
        }
        self._anchos = {
            "timestamp": 150, "sku": 70, "almacen": 70,
            "predespacho": 80, "disponible": 80, "descripcion": 220,
            "um": 60, "linea": 100, "grupo": 100, "tipo": 60, "familia": 80,
        }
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
        self.lbl_vacio.grid_remove()

        self.grid_rowconfigure(2, weight=1)

    def _limpiar(self) -> None:
        self.ent_sku.delete(0, tk.END)
        self.ent_alm.delete(0, tk.END)
        self.ent_desde.delete(0, tk.END)
        self._cargar()

    def _valor_por_columna(self, col: str):
        """Devuelve una función que extrae el valor ordenable de una fila para `col`.

        - timestamp -> ISO datetime
        - disponible -> numérico
        - predespacho -> numérico solo si es campo válido del almacén; si no None
        - sku, almacen, descripcion, um, linea, grupo, tipo, familia -> texto
        """
        if col == "timestamp":
            return lambda f: f.get("timestamp", "")
        if col == "predespacho":
            return lambda f: (
                f.get("predespacho")
                if campo_valido(f.get("almacen", ""), "predespacho")
                else None
            )
        if col == "disponible":
            return lambda f: f.get("disponible")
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
                self.tree.insert(
                    "", "end",
                    values=tuple(_valor_celda(f, col) for col in self._columnas),
                )
        else:
            self.lbl_vacio.configure(text=_texto_vacio())
            self.lbl_vacio.grid()

    def _ordenar_por(self, col: str) -> None:
        """Ordena las filas por `col` y re-pinta el tree."""
        self._orden_col, self._orden_asc = siguiente_orden(
            self._orden_col, self._orden_asc, col
        )
        valor_de = self._valor_por_columna(col)
        self._filas = ordenar_filas(self._filas, valor_de, inverso=not self._orden_asc)
        self._pintar()

    def _cargar(self) -> None:
        sku = self.ent_sku.get().strip() or None
        almacen = self.ent_alm.get().strip() or None
        desde = self.ent_desde.get().strip() or None

        filas = self.db.obtener_historico(
            fecha_desde=desde, sku=sku, almacen=almacen, limit=500
        )
        self._filas = filas

        # Re-aplicar el orden activo si lo hay; si no, mantener el orden de la consulta.
        if self._orden_col is not None:
            valor_de = self._valor_por_columna(self._orden_col)
            self._filas = ordenar_filas(
                self._filas, valor_de, inverso=not self._orden_asc
            )

        self._pintar()
