"""Tests del modo congelado (Nuitka) de g360-stock-watch.

Headless: no abre Tk, no toca red, no lanza Nuitka ni el .exe.
Valida:
- rutas.py en modo normal (byte-identicas) y congelado (bajo LOCALAPPDATA),
- autostart._comando_esperado() en congelado (.exe directo) y normal (wscript.exe start.vbs),
- instancia._LockfileBackend bajo DIR_DATOS (congelado) y bajo RAIZ/data (normal),
- contenido estático de scripts/build_exe.ps1 (flags requeridos, sin rutas de máquina).
"""
from __future__ import annotations

import os
import sys
import types
from pathlib import Path

import pytest

# Ruta absoluta del módulo rutas (para RAIZ normal == raíz del worktree).
RUTAS_PATH = Path(__file__).resolve().parents[1] / "src" / "rutas.py"
RUTAS_SOURCE = RUTAS_PATH.read_text(encoding="utf-8")

import src.rutas as rutas
import src.autostart as autostart
import src.instancia as instancia


# ---------------------------------------------------------------------------
# Helper: cargar rutas.py en un namespace aislado (sin tocar sys.modules).
# ---------------------------------------------------------------------------
def _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=False, compiled=False):
    """Ejecuta src/rutas.py en un `ns` propio para simular normal/congelado.

    - `frozen=True`: monkeypatchea sys.frozen=True (pytest lo deshace solo).
    - `compiled=True`: pone "__compiled__" en ns (detectado por es_congelado).
    - LOCALAPPDATA apunta a tmp_path para isolar del LOCALAPPDATA real.
    """
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    if frozen:
        monkeypatch.setattr(sys, "frozen", True, raising=False)
    # sys.executable apunta al "exe" de instalación falsa.
    monkeypatch.setattr(sys, "executable", str(tmp_path / "install" / "main.dist" / "main.exe"))

    ns = {
        "__name__": "src.rutas_test_aislado",
        "__file__": str(RUTAS_PATH.resolve()),
    }
    if compiled:
        ns["__compiled__"] = object()
    # `import sys` dentro del exec importa el sys real, pero "__compiled__" se lee
    # de ns, no del sys real -> funciona para probar __compiled__.
    exec(compile(RUTAS_SOURCE, str(RUTAS_PATH), "exec"), ns)
    return ns


# ---------------------------------------------------------------------------
# Rutas normales (byte-identicas a HEAD).
# ---------------------------------------------------------------------------
def test_rutas_normales_byte_identicas_en_namespace(monkeypatch, tmp_path):
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=False, compiled=False)
    raiz_repo = Path(rutas.__file__).resolve().parents[1]
    assert ns["RAIZ"] == raiz_repo
    assert ns["DIR_DATOS"] == raiz_repo / "data"
    assert ns["RUTA_ENV"] == raiz_repo / ".env"
    assert ns["RUTA_DB"] == raiz_repo / "data" / "stock_watch.db"
    assert ns["RUTA_ICONO"] == raiz_repo / "assets" / "icon.ico"
    assert ns["RUTA_START_VBS"] == raiz_repo / "start.vbs"
    assert ns["RUTA_LOG"] == raiz_repo / "data" / "app.log"
    assert ns["RUTA_NOTIFICACIONES"] == raiz_repo / "data" / "notificaciones.log"
    assert ns["DIR_BUNDLE"] == raiz_repo
    assert ns["resolver"]("data/stock_watch.db") == ns["RUTA_DB"]
    # Canary: el modulo real no se movio.
    assert rutas.RAIZ == raiz_repo


def test_es_congelado_detecta_sys_frozen_y_compiled(monkeypatch, tmp_path):
    # Normal -> False.
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=False, compiled=False)
    assert ns["es_congelado"]() is False

    # sys.frozen=True -> True (monkeypatch lo deshace al final del test).
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=True, compiled=False)
    assert ns["es_congelado"]() is True

    # __compiled__ en ns -> True.
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=False, compiled=True)
    assert ns["es_congelado"]() is True


# ---------------------------------------------------------------------------
# Rutas congeladas bajo LOCALAPPDATA (parametrizado por mecanismo).
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("frozen,compiled", [(True, False), (False, True)])
def test_rutas_congeladas_bajo_localappdata(monkeypatch, tmp_path, frozen, compiled):
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=frozen, compiled=compiled)
    expected_raiz = Path(os.environ["LOCALAPPDATA"]) / "g360-stock-watch"
    assert ns["RAIZ"] == expected_raiz
    assert ns["DIR_DATOS"] == expected_raiz / "data"
    assert ns["RUTA_ENV"] == expected_raiz / ".env"
    assert ns["RUTA_DB"] == expected_raiz / "data" / "stock_watch.db"
    assert ns["RUTA_LOG"] == expected_raiz / "data" / "app.log"
    assert ns["RUTA_NOTIFICACIONES"] == expected_raiz / "data" / "notificaciones.log"
    # Ninguna ruta de datos empieza con el directorio de instalacion del EXE.
    instalacion = tmp_path / "install"
    for nombre in ("RUTA_ENV", "RUTA_DB", "RUTA_LOG", "RUTA_NOTIFICACIONES", "DIR_DATOS"):
        assert not str(ns[nombre]).startswith(str(instalacion))


def test_icono_congelado_en_bundle(monkeypatch, tmp_path):
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=True, compiled=False)
    # RUTA_ICONO = DIR_BUNDLE/assets/icon.ico; DIR_BUNDLE = parent de sys.executable (monkeypatcheado).
    assert ns["RUTA_ICONO"] == Path(sys.executable).parent / "assets" / "icon.ico"
    assert str(ns["RUTA_ICONO"]).startswith(str(tmp_path / "install" / "main.dist"))


# ---------------------------------------------------------------------------
# resolver en congelado.
# ---------------------------------------------------------------------------
def test_resolver_congelado(monkeypatch, tmp_path):
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=True, compiled=False)
    raiz = ns["RAIZ"]
    assert ns["resolver"]("data/stock_watch.db") == ns["RUTA_DB"]
    assert ns["resolver"]("mi.db") == raiz / "mi.db"
    otro = tmp_path / "otro.db"
    assert ns["resolver"](otro) == otro


def test_rutas_normal_no_apunta_a_localappdata(monkeypatch, tmp_path):
    # En modo normal RAIZ sigue siendo la raíz del repo (no LOCALAPPDATA).
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=False, compiled=False)
    raiz_repo = Path(rutas.__file__).resolve().parents[1]
    assert ns["RAIZ"] == raiz_repo
    assert str(ns["RAIZ"]).lower() != str(Path(os.environ["LOCALAPPDATA"])).lower()


def test_rutas_congelada_raiz_no_es_repo(monkeypatch, tmp_path):
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=True, compiled=False)
    raiz_repo = Path(rutas.__file__).resolve().parents[1]
    assert ns["RAIZ"] != raiz_repo
    assert ns["RAIZ"] == Path(os.environ["LOCALAPPDATA"]) / "g360-stock-watch"


# ---------------------------------------------------------------------------
# S1_DB_PATH default bajo RAIZ congelado (Settings sin recargar).
# ---------------------------------------------------------------------------
def test_db_path_default_congelado(monkeypatch, tmp_path):
    from src.config import Settings
    ns = _cargar_rutas_en_namespace(monkeypatch, tmp_path, frozen=True, compiled=False)
    default_db = Settings.model_fields["db_path"].default
    assert ns["resolver"](default_db) == ns["RUTA_DB"]


# ---------------------------------------------------------------------------
# Autostart congelado (.exe directo) y normal (wscript.exe start.vbs).
# ---------------------------------------------------------------------------
def test_autostart_congelado_apunta_al_exe(monkeypatch, tmp_path):
    exe_falso = tmp_path / "install" / "main.dist" / "main.exe"
    monkeypatch.setattr(autostart, "es_congelado", lambda: True)
    monkeypatch.setattr(sys, "executable", str(exe_falso))
    # No recargamos autostart: es_congelado se lee como global del modulo.
    comando = autostart._comando_esperado()
    assert comando == f'"{Path(exe_falso).resolve()}"'
    assert "wscript.exe" not in comando
    assert "start.vbs" not in comando

    # Ciclo completo con FakeStore propio.
    class FakeStore:
        def __init__(self):
            self.valor = None
        def leer(self):
            return self.valor
        def escribir(self, comando):
            self.valor = comando
        def borrar(self):
            self.valor = None

    store = FakeStore()
    assert autostart.esta_activo(store=store) is False
    autostart.activar(store=store)
    assert store.valor == comando
    assert autostart.esta_activo(store=store) is True  # idempotente
    autostart.sincronizar(True, store=store)
    assert store.valor == comando
    autostart.desactivar(store=store)
    assert store.valor is None
    assert autostart.esta_activo(store=store) is False


def test_autostart_normal_sin_cambios():
    # Canary real: sin monkeypatch de es_congelado.
    assert autostart.es_congelado() is False
    comando = autostart._comando_esperado()
    assert "wscript.exe" in comando
    assert "start.vbs" in comando


# ---------------------------------------------------------------------------
# Lockfile bajo DIR_DATOS (congelado) y bajo RAIZ/data (normal).
# ---------------------------------------------------------------------------
def test_lockfile_congelado_bajo_dir_datos(monkeypatch, tmp_path):
    datos_frozen = tmp_path / "datos_frozen"
    monkeypatch.setattr(instancia, "DIR_DATOS", datos_frozen)
    backend = instancia._LockfileBackend()
    assert str(backend._ruta).startswith(str(datos_frozen))
    assert backend._ruta.name.endswith(".lock")


def test_lockfile_normal_bajo_raiz_data():
    backend = instancia._LockfileBackend()
    assert backend._ruta.parent == rutas.RAIZ / "data"
    assert backend._ruta.name.endswith(".lock")


# ---------------------------------------------------------------------------
# Contenido estático de scripts/build_exe.ps1 (Opción A).
# ---------------------------------------------------------------------------
def test_build_script_contenido():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "build_exe.ps1"
    contenido = script_path.read_text(encoding="utf-8-sig").lower()
    # Opción A: Nuitka en extra `build`, instalado temporalmente para compilar.
    requeridos = [
        "--standalone",
        "--enable-plugin=tk-inter",
        "--windows-console-mode=disable",
        "--include-package-data=customtkinter",
        "--include-data-dir=assets=assets",
        "--windows-icon-from-ico=assets/icon.ico",
        "--remove-output",
        "--include-module=plyer.platforms.win.notification",
        "--include-package=pystray",
        "--include-package=windows_toasts",
        "--extra build",
        "--extra dev",
        "--offline",
        "--cache-dir",
        "find_spec('nuitka')",
        "main.dist",
        "main.exe",
        "bandeja visible: no_verificado",
    ]
    for token in requeridos:
        assert token in contenido, f"Falta en build_exe.ps1: {token}"
    # Sin rutas absolutas de máquina, sin Fallback B, sin -PythonExe obligatorio,
    # sin sys.frozen hack, sin assume-yes-for-downloads.
    assert "c:\\users\\" not in contenido
    assert "fallback b" not in contenido
    assert "3.15" not in contenido
    assert "-pythonexe" not in contenido
    assert "sys.frozen" not in contenido
    assert "--assume-yes-for-downloads" not in contenido

    # El bloque $NuitkaFlags = @( ... ) del .ps1 NO debe usar "+" dentro del
    # array literal (PowerShell lo partiría en elementos separados) y debe
    # definir --output-dir como un solo token.
    inicio = contenido.index("$nuitkaflags = @(")
    fin_mainpy = contenido.index('"main.py"', inicio)
    fin = contenido.index(")", fin_mainpy)
    bloque_flags = contenido[inicio:fin + 1]
    assert " + " not in bloque_flags, "bloque NuitkaFlags usa '+' (rompe el array de PowerShell)"
    assert "--output-dir=$outputdir" in bloque_flags, "bloque NuitkaFlags no define --output-dir como un solo token"

    # Todo comando nativo (uv/python/nuitka) debe pasar por el helper
    # Invoke-Native (que domina $ErrorActionPreference) y nunca invocarse con
    # `&` directo ni redirecciones crudas `> $null 2>&1` / `2>$null`.
    assert "invoke-native" in contenido
    assert "& uv " not in contenido
    assert "& $pyexe " not in contenido
    assert "> $null 2>&1" not in contenido
    assert "2>$null" not in contenido
    # -m nuitka es obligatorio: sin el modulo, python.exe interpreta --standalone
    # como flag propia y falla.
    assert '"-m", "nuitka"' in contenido


# ---------------------------------------------------------------------------
# Validacion de sintaxis PowerShell del script de build (headless, sin red).
# ---------------------------------------------------------------------------
def test_build_script_sintaxis_powershell_valida():
    """Valida que scripts/build_exe.ps1 parsea sin errores en PowerShell.

    - Busca powershell.exe (y fallback pwsh) via shutil.which; si no hay ninguno,
      falla cerrado (AssertionError), nunca skip.
    - Ejecuta [System.Management.Automation.Language.Parser]::ParseFile sobre el
      .ps1 y cuenta errores. returncode debe ser 0.
    - Assert estatico: la funcion Invoke-Native aparece una sola vez (sin
      duplicados que rompan ParseFile).
    """
    import shutil
    import subprocess

    ps_exe = shutil.which("powershell.exe") or shutil.which("pwsh")
    if ps_exe is None:
        raise AssertionError(
            "Se requiere powershell.exe o pwsh para validar sintaxis del script de build"
        )

    script_path = Path(__file__).resolve().parents[1] / "scripts" / "build_exe.ps1"
    script_abs = str(script_path.resolve())
    # Ruta segura dentro de un literal single-quoted de PowerShell: se escapan
    # las comillas simples duplicandolas ('' -> ').
    ruta_ps1_safe = script_abs.replace("'", "''")

    # Comando PowerShell: ParseFile + conteo de errores + AST check de Join-Path.
    comando = (
        "$src = Get-Content '"
        + ruta_ps1_safe
        + "' -Raw; "
        "$tokens = $null; $errors = $null; "
        "[System.Management.Automation.Language.Parser]::ParseInput($src, [ref]$tokens, [ref]$errors) | Out-Null; "
        "$errors | ForEach-Object { Write-Host $_.Message }; "
        "$ast = [System.Management.Automation.Language.Parser]::ParseInput($src, [ref]$tokens, [ref]$errors); "
    )
    # --- AST check inyectado como segundo comando PowerShell para clarity ---
    ast_check = (
        "$bad = 0; "
        "$ast.FindAll({ $args[0] -is [System.Management.Automation.Language.CommandAst] }, $true) | ForEach-Object { "
        "  $cmd = $_; "
        "  $pos = ($cmd.CommandElements | Where-Object { $_ -isnot [System.Management.Automation.Language.CommandParameterAst] }).Count - 1; "
        "  if ($cmd.CommandElements[0].ToString() -eq 'Join-Path' -and $pos -gt 2) { "
        "    Write-Host ('Join-Path con ' + $pos + ' posicionales en linea ' + $cmd.Extent.StartLine); "
        "    $bad = 1; "
        "  } "
        "}; "
        "exit $bad"
    )

    proc = subprocess.run(
        [ps_exe, "-NoProfile", "-Command", comando + " " + ast_check],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, (
        "Errores de sintaxis en build_exe.ps1 (returncode="
        + str(proc.returncode)
        + ")\nSTDOUT:\n"
        + proc.stdout
        + "\nSTDERR:\n"
        + proc.stderr
    )

    # Assert estatico: Invoke-Native definida exactamente una vez (case-insensitive).
    contenido = script_path.read_text(encoding="utf-8-sig").lower()
    assert contenido.count("function invoke-native") == 1, (
        "Invoke-Native esta duplicada en build_exe.ps1 (ParseFile fallaria)"
    )


# ---------------------------------------------------------------------------
# pyproject.toml: Nuitka solo en extra `build`, nunca en `dev`.
# ---------------------------------------------------------------------------
def test_pyproject_extra_build_no_contamina_dev():
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    import tomllib
    with open(pyproject_path, "rb") as f:
        pyproject = tomllib.load(f)

    opcionales = pyproject["project"]["optional-dependencies"]

    # `build` existe y contiene exactamente una spec de nuitka.
    specs_build = opcionales["build"]
    nuitka_specs = [s for s in specs_build if s.startswith("nuitka")]
    assert nuitka_specs == ["nuitka==4.4.4"], f"Esperado ['nuitka==4.4.4'], obtuve {nuitka_specs}"

    # `nuitka` NO aparece en `dependencies` (runtime).
    deps_runtime = pyproject["project"]["dependencies"]
    assert not any(s.startswith("nuitka") for s in deps_runtime), "nuitka no debe estar en dependencias de runtime"

    # `nuitka` NO aparece en `dev`.
    specs_dev = opcionales["dev"]
    assert not any(s.startswith("nuitka") for s in specs_dev), "nuitka no debe estar en el extra dev"

