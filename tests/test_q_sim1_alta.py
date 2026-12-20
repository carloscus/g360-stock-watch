"""Tests Q-SIM1: fixes ALTA de la simulación funcional (A1 parser, A2 config).

- A1: un SKU anterior a la primera fila de categoría no debe heredar la última
  categoría del archivo (leak del pre-scan de categorías).
- A2: config inválida en el arranque debe producir un mensaje humano y un
  diálogo visible (sin dump crudo de pydantic) y salir con código != 0.

Offline y sin Tk real: fakes que registran llamadas y helpers puros.
"""

from __future__ import annotations

from types import SimpleNamespace

from pydantic import ValidationError

import main as main_mod
from src.config import Settings


# ── Helpers de reporte sintético (parser) ──────────────────────────────

def _fila(ancho=20):
    return [""] * ancho


def _cabecera():
    cab = _fila()
    cab[2] = "ARTICULO"
    cab[9] = "ALMACEN"
    cab[12] = "UM"
    cab[13] = "STOCK"
    cab[16] = "PREDESPACHO"
    cab[18] = "DISPONIBLE"
    return cab


def _fila_dato(sku, desc, almacen="VES", stock=10, pred=0, disp=10):
    fila = _fila()
    fila[1] = sku
    fila[2] = desc
    fila[9] = almacen
    fila[12] = "UND"
    fila[13] = str(stock)
    fila[16] = str(pred)
    fila[18] = str(disp)
    return fila


def _fila_categoria(texto):
    fila = _fila()
    fila[1] = texto
    return fila


def _reporte_q_sim1():
    """Metadatos + cabecera + SKU previo a la primera categoría + categorías
    progresivas. El header queda en el índice 9 y los datos arrancan en 10."""
    filas = [_fila() for _ in range(9)]
    filas.append(_cabecera())
    filas.extend(
        [
            _fila_dato("40001", "Antes"),
            _fila_categoria("LINEA: 0101 - Bebidas"),
            _fila_dato("40002", "Cola"),
            _fila_categoria("GRUPO: 01 - Gaseosas"),
            _fila_dato("40003", "Cola 400"),
            _fila_categoria("LINEA: 0202"),
            _fila_dato("40004", "Jugo"),
        ]
    )
    return filas


def _parsear(monkeypatch, filas):
    from src.services import parsers

    monkeypatch.setattr(parsers, "leer_xls", lambda ruta: filas)
    return parsers.parsear_stock_desde_xls("sintetico.xls")


# ── A1: leak de categorías ─────────────────────────────────────────────

def test_a1_sku_previo_a_primera_categoria_no_hereda_categoria(monkeypatch):
    resultado = _parsear(monkeypatch, _reporte_q_sim1())
    ves = resultado["VES"]

    # Antes de cualquier "LINEA:" el estado de categorías está vacío.
    assert ves["40001"]["linea"] == ""
    assert ves["40001"]["grupo"] == ""
    assert ves["40001"]["tipo"] == ""
    assert ves["40001"]["familia"] == ""

    # Los SKUs posteriores reciben la categoría vigente (progresiva).
    assert ves["40002"]["linea"] == "0101 - Bebidas"
    assert ves["40002"]["grupo"] == ""
    assert ves["40003"]["linea"] == "0101 - Bebidas"
    assert ves["40003"]["grupo"] == "01 - Gaseosas"

    # Una nueva LINEA resetea grupo/tipo/familia.
    assert ves["40004"]["linea"] == "0202"
    assert ves["40004"]["grupo"] == ""
    assert ves["40004"]["tipo"] == ""
    assert ves["40004"]["familia"] == ""


def test_a1_categoria_antes_de_fila_datos_se_ignora(monkeypatch):
    """La zona de metadatos no produce registros: una fila de categoría
    previa a la cabecera no debe filtrarse a los datos."""
    filas = [_fila() for _ in range(9)]
    filas[3] = _fila_categoria("LINEA: 9999 - Fantasma")
    filas.append(_cabecera())
    filas.append(_fila_dato("40010", "Primero"))

    resultado = _parsear(monkeypatch, filas)
    assert resultado["VES"]["40010"]["linea"] == ""


# ── A2: config inválida con feedback visible ───────────────────────────

def _error_config(**kwargs) -> ValidationError:
    try:
        Settings(_env_file=None, **kwargs)
    except ValidationError as exc:
        return exc
    raise AssertionError(f"Settings aceptó valores inválidos: {kwargs}")


class _FakeRoot:
    def __init__(self):
        self.withdrawn = False
        self.destroyed = False

    def withdraw(self):
        self.withdrawn = True

    def destroy(self):
        self.destroyed = True


def _fake_tk(root):
    return SimpleNamespace(Tk=lambda: root)


def _fake_messagebox(registro: list):
    return SimpleNamespace(
        showerror=lambda titulo, mensaje, **kw: registro.append((titulo, mensaje))
    )


def _preparar_main(monkeypatch, settings_factory):
    """Aísla main() de logging, instancia única y tray/app."""
    monkeypatch.setattr(main_mod, "configurar_logging", lambda *a, **k: None)
    monkeypatch.setattr(main_mod, "adquirir", lambda *a, **k: True)
    liberados = []
    monkeypatch.setattr(main_mod, "liberar", lambda: liberados.append(True))
    monkeypatch.setattr(main_mod, "Settings", settings_factory)
    return liberados


def test_formatear_error_config_usa_etiqueta_humana_sin_dump_crudo(monkeypatch):
    exc = _error_config(umbral_pct_inspeccion_ves=1.5)
    mensaje = main_mod.formatear_error_config(exc)
    etiqueta = main_mod.ETIQUETAS_CAMPO["umbral_pct_inspeccion_ves"]

    assert etiqueta in mensaje
    assert "umbral_pct_inspeccion_ves" not in mensaje
    for crudo in ("ValidationError", "input_value", "errors.pydantic.dev", "Value error"):
        assert crudo not in mensaje


def test_formatear_error_config_umbral_negativo(monkeypatch):
    exc = _error_config(umbral_abs_inspeccion_ves=-1)
    mensaje = main_mod.formatear_error_config(exc)
    etiqueta = main_mod.ETIQUETAS_CAMPO["umbral_abs_inspeccion_ves"]

    assert etiqueta in mensaje
    assert "umbral_abs_inspeccion_ves" not in mensaje
    assert "Value error" not in mensaje


def test_formatear_error_config_validador_cruzado_es_legible():
    exc = _error_config(dedupe_ventana_segundos=600, check_interval_seconds=600)
    mensaje = main_mod.formatear_error_config(exc)

    assert "S1_DEDUPE_VENTANA_SEGUNDOS" in mensaje
    assert "debe ser menor" in mensaje
    for crudo in ("ValidationError", "input_value", "Value error", "errors.pydantic.dev"):
        assert crudo not in mensaje


def test_main_config_invalida_muestra_messagebox_y_sale_con_error(monkeypatch):
    exc = _error_config(umbral_pct_inspeccion_ves=1.5)
    liberados = _preparar_main(monkeypatch, lambda: (_ for _ in ()).throw(exc))

    root = _FakeRoot()
    errores: list = []
    monkeypatch.setattr(main_mod, "tk", _fake_tk(root))
    monkeypatch.setattr(main_mod, "messagebox", _fake_messagebox(errores))

    codigo = main_mod.main()

    assert codigo != 0
    assert len(errores) == 1
    titulo, mensaje = errores[0]
    assert titulo == "Configuración inválida"
    assert main_mod.ETIQUETAS_CAMPO["umbral_pct_inspeccion_ves"] in mensaje
    assert "umbral_pct_inspeccion_ves" not in mensaje
    assert root.withdrawn is True
    assert root.destroyed is True
    assert liberados == [True]


def test_main_config_invalida_sin_display_no_revienta(monkeypatch):
    exc = _error_config(umbral_abs_inspeccion_ves=-1)
    _preparar_main(monkeypatch, lambda: (_ for _ in ()).throw(exc))

    def _sin_display():
        raise RuntimeError("no display name and no $DISPLAY environment variable")

    errores: list = []
    monkeypatch.setattr(main_mod, "tk", SimpleNamespace(Tk=_sin_display))
    monkeypatch.setattr(main_mod, "messagebox", _fake_messagebox(errores))

    codigo = main_mod.main()

    assert codigo != 0
    assert errores == []


def test_main_config_valida_no_muestra_messagebox(monkeypatch):
    liberados = _preparar_main(monkeypatch, lambda: Settings(_env_file=None))

    # Cortar el arranque real después de Settings: Database falla y el handler
    # genérico lo registra, pero no debe abrirse el diálogo de config inválida.
    def _database_rota(*a, **k):
        raise RuntimeError("corte de prueba")

    monkeypatch.setattr(main_mod, "Database", _database_rota)
    root = _FakeRoot()
    errores: list = []
    monkeypatch.setattr(main_mod, "tk", _fake_tk(root))
    monkeypatch.setattr(main_mod, "messagebox", _fake_messagebox(errores))

    codigo = main_mod.main()

    assert codigo == 1
    assert errores == []
    assert root.withdrawn is False
    assert liberados == [True]
