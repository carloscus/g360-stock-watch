"""Vista de permanencia en almacén 121 (ciclos de inspección).

Toplevel con Treeview de ciclos de permanencia (ingreso → salida o "En
inspección"), filtrados por periodo (24h / 7d / todo). Consume
`src.services.consultas.obtener_permanencias_121`. No se instancia en tests;
solo compila/importa.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from datetime import datetime

from src.database import Database
from src.services import consultas
from src.ui.orden_tabla import (
    etiqueta_periodo,
    formatear_fecha,
    ordenar_filas,
    siguiente_orden,
    texto_encabezado,
)
from src.ui import tema


def tag_por_dias(dias, base=7, critico=14) -> str:
    """Etiqueta de color para una fila de permanencia según días transcurridos.

    - None -> ""
    - dias >= critico -> "permanencia_rojo"
    - base <= dias < critico -> "permanencia_ambar"
    - si no -> ""
    """
    if dias is None:
        return ""
    try:
        dias = float(dias)
    except (TypeError, ValueError):
        return ""
    if dias >= critico:
        return "permanencia_rojo"
    if dias >= base:
        return "permanencia_ambar"
    return ""


def _texto_vacio(periodo: str) -> str:
    """Literal único de estado vacío de permanencias."""
    return f"Sin permanencias en el periodo ({periodo})."


class PermanenciaView(tk.Toplevel):
    """Ventana de permanencia en almacén 121 (ciclos de inspección)."""

    def __init__(self, parent, db: Database, settings=None) -> None:
        super().__init__(parent)
        self.db = db
        self.settings = settings
        self.base = getattr(settings, "umbral_permanencia_121_dias", 7)
        self.critico = getattr(settings, "umbral_permanencia_121_dias_critico", 14)
        self.title("Permanencia en 121")
        self.geometry("900x480")
        self._filas: list[dict] = []
        self._orden_col: str | None = None
        self._orden_asc: bool = True
        self._construir_ui()
        self._aplicar_estilo()
        self._cargar()

    def _construir_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        # Barra superior: periodo y acciones
        top = tk.Frame(self)
        top.grid(row=0, column=0, padx=8, pady=6, sticky="ew")
        top.grid_columnconfigure(1, weight=1)

        tk.Label(top, text="Periodo:").grid(row=0, column=0, padx=(0, 4), sticky="w")

        self.combo_periodo = ttk.Combobox(
            top, values=("24h", "7d", "todo"), state="readonly", width=10
        )
        self.combo_periodo.set("todo")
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

        # Tabla de permanencia (sku, descripcion, ingreso, salida, duracion, estado).
        self._columnas = ("sku", "descripcion", "ingreso", "salida", "duracion", "estado")
        self.tree = ttk.Treeview(self, columns=self._columnas, show="headings")
        self._encabezados = {
            "sku": "SKU",
            "descripcion": "Descripción",
            "ingreso": "Ingreso",
            "salida": "Salida",
            "duracion": "Duración",
            "estado": "Estado",
        }
        self._anchos = {
            "sku": 90, "descripcion": 260, "ingreso": 140,
            "salida": 140, "duracion": 100, "estado": 110,
        }
        for col in self._columnas:
            self.tree.heading(
                col,
                text=self._encabezados[col],
                command=lambda c=col: self._ordenar_por(c),
            )
            self.tree.column(col, width=self._anchos[col], anchor="w")

        self.tree.grid(row=2, column=0, padx=8, pady=6, sticky="nsew")

        # Scroll vertical
        scroll = tk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        # Scroll horizontal
        hscroll = tk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        hscroll.grid(row=3, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=scroll.set, xscrollcommand=hscroll.set)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # Label de vacío (fila siguiente para no chocar con la scrollbar horizontal)
        self.lbl_vacio = tk.Label(self, text="", fg=tema.color("texto_secundario"), bg=tema.color("fondo_neutro"))
        self.lbl_vacio.grid(row=4, column=0, columnspan=2, pady=4)

    def _periodo_efectivo(self) -> str:
        """Periodo efectivo del filtro local (desconocido -> todo)."""
        return consultas.resolver_periodo(
            self.combo_periodo.get(), consultas.PERIODO_DEFECTO_PERMANENCIAS
        )

    def _actualizar_lbl_periodo(self) -> None:
        self.lbl_periodo.configure(text=etiqueta_periodo(self._periodo_efectivo()))

    def _duracion_segundos(self, duracion) -> float | None:
        """Devuelve la duracion en segundos para ordenar; None si no hay duracion.

        None queda al final en orden ascendente (clave_ordenable trata vacio como
        el menor valor).
        """
        if duracion is None:
            return None
        try:
            return float(duracion.total_seconds())
        except AttributeError:
            return None

    def _valor_por_columna(self, col: str):
        """Devuelve una función que extrae el valor ordenable de una fila para `col`.

        - duracion y texto -> segundos de duracion real (None al final)
        - ingreso, salida -> ISO datetime (salida None al final)
        - sku, descripcion, estado -> texto
        """
        if col in ("duracion", "texto"):
            return lambda f: self._duracion_segundos(f.get("duracion"))
        if col == "ingreso":
            return lambda f: f.get("ingreso", "")
        if col == "salida":
            return lambda f: f.get("salida") or ""
        # sku, descripcion, estado (y cualquier otra columna de texto)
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
                text=texto_encabezado(
                    self._encabezados[col],
                    activa,
                    self._orden_asc,
                ),
            )

        if filas:
            self.lbl_vacio.grid_remove()
            for f in filas:
                ingreso_fmt = self._fmt_ts(f.get("ingreso", ""))
                salida_fmt = self._fmt_ts(f.get("salida")) if f.get("salida") else "—"
                tag = ""
                if f.get("estado") == "En inspección" and f.get("duracion") is not None:
                    try:
                        dias = f["duracion"].total_seconds() / 86400
                    except AttributeError:
                        dias = None
                    tag = tag_por_dias(dias, self.base, self.critico)
                self.tree.insert(
                    "", "end",
                    values=(
                        f.get("sku", ""),
                        f.get("descripcion", ""),
                        ingreso_fmt,
                        salida_fmt,
                        f.get("texto", ""),
                        f.get("estado", ""),
                    ),
                    tags=(tag,) if tag else (),
                )
        else:
            self.lbl_vacio.configure(text=_texto_vacio(self._periodo_efectivo()))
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
        self.tree.tag_configure("permanencia_ambar", foreground=tema.color("ambar"))
        self.tree.tag_configure("permanencia_rojo", foreground=tema.color("error"))

    def _cargar(self) -> None:
        self._actualizar_lbl_periodo()
        periodo = self._periodo_efectivo()
        filas = consultas.obtener_permanencias_121(self.db)

        ahora = datetime.now()
        desde = consultas.desde_de_periodo(
            periodo, ahora, consultas.PERIODO_DEFECTO_PERMANENCIAS
        )

        for item in self.tree.get_children():
            self.tree.delete(item)

        filtradas = []
        for f in filas:
            if desde is None:
                filtradas.append(f)
                continue
            ts_ingreso = f.get("ingreso", "")
            try:
                ts_dt = datetime.fromisoformat(ts_ingreso)
            except ValueError:
                continue
            if ts_dt >= desde:
                filtradas.append(f)

        self._filas = filtradas

        # Re-aplicar el orden activo si lo hay; si no, mantener el orden de la consulta.
        if self._orden_col is not None:
            valor_de = self._valor_por_columna(self._orden_col)
            self._filas = ordenar_filas(
                self._filas, valor_de, inverso=not self._orden_asc
            )

        self._pintar()

    @staticmethod
    def _fmt_ts(ts: str) -> str:
        """Formatea un timestamp ISO a dd/mm HH:MM; '' si vacío/None, original si inválido."""
        return formatear_fecha(ts)