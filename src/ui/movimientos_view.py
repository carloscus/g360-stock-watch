"""Vista de movimientos significativos (transferencias) para g360-stock-watch.

Toplevel con Treeview de movimientos filtrados por periodo (24h / 7d / todo).
Consume `src.services.consultas.obtener_movimientos`. No se instancia en tests;
solo compila/importa.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from src.database import Database
from src.services import consultas
from src.config import Settings


class MovimientosView(tk.Toplevel):
    """Ventana de movimientos significativos (transferencias)."""

    def __init__(self, parent, db: Database, settings: Settings) -> None:
        super().__init__(parent)
        self.db = db
        self.settings = settings
        self.title("Movimientos significativos")
        self.geometry("1000x520")
        self._construir_ui()
        self._aplicar_estilo()
        self._cargar()

    def _construir_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # Barra superior: periodo y acciones
        top = tk.Frame(self)
        top.grid(row=0, column=0, padx=8, pady=6, sticky="ew")
        top.grid_columnconfigure(1, weight=1)

        tk.Label(top, text="Periodo:").grid(row=0, column=0, padx=(0, 4), sticky="w")

        self.combo_periodo = ttk.Combobox(
            top, values=("24h", "7d", "todo"), state="readonly", width=10
        )
        self.combo_periodo.set("24h")
        self.combo_periodo.grid(row=0, column=1, sticky="w")
        self.combo_periodo.bind("<<ComboboxSelected>>", lambda _e: self._cargar())

        btn_actualizar = tk.Button(top, text="Actualizar", command=self._cargar)
        btn_actualizar.grid(row=0, column=2, padx=(8, 0))

        self.lbl_periodo = tk.Label(top, text="Últimas 24 horas", anchor="e")
        self.lbl_periodo.grid(row=0, column=3, padx=(8, 0), sticky="e")

        # Tabla
        columnas = (
            "hora", "sku", "descripcion", "origen_destino",
            "delta_o", "delta_d", "ratio", "predespacho",
        )
        self.tree = ttk.Treeview(self, columns=columnas, show="headings")
        encabezados = {
            "hora": "Hora",
            "sku": "SKU",
            "descripcion": "Descripción",
            "origen_destino": "Origen → Destino",
            "delta_o": "Δ Origen",
            "delta_d": "Δ Destino",
            "ratio": "Ratio",
            "predespacho": "Predespacho",
        }
        anchos = {
            "hora": 130, "sku": 80, "descripcion": 240,
            "origen_destino": 160, "delta_o": 100, "delta_d": 100,
            "ratio": 80, "predespacho": 100,
        }
        for col in columnas:
            self.tree.heading(col, text=encabezados[col])
            self.tree.column(col, width=anchos[col], anchor="w")

        self.tree.grid(row=2, column=0, padx=8, pady=6, sticky="nsew")

        scroll = tk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

        # Label de vacío (se muestra/oculta)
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
        periodo = self.combo_periodo.get()
        filas = consultas.obtener_movimientos(self.db, periodo=periodo, limit=2000)

        for item in self.tree.get_children():
            self.tree.delete(item)

        if filas:
            self.lbl_vacio.grid_remove()
            for f in filas:
                ts = f.get("timestamp", "")
                try:
                    from datetime import datetime

                    ts_fmt = datetime.fromisoformat(ts).strftime("%d/%m %H:%M")
                except ValueError:
                    ts_fmt = ts
                self.tree.insert(
                    "", "end",
                    values=(
                        ts_fmt,
                        f.get("sku", ""),
                        f.get("descripcion", ""),
                        f"{f.get('origen', '')} → {f.get('destino', '')}",
                        f.get("delta_o", 0),
                        f.get("delta_d", 0),
                        f.get("ratio", 0),
                        f.get("predespacho", 0),
                    ),
                )
        else:
            self.lbl_vacio.configure(text=f"Sin movimientos en el período ({periodo}).")
            self.lbl_vacio.grid()
