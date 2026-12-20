"""Vista de existencias por almacén para g360-stock-watch.

Toplevel que muestra el último snapshot del almacén configurado, con búsqueda
case-insensitive por SKU/descripción. Consume `src.services.consultas.obtener_existencias`.

Para almacén 121, incluye columnas de referencia VES: Disponible VES y Predespacho VES.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from src.database import Database
from src.services import consultas
from src.config import Settings
from src.ui.orden_tabla import ordenar_filas, siguiente_orden, texto_encabezado


def _columnas_para(almacen: str) -> tuple[tuple[str, ...], dict[str, str], dict[str, int]]:
    """Devuelve (columnas, encabezados, anchos) según el almacén.

    Para almacén "121" incluye: disponible_ves, predespacho_ves.
    Para otros almacenes, columnas estándar sin referencia VES.
    La suma de anchos total <= 900 para pantalla cómoda.
    """
    if str(almacen) == "121":
        columnas = ("sku", "descripcion", "um", "stock", "predespacho", "disponible",
                    "disponible_ves", "predespacho_ves")
        encabezados = {
            "sku": "SKU",
            "descripcion": "Descripción",
            "um": "UM",
            "stock": "Stock",
            "predespacho": "Predespacho",
            "disponible": "Disponible 121",
            "disponible_ves": "Disponible VES",
            "predespacho_ves": "Predesp. VES",
        }
        anchos = {
            "sku": 100, "descripcion": 300, "um": 60,
            "stock": 80, "predespacho": 100, "disponible": 100,
            "disponible_ves": 100, "predespacho_ves": 100,
        }
    else:
        columnas = ("sku", "descripcion", "um", "stock", "predespacho", "disponible")
        encabezados = {
            "sku": "SKU",
            "descripcion": "Descripción",
            "um": "UM",
            "stock": "Stock",
            "predespacho": "Predespacho",
            "disponible": "Disponible",
        }
        anchos = {
            "sku": 100, "descripcion": 300, "um": 60,
            "stock": 80, "predespacho": 100, "disponible": 100,
        }
    return columnas, encabezados, anchos


class ExistenciasView(tk.Toplevel):
    """Ventana de existencias de un almacén."""

    def __init__(self, parent, db: Database, settings: Settings) -> None:
        super().__init__(parent)
        self.db = db
        self.settings = settings
        self.es_121 = str(settings.almacen_vista_defecto) == "121"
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

        btn_buscar = tk.Button(top, text="Buscar", command=self._cargar)
        btn_buscar.grid(row=0, column=4, padx=(6, 0))

        btn_actualizar = tk.Button(top, text="Actualizar", command=self._cargar)
        btn_actualizar.grid(row=0, column=5, padx=(6, 0))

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
            self.tree.column(col, width=self._anchos[col], anchor="w")

        self.tree.grid(row=2, column=0, padx=8, pady=6, sticky="nsew")

        scroll = tk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        hscroll = tk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        hscroll.grid(row=3, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=scroll.set, xscrollcommand=hscroll.set)

        self.lbl_vacio = tk.Label(self, text="", fg="#aaaaaa", bg="#2b2b2b")
        self.lbl_vacio.grid(row=4, column=0, columnspan=2, pady=4)

        self.grid_rowconfigure(2, weight=1)

    def _valor_por_columna(self, col: str):
        """Devuelve una función que extrae el valor ordenable de una fila para `col`.

        - stock, predespacho, disponible, disponible_ves, predespacho_ves -> numérico
        - sku, descripcion, um -> texto
        """
        if col in ("stock", "predespacho", "disponible", "disponible_ves", "predespacho_ves"):
            return lambda f: f.get(col, 0)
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
                valores = (
                    f.get("sku", ""),
                    f.get("descripcion", ""),
                    f.get("um", ""),
                    f.get("stock", 0),
                    f.get("predespacho", 0),
                    f.get("disponible", 0),
                )
                if self.es_121:
                    valores += (
                        f.get("disponible_ves", 0),
                        f.get("predespacho_ves", 0),
                    )
                self.tree.insert("", "end", values=valores)
        else:
            self.lbl_vacio.configure(
                text=f"Sin datos para el almacén {self.settings.almacen_vista_defecto}."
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
        fondo = "#2b2b2b"
        estilo.configure(
            "Treeview",
            background=fondo,
            fieldbackground=fondo,
            foreground="#ffffff",
            rowheight=22,
        )
        estilo.configure(
            "Treeview.Heading",
            background="#1f1f1f",
            foreground="#ffffff",
            font=("Segoe UI", 10, "bold"),
        )
        estilo.map("Treeview", background=[("selected", "#0078d7")])

    def _cargar(self) -> None:
        busqueda = self.ent_buscar.get().strip() or None
        almacen = self.settings.almacen_vista_defecto
        timestamp, filas = consultas.obtener_existencias(
            self.db, almacen, busqueda=busqueda, limit=500,
            incluir_referencia_ves=self.es_121
        )

        self.lbl_ts.configure(text=f"Último snapshot: {timestamp or '—'}")
        self._filas = filas

        # Re-aplicar el orden activo si lo hay; si no, mantener el orden de la consulta.
        if self._orden_col is not None:
            valor_de = self._valor_por_columna(self._orden_col)
            self._filas = ordenar_filas(
                self._filas, valor_de, inverso=not self._orden_asc
            )

        self._pintar()
