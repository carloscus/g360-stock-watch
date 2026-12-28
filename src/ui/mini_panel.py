"""MiniPanel: ventana compacta accesible desde el tray de bandeja.

Muestra: estado del scheduler, contador de no leídas, última actualización,
últimas 5 alertas y botones de acceso rápido a alertas / movimientos /
existencias. Los datos siempre se leen de `db` (no depende de root.refrescar).

Cierre X -> withdraw (no destroy). Se posiciona en la esquina inferior
derecha con margen 24 (sin topmost).
"""

from __future__ import annotations

import logging
from datetime import datetime
import tkinter as tk

import customtkinter as ctk

from src.config import Settings
from src.database import Database
from src.ui import tema
from src.ui.orden_tabla import (
    etiqueta_tipo,
    formatear_fecha,
    texto_sin_datos,
    texto_ultima_actualizacion,
    texto_vacio_alertas,
)

logger = logging.getLogger(__name__)

MARGEN = 24
ALTO = 300
ANCHO = 400
TITULO = "Stock Watch — Panel rápido"


# ── helpers puros a nivel de módulo ──────────────────────────────────────

def _formatear_alerta(fila: dict) -> str:
    """Formatea una alerta para el mini panel.

    Formato: "dd/mm HH:MM · TIPO_LEGIBLE · SKU". Un timestamp inválido no lanza.
    """
    ts = fila.get("timestamp", "") or ""
    ts_fmt = formatear_fecha(ts)
    tipo = etiqueta_tipo(fila.get("alert_type", ""))
    sku = fila.get("sku", "")
    return f"{ts_fmt} · {tipo} · {sku}"


def _texto_sin_datos_scheduler(scheduler, ahora=None) -> str:
    """Aviso visible de XLS vacío según el estado del scheduler ('' si hay datos)."""
    ts = getattr(scheduler, "sin_datos_desde", None)
    if not ts:
        return ""
    return texto_sin_datos(ts, ahora=ahora)


def _posicion_ventana(ancho_pantalla: int, alto_pantalla: int) -> tuple[int, int]:
    """Calcula la posición (x, y) esquina inferior derecha con margen 24.

    Función pura: testeable sin Tk ni ventana real.
    """
    x = ancho_pantalla - ANCHO - MARGEN
    y = alto_pantalla - ALTO - MARGEN
    return (x, y)


# ── MiniPanel ────────────────────────────────────────────────────────────

class MiniPanel(ctk.CTkToplevel):
    """Panel rápido de bandeja: estado, últimas alertas y accesos a detalle."""

    def __init__(self, root, db: Database, settings: Settings, tray) -> None:
        super().__init__(root)
        self.db = db
        self.settings = settings
        self.tray = tray

        self.title(TITULO)
        self.geometry(f"{ANCHO}x{ALTO}")
        self.resizable(False, False)

        # Posición inicial: esquina inferior derecha con margen 24.
        try:
            x, y = _posicion_ventana(
                self.winfo_screenwidth(), self.winfo_screenheight()
            )
            self.geometry(f"+{x}+{y}")
        except Exception:  # noqa: BLE001 - si falla la pantalla, usar default
            pass

        self._construir_ui()
        self.refrescar()

        # Cierre X: withdraw, no destroy.
        self.protocol("WM_DELETE_WINDOW", self._on_cerrar)

    # ── UI ─────────────────────────────────────────────────────────────

    def _construir_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        # Estado del scheduler
        self.lbl_estado = ctk.CTkLabel(
            self, text="● Iniciando", text_color=tema.color("naranja_estado"),
            font=("Segoe UI", 13, "bold"),
        )
        self.lbl_estado.grid(row=0, column=0, padx=16, pady=(16, 4), sticky="w")

        # Contador no leídas
        self.lbl_no_leidas = ctk.CTkLabel(
            self, text="0 no leídas", font=("Segoe UI", 12, "bold")
        )
        self.lbl_no_leidas.grid(row=1, column=0, padx=16, pady=(0, 4), sticky="w")

        # Última actualización
        self.lbl_ultima = ctk.CTkLabel(
            self, text="Última actualización: —", font=("Segoe UI", 11)
        )
        self.lbl_ultima.grid(row=2, column=0, padx=16, pady=(0, 12), sticky="w")

        # Aviso de XLS vacío (oculto mientras haya datos frescos).
        self.lbl_sin_datos = ctk.CTkLabel(
            self, text="", text_color=tema.color("amarillo_aviso"),
            font=("Segoe UI", 11, "bold"), anchor="w",
        )
        self.lbl_sin_datos.grid(row=3, column=0, padx=16, pady=(0, 8), sticky="w")
        self.lbl_sin_datos.grid_remove()

        # Últimas alertas
        self.lbl_alertas_titulo = ctk.CTkLabel(
            self, text="Últimas alertas", font=("Segoe UI", 12, "bold")
        )
        self.lbl_alertas_titulo.grid(row=4, column=0, padx=16, pady=(0, 4), sticky="w")

        self.frame_alertas = ctk.CTkScrollableFrame(self, corner_radius=6)
        self.frame_alertas.grid(row=5, column=0, padx=16, pady=(0, 12), sticky="nsew")
        self.grid_rowconfigure(5, weight=1)

        # Botones de acceso rápido
        self.btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.btn_frame.grid(row=6, column=0, padx=16, pady=(0, 16), sticky="ew")
        for i in range(3):
            self.btn_frame.grid_columnconfigure(i, weight=1)

        self.btn_alertas = ctk.CTkButton(
            self.btn_frame, text="Ver alertas", width=100,
            command=lambda: self.tray.abrir_alertas(),
        )
        self.btn_alertas.grid(row=0, column=0, padx=4, pady=4)

        self.btn_movimientos = ctk.CTkButton(
            self.btn_frame, text="Movimientos", width=100,
            command=lambda: self.tray.abrir_movimientos(),
        )
        self.btn_movimientos.grid(row=0, column=1, padx=4, pady=4)

        self.btn_existencias = ctk.CTkButton(
            self.btn_frame, text="Existencias", width=100,
            command=lambda: self.tray.abrir_existencias(),
        )
        self.btn_existencias.grid(row=0, column=2, padx=4, pady=4)

    # ── ciclo de vida ──────────────────────────────────────────────────

    def _on_cerrar(self) -> None:
        """Clic en la X: withdraw (ocultar), no destruir."""
        self.withdraw()

    def refrescar(self, ahora: datetime | None = None) -> None:
        """Re-lee todo desde la DB y refresca la UI.

        `ahora` es el instante de referencia para el aviso de "sin datos"
        (solo cuando el scheduler está sin datos frescos). Si se omite, se
        usa el comportamiento actual: fecha real del sistema.
        Tolerante a TclError (ventana ya no existe) y a fallos de DB
        (no romper el ciclo).
        """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:  # noqa: BLE001
            return

        # Estado del scheduler (patrón de main_window).
        try:
            scheduler_estado = self._estado_scheduler(modo=tema.modo_actual())
            self.lbl_estado.configure(text=scheduler_estado[0], text_color=scheduler_estado[1])
        except Exception:  # noqa: BLE001
            logger.debug("No se pudo refrescar el estado del mini panel", exc_info=True)

        # Contador de no leídas.
        try:
            n = self.db.contar_alertas_no_leidas()
            self.lbl_no_leidas.configure(text=f"{n} no leídas")
        except Exception:  # noqa: BLE001
            logger.debug("No se pudo contar no leídas para el mini panel", exc_info=True)

        # Última actualización.
        try:
            ts = self.db.obtener_ultimo_timestamp()
            self.lbl_ultima.configure(text=texto_ultima_actualizacion(ts))
        except Exception:  # noqa: BLE001
            logger.debug("No se pudo obtener último timestamp para el mini panel", exc_info=True)

        # Aviso de XLS vacío (solo si el scheduler está sin datos frescos).
        try:
            lbl_sin_datos = getattr(self, "lbl_sin_datos", None)
            if lbl_sin_datos is not None:
                aviso = _texto_sin_datos_scheduler(
                    getattr(self.tray, "scheduler", None), ahora=ahora
                )
                if aviso:
                    lbl_sin_datos.configure(text=aviso)
                    lbl_sin_datos.grid()
                else:
                    lbl_sin_datos.grid_remove()
        except Exception:  # noqa: BLE001
            logger.debug("No se pudo refrescar el aviso de sin datos", exc_info=True)

        # Últimas 5 alertas.
        self._refrescar_lista_alertas()

    def _estado_scheduler(self, modo: str = "dark") -> tuple[str, str]:
        """Devuelve (texto, color) del estado del scheduler.

        Usa los mismos textos/colores que main_window.py:
        - Error -> rojo
        - Exito -> verde
        - fallback -> naranja "Iniciando".
        Los colores se resuelven vía tema.py para que `modo="light"` devuelva
        el par claro y el default ("dark") conserve el render actual.
        """
        scheduler = getattr(self.tray, "scheduler", None)
        if scheduler is not None:
            ultimo_error = getattr(scheduler, "ultimo_error", None)
            ultimo_exito = getattr(scheduler, "ultimo_exito", None)
            if ultimo_error:
                return ("● Error", tema.color("error", modo))
            if ultimo_exito:
                return ("● Activo", tema.color("exito", modo))
        return ("● Iniciando", tema.color("naranja_estado", modo))

    def _refrescar_lista_alertas(self) -> None:
        """Lee las últimas 5 alertas de la DB y las muestra."""
        try:
            for widget in self.frame_alertas.winfo_children():
                widget.destroy()
        except tk.TclError:  # noqa: BLE001
            return

        try:
            alertas = self.db.obtener_alertas(limit=5)
        except Exception:  # noqa: BLE001 - DB puede no estar lista
            logger.debug("No se pudo leer alertas para el mini panel", exc_info=True)
            self._mostrar_vacio(texto_vacio_alertas())
            return

        if not alertas:
            self._mostrar_vacio(texto_vacio_alertas())
            return

        for idx, fila in enumerate(alertas):
            texto = _formatear_alerta(fila)
            lbl = ctk.CTkLabel(
                self.frame_alertas,
                text=texto,
                anchor="w",
                justify="left",
                wraplength=330,
                font=("Segoe UI", 11),
            )
            lbl.grid(row=idx, column=0, padx=4, pady=2, sticky="w")

    def _mostrar_vacio(self, texto: str) -> None:
        """Muestra un texto de estado vacío en la lista de alertas."""
        try:
            for widget in self.frame_alertas.winfo_children():
                widget.destroy()
        except tk.TclError:  # noqa: BLE001
            return
        lbl = ctk.CTkLabel(
            self.frame_alertas,
            text=texto,
            anchor="w",
            justify="left",
            wraplength=330,
            font=("Segoe UI", 11, "italic"),
            text_color=tema.color("texto_tenue"),
        )
        lbl.grid(row=0, column=0, padx=4, pady=2, sticky="w")
