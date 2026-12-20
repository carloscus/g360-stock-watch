"""Punto de entrada de g360-stock-watch v2.

Arranca el scheduler (daemon) y el icono de bandeja del sistema. No abre
ventana al inicio: la app vive en la bandeja y se muestra a demanda
(click izquierdo en el icono o menú "Ver alertas").

Cerrar la ventana (X) hace withdraw (no destroy). Salir desde el tray detiene
el scheduler, detiene el tray, cierra el root y cierra la DB.
"""

from __future__ import annotations

import logging
import signal
import sys
import tkinter as tk
from tkinter import messagebox

from pydantic import ValidationError

from src.config import Settings
from src.database import Database
from src.instancia import adquirir, liberar
from src.logs import configurar_logging
from src.scheduler import Scheduler
from src.services import toast_nativo
from src.tray import TrayApp
from src.ui.config_dialog import ETIQUETAS_CAMPO
from src.ui.main_window import MainWindow


def formatear_error_config(exc: ValidationError) -> str:
    """Convierte una ValidationError de Settings en un mensaje humano.

    Reutiliza ETIQUETAS_CAMPO del diálogo de configuración para nombrar los
    campos y descarta el dump crudo de pydantic (urls, input, "Value error").
    Los validadores cruzados llegan con loc vacío pero su mensaje ya nombra
    las variables S1_ involucradas.
    """
    partes: list[str] = []
    for err in exc.errors():
        loc = err.get("loc") or ()
        campo = str(loc[0]) if loc else ""
        mensaje = str(err.get("msg") or "Valor inválido").removeprefix("Value error, ")
        etiqueta = ETIQUETAS_CAMPO.get(campo, campo)
        partes.append(f"{etiqueta}: {mensaje}" if etiqueta else mensaje)
    if not partes:
        return "Revise las variables S1_ del archivo .env."
    return "; ".join(partes)


def _mostrar_error_arranque(titulo: str, mensaje: str) -> bool:
    """Muestra el error en un messagebox nativo; False si no hay display."""
    try:
        root = tk.Tk()
        root.withdraw()
        try:
            messagebox.showerror(titulo, mensaje, parent=root)
        finally:
            root.destroy()
        return True
    except Exception:  # noqa: BLE001 - sin display: el log ya tiene el detalle
        logging.getLogger(__name__).debug(
            "No se pudo mostrar el diálogo de error de arranque", exc_info=True
        )
        return False


def _instalar_manejador_senal(scheduler: Scheduler) -> None:
    """Registra SIGINT/SIGTERM para pedir al scheduler que se detenga."""
    def _manejador(signum, frame):  # pragma: no cover - depende del SO
        print(f"\nSeñal {signum} recibida, deteniendo scheduler...")
        scheduler.detener()

    try:
        signal.signal(signal.SIGINT, _manejador)
    except (AttributeError, OSError):
        pass
    try:
        signal.signal(signal.SIGTERM, _manejador)
    except (AttributeError, OSError):
        pass


def _on_check(alertas, sembrado: bool, resumen: dict) -> None:
    """Callback del scheduler: actualiza badge del tray y refresca la ventana."""
    tray = _on_check.tray
    if tray is not None:
        try:
            if not sembrado:
                tray.actualizar_contador()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("No se pudo actualizar el badge del tray", exc_info=True)

    # Refrescar el mini panel siempre (también en siembra), con try/except,
    # además del badge existente.
    tray = _on_check.tray
    if tray is not None:
        try:
            tray.refrescar_mini_panel()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("No se pudo refrescar el mini panel", exc_info=True)

    app = _on_check.app
    if app is not None:
        cb = getattr(app, "on_check", None)
        if cb is not None:
            try:
                cb(alertas, sembrado, resumen)
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).debug("app.on_check falló", exc_info=True)


_on_check.tray = None  # type: ignore[attr-defined]
_on_check.app = None  # type: ignore[attr-defined]


def main() -> int:
    # ── Bootstrap de logging ANTES de Settings (nunca falla por config) ──
    configurar_logging("INFO")
    logger = logging.getLogger(__name__)

    # ── Instancia única (antes de tocar la DB) ──
    if not adquirir():
        logger.warning("Ya hay una instancia de Stock Watch en ejecución.")
        try:
            from plyer import notification  # type: ignore
            notification.notify(
                title="Stock Watch",
                message="Ya hay una instancia en ejecución.",
                app_name="Stock Watch",
                timeout=5,
            )
        except Exception:  # noqa: BLE001
            pass
        return 0

    settings = None
    db = None
    scheduler = None
    tray = None
    app = None

    try:
        try:
            settings = Settings()
        except ValidationError as exc:
            # En modo bandeja no hay ventana: sin diálogo visible una config
            # inválida mata la app en silencio (solo data/app.log). Se muestra
            # el error humanizado y se sale con código != 0 (no arrancar con
            # config inválida).
            mensaje = formatear_error_config(exc)
            logger.error("Configuración inválida: %s", mensaje)
            _mostrar_error_arranque("Configuración inválida", mensaje)
            return 1
        # Aplicar el nivel de log configurado.
        configurar_logging(settings.log_nivel)
        logger.info("Arranque de g360-stock-watch v2.0.0 (nivel de log: %s)", settings.log_nivel)

        db = Database(settings.db_path)
        db.inicializar()

        scheduler = Scheduler(settings, db)

        # Ventana principal sin mostrar al inicio (modo bandeja).
        app = MainWindow(settings, db, scheduler, mostrar_inicio=False)

        # Tray (degradación graceful: si pystray falta, sigue en modo scheduler-only).
        tray = TrayApp(settings, db, scheduler, app)
        app.tray = tray
        # Conectar tray al menú para el cierre ordenado.
        app.menu.tray = tray

        # Conectar callback del scheduler al badge del tray y a la ventana.
        _on_check.tray = tray
        _on_check.app = app
        scheduler.on_check_callback = _on_check

        tray.iniciar()
        # Reflejar alertas no leídas existentes al arrancar (aunque el primer
        # ciclo sea siembra y no genere alertas).
        try:
            tray.actualizar_contador()
        except Exception:  # noqa: BLE001
            logger.debug("No se pudo actualizar el contador inicial del tray")

        # Toast nativo de Windows (click en el cuerpo abre la ventana de
        # alertas). Si falla la inicialización, se sigue con plyer.
        if settings.toast_nativo:
            try:
                toast_nativo.configurar(lambda: tray.abrir_alertas())
            except Exception:  # noqa: BLE001 - fallback silencioso a plyer
                logger.debug("toast_nativo no se pudo configurar", exc_info=True)

        # Arrancar el scheduler (una sola vez, vía app.iniciar_scheduler que
        # también pone el label "Activo").
        app.iniciar_scheduler()

        app.mainloop()

        return 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("Error fatal al iniciar la app: %s", exc)
        return 1
    finally:
        # Cierre idempotente.
        try:
            if scheduler is not None:
                scheduler.detener()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("Error deteniendo scheduler", exc_info=True)
        try:
            if tray is not None:
                tray.detener()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("Error deteniendo tray", exc_info=True)
        try:
            if app is not None:
                app.destroy()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("Error destruyendo root", exc_info=True)
        try:
            if db is not None:
                db.cerrar()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).debug("Error cerrando DB", exc_info=True)
        try:
            liberar()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    sys.exit(main())
