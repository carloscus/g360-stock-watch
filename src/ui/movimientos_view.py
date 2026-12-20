"""Vista de movimientos significativos (transferencias) para g360-stock-watch.

Toplevel con Treeview de movimientos filtrados por periodo (24h / 7d / todo).
Consume `src.services.consultas.obtener_movimientos`; las columnas se reconfiguran
según los orígenes de las filas (smoke test en tests/test_campos_validos_api.py).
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

        # Tabla: columnas base (sin predespacho). Se reconfigura en _cargar
        # según los origenes de las filas obtenidas.
        columnas = consultas.columnas_movimientos([])
        self.tree = ttk.Treeview(self, columns=columnas, show="headings")
        self._encabezados = consultas.ENCABEZADOS_MOVIMIENTOS
        self._anchos = consultas.ANCHOS_MOVIMIENTOS
        self._aplicar_columnas(columnas)

        self.tree.grid(row=2, column=0, padx=8, pady=6, sticky="nsew")

        scroll = tk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

        # Label de vacío (se muestra/oculta)
        self.lbl_vacio = tk.Label(self, text="", fg="#aaaaaa", bg="#2b2b2b")
        self.lbl_vacio.grid(row=3, column=0, columnspan=2, pady=4)

    def _aplicar_columnas(self, columnas: tuple[str, ...]) -> None:
        """Configura encabezados y anchos del tree a partir de los ids de columna."""
        self.tree["columns"] = columnas
        for col in columnas:
            self.tree.heading(col, text=self._encabezados[col])
            self.tree.column(col, width=self._anchos[col], anchor="w")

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
        from datetime import datetime

        periodo = self.combo_periodo.get()
        filas = consultas.obtener_movimientos(self.db, periodo=periodo, limit=2000)

        # Columnas dinamicas segun los origenes de las filas (predespacho solo
        # si alguno de los origenes lo tiene como campo valido).
        origenes = {f.get("origen", "") for f in filas}
        self._aplicar_columnas(consultas.columnas_movimientos(origenes))

        for item in self.tree.get_children():
            self.tree.delete(item)

        if filas:
            self.lbl_vacio.grid_remove()
            for f in filas:
                ts = f.get("timestamp", "")
                try:
                    ts_fmt = datetime.fromisoformat(ts).strftime("%d/%m %H:%M")
                except ValueError:
                    ts_fmt = ts
                valores = []
                for col in self.tree["columns"]:
                    if col == "hora":
                        valores.append(ts_fmt)
                    elif col == "sku":
                        valores.append(f.get("sku", ""))
                    elif col == "descripcion":
                        valores.append(f.get("descripcion", ""))
                    elif col == "origen_destino":
                        valores.append(
                            f"{f.get('origen', '')} → {f.get('destino', '')}"
                        )
                    elif col == "delta_o":
                        valores.append(f.get("delta_o", 0))
                    elif col == "delta_d":
                        valores.append(f.get("delta_d", 0))
                    elif col == "ratio":
                        valores.append(f.get("ratio", 0))
                    elif col == "predespacho":
                        # Si la columna esta, la fila la trae; si no, "" (nunca 0 inventado).
                        valores.append(f.get("predespacho", ""))
                    else:
                        valores.append(f.get(col, ""))
                self.tree.insert("", "end", values=tuple(valores))
        else:
            self.lbl_vacio.configure(text=f"Sin movimientos en el período ({periodo}).")
            self.lbl_vacio.grid()
