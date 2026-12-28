r"""Autostart de Windows para g360-stock-watch.

Modo desarrollo: registra `wscript.exe start.vbs` (arranque silencioso sin
consola) bajo `HKCU\...\Run`.
Modo congelado (Nuitka `.exe`): registra directamente `"<ruta>\main.exe"`,
sin `wscript.exe` ni `start.vbs`.

`esta_activo` retorna True solo si el comando almacenado coincide (normcase)
con el comando esperado; si el repo se movió, retorna False y `activar`
reescribe el registro.

No se escribe en el registro al arrancar: solo el menú de bandeja lo hace.
El store es inyectable para tests.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from src.rutas import RUTA_START_VBS, es_congelado

logger = logging.getLogger(__name__)

REG_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALOR_REG = "G360StockWatch"

try:  # winreg solo existe en Windows
    import winreg  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - no-Windows
    winreg = None  # type: ignore[assignment]


class _AutostartStore:
    """Interfaz de acceso al registro (inyectable en tests)."""

    def leer(self) -> str | None:  # pragma: no cover - interfaz
        raise NotImplementedError

    def escribir(self, comando: str) -> None:  # pragma: no cover - interfaz
        raise NotImplementedError

    def borrar(self) -> None:  # pragma: no cover - interfaz
        raise NotImplementedError


class _RegistroStore(_AutostartStore):
    r"""Store real sobre el registro de Windows (HKCU "..."\Run)."""

    def _abrir(self, escritura: bool):
        if winreg is None:
            raise OSError("winreg no disponible en esta plataforma")
        acceso = (
            winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
            if escritura
            else winreg.KEY_QUERY_VALUE
        )
        return winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN, 0, acceso)

    def leer(self) -> str | None:
        if sys.platform != "win32":
            return None
        try:
            with self._abrir(False) as clave:
                valor, _ = winreg.QueryValueEx(clave, VALOR_REG)
                return valor
        except FileNotFoundError:
            return None
        except OSError as exc:  # noqa: BLE001
            logger.debug("No se pudo leer autostart del registro: %s", exc)
            return None

    def escribir(self, comando: str) -> None:
        if sys.platform != "win32":
            return
        try:
            with self._abrir(True) as clave:
                winreg.SetValueEx(clave, VALOR_REG, 0, winreg.REG_SZ, comando)
        except OSError as exc:  # noqa: BLE001
            logger.warning("No se pudo escribir autostart en el registro: %s", exc)

    def borrar(self) -> None:
        if sys.platform != "win32":
            return
        try:
            with self._abrir(True) as clave:
                winreg.DeleteValue(clave, VALOR_REG)
        except FileNotFoundError:
            pass
        except OSError as exc:  # noqa: BLE001
            logger.warning("No se pudo borrar autostart del registro: %s", exc)


def _comando_esperado() -> str:
    """Comando que se registra: wscript.exe start.vbs en desarrollo, .exe directo en congelado."""
    if es_congelado():
        return f'"{Path(sys.executable).resolve()}"'
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    wscript = Path(system_root) / "System32" / "wscript.exe"
    return f'"{wscript}" "{RUTA_START_VBS}"'


def esta_activo(store: _AutostartStore | None = None) -> bool:
    """True solo si el registro tiene el comando esperado (coincide normcase)."""
    s = store or _RegistroStore()
    try:
        valor = s.leer()
    except Exception:  # noqa: BLE001
        return False
    if not valor:
        return False
    return os.path.normcase(valor) == os.path.normcase(_comando_esperado())


def activar(store: _AutostartStore | None = None) -> None:
    """Escribe (reescribe) el comando de autostart en el registro."""
    s = store or _RegistroStore()
    s.escribir(_comando_esperado())


def desactivar(store: _AutostartStore | None = None) -> None:
    """Borra el valor de autostart del registro."""
    s = store or _RegistroStore()
    s.borrar()


def sincronizar(
    deseado: bool, store: _AutostartStore | None = None
) -> bool:
    """Sincroniza el estado de autostart con el valor deseado.

    - Si `deseado` es True y `esta_activo(store)` es False, activa (escribe el
      comando en el registro).
    - Si `deseado` es False y `esta_activo(store)` es True, desactiva (borra el
      valor del registro).
    - Si el estado ya coincide con lo deseado, no escribe ni borra nada
      (idempotente).

    Devuelve el estado activo resultante (`esta_activo(store)`).
    """
    s = store or _RegistroStore()
    if deseado and not esta_activo(store=s):
        activar(store=s)
    elif not deseado and esta_activo(store=s):
        desactivar(store=s)
    return esta_activo(store=s)
