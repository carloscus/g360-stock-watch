"""System tray de g360-stock-watch (pystray + Pillow).

Icono en bandeja con menú contextual:
- Ver movimientos significativos (default_action)
- Ver existencias en almacén <almacen_vista_defecto>
- Activar con Windows (checked)
- Más ▸ Configuración / Resetear baseline / Ver alertas / Histórico
- Salir

Todo el acceso a Tk se hace desde el hilo principal mediante
`root.after(0, callback)` para evitar llamadas a Tk desde hilos secundarios
(pystray y scheduler corren en hilos propios).

Si pystray no está instalado o falla al inicializar, la app sigue en modo
scheduler-only (sin bandeja) y el degradation es silenciosa.
"""

from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from src import autostart, rutas
from src.config import Settings
from src.database import Database
from src.scheduler import Scheduler
from src.ui import tema

logger = logging.getLogger(__name__)

TOOLTIP = "Stock Watch — Monitoreo de almacenes"
BADGE_COLOR = tema.color("badge_fondo", "dark")  # rojo
BADGE_BORDER = tema.color("texto_primario", "dark")


# ── badge puro (testeable sin Tk) ──────────────────────────────────────


def renderizar_badge(contador: int) -> Image.Image:
    """Renderiza el icono de bandeja con badge de contador.

    Función pura a nivel de módulo: no depende de Tk ni de pystray.

    - Carga `rutas.RUTA_ICONO` con Pillow, `convert("RGBA")`, resize 64x64
      (LANCZOS). Si falla, base azul 64x64.
    - `contador <= 0` => devuelve la base sin badge.
    - Si >0: círculo rojo con borde blanco en la esquina inferior derecha,
      texto blanco ("9+" si >9, si no el número). Fuente arial 22 con
      fallback `ImageFont.load_default()`.
    """
    # Cargar base
    try:
        base = Image.open(str(rutas.RUTA_ICONO)).convert("RGBA")
        base = base.resize((64, 64), Image.LANCZOS)
    except Exception:  # noqa: BLE001
        base = Image.new("RGBA", (64, 64), color=(0, 120, 215, 255))

    if contador <= 0:
        return base

    img = base.copy()
    draw = ImageDraw.Draw(img)

    # Círculo rojo en esquina inferior derecha con borde blanco.
    radio = 26
    cx = 64 - radio - 4
    cy = 64 - radio - 4
    draw.ellipse(
        [cx - radio, cy - radio, cx + radio, cy + radio],
        fill=BADGE_COLOR,
        outline=BADGE_BORDER,
        width=3,
    )

    # Texto del contador.
    texto = "9+" if contador > 9 else str(contador)
    try:
        fuente = ImageFont.truetype("arial.ttf", 22)
    except Exception:  # noqa: BLE001
        fuente = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), texto, font=fuente)
    ancho_texto = bbox[2] - bbox[0]
    alto_texto = bbox[3] - bbox[1]
    x = cx - ancho_texto / 2 - bbox[0]
    y = cy - alto_texto / 2 - bbox[1]
    draw.text((x, y), texto, font=fuente, fill=BADGE_BORDER)

    return img


class TrayApp:
    """Icono de bandeja y menú contextual de g360-stock-watch."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        scheduler: Scheduler,
        root: tk.Tk,
    ) -> None:
        self.settings = settings
        self.db = db
        self.scheduler = scheduler
        self.root = root
        self._icon: object | None = None
        self._disponible = False
        self._contador_no_leidas = 0
        self._ultimo_contador = None
        self._movimientos_view = None
        self._existencias_view = None
        self._mini_panel = None
        self._permanencia_view = None
        self._saliendo = False
        self._pystray = self._importar_pystray()

    # ── import condicional de pystray ──────────────────────────────────

    def _importar_pystray(self):
        """Importa pystray de forma condicional (Linux/macOS sin bandeja)."""
        try:
            import pystray  # type: ignore
            from PIL import Image  # type: ignore

            return pystray, Image
        except Exception as exc:  # noqa: BLE001 - degradation graceful
            logger.debug("pystray no disponible (modo scheduler-only): %s", exc)
            return None

    # ── ciclo de vida ────────────────────────────────────────────────

    def iniciar(self) -> None:
        """Arranca el icono de bandeja (bloqueante en su propio hilo)."""
        if self._pystray is None:
            self._disponible = False
            return
        try:
            self._construir_icono()
            self._disponible = True
            # pystray.run es bloqueante; corre en hilo daemon para no trabar mainloop.
            import threading

            self._hilo = threading.Thread(
                target=self._icon.run, daemon=True, name="stock-watch-tray"
            )
            self._hilo.start()
        except Exception as exc:  # noqa: BLE001 - no romper la app por el tray
            logger.warning("No se pudo iniciar el icono de bandeja: %s", exc)
            self._disponible = False

    def _construir_icono(self) -> None:
        pystray, Image = self._pystray

        imagen = self._cargar_imagen_icono()

        menu = pystray.Menu(
            pystray.MenuItem(
                "Ver movimientos significativos",
                self._abrir_movimientos,
                default=True,
            ),
            pystray.MenuItem(
                "Mini panel",
                self._abrir_mini_panel,
            ),
            pystray.MenuItem(
                f"Ver existencias en almacén {self.settings.almacen_vista_defecto}",
                self._abrir_existencias,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Activar con Windows",
                self._toggle_autostart,
                checked=lambda item: autostart.esta_activo(),
            ),
            pystray.MenuItem(
                "Más",
                pystray.Menu(
                    pystray.MenuItem("Configuración…", self._abrir_configuracion),
                    pystray.MenuItem("Resetear baseline", self._resetear_baseline),
                    pystray.MenuItem("Ver alertas", self._abrir_alertas),
                    pystray.MenuItem("Histórico", self._abrir_historico),
                    pystray.MenuItem("Permanencia en 121", self._abrir_permanencia),
                ),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Salir", self._salir),
        )

        self._icon = pystray.Icon(
            "g360-stock-watch",
            icon=imagen,
            title=TOOLTIP,
            menu=menu,
        )

        # Click izquierdo: abre movimientos significativos (default_action).
        self._icon.default_action = self._abrir_movimientos

    def _cargar_imagen_icono(self) -> Image.Image:
        """Devuelve una PIL Image para el icono del tray.

        Usa `rutas.RUTA_ICONO` si existe; si no, genera una imagen de fallback
        (cuadrado azul) para que pystray no falle.
        """
        try:
            return Image.open(str(rutas.RUTA_ICONO)).convert("RGBA")
        except Exception as exc:  # noqa: BLE001
            logger.debug("No se pudo leer %s: %s", rutas.RUTA_ICONO, exc)
        return Image.new("RGBA", (64, 64), color=(0, 120, 215, 255))

    # ── acciones del menú (todas marshalean a Tk vía root.after) ─────

    def _programar(self, callback) -> None:
        """Ejecuta `callback` en el hilo principal de Tk."""
        self.root.after(0, callback)

    def _abrir_movimientos(self) -> None:
        """Abre (o reusa) la vista de movimientos significativos."""

        def _accion() -> None:
            view = self._movimientos_view
            if view is not None and view.winfo_exists():
                view.deiconify()
                view.lift()
                return
            from src.ui.movimientos_view import MovimientosView

            view = MovimientosView(self.root, self.db, self.settings)
            self._movimientos_view = view

            def _cerrar() -> None:
                view.destroy()
                self._movimientos_view = None

            view.protocol("WM_DELETE_WINDOW", _cerrar)

        self._programar(_accion)

    def _abrir_existencias(self) -> None:
        """Abre (o reusa) la vista de existencias del almacén por defecto."""

        def _accion() -> None:
            view = self._existencias_view
            if view is not None and view.winfo_exists():
                view.deiconify()
                view.lift()
                return
            from src.ui.existencias_view import ExistenciasView

            view = ExistenciasView(self.root, self.db, self.settings)
            self._existencias_view = view

            def _cerrar() -> None:
                view.destroy()
                self._existencias_view = None

            view.protocol("WM_DELETE_WINDOW", _cerrar)

        self._programar(_accion)

    def _abrir_alertas(self) -> None:
        """Muestra la ventana de alertas (deiconify + lift + refrescar diferido)."""

        def _accion() -> None:
            self.root.deiconify()
            self.root.lift()
            if hasattr(self.root, "refrescar"):
                try:
                    self.root.after(0, self.root.refrescar)
                except Exception:  # noqa: BLE001
                    logger.debug("root.refrescar diferido falló", exc_info=True)

        self._programar(_accion)

    def abrir_alertas(self) -> None:
        """Abre la ventana de alertas (delegador público del _abrir_alertas)."""
        self._abrir_alertas()

    def abrir_movimientos(self) -> None:
        """Abre la vista de movimientos significativos (delegador público)."""
        self._abrir_movimientos()

    def abrir_existencias(self) -> None:
        """Abre la vista de existencias del almacén (delegador público)."""
        self._abrir_existencias()

    def refrescar_mini_panel(self) -> None:
        """Programa el refresco del mini panel en el hilo principal de Tk.

        Se puede llamar desde cualquier hilo (ej. callback del scheduler).
        No-op real si no existe el panel (no programa after ni trabajo inútil
        en cada ciclo).
        """
        if self._mini_panel is None:
            return
        self.root.after(0, self._refrescar_mini_panel)

    def _refrescar_mini_panel(self) -> None:
        """Refresca el mini panel si existe (llama a panel.refrescar)."""
        if self._mini_panel is None:
            return
        try:
            if not self._mini_panel.winfo_exists():
                self._mini_panel = None
                return
        except tk.TclError:  # pragma: no cover - ventana destruida externamente
            self._mini_panel = None
            return
        try:
            self._mini_panel.refrescar()
        except Exception:  # noqa: BLE001 - no romper el ciclo por un panel
            logger.debug("refrescar del mini panel falló", exc_info=True)

    def _abrir_mini_panel(self) -> None:
        """Abre (o reusa) el MiniPanel compacto en la bandeja.

        Si ya existe y no fue destruido: deiconify + lift.
        Si no existe o fue destruido: se crea con (root, db, settings, self).
        WM_DELETE_WINDOW -> withdraw (no destroy).
        """

        def _accion() -> None:
            panel = self._mini_panel
            if panel is not None:
                try:
                    if panel.winfo_exists():
                        panel.deiconify()
                        panel.lift()
                        return
                except tk.TclError:  # pragma: no cover - destruido externamente
                    pass
                self._mini_panel = None

            from src.ui.mini_panel import MiniPanel

            panel = MiniPanel(self.root, self.db, self.settings, self)
            self._mini_panel = panel

            def _cerrar() -> None:
                try:
                    panel.withdraw()
                except tk.TclError:  # noqa: BLE001
                    pass

            panel.protocol("WM_DELETE_WINDOW", _cerrar)

        self._programar(_accion)

    def _abrir_configuracion(self) -> None:
        """Abre el diálogo de configuración."""

        def _accion() -> None:
            from src.ui.config_dialog import ConfigDialog

            ConfigDialog(self.root, self.settings)

        self._programar(_accion)

    def _abrir_historico(self) -> None:
        """Abre la ventana de histórico."""

        def _accion() -> None:
            from src.ui.history_view import HistoryView

            HistoryView(self.root, self.db)

        self._programar(_accion)

    def _abrir_permanencia(self) -> None:
        """Abre (o reusa) la vista de permanencia en 121."""

        def _accion() -> None:
            view = self._permanencia_view
            if view is not None:
                try:
                    if view.winfo_exists():
                        view.deiconify()
                        view.lift()
                        return
                except tk.TclError:  # pragma: no cover - destruido externamente
                    pass
                self._permanencia_view = None

            from src.ui.permanencia_view import PermanenciaView

            view = PermanenciaView(self.root, self.db, self.settings)
            self._permanencia_view = view

            def _cerrar() -> None:
                view.destroy()
                self._permanencia_view = None

            view.protocol("WM_DELETE_WINDOW", _cerrar)

        self._programar(_accion)

    def _toggle_autostart(self) -> None:
        """Activa/desactiva el autostart de Windows."""

        def _accion() -> None:
            try:
                if autostart.esta_activo():
                    autostart.desactivar()
                    logger.info("Autostart desactivado")
                else:
                    autostart.activar()
                    logger.info("Autostart activado")
                if self._disponible and self._icon is not None:
                    try:
                        self._icon.update_menu()
                    except Exception:  # noqa: BLE001
                        logger.debug("No se pudo actualizar el menú del tray")
            except Exception:  # noqa: BLE001
                logger.exception("Error toggle autostart")

        self._programar(_accion)

    def _resetear_baseline(self) -> None:
        """Solicita reset del baseline al scheduler (re-siembre en próximo check)."""

        def _accion() -> None:
            self.scheduler.solicitar_reset_baseline()
            self._actualizar_contador()

        self._programar(_accion)

    def salir(self) -> None:
        """Cierre ordenado público: scheduler → tray → root → DB.

        Expone `_salir` para que otros módulos (menu_bar) no llamen a un
        método "privado" directamente.
        """
        self._salir()

    def _salir(self) -> None:
        """Cierre ordenado: scheduler → tray → root → DB."""

        def _accion() -> None:
            if self._saliendo:
                return
            self._saliendo = True
            self.scheduler.detener()
            self.detener()
            self.root.destroy()
            self.db.cerrar()

        self._programar(_accion)

    # ── badge de alertas no leídas ───────────────────────────────────

    def actualizar_contador(self) -> None:
        """Actualiza el contador de alertas no leídas en el badge del tray.

        Se puede llamar desde cualquier hilo; se marshalea a Tk.
        """
        self.root.after(0, self._actualizar_contador)

    def _actualizar_contador(self) -> None:
        try:
            n = self.db.contar_alertas_no_leidas()
        except Exception as exc:  # noqa: BLE001 - DB puede no estar lista
            logger.debug("No se pudo contar alertas no leídas: %s", exc)
            n = 0

        self._contador_no_leidas = n
        titulo = TOOLTIP if n == 0 else f"{TOOLTIP} ({n} no leídas)"

        if self._disponible and self._icon is not None:
            try:
                self._icon.title = titulo
            except Exception as exc:  # noqa: BLE001
                logger.debug("No se pudo actualizar el título del tray: %s", exc)

            if n != self._ultimo_contador:
                try:
                    self._icon.icon = renderizar_badge(n)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("No se pudo actualizar el badge del tray: %s", exc)
                self._ultimo_contador = n

    def detener(self) -> None:
        """Detiene el icono de bandeja y destruye los paneles si existen."""
        if self._mini_panel is not None:
            try:
                self._mini_panel.destroy()
            except tk.TclError:  # noqa: BLE001
                pass
            self._mini_panel = None
        if self._permanencia_view is not None:
            try:
                self._permanencia_view.destroy()
            except tk.TclError:  # noqa: BLE001
                pass
            self._permanencia_view = None
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Error deteniendo el icono de bandeja: %s", exc)
            self._icon = None
        self._disponible = False
