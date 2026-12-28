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
from src.ui.orden_tabla import (
    clave_ordenable,
    etiqueta_periodo,
    formatear_celda,
    formatear_fecha,
    ordenar_filas,
    siguiente_orden,
    texto_encabezado,
)
from src.ui import tema

# Encabezados de deltas genéricos ("Variación"): las filas históricas guardan
# stock y las nuevas disponible, así que no se puede rotular "Disponible".
ENCABEZADOS_MOVIMIENTOS = {
    "hora": "Hora",
    "sku": "SKU",
    "descripcion": "Descripción",
    "origen_destino": "Origen → Destino",
    "delta_o": "Variación origen",
    "delta_d": "Variación destino",
    "ratio": "Ratio",
    "predespacho": "Predespacho",
}

ANCHOS_MOVIMIENTOS = {
    "hora": 130, "sku": 80, "descripcion": 240,
    "origen_destino": 160, "delta_o": 110, "delta_d": 110,
    "ratio": 80, "predespacho": 100,
}

# Columnas numéricas (lista explícita): alineación derecha.
COLUMNAS_NUMERICAS_MOVIMIENTOS = ("delta_o", "delta_d", "ratio", "predespacho")


def _ancla_columna(col: str) -> str:
    """Ancla de celda: "e" en columnas numéricas, "w" en texto."""
    return "e" if col in COLUMNAS_NUMERICAS_MOVIMIENTOS else "w"


def _texto_vacio(periodo: str) -> str:
    """Literal único de estado vacío de movimientos."""
    return f"Sin movimientos en el periodo ({periodo})."


class MovimientosView(tk.Toplevel):
    """Ventana de movimientos significativos (transferencias)."""

    def __init__(self, parent, db: Database, settings: Settings) -> None:
        super().__init__(parent)
        self.db = db
        self.settings = settings
        self.title("Movimientos significativos")
        self.geometry("1000x520")
        self._filas: list[dict] = []
        self._orden_col: str | None = None
        self._orden_asc: bool = True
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

        self.lbl_periodo = tk.Label(
            top,
            text=etiqueta_periodo(self._periodo_efectivo()),
            anchor="e",
        )
        self.lbl_periodo.grid(row=0, column=3, padx=(8, 0), sticky="e")

        # Tabla (columnas/anchos/encabezados en atributos de instancia para
        # que _pintar y _ordenar_por los usen; evitan NameError al pintar antes
        # de que exista la variable local de _construir_ui).
        self._columnas = (
            "hora", "sku", "descripcion", "origen_destino",
            "delta_o", "delta_d", "ratio", "predespacho",
        )
        self.tree = ttk.Treeview(self, columns=self._columnas, show="headings")
        self._encabezados = ENCABEZADOS_MOVIMIENTOS
        self._anchos = ANCHOS_MOVIMIENTOS
        for col in self._columnas:
            self.tree.heading(
                col,
                text=self._encabezados[col],
                command=lambda c=col: self._ordenar_por(c),
            )
            self.tree.column(col, width=self._anchos[col], anchor=_ancla_columna(col))

        self.tree.grid(row=2, column=0, padx=8, pady=6, sticky="nsew")

        # Scroll vertical
        scroll = tk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        # Scroll horizontal
        hscroll = tk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        hscroll.grid(row=3, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=scroll.set, xscrollcommand=hscroll.set)

        # Label de vacío (fila siguiente para no chocar con la scrollbar horizontal)
        self.lbl_vacio = tk.Label(self, text="", fg=tema.color("texto_secundario"), bg=tema.color("fondo_neutro"))
        self.lbl_vacio.grid(row=4, column=0, columnspan=2, pady=4)

        # El tree expande; la fila de la scrollbar horizontal no crece.
        self.grid_rowconfigure(2, weight=1)

    def _valor_por_columna(self, col: str):
        """Devuelve una función que extrae el valor ordenable de una fila para `col`.

        - hora -> timestamp ISO (se ordena como datetime)
        - delta_o, delta_d, ratio, predespacho -> numérico
        - sku, descripcion, origen_destino -> texto (origen_destino se calcula)
        """
        if col == "hora":
            return lambda f: f.get("timestamp", "")
        if col == "predespacho":
            return lambda f: f.get("predespacho")
        if col in ("delta_o", "delta_d", "ratio"):
            return lambda f: f.get(col, 0)
        if col == "origen_destino":
            return lambda f: f"{f.get('origen', '')} → {f.get('destino', '')}"
        # sku, descripcion (y cualquier otra columna de texto)
        return lambda f: f.get(col, "")

    def _pintar(self, filas: list[dict] | None = None) -> None:
        """Limpia el tree e inserta `filas` (o self._filas si no se pasa).

        Re-aplica los textos de encabezado con la flecha de orden activo.
        """
        if filas is None:
            filas = self._filas

        for item in self.tree.get_children():
            self.tree.delete(item)

        # Actualizar textos de encabezado con flecha según orden activo.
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
                    values=(
                        self._fmt_ts(f.get("timestamp", "")),
                        f.get("sku", ""),
                        f.get("descripcion", ""),
                        f"{f.get('origen', '')} → {f.get('destino', '')}",
                        f.get("delta_o", 0),
                        f.get("delta_d", 0),
                        f.get("ratio", 0),
                        # None (origen sin predespacho válido, ej. 121) -> "—"
                        formatear_celda(f.get("predespacho")),
                    ),
                )
        else:
            self.lbl_vacio.configure(text=_texto_vacio(self._periodo_efectivo()))
            self.lbl_vacio.grid()

    @staticmethod
    def _fmt_ts(ts: str) -> str:
        """Formatea un timestamp ISO a dd/mm HH:MM; devuelve el original si no parsea."""
        return formatear_fecha(ts)

    def _periodo_efectivo(self) -> str:
        """Periodo que realmente aplica la consulta (desconocido -> 24h)."""
        return consultas.resolver_periodo(
            self.combo_periodo.get(), consultas.PERIODO_DEFECTO_MOVIMIENTOS
        )

    def _actualizar_lbl_periodo(self) -> None:
        """Sincroniza la etiqueta del periodo con el filtro efectivo."""
        self.lbl_periodo.configure(text=etiqueta_periodo(self._periodo_efectivo()))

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
        periodo = self._periodo_efectivo()
        self._actualizar_lbl_periodo()
        filas = consultas.obtener_movimientos(self.db, periodo=periodo, limit=2000)

        self._filas = filas

        # Re-aplicar el orden activo si lo hay; si no, mantener el orden devuelto por la consulta.
        if self._orden_col is not None:
            valor_de = self._valor_por_columna(self._orden_col)
            self._filas = ordenar_filas(
                self._filas, valor_de, inverso=not self._orden_asc
            )

        self._pintar()
