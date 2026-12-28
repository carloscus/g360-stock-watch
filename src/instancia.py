r"""Garantía de instancia única de g360-stock-watch.

Windows: mutex con nombre "Local\G360StockWatch" vía CreateMutexW.
Si `GetLastError` devuelve `ERROR_ALREADY_EXISTS (183)`, ya hay una instancia.

No-Windows: lockfile en `data/` con el PID del proceso.

`adquirir` mantiene el vivo mientras la app corra; `liberar` lo cierra.
El backend es inyectable para tests (pasar `backend` a `adquirir`).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import os
import sys
from pathlib import Path

from src.rutas import DIR_DATOS

logger = logging.getLogger(__name__)

ERROR_ALREADY_EXISTS = 183
MUTEX_NOMBRE = r"Local\G360StockWatch"

_LÍMITES_DE_TIEMPO = 5  # segundos de espera del lockfile (no se usa en Windows)

# Backend activo a nivel de módulo para que liberar() use el mismo que adquirir().
_backend_activo: _InstanciaBackend | None = None

# Declaraciones de tipos para CreateMutexW / CloseHandle (evitan truncamiento de
# HANDLE a c_int en 64-bit). Solo en Windows: ctypes.windll no existe en
# Linux/macOS y el import rompería el fallback lockfile documentado.
if sys.platform == "win32":
    _kernel32 = ctypes.windll.kernel32
    _kernel32.CreateMutexW.restype = ctypes.wintypes.HANDLE
    _kernel32.CreateMutexW.argtypes = [
        ctypes.wintypes.LPVOID,
        ctypes.wintypes.BOOL,
        ctypes.wintypes.LPCWSTR,
    ]
    _kernel32.CloseHandle.restype = ctypes.wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
else:
    _kernel32 = None


class _InstanciaBackend:
    """Interfaz del backend de exclusión mutua (inyectable en tests)."""

    def adquirir(self) -> bool:  # pragma: no cover - interfaz
        raise NotImplementedError

    def liberar(self) -> None:  # pragma: no cover - interfaz
        raise NotImplementedError


class _MutexBackend(_InstanciaBackend):
    """Backend Windows con CreateMutexW."""

    def __init__(self, nombre: str = MUTEX_NOMBRE) -> None:
        self.nombre = nombre
        self._handle = None
        self._ya_existia = False

    def adquirir(self) -> bool:
        if _kernel32 is None:
            # No-Windows: este backend no aplica; el llamador usará el lockfile.
            return False
        self._handle = _kernel32.CreateMutexW(None, False, self.nombre)
        if self._handle is None or self._handle == 0:
            logger.warning("No se pudo crear el mutex de instancia única")
            return False
        self._ya_existia = _kernel32.GetLastError() == ERROR_ALREADY_EXISTS
        return not self._ya_existia

    def liberar(self) -> None:
        if self._handle is not None:
            try:
                _kernel32.CloseHandle(self._handle)
            except Exception:  # noqa: BLE001
                pass
            self._handle = None


class _LockfileBackend(_InstanciaBackend):
    """Backend no-Windows: archivo de bloqueo con PID en `data/`."""

    def __init__(self, nombre: str = MUTEX_NOMBRE) -> None:
        self.nombre = nombre
        self._ruta = DIR_DATOS / f"{nombre.replace('\\', '_').replace('/', '_')}.lock"
        self._fd = None

    def adquirir(self) -> bool:
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        if self._ruta.exists():
            try:
                pid_antiguo = int(self._ruta.read_text(encoding="utf-8").strip())
            except (ValueError, OSError):
                pid_antiguo = None
            if pid_antiguo and self._pid_vivo(pid_antiguo):
                logger.warning("Instancia ya en ejecución (PID %s)", pid_antiguo)
                return False
            # PID muerto: sobrescribir.
        try:
            self._fd = os.open(
                str(self._ruta), os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o644
            )
            os.write(self._fd, str(os.getpid()).encode())
            return True
        except OSError as exc:  # noqa: BLE001
            logger.warning("No se pudo crear el lockfile de instancia: %s", exc)
            return False

    def liberar(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:  # noqa: BLE001
                pass
            self._fd = None
        try:
            self._ruta.unlink(missing_ok=True)  # type: ignore[attr-defined]
        except OSError:  # noqa: BLE001
            pass

    @staticmethod
    def _pid_vivo(pid: int) -> bool:
        if sys.platform == "win32":
            import ctypes.wintypes  # noqa: PLC0415

            h = ctypes.windll.kernel32.OpenProcess(1, False, pid)  # PROCESS_QUERY_INFORMATION
            if h:
                ctypes.windll.kernel32.CloseHandle(h)
                return True
            return False
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False


def _backend_por_defecto() -> _InstanciaBackend:
    if sys.platform == "win32":
        return _MutexBackend()
    return _LockfileBackend()


def adquirir(nombre: str = MUTEX_NOMBRE, backend: _InstanciaBackend | None = None) -> bool:
    """Intenta adquirir la exclusión de instancia única.

    Retorna True si esta instancia es la única (puede seguir). Retorna False si
    ya hay otra ejecutándose. `backend` se inyecta en tests.

    El backend adquirido se guarda a nivel de módulo para que `liberar()` use
    el mismo recurso (no uno distinto).
    """
    global _backend_activo
    b = backend or _backend_por_defecto()
    try:
        resultado = b.adquirir()
    except Exception as exc:  # noqa: BLE001 - nunca romper el arranque por esto
        logger.warning("Backend de instancia única falló: %s", exc)
        resultado = True  # si no podemos verificar, dejamos pasar
    _backend_activo = b
    return resultado


def liberar() -> None:
    """Libera el recurso de instancia única adquirido por `adquirir`."""
    global _backend_activo
    b = _backend_activo
    _backend_activo = None
    if b is None:
        return
    try:
        b.liberar()
    except Exception:  # noqa: BLE001 - nunca fallar al cerrar
        pass
