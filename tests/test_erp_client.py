"""Tests del cliente ERP: fusión de reportes y manejo de errores, sin red."""

from __future__ import annotations

from src.config import Settings
from src.services.erp_client import ERPClient, ERPClientError, _fusionar


def test_fusiona_reportes_suma_stock():
    a = {
        "VES": {"SKU1": {"stock": 10, "predespacho": 1, "descripcion": "D1"}},
        "40": {"SKU2": {"stock": 5, "predespacho": 0, "descripcion": "D2"}},
    }
    b = {
        "VES": {"SKU1": {"stock": 7, "predespacho": 2, "descripcion": "D1"}},
        "121": {"SKU3": {"stock": 3, "predespacho": 0, "descripcion": "D3"}},
    }
    resultado = _fusionar(a, b)

    assert resultado["VES"]["SKU1"]["stock"] == 17
    assert resultado["VES"]["SKU1"]["predespacho"] == 3
    assert resultado["40"]["SKU2"]["stock"] == 5
    assert resultado["121"]["SKU3"]["stock"] == 3


def test_fusiona_no_duplica_skus_distintos():
    a = {"VES": {"SKU1": {"stock": 1, "predespacho": 0, "descripcion": "D"}}}
    b = {"VES": {"SKU2": {"stock": 2, "predespacho": 0, "descripcion": "D"}}}
    resultado = _fusionar(a, b)
    assert set(resultado["VES"].keys()) == {"SKU1", "SKU2"}


def test_fusiona_disponible():
    a = {
        "VES": {"SKU1": {"stock": 10, "predespacho": 1, "disponible": 9, "descripcion": "D1"}},
    }
    b = {
        "VES": {"SKU1": {"stock": 7, "predespacho": 2, "disponible": 5, "descripcion": "D1"}},
    }
    # Ambos con disponible: suma disponible 9+5=14, stock 17, pred 3.
    resultado = _fusionar(a, b)
    assert resultado["VES"]["SKU1"]["stock"] == 17
    assert resultado["VES"]["SKU1"]["predespacho"] == 3
    assert resultado["VES"]["SKU1"]["disponible"] == 14

    # Uno sin disponible: se recalcula max(0, 17 - 3) = 14.
    c = {
        "VES": {"SKU1": {"stock": 7, "predespacho": 2, "descripcion": "D1"}},
    }
    resultado2 = _fusionar(a, c)
    assert resultado2["VES"]["SKU1"]["stock"] == 17
    assert resultado2["VES"]["SKU1"]["predespacho"] == 3
    assert resultado2["VES"]["SKU1"]["disponible"] == 14


def test_erp_client_error_vacia():
    settings = Settings(source1_url="http://x", source2_url="http://y")
    cliente = ERPClient(settings)
    try:
        # descargar_y_parsear con una URL inexistente → error de red
        try:
            cliente.descargar_y_parsear("http://localhost:1/invalido.xls")
            assert False, "debería haber levantado ERPClientError"
        except ERPClientError:
            pass
    finally:
        cliente.cerrar()
