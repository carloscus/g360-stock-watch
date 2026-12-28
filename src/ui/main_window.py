"""Ventana principal de g360-stock-watch (customtkinter, modo oscuro, 900x650).

Header: última actualización, estado, badge de alertas no leídas y botón
"Marcar todas leídas".
Tabla de alertas con filas: timestamp, tipo, SKU, descripción, deltas, botón "Leída".

La ventana se inicia oculta (withdraw) cuando se usa el modo bandeja: el tray
controla la visibilidad con deiconify/withdraw. Cerrar con la X hace withdraw
(en lugar de destroy) para seguir recibiendo alertas en bandeja.
"""

from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from src.config import Settings
from src.database import Database
from src.models import campo_valido
from src.scheduler import Scheduler
from src.ui.config_dialog import ConfigDialog
from src.ui.history_view import HistoryView
from src.ui.orden_tabla import (
    ETIQUETAS_TIPO as _ETIQUETAS_TIPO,
    etiqueta_tipo as _etiqueta_tipo,
    etiqueta_tipo,
    formatear_cantidad,
    formatear_fecha,
    ordenar_filas,
    siguiente_orden,
    texto_encabezado,
    texto_sin_datos,
    texto_ultima_actualizacion,
    texto_vacio_alertas,
)


# ── helpers puros (testables sin Tk) ───────────────────────────────────

def _recortar(texto: str, max_chars: int) -> str:
    """Recorta `texto` a `max_chars` agregando "…" si excede el límite.

    - None o no-str -> ""
    - len <= max_chars -> devuelve igual
    - si no, corta y agrega "…" respetando max_chars como largo total
    """
    if not isinstance(texto, str):
        return ""
    if len(texto) <= max_chars:
        return texto
    if max_chars <= 1:
        return "…"
    return texto[: max_chars - 1] + "…"


# Columnas de la tabla de alertas: (etiqueta, ancho en px). Se comparte entre
# _construir_ui (encabezados) y _refrescar_alertas (filas) para que los anchos
# coincidan y no dependan de una variable local de un solo método.
# La suma de anchos es 792; con PADX_FILA_ALERTA=2 sobre 11 columnas da 836 <= 848.
COLUMNAS_ALERTAS = [
    ("Hora", 64),
    ("Tipo", 104),
    ("SKU", 44),
    ("Descripción", 130),
    ("Origen → Destino", 76),
    # Encabezado genérico: filas históricas guardan stock y las nuevas disponible.
    ("Variación O/D", 92),
    ("Predesp.", 70),
    ("Stock act.", 70),
    ("Umbral", 44),
    ("Estado", 52),
    ("", 46),  # botón Leída
]

# Ancho útil del contenedor de tabla: 900 - 2*16 (padx contenedor) - ~20 (scrollbar).
ANCHO_UTIL_ALERTAS = 848
PADX_FILA_ALERTA = 2


def _indice_columna_alerta(etiqueta: str) -> int:
    """Devuelve el índice de la columna cuya etiqueta coincide con `etiqueta`."""
    for i, (texto, _ancho) in enumerate(COLUMNAS_ALERTAS):
        if texto == etiqueta:
            return i
    raise KeyError(f"columna de alerta no encontrada: {etiqueta!r}")


# Índices derivados de COLUMNAS_ALERTAS (no hardcodeados).
_COL_ACCION = len(COLUMNAS_ALERTAS) - 1  # botón "Leída"
_COL_DESCRIPCION = _indice_columna_alerta("Descripción")
_COL_ESTADO = _indice_columna_alerta("Estado")


def _valores_fila_alerta(a: dict) -> list[str]:
    """Celdas de una fila de alerta (10 celdas, índices 0..9): fecha canónica,
    etiqueta, SKU, descripción, ruta, variación O/D, Predespacho, Stock act.,
    Umbral y Estado. Cantidades sin ".0" y None -> "—"."""
    return [
        formatear_fecha(a.get("timestamp", "")),
        etiqueta_tipo(a.get("alert_type", "")),
        a.get("sku", ""),
        _recortar(a.get("descripcion", ""), 20),
        f"{a.get('almacen_origen', '')} → {a.get('almacen_destino', '')}",
        f"{formatear_cantidad(a.get('delta_stock_origen', 0))} / "
        f"{formatear_cantidad(a.get('delta_stock_destino', 0))}",
        _predespacho_texto(a),
        formatear_cantidad(a.get("stock_actual")),
        formatear_cantidad(a.get("umbral_usado", 0)),
        _estado_alerta(a.get("leida")),
    ]


def _predespacho_alerta(a: dict) -> int | None:
    """Valor de Predespacho de la alerta, o None si no aplica a su origen.

    Nunca se inventa un cero: INGRESO_APT / INGRESO_VES_EXTERNO no tienen
    predespacho, ni almacenes sin campo "predespacho" válido.
    """
    alert_type = a.get("alert_type")
    if alert_type in ("INGRESO_APT", "INGRESO_VES_EXTERNO"):
        return None
    if not campo_valido(a.get("almacen_origen", ""), "predespacho"):
        return None
    return a.get("predespacho_valor")


def _predespacho_texto(a: dict) -> str:
    """Texto de celda para Predespacho: "—" si no aplica, cantidad formateada si no."""
    valor = _predespacho_alerta(a)
    if valor is None:
        return "—"
    return formatear_cantidad(valor)


def _estado_alerta(leida) -> str:
    """Estado legible de una alerta: "Leída" o "No leída" (acepta int 0/1)."""
    return "Leída" if leida else "No leída"


def _estilo_estado_alerta(leida) -> tuple[str, tuple]:
    """(color, fuente) para la celda Estado: negrita azul si no leída, gris si leída."""
    if leida:
        return ("#888888", ("Segoe UI", 11))
    return ("#66b3ff", ("Segoe UI", 11, "bold"))


_NUMERICAS_ALERTA = ("Variación O/D", "Predesp.", "Stock act.", "Umbral")


def _ancla_columna_alerta(col_idx: int) -> str:
    """Ancla de texto por columna: derecha en numéricas y botón, centro en Estado,
    izquierda en el resto."""
    texto = COLUMNAS_ALERTAS[col_idx][0]
    if texto in _NUMERICAS_ALERTA or col_idx == _COL_ACCION:
        return "e"
    if texto == "Estado":
        return "center"
    return "w"


class MainWindow(ctk.CTk):
    def __init__(
        self,
        settings: Settings,
        db: Database,
        scheduler: Scheduler,
        mostrar_inicio: bool = True,
    ) -> None:
        super().__init__()

        self.settings = settings
        self.db = db
        self.scheduler = scheduler
        self.tray = None

        self._alertas: list[dict] = []
        self._orden_col: int | None = None
        self._orden_asc: bool = True
        self._header_labels: list[ctk.CTkLabel] = []
        self._solo_no_leidas: bool = False
        self._var_solo_no_leidas: ctk.BooleanVar | None = None

        self.title("g360-stock-watch — Monitoreo de Stock CIPSA")
        self.geometry("900x650")
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self._construir_ui()
        self._refrescar_alertas()
        self._refrescar_header()

        # Manejo del cierre de ventana (X): withdraw, no destroy.
        self.protocol("WM_DELETE_WINDOW", self._on_cerrar)

        # Mostrar u ocultar al inicio según el modo de arranque.
        if not mostrar_inicio:
            self.withdraw()

    # ── construcción de UI ──────────────────────────────────────────

    def _construir_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # Barra de menú
        from src.ui.menu_bar import MenuBar
        self.menu = MenuBar(self, self.settings, self.db, self.scheduler)
        self.config(menu=self.menu)

        # Header (row 0)
        self.header = ctk.CTkFrame(self, height=70, corner_radius=0)
        self.header.grid(row=0, column=0, sticky="ew")
        self.header.grid_propagate(False)
        self.header.grid_columnconfigure(1, weight=1)

        self.lbl_estado = ctk.CTkLabel(
            self.header, text="● Iniciando", text_color="#ff8800",
            font=("Segoe UI", 13, "bold"),
        )
        self.lbl_estado.grid(row=0, column=0, padx=16, pady=(16, 2), sticky="w")

        self.btn_todas = ctk.CTkButton(
            self.header, text="Marcar todas leídas", width=150,
            command=self._marcar_todas,
        )
        self.btn_todas.grid(row=0, column=3, rowspan=2, padx=16, pady=16, sticky="e")

        self.lbl_ultima = ctk.CTkLabel(
            self.header, text="Última actualización: —", font=("Segoe UI", 12)
        )
        self.lbl_ultima.grid(row=1, column=0, padx=16, pady=(0, 16), sticky="w")

        self.chk_solo_no_leidas = ctk.CTkCheckBox(
            self.header,
            text="Solo no leídas",
            variable=ctk.BooleanVar(value=False),
            command=self._on_filtro_no_leidas,
        )
        self.chk_solo_no_leidas.grid(row=1, column=1, padx=16, sticky="w")
        self._var_solo_no_leidas = self.chk_solo_no_leidas.cget("variable")

        self.badge = ctk.CTkLabel(
            self.header,
            text="0 no leídas",
            width=120,
            corner_radius=16,
            fg_color="#2b2b2b",
            text_color="#ffffff",
            font=("Segoe UI", 12, "bold"),
        )
        self.badge.grid(row=0, column=2, rowspan=2, padx=16, pady=16, sticky="e")

        # Título (row 1)
        self.lbl_titulo = ctk.CTkLabel(
            self, text="Alertas de stock", font=("Segoe UI", 16, "bold")
        )
        self.lbl_titulo.grid(row=1, column=0, padx=16, pady=(8, 0), sticky="w")

        # Contenedor de tabla (row 2, con weight)
        self.tabla_container = ctk.CTkScrollableFrame(self, corner_radius=8)
        self.tabla_container.grid(row=2, column=0, padx=16, pady=(8, 16), sticky="nsew")
        self.tabla_container.grid_columnconfigure(_COL_DESCRIPCION, weight=1)

        # Encabezados de columna. Todas salvo la última (botón "Leída") son
        # ordenables. Los anchos se toman de COLUMNAS_ALERTAS.
        self._header_labels = []
        for i, (texto, ancho) in enumerate(COLUMNAS_ALERTAS):
            ordenable = i < _COL_ACCION
            lbl = ctk.CTkLabel(
                self.tabla_container,
                text=texto,
                font=("Segoe UI", 12, "bold"),
                anchor="w",
                width=ancho,
                cursor="hand2" if ordenable else "arrow",
            )
            if ordenable:
                lbl.bind("<Button-1>", lambda e, c=i: self._ordenar_por_alerta(c))
            lbl.grid(row=0, column=i, padx=PADX_FILA_ALERTA, pady=(4, 2), sticky="w")
            self._header_labels.append(lbl)

        self.filas_frame = self.tabla_container  # se agregan filas debajo del header

    # ── ciclo de vida ───────────────────────────────────────────────

    def iniciar_scheduler(self) -> None:
        self.scheduler.iniciar()
        self.lbl_estado.configure(text="● Activo", text_color="#00cc66")
        self.after(30_000, self._refrescar_periodico)

    def _refrescar_periodico(self) -> None:
        self.refrescar()
        self.after(30_000, self._refrescar_periodico)

    def _on_cerrar(self) -> None:
        """Clic en la X: withdraw (ocultar), no destruir la ventana."""
        self.withdraw()

    # ── refrescos ───────────────────────────────────────────────────

    def refrescar(self) -> None:
        """Refresca header y (si la ventana es visible) la tabla de alertas."""
        self._refrescar_header()
        if self.winfo_viewable():
            self._refrescar_alertas()

    def _refrescar_header(self) -> None:
        # Estado del scheduler: error > XLS vacío (datos rancios) > activo/iniciando.
        sin_datos = getattr(self.scheduler, "sin_datos_desde", None)
        if self.scheduler.ultimo_error:
            self.lbl_estado.configure(
                text=f"● Error: {self.scheduler.ultimo_error[:60]}",
                text_color="#ff4444",
            )
        elif sin_datos:
            self.lbl_estado.configure(
                text=f"● {texto_sin_datos(sin_datos)}",
                text_color="#ff8800",
            )
        elif self.scheduler.ultimo_exito:
            self.lbl_estado.configure(text="● Activo", text_color="#00cc66")
        else:
            self.lbl_estado.configure(text="● Iniciando", text_color="#ff8800")

        ts = self.db.obtener_ultimo_timestamp()
        self.lbl_ultima.configure(text=texto_ultima_actualizacion(ts))

        no_leidas = self.db.contar_alertas_no_leidas()
        self.badge.configure(text=f"{no_leidas} no leídas")

    def _valor_alerta(self, col_idx: int):
        """Devuelve una función que extrae el valor ordenable de una alerta.

        Criterios por columna (indices 0..9 de COLUMNAS_ALERTAS):
          - 0 Hora: timestamp ISO (ordenable como datetime)
          - 1 Tipo: alert_type (texto)
          - 2 SKU: sku (texto)
          - 3 Descripcion: descripcion (texto)
          - 4 Origen -> Destino: almacen_origen + almacen_destino (texto)
          - 5 Delta O/D: delta_stock_origen (se muestra "origen / destino" pero
            se ordena por el delta de origen)
          - 6 Predesp.: predespacho_valor (None si no aplica)
          - 7 Stock act.: stock_actual
          - 8 Umbral: umbral_usado
          - 9 Estado: 1 si leída, 0 si no leída
        """
        if col_idx == 0:  # Hora
            return lambda a: a.get("timestamp", "")
        if col_idx == 1:  # Tipo
            return lambda a: a.get("alert_type", "")
        if col_idx == 2:  # SKU
            return lambda a: a.get("sku", "")
        if col_idx == 3:  # Descripcion
            return lambda a: a.get("descripcion", "")
        if col_idx == 4:  # Origen -> Destino
            return lambda a: f"{a.get('almacen_origen', '')} → {a.get('almacen_destino', '')}"
        if col_idx == 5:  # Delta O/D -> delta_stock_origen
            return lambda a: a.get("delta_stock_origen", 0)
        if col_idx == 6:  # Predesp.
            return lambda a: _predespacho_alerta(a)
        if col_idx == 7:  # Stock act.
            return lambda a: a.get("stock_actual")
        if col_idx == 8:  # Umbral
            return lambda a: a.get("umbral_usado", 0)
        if col_idx == 9:  # Estado
            return lambda a: 1 if a.get("leida") else 0
        return lambda a: ""

    def _pintar_alertas(self, alertas: list[dict]) -> None:
        """Pinta las filas de alertas (salvo encabezado en fila 0).

        Limpia primero los widgets con row > 0. `alertas` ya debe venir
        ordenada segun el estado de orden activo.
        """
        # Limpiar filas existentes (salvo encabezado en fila 0)
        for widget in self.filas_frame.winfo_children():
            info = widget.grid_info()
            if int(info.get("row", 0)) > 0:
                widget.destroy()

        if not alertas:
            vacio = ctk.CTkLabel(
                self.filas_frame,
                text=texto_vacio_alertas(),
                anchor="w",
                font=("Segoe UI", 11, "italic"),
                text_color="#888888",
            )
            vacio.grid(
                row=1, column=0, columnspan=len(COLUMNAS_ALERTAS),
                padx=PADX_FILA_ALERTA, pady=8, sticky="w",
            )
            return

        for idx, a in enumerate(alertas, start=1):
            fila = ctk.CTkFrame(self.filas_frame, corner_radius=6, fg_color="#2b2b2b")
            fila.grid(
                row=idx, column=0, columnspan=len(COLUMNAS_ALERTAS),
                padx=PADX_FILA_ALERTA, pady=2, sticky="ew",
            )
            fila.grid_columnconfigure(_COL_DESCRIPCION, weight=1)

            valores = _valores_fila_alerta(a)
            for col, val in enumerate(valores):
                text_color = None
                font = ("Segoe UI", 11)
                if col == _COL_ESTADO:
                    text_color, font = _estilo_estado_alerta(a.get("leida"))
                lbl = ctk.CTkLabel(
                    fila,
                    text=val,
                    anchor=_ancla_columna_alerta(col),
                    font=font,
                    width=COLUMNAS_ALERTAS[col][1],
                    text_color=text_color,
                )
                lbl.grid(row=0, column=col, padx=PADX_FILA_ALERTA, pady=4, sticky="w")

            btn = ctk.CTkButton(
                fila,
                text="Leída",
                width=COLUMNAS_ALERTAS[_COL_ACCION][1],
                height=24,
            )
            if a.get("leida"):
                btn.configure(state="disabled", command=None)
            else:
                btn.configure(command=lambda aid=a.get("id"): self._marcar_leida(aid))
            btn.grid(
                row=0, column=_COL_ACCION,
                padx=PADX_FILA_ALERTA, pady=4, sticky="e",
            )

    def _ordenar_por_alerta(self, col_idx: int) -> None:
        """Ordena las alertas mostradas por la columna `col_idx` y re-pinta."""
        self._orden_col, self._orden_asc = siguiente_orden(
            self._orden_col, self._orden_asc, col_idx
        )
        if self._orden_col is not None:
            valor_de = self._valor_alerta(self._orden_col)
            self._alertas = ordenar_filas(
                self._alertas, valor_de, inverso=not self._orden_asc
            )

        # Actualizar flecha en el encabezado activo.
        for i, lbl in enumerate(self._header_labels):
            activa = i == self._orden_col and self._orden_col is not None
            base = COLUMNAS_ALERTAS[i][0]
            lbl.configure(text=texto_encabezado(base, activa, self._orden_asc))

        self._pintar_alertas(self._alertas)

    def _on_filtro_no_leidas(self) -> None:
        """Marca el filtro "Solo no leídas" y re-pinta la tabla."""
        var = self._var_solo_no_leidas
        if var is None:
            return
        self._solo_no_leidas = bool(var.get())
        self._refrescar_alertas()

    def _refrescar_alertas(self) -> None:
        self._alertas = self.db.obtener_alertas(
            solo_no_leidas=self._solo_no_leidas, limit=300
        )

        # Re-aplicar el orden activo si lo hay; si no, mantener el orden de la DB (timestamp DESC).
        if self._orden_col is not None:
            valor_de = self._valor_alerta(self._orden_col)
            self._alertas = ordenar_filas(
                self._alertas, valor_de, inverso=not self._orden_asc
            )

        self._pintar_alertas(self._alertas)

    def _marcar_leida(self, alerta_id: int) -> None:
        self.db.marcar_alerta_leida(alerta_id)
        self._refrescar_alertas()
        self._refrescar_header()
        if self.tray is not None:
            self.tray.actualizar_contador()

    def _marcar_todas(self) -> None:
        self.db.marcar_todas_leidas()
        self.refrescar()
        if self.tray is not None:
            self.tray.actualizar_contador()

    def on_check(self, alertas, sembrado: bool, resumen: dict) -> None:
        """Callback del scheduler: refresca la UI en el hilo de Tk."""
        self.after(0, self.refrescar)
