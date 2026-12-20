"""Barra de menú: Archivo / Ver / Ayuda.

Integrada con el system tray: "Salir" realiza el cierre ordenado a través del
tray (scheduler → tray → root → DB). Cerrar la ventana principal (X) hace
withdraw, no destroy, por lo que la app sigue viva en bandeja.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox

from src.config import Settings
from src.database import Database
from src.scheduler import Scheduler
from src.ui.config_dialog import ConfigDialog
from src.ui.history_view import HistoryView


class MenuBar(tk.Menu):
    def __init__(
        self,
        parent,
        settings: Settings,
        db: Database,
        scheduler: Scheduler,
        tray=None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.db = db
        self.scheduler = scheduler
        self.tray = tray
        self._construir()

    def _construir(self) -> None:
        # ── Archivo ────────────────────────────────────────────────
        m_archivo = tk.Menu(self, tearoff=0)
        m_archivo.add_command(label="Resetear baseline", command=self._reset_baseline)
        m_archivo.add_separator()
        m_archivo.add_command(label="Salir", command=self._salir)
        self.add_cascade(label="Archivo", menu=m_archivo)

        # ── Ver ────────────────────────────────────────────────────
        m_ver = tk.Menu(self, tearoff=0)
        m_ver.add_command(label="Histórico", command=self._abrir_historial)
        m_ver.add_command(label="Configuración…", command=self._abrir_config)
        self.add_cascade(label="Ver", menu=m_ver)

        # ── Ayuda ──────────────────────────────────────────────────
        m_ayuda = tk.Menu(self, tearoff=0)
        m_ayuda.add_command(label="Acerca de", command=self._acerca)
        self.add_cascade(label="Ayuda", menu=m_ayuda)

    # ── acciones ───────────────────────────────────────────────────

    def _reset_baseline(self) -> None:
        if not messagebox.askyesno(
            "Resetear baseline",
            "¿Borrar el baseline actual? La próxima corrida lo volverá a "
            "establecer desde cero y podría generar muchas alertas de transferencia.",
        ):
            return
        self.scheduler.solicitar_reset_baseline()
        messagebox.showinfo(
            "Baseline",
            "Baseline marcado para reset. Se re-siembrará en el próximo chequeo.",
        )

    def _abrir_historial(self) -> None:
        HistoryView(self, self.db)

    def _abrir_config(self) -> None:
        ConfigDialog(self, self.settings)

    def _salir(self) -> None:
        """Cierre ordenado a través del tray (scheduler → tray → root → DB)."""
        if self.tray is not None:
            self.tray.salir()
        else:
            self.scheduler.detener()
            self.master.destroy()
            self.db.cerrar()

    def _acerca(self) -> None:
        messagebox.showinfo(
            "Acerca de",
            "g360-stock-watch v2.0.0\n\n"
            "Monitoreo de stock CIPSA: detección de transferencias "
            "(INSPECCION→VES, APT→VES) con umbrales híbridos (absoluto + "
            "porcentual) y alertas de predespacho.\n"
            "App de bandeja del sistema. Parte del ecosistema G360.",
        )
