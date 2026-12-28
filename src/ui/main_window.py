"""Ventana principal de g360-stock-watch (customtkinter, modo oscuro, 900x650).

Header: última actualización, estado, badge de alertas no leídas y botón
"Marcar todas leídas".
Tabla de alertas con filas: timestamp, tipo, SKU, descripción, almacén,
variación O/D, disponible / predespacho, umbral y botón "Leída".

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
from src.ui import tema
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
    texto_vacio_alertas,
    texto_ultima_actualizacion,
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
# 9 columnas; suma de anchos = 784, con PADX_FILA_ALERTA=2 sobre 9 columnas da
# 784 + 36 = 820 <= 839 (ANCHO_UTIL_ALERTAS).
COLUMNAS_ALERTAS = [
    ("Hora", 64),
    ("Tipo", 104),
    ("SKU", 44),
    ("Descripción", 204),
    ("Almacén", 64),
    ("Variación O/D", 92),
    ("Disp. / Pred.", 112),
    ("Umbral", 54),
    ("", 46),  # botón Leída
]

ANCHO_UTIL_ALERTAS = 839
PADX_FILA_ALERTA = 2


def _indice_columna_alerta(etiqueta: str) -> int:
    """Devuelve el índice de la columna cuya etiqueta coincide con `etiqueta`."""
    for i, (texto, _ancho) in enumerate(COLUMNAS_ALERTAS):
        if texto == etiqueta:
            return i
    raise KeyError(f"columna de alerta no encontrada: {etiqueta!r}")


# Índices derivados de COLUMNAS_ALERTAS (no hardcodeados).
_COL_ACCION = len(COLUMNAS_ALERTAS) - 1  # botón "Leída"
_COL_DESCRIPCION = _indice_columna_alerta("Descripción")  # 3
_COL_DISP_PRED = _indice_columna_alerta("Disp. / Pred.")  # 6


def _ancla_columna_alerta(col_idx: int) -> str:
    """Ancla de texto por columna.

    "e" en Variación O/D, Disp. / Pred., Umbral y acción; "w" en el resto.
    """
    texto = COLUMNAS_ALERTAS[col_idx][0]
    if texto in ("Variación O/D", "Disp. / Pred.", "Umbral") or col_idx == _COL_ACCION:
        return "e"
    return "w"


def _almacen_alerta(a: dict) -> str:
    """Almacén propio de la alerta.

    En transferencias es el ORIGEN; en ingresos el DESTINO. Si no hay ninguno,
    devuelve "—".
    """
    alert_type = a.get("alert_type")
    if alert_type in ("INGRESO_APT", "INGRESO_VES_EXTERNO"):
        return a.get("almacen_destino") or "—"
    return a.get("almacen_origen") or a.get("almacen_destino") or "—"


def _disponible_alerta(a: dict):
    """Disponible de la alerta.

    Docstring: en transferencias es el disponible del ORIGEN.
    Devuelve stock_actual si el almacén tiene campo "disponible" válido y hay
    almacén, si no None.
    """
    alm = _almacen_alerta(a)
    if alm == "—":
        return None
    if not campo_valido(alm, "disponible"):
        return None
    return a.get("stock_actual")


def _predespacho_alerta(a: dict):
    """Valor de predespacho de la alerta, o None si no aplica.

    None si alert_type en ("INGRESO_APT", "INGRESO_VES_EXTERNO"), o si no hay
    almacén, o si el almacén no tiene campo "predespacho" válido. Si no,
    devuelve a.get("predespacho_valor").
    """
    alert_type = a.get("alert_type")
    if alert_type in ("INGRESO_APT", "INGRESO_VES_EXTERNO"):
        return None
    alm = _almacen_alerta(a)
    if alm == "—":
        return None
    if not campo_valido(alm, "predespacho"):
        return None
    return a.get("predespacho_valor")


def _texto_variacion_alerta(a: dict) -> str:
    """Texto de variación O/D.

    "—" si ambos deltas son 0 o ausentes, si no
    f"{formatear_cantidad(o)} / {formatear_cantidad(d)}".
    """
    o = a.get("delta_stock_origen", 0)
    d = a.get("delta_stock_destino", 0)
    if not o and not d:
        return "—"
    return f"{formatear_cantidad(o)} / {formatear_cantidad(d)}"


def _texto_umbral_alerta(a: dict) -> str:
    """Texto de umbral usado.

    "—" si no hay umbral_usado, si no formatear_cantidad.
    """
    if not a.get("umbral_usado"):
        return "—"
    return formatear_cantidad(a.get("umbral_usado"))


def _texto_boton_leida(leida) -> str:
    """Texto del botón de acción: "✓" si está leída, si no "Leída"."""
    return "✓" if leida else "Leída"


def _celda_disp_pred(a: dict, modo: str = "dark") -> tuple[str, str, str, str]:
    """(disp_txt, disp_color, pred_txt, pred_color) para la celda Disp. / Pred.

    Los colores se resuelven por token (tema.py): exito (disponible),
    ambar (predespacho), texto_tenue ("—"). El modo por defecto es "dark" para
    conservar el render actual (IDÉNTICO en oscuro).
    """
    disp = _disponible_alerta(a)
    pred = _predespacho_alerta(a)

    if disp is None:
        disp_txt, disp_color = "—", tema.color("texto_tenue", modo)
    else:
        disp_txt, disp_color = formatear_cantidad(disp), tema.color("exito", modo)

    if pred is None:
        pred_txt, pred_color = "—", tema.color("texto_tenue", modo)
    else:
        pred_txt, pred_color = formatear_cantidad(pred), tema.color("ambar", modo)

    return disp_txt, disp_color, pred_txt, pred_color


def _valores_fila_alerta(a: dict) -> list[str]:
    """Celdas de una fila de alerta (EXACTAMENTE 8 celdas, índices 0..7):

    [fecha, etiqueta_tipo, sku, descripcion recortada a 22, almacén,
     variación O/D, "disp_txt / pred_txt", umbral].
    """
    celda = _celda_disp_pred(a, modo=tema.modo_actual())
    return [
        formatear_fecha(a.get("timestamp", "")),
        etiqueta_tipo(a.get("alert_type", "")),
        a.get("sku", ""),
        _recortar(a.get("descripcion", ""), 22),
        _almacen_alerta(a),
        _texto_variacion_alerta(a),
        f"{celda[0]} / {celda[2]}",
        _texto_umbral_alerta(a),
    ]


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
        self.header = ctk.CTkFrame(self, height=84, corner_radius=0)
        self.header.grid(row=0, column=0, sticky="ew")
        self.header.grid_propagate(False)
        self.header.grid_rowconfigure(0, minsize=36, weight=1)
        self.header.grid_rowconfigure(1, minsize=36, weight=1)
        self.header.grid_columnconfigure(1, weight=1)

        self.lbl_estado = ctk.CTkLabel(
            self.header, text="● Iniciando", text_color=tema.color("naranja_estado"),
            font=("Segoe UI", 13, "bold"),
        )
        self.lbl_estado.grid(row=0, column=0, padx=16, pady=(8, 0), sticky="w")

        self.btn_todas = ctk.CTkButton(
            self.header, text="Marcar todas leídas", width=150,
            command=self._marcar_todas,
        )
        self.btn_todas.grid(row=0, column=3, rowspan=2, padx=16, pady=12, sticky="e")

        self.lbl_ultima = ctk.CTkLabel(
            self.header, text="Última actualización: —", font=("Segoe UI", 12)
        )
        self.lbl_ultima.grid(row=1, column=0, padx=16, pady=(0, 8), sticky="w")

        self.chk_solo_no_leidas = ctk.CTkCheckBox(
            self.header,
            text="Solo no leídas",
            variable=ctk.BooleanVar(value=False),
            command=self._on_filtro_no_leidas,
        )
        self.chk_solo_no_leidas.grid(row=1, column=1, padx=16, pady=(0, 4), sticky="w")
        self._var_solo_no_leidas = self.chk_solo_no_leidas.cget("variable")

        self.badge = ctk.CTkLabel(
            self.header,
            text="0 no leídas",
            width=120,
            corner_radius=16,
            fg_color=tema.color("fondo_neutro"),
            text_color=tema.color("texto_primario"),
            font=("Segoe UI", 12, "bold"),
        )
        self.badge.grid(row=0, column=2, rowspan=2, padx=16, pady=12, sticky="e")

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
                anchor=_ancla_columna_alerta(i),
                width=ancho,
                cursor="hand2" if ordenable else "arrow",
            )
            if ordenable:
                lbl.bind("<Button-1>", lambda e, c=i: self._ordenar_por_alerta(c))
            lbl.grid(row=0, column=i, padx=PADX_FILA_ALERTA, pady=(6, 4), sticky="w")
            self._header_labels.append(lbl)

        self.filas_frame = self.tabla_container  # se agregan filas debajo del header

    # ── ciclo de vida ───────────────────────────────────────────────

    def iniciar_scheduler(self) -> None:
        self.scheduler.iniciar()
        self.lbl_estado.configure(text="● Activo", text_color=tema.color("exito"))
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
                text_color=tema.color("error"),
            )
        elif sin_datos:
            self.lbl_estado.configure(
                text=f"● {texto_sin_datos(sin_datos)}",
                text_color=tema.color("naranja_estado"),
            )
        elif self.scheduler.ultimo_exito:
            self.lbl_estado.configure(text="● Activo", text_color=tema.color("exito"))
        else:
            self.lbl_estado.configure(text="● Iniciando", text_color=tema.color("naranja_estado"))

        ts = self.db.obtener_ultimo_timestamp()
        self.lbl_ultima.configure(text=texto_ultima_actualizacion(ts))

        no_leidas = self.db.contar_alertas_no_leidas()
        self.badge.configure(text=f"{no_leidas} no leídas")

    def _valor_alerta(self, col_idx: int):
        """Devuelve una función que extrae el valor ordenable de una alerta.

        Criterios por columna (indices 0..7 de COLUMNAS_ALERTAS, el 8 es acción):
          - 0 Hora: timestamp ISO (ordenable como datetime)
          - 1 Tipo: alert_type (texto)
          - 2 SKU: sku (texto)
          - 3 Descripcion: descripcion (texto)
          - 4 Almacén: _almacen_alerta(a) (texto)
          - 5 Variación O/D: delta_stock_origen (se ordena por delta de origen)
          - 6 Disp. / Pred.: _disponible_alerta(a) (ordena solo por disponible)
          - 7 Umbral: umbral_usado
          - default: ""
        """
        if col_idx == 0:  # Hora
            return lambda a: a.get("timestamp", "")
        if col_idx == 1:  # Tipo
            return lambda a: a.get("alert_type", "")
        if col_idx == 2:  # SKU
            return lambda a: a.get("sku", "")
        if col_idx == 3:  # Descripcion
            return lambda a: a.get("descripcion", "")
        if col_idx == 4:  # Almacen
            return lambda a: _almacen_alerta(a)
        if col_idx == 5:  # Variacion O/D -> delta_stock_origen
            return lambda a: a.get("delta_stock_origen", 0)
        if col_idx == 6:  # Disp. / Pred. -> disponible (ordena solo por disponible)
            return lambda a: _disponible_alerta(a)
        if col_idx == 7:  # Umbral
            return lambda a: a.get("umbral_usado", 0)
        return lambda a: ""

    def _pintar_alertas(self, alertas: list[dict]) -> None:
        """Pinta las filas de alertas (salvo encabezado en fila 0).

        Limpia primero los widgets con row > 0. `alertas` ya debe venir
        ordenada según el estado de orden activo.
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
                text_color=tema.color("texto_tenue"),
            )
            vacio.grid(
                row=1, column=0, columnspan=len(COLUMNAS_ALERTAS),
                padx=PADX_FILA_ALERTA, pady=8, sticky="w",
            )
            return

        # Fuente de la fila: normal si leída, bold si no leída.
        for idx, a in enumerate(alertas, start=1):
            leida = bool(a.get("leida"))
            fila_font = ("Segoe UI", 11, "bold") if not leida else ("Segoe UI", 11)
            fila_fg = tema.color("fondo_no_leida") if not leida else tema.color("fondo_neutro")

            fila = ctk.CTkFrame(
                self.filas_frame, corner_radius=6, fg_color=fila_fg,
            )
            fila.grid(
                row=idx, column=0, columnspan=len(COLUMNAS_ALERTAS),
                padx=PADX_FILA_ALERTA, pady=4, sticky="ew",
            )
            fila.grid_columnconfigure(_COL_DESCRIPCION, weight=1)

            # Celdas 0..5, 7 (salvo la compuesta 6 y la acción 8).
            valores = _valores_fila_alerta(a)
            for col in range(len(COLUMNAS_ALERTAS)):
                if col == _COL_ACCION:
                    continue
                if col == _COL_DISP_PRED:
                    continue
                val = valores[col]
                lbl = ctk.CTkLabel(
                    fila,
                    text=val,
                    anchor=_ancla_columna_alerta(col),
                    font=fila_font,
                    width=COLUMNAS_ALERTAS[col][1],
                )
                lbl.grid(
                    row=0, column=col,
                    padx=PADX_FILA_ALERTA, pady=4,
                    sticky=_ancla_columna_alerta(col),
                )

            # Celda compuesta Disp. / Pred. (columna 6): frame 112x24 con 3 labels.
            disp_txt, disp_color, pred_txt, pred_color = _celda_disp_pred(a, modo=tema.modo_actual())
            frame_disp = ctk.CTkFrame(
                fila, width=112, height=24, fg_color="transparent",
            )
            frame_disp.grid_propagate(False)
            frame_disp.grid(
                row=0, column=_COL_DISP_PRED,
                padx=PADX_FILA_ALERTA, pady=4, sticky="w",
            )

            lbl_disp = ctk.CTkLabel(
                frame_disp,
                text=disp_txt,
                width=50, anchor="e",
                font=fila_font,
                text_color=disp_color,
            )
            lbl_disp.grid(row=0, column=0, sticky="e")

            lbl_sep = ctk.CTkLabel(
                frame_disp,
                text="/",
                width=12, anchor="center",
                font=fila_font,
                text_color=tema.color("texto_tenue"),
            )
            lbl_sep.grid(row=0, column=1, sticky="ew")

            lbl_pred = ctk.CTkLabel(
                frame_disp,
                text=pred_txt,
                width=50, anchor="w",
                font=fila_font,
                text_color=pred_color,
            )
            lbl_pred.grid(row=0, column=2, sticky="w")

            # Botón de acción (columna _COL_ACCION = 8).
            btn_texto = _texto_boton_leida(leida)
            btn = ctk.CTkButton(
                fila,
                text=btn_texto,
                width=COLUMNAS_ALERTAS[_COL_ACCION][1],
                height=24,
                font=fila_font,
            )
            if leida:
                btn.configure(state="disabled", command=None)
            else:
                btn.configure(
                    state="normal",
                    command=lambda aid=a.get("id"): self._marcar_leida(aid),
                )
            btn.grid(
                row=0, column=_COL_ACCION,
                padx=PADX_FILA_ALERTA, pady=4,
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
