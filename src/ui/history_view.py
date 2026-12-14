"""Ventana modal de histórico: tabla filtrable de snapshots de stock."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from src.database import Database


class HistoryView(tk.Toplevel):
    def __init__(self, parent, db: Database) -> None:
        super().__init__(parent)
        self.db = db
        self.title("Histórico de stock")
        self.geometry("900x500")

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

        # Tabla
        columnas = (
            "timestamp", "sku", "almacen", "stock", "predespacho",
            "disponible", "descripcion", "um", "linea", "grupo", "tipo", "familia",
        )
        self.tree = ttk.Treeview(self, columns=columnas, show="headings")
        encabezados = {
            "timestamp": "Fecha/Hora",
            "sku": "SKU",
            "almacen": "Almacén",
            "stock": "Stock",
            "predespacho": "Predespacho",
            "disponible": "Disponible",
            "descripcion": "Descripción",
            "um": "UM",
            "linea": "Línea",
            "grupo": "Grupo",
            "tipo": "Tipo",
            "familia": "Familia",
        }
        anchos = {
            "timestamp": 150, "sku": 70, "almacen": 70, "stock": 70,
            "predespacho": 80, "disponible": 80, "descripcion": 220,
            "um": 60, "linea": 100, "grupo": 100, "tipo": 60, "familia": 80,
        }
        for col in columnas:
            self.tree.heading(col, text=encabezados[col])
            self.tree.column(col, width=anchos[col], anchor="w")

        self.tree.grid(row=2, column=0, padx=8, pady=6, sticky="nsew")

        scroll = tk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

    def _limpiar(self) -> None:
        self.ent_sku.delete(0, tk.END)
        self.ent_alm.delete(0, tk.END)
        self.ent_desde.delete(0, tk.END)
        self._cargar()

    def _cargar(self) -> None:
        sku = self.ent_sku.get().strip() or None
        almacen = self.ent_alm.get().strip() or None
        desde = self.ent_desde.get().strip() or None

        for item in self.tree.get_children():
            self.tree.delete(item)

        filas = self.db.obtener_historico(
            fecha_desde=desde, sku=sku, almacen=almacen, limit=500
        )
        for f in filas:
            self.tree.insert(
                "", "end",
                values=(
                    f["timestamp"], f["sku"], f["almacen"], f["stock"],
                    f["predespacho"], f["disponible"], f["descripcion"],
                    f["um"], f["linea"], f["grupo"], f["tipo"], f["familia"],
                ),
            )
