"""Tests del parser XLS: detección de columnas y parseo sintético."""

from __future__ import annotations

from src.services import parsers


def _fila(ancho=20):
    return [""] * ancho


def _reporte(con_disponible=True):
    filas = [_fila() for _ in range(9)]
    cabecera = _fila()
    cabecera[2] = "ARTICULO"
    cabecera[9] = "ALMACEN"
    cabecera[12] = "UM"
    cabecera[13] = "STOCK"
    cabecera[16] = "PREDESPACHO"
    if con_disponible:
        cabecera[18] = "DISPONIBLE"
    filas.append(cabecera)
    for texto in ("LINEA: 0101 - PELOTAS", "GRUPO: 02 - FUTBOL"):
        fila = _fila()
        fila[1] = texto
        filas.append(fila)
    for sku, desc, almacen, stock, pred, disp in (
        ("016763", "PELOTA VINIBALL N5", "VES", 5, 2, 3),
        ("016763", "PELOTA VINIBALL N5", "VES", 3, 1, 2),
        ("016764", "PELOTA VINIFAN N3", "118", 7, 0, 7),
    ):
        fila = _fila()
        fila[1] = sku
        fila[2] = desc
        fila[9] = almacen
        fila[12] = "UND"
        fila[13] = stock
        fila[16] = pred
        if con_disponible:
            fila[18] = disp
        filas.append(fila)
    total = _fila()
    total[1] = "TOTAL"
    filas.append(total)
    return filas


def test_detectar_columnas_encabezado_real():
    columnas = parsers.detectar_columnas(_reporte())
    assert columnas is not None
    assert columnas.fila_datos == 10
    assert columnas.sku == 1
    assert columnas.descripcion == 2
    assert columnas.almacen == 9
    assert columnas.um == 12
    assert columnas.stock == 13
    assert columnas.predespacho == 16
    assert columnas.disponible == 18


def test_detectar_columnas_sin_encabezado_devuelve_none():
    assert parsers.detectar_columnas([_fila() for _ in range(15)]) is None


def test_parsear_stock_disponible():
    import src.services.parsers as mod

    original = mod.leer_xls
    mod.leer_xls = lambda ruta: _reporte(con_disponible=True)
    try:
        resultado = parsers.parsear_stock_desde_xls("sintetico.xls")
    finally:
        mod.leer_xls = original

    assert "VES" in resultado
    assert "118" in resultado
    assert resultado["VES"]["016763"]["stock"] == 8  # 5 + 3 acumulado
    assert resultado["VES"]["016763"]["predespacho"] == 3  # 2 + 1
    assert resultado["VES"]["016763"]["disponible"] == 5  # 3 + 2 acumulado
    assert resultado["VES"]["016763"]["linea"] == "0101 - PELOTAS"
    assert resultado["VES"]["016763"]["grupo"] == "02 - FUTBOL"
    assert resultado["118"]["016764"]["disponible"] == 7  # 7 - 0 = 7

    # No debe crear SKU TOTAL
    for productos in resultado.values():
        assert "TOTAL" not in {s.upper() for s in productos}


def test_parsear_stock_disponible_fallback():
    """Sin columna DISPONIBLE, disponible = max(0, stock - predespacho)."""
    import src.services.parsers as mod

    original = mod.leer_xls
    mod.leer_xls = lambda ruta: _reporte(con_disponible=False)
    try:
        resultado = parsers.parsear_stock_desde_xls("sintetico.xls")
    finally:
        mod.leer_xls = original

    assert resultado["VES"]["016763"]["stock"] == 8  # 5 + 3 acumulado
    assert resultado["VES"]["016763"]["predespacho"] == 3  # 2 + 1
    assert resultado["VES"]["016763"]["disponible"] == 5  # max(0, 8 - 3) = 5
