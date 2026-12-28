"""Tests del módulo config: defaults, lectura de .env y validaciones."""
from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from src.config import Settings
from src.ui.config_dialog import ConfigDialog, validar_valores


def _escribir_env(tmp_path: Path, contenido: str) -> Path:
    ruta_env = tmp_path / ".env"
    ruta_env.write_text(contenido, encoding="utf-8")
    return ruta_env


def test_defaults_nuevos():
    """Los valores por defecto coinciden con .env.example."""
    s = Settings(_env_file=None)
    assert s.check_interval_seconds == 600
    assert s.max_toasts_por_ciclo == 5
    assert s.notificar_predespacho_alto is False
    assert s.dedupe_ventana_segundos == 0
    assert s.retencion_dias == 7
    assert s.umbral_pct_inspeccion_ves == 0.15


def test_settings_lee_env(tmp_path, monkeypatch):
    """Settings(_env_file=tmp) lee las variables S1_ del .env."""
    env = _escribir_env(
        tmp_path,
        "S1_CHECK_INTERVAL_SECONDS=300\n"
        "S1_MAX_TOASTS_POR_CICLO=2\n"
        'S1_NOTIFICAR_PREDESPACHO_ALTO=true\n',
    )
    s = Settings(_env_file=str(env))
    assert s.check_interval_seconds == 300
    assert s.max_toasts_por_ciclo == 2
    assert s.notificar_predespacho_alto is True


def test_db_path_relativo_se_resuelve_bajo_raiz(tmp_path, monkeypatch):
    """db_path relativa se resuelve contra rutas.RAIZ."""
    from src import rutas

    s = Settings(_env_file=None)
    assert Path(s.db_path).is_absolute()
    assert s.db_path == str(rutas.RAIZ / "data" / "stock_watch.db")


def test_db_path_absoluto_se_respetta(tmp_path, monkeypatch):
    """db_path absoluta se respeta tal cual."""
    abs_path = str(tmp_path / "mi_db.db")
    s = Settings(_env_file=None, db_path=abs_path)
    assert s.db_path == abs_path


def test_log_nivel_invalido_lanza_validacion_error(tmp_path, monkeypatch):
    """S1_LOG_NIVEL inválido => pydantic.ValidationError."""
    env = _escribir_env(tmp_path, "S1_LOG_NIVEL=INEEXISTENTE\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_dedupe_mayor_o_igual_que_intervalo_lanza_validacion_error(tmp_path, monkeypatch):
    """S1_DEDUPE_VENTANA_SEGUNDOS >= S1_CHECK_INTERVAL_SECONDS => ValidationError."""
    env = _escribir_env(
        tmp_path, "S1_CHECK_INTERVAL_SECONDS=600\nS1_DEDUPE_VENTANA_SEGUNDOS=600\n"
    )
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_max_toasts_negativo_lanza_validacion_error(tmp_path, monkeypatch):
    """max_toasts_por_ciclo = -1 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_MAX_TOASTS_POR_CICLO=-1\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_retencion_negativa_lanza_validacion_error(tmp_path, monkeypatch):
    """retencion_dias = -1 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_RETENCION_DIAS=-1\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_escribir_env_atomico(tmp_path, monkeypatch):
    """ConfigDialog._escribir_env escribe S1_ claves sin dejar .tmp."""
    d = ConfigDialog.__new__(ConfigDialog)  # sin Tk, no llama __init__
    ruta_env = tmp_path / ".env"
    ruta_tmp = tmp_path / ".env.tmp"
    monkeypatch.setattr("src.rutas.RUTA_ENV", ruta_env)

    d._escribir_env(
        {
            "umbral_pct_inspeccion_ves": 0.15,
            "notificar_predespacho_alto": True,
        }
    )

    contenido = ruta_env.read_text(encoding="utf-8")
    assert "S1_UMBRAL_PCT_INSPECCION_VES=0.15" in contenido
    assert "S1_NOTIFICAR_PREDESPACHO_ALTO=true" in contenido
    assert not ruta_tmp.exists()


def test_validar_valores_umbral_negativo_devuelve_error():
    """umbral_abs_apt_ves = -1 => mensaje de error (no None)."""
    settings = Settings(_env_file=None)
    error = validar_valores(settings, {"umbral_abs_apt_ves": -1})
    assert error is not None
    assert isinstance(error, str)


def test_validar_valores_correlacion_negativa_devuelve_error():
    """umbral_correlacion_min = -0.5 => mensaje de error (no None)."""
    settings = Settings(_env_file=None)
    error = validar_valores(settings, {"umbral_correlacion_min": -0.5})
    assert error is not None
    assert isinstance(error, str)


def test_validar_valores_defaults_devuelve_none():
    """Con los defaults del settings, validar_valores devuelve None."""
    settings = Settings(_env_file=None)
    valores = {
        "umbral_abs_inspeccion_ves": settings.umbral_abs_inspeccion_ves,
        "umbral_abs_apt_ves": settings.umbral_abs_apt_ves,
        "umbral_predespacho_ves": settings.umbral_predespacho_ves,
        "umbral_predespacho_inspeccion": settings.umbral_predespacho_inspeccion,
        "umbral_predespacho_apt": settings.umbral_predespacho_apt,
        "umbral_correlacion_min": settings.umbral_correlacion_min,
        "umbral_correlacion_max": settings.umbral_correlacion_max,
    }
    assert validar_valores(settings, valores) is None


def test_defaults_ingresos_y_envio_coinciden_con_env_example():
    """Defaults de las 6 variables nuevas coinciden con .env.example."""
    s = Settings(_env_file=None)
    assert s.umbral_ingreso_apt_abs == 100
    assert s.umbral_ingreso_apt_pct == 0.20
    assert s.umbral_ingreso_ves_abs == 150
    assert s.umbral_ingreso_ves_pct == 0.20
    assert s.umbral_envio_ves_121_abs == 30
    assert s.umbral_envio_ves_121_pct == 0.15


def test_defaults_salida_no_explicada_coinciden_con_env_example():
    """Defaults de las 4 variables de salida no explicada coinciden con .env.example."""
    s = Settings(_env_file=None)
    assert s.umbral_salida_121_abs == 30
    assert s.umbral_salida_121_pct == 0.15
    assert s.umbral_salida_40_abs == 100
    assert s.umbral_salida_40_pct == 0.20


def test_settings_lee_env_salida_no_explicada(tmp_path, monkeypatch):
    """Settings(_env_file=tmp) lee S1_UMBRAL_SALIDA_* del .env."""
    env = _escribir_env(
        tmp_path,
        "S1_UMBRAL_SALIDA_121_ABS=50\n"
        "S1_UMBRAL_SALIDA_121_PCT=0.25\n"
        "S1_UMBRAL_SALIDA_40_ABS=200\n"
        "S1_UMBRAL_SALIDA_40_PCT=0.50\n",
    )
    s = Settings(_env_file=str(env))
    assert s.umbral_salida_121_abs == 50
    assert s.umbral_salida_121_pct == 0.25
    assert s.umbral_salida_40_abs == 200
    assert s.umbral_salida_40_pct == 0.50


def test_salida_121_abs_negativo_lanza_validacion_error(tmp_path, monkeypatch):
    """S1_UMBRAL_SALIDA_121_ABS < 0 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_UMBRAL_SALIDA_121_ABS=-1\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_salida_40_abs_negativo_lanza_validacion_error(tmp_path, monkeypatch):
    """S1_UMBRAL_SALIDA_40_ABS < 0 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_UMBRAL_SALIDA_40_ABS=-5\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_salida_121_pct_negativo_lanza_validacion_error(tmp_path, monkeypatch):
    """S1_UMBRAL_SALIDA_121_PCT < 0 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_UMBRAL_SALIDA_121_PCT=-0.1\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_salida_40_pct_mayor_que_uno_lanza_validacion_error(tmp_path, monkeypatch):
    """S1_UMBRAL_SALIDA_40_PCT > 1 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_UMBRAL_SALIDA_40_PCT=1.5\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_pct_fuera_de_rango_lanza_validacion_error(tmp_path, monkeypatch):
    """umbral_ingreso_apt_pct > 1.0 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_UMBRAL_INGRESO_APT_PCT=1.5\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_abs_negativo_lanza_validacion_error(tmp_path, monkeypatch):
    """umbral_ingreso_ves_abs = -5 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_UMBRAL_INGRESO_VES_ABS=-5\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_envio_ves_121_abs_negativo_lanza_validacion_error(tmp_path, monkeypatch):
    """umbral_envio_ves_121_abs = -1 => ValidationError."""
    env = _escribir_env(tmp_path, "S1_UMBRAL_ENVIO_VES_121_ABS=-1\n")
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_correlacion_min_mayor_que_max_lanza_validacion_error(tmp_path, monkeypatch):
    """umbral_correlacion_min > umbral_correlacion_max => ValidationError (model_validator)."""
    env = _escribir_env(
        tmp_path,
        "S1_UMBRAL_CORRELACION_MIN=0.9\nS1_UMBRAL_CORRELACION_MAX=0.7\n",
    )
    with pytest.raises(ValidationError):
        Settings(_env_file=str(env))


def test_validar_valores_correlacion_min_mayor_que_max_devuelve_error():
    """validar_valores con correlacion min>max devuelve mensaje de error (no None)."""
    settings = Settings(_env_file=None)
    error = validar_valores(
        settings,
        {"umbral_correlacion_min": 0.9, "umbral_correlacion_max": 0.7},
    )
    assert error is not None
    assert isinstance(error, str)

