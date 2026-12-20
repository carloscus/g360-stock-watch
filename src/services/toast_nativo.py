"""Backend nativo de toasts de Windows (windows-toasts) con fallback silencioso.

Usa EXCLUSIVAMENTE ``WindowsToaster("Stock Watch")`` +
``Toast(text_fields=[...], on_activated=callback)``. Prohibido agregar
ToastButton/inputs/actions: ``WindowsToaster`` no los soporta y
``InteractableWindowsToaster`` exigiría registrar un AUMID en el registro de
Windows (la restricción del proyecto es no tocar el registro).

El wrapper de activación NO toca Tk: recibe el ``evento`` (lo ignora) y llama
al callback configurado por la app sin argumentos. El callback de main es
``tray.abrir_alertas()``, que ya marshalea con ``root.after`` como el resto
del menú del tray.

Notas de visibilidad (documentar, no prometer):
- Windows puede tener notificaciones desactivadas; el toast puede no verse.
- El click solo se recibe mientras la app está corriendo (limitación de
  WindowsToaster sin activator/AUMID).
"""

from __future__ import annotations

import logging
from typing import Callable

logger = logging.getLogger(__name__)

APP_NAME = "Stock Watch"

# ── estado a nivel de módulo (singleton peregrino) ───────────────────────

_backend = None  # WindowsToaster instancia o None
_toast_cls = None  # clase Toast inyectable o None
_configurado = False
_on_activado: Callable[[], None] | None = None


def _importar_windows_toasts():
    """Factory inyectable: import perezoso de windows-toasts.

    Devuelve una tupla ``(WindowsToaster, Toast)`` o ``(None, None)`` si no
    se pudo importar (no-Windows / sin dependencia / Python < 3.11).
    Nunca se importa a nivel de módulo para que los tests offline puedan
    monkeypatchear esta función y devolver un fake (o None) sin tocar el SO.
    """
    try:
        from windows_toasts import WindowsToaster, Toast  # type: ignore

        return (WindowsToaster, Toast)
    except Exception:  # noqa: BLE001 - no-Windows / sin dependencia / py<3.11
        logger.debug("windows-toasts no disponible: se usará plyer como fallback")
        return (None, None)


def _construir_backend():
    """Crea (o reusa) el toaster singleton. Devuelve None si falla."""
    global _backend, _toast_cls
    if _backend is not None and _toast_cls is not None:
        return _backend
    WindowsToaster, Toast = _importar_windows_toasts()
    if WindowsToaster is None or Toast is None:
        _backend = None
        _toast_cls = None
        return None
    try:
        _backend = WindowsToaster(APP_NAME)
        _toast_cls = Toast
    except Exception as exc:  # noqa: BLE001 - "Element not found", etc.
        logger.debug("No se pudo construir WindowsToaster: %s", exc)
        _backend = None
        _toast_cls = None
    return _backend


# ── API pública ──────────────────────────────────────────────────────────

def configurar(on_activado: Callable[[], None]) -> None:
    """Intenta inicializar el backend nativo; si falla queda deshabilitado.

    Idempotente: si ya está configurado, actualiza el callback. Nunca lanza.
    _configurado solo es True si el backend se construyó realmente.
    """
    global _configurado, _on_activado
    _on_activado = on_activado
    backend = _construir_backend()
    _configurado = backend is not None


def esta_configurado() -> bool:
    """True si el backend nativo está listo para mostrar toasts."""
    return _configurado


def mostrar_toast(mensaje: str) -> bool:
    """Muestra un toast nativo con el mensaje.

    Devuelve True si la llamada no lanzó; False si no está configurado o falló.
    Nunca propaga excepciones.
    """
    global _configurado
    if not _configurado:
        return False
    backend = _construir_backend()
    Toast = _toast_cls
    if backend is None or Toast is None:
        _configurado = False
        return False
    try:

        def _on_activated(evento) -> None:  # tipo: ignore[no-untyped-def]
            """Wrapper de activación: ignora el evento y llama al callback."""
            if _on_activado is not None:
                try:
                    _on_activado()
                except Exception:  # noqa: BLE001 - callback de app, no romper
                    logger.debug("Callback de activación de toast falló", exc_info=True)

        toast = Toast(text_fields=[mensaje], on_activated=_on_activated)
        backend.show_toast(toast)
        return True
    except Exception as exc:  # noqa: BLE001 - nunca propagar
        logger.debug("mostrar_toast falló: %s", exc)
        _configurado = False
        return False
