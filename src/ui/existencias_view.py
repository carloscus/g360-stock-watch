"""Vista de existencias por almacén para g360-stock-watch.

Toplevel que muestra el último snapshot del almacén configurado, con búsqueda
case-insensitive por SKU/descripción. Consume `src.services.consultas.obtener_existencias`.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from src.database import Database
from src.services import consultas
from src.config import Settings


class ExistenciasView(tk.Toplevel):
    """Ventana de existencias de un almacén."""

    def __init__(self, parent, db: Database, settings: Settings) -> None:
        super().__init__(parent)
        self.db = db
        self.settings = settings
        self.title(f"Existencias — almacén {settings.almacen_vista_defecto}")
        self.geometry("900x520")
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

        # Tabla
        columnas = ("sku", "descripcion", "um", "stock", "predespacho", "disponible")
        self.tree = ttk.Treeview(self, columns=columnas, show="headings")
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
        for col in columnas:
            self.tree.heading(col, text=encabezados[col])
            self.tree.column(col, width=anchos[col], anchor="w")

        self.tree.grid(row=2, column=0, padx=8, pady=6, sticky="nsew")

        scroll = tk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

        self.lbl_vacio = tk.Label(self, text="", fg="#aaaaaa", bg="#2b2b2b")
        self.lbl_vacio.grid(row=3, column=0, columnspan=2, pady=4)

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
            self.db, almacen, busqueda=busqueda, limit=500
        )

        self.lbl_ts.configure(text=f"Último snapshot: {timestamp or '—'}")

        for item in self.tree.get_children():
            self.tree.delete(item)

        if filas:
            self.lbl_vacio.grid_remove()
            for f in filas:
                self.tree.insert(
                    "", "end",
                    values=(
                        f.get("sku", ""),
                        f.get("descripcion", ""),
                        f.get("um", ""),
                        f.get("stock", 0),
                        f.get("predespacho", 0),
                        f.get("disponible", 0),
                    ),
                )
        else:
            self.lbl_vacio.configure(
                text=f"Sin datos para el almacén {almacen}."
            )
            self.lbl_vacio.grid()
