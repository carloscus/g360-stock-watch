"""Tests del cliente ERP: fusión de reportes, fuente 2 opcional y manejo de errores, sin red."""

from __future__ import annotations

from src.config import Settings
from src.services.erp_client import ERPClient, ERPClientError, _fusionar


class _Fuentes:
    """Registra las URLs con las que se llamó a descargar_y_parsear."""

    def __init__(self) -> None:
        self.urls: list[str] = []

    def __call__(self, url: str) -> dict[str, dict[str, dict]]:
        self.urls.append(url)
        return {"VES": {"SKU1": {"stock": 1, "predespacho": 0, "descripcion": "D"}}}


def test_descargar_ambas_sin_source2_descarga_solo_fuente1(monkeypatch):
    """source2_url vacío => descarga_y_parsear se llama solo con source1_url y se devuelve res1 sin fusionar."""
    settings = Settings(source1_url="http://x/1", source2_url="")
    cliente = ERPClient(settings)
    fuentes = _Fuentes()
    monkeypatch.setattr(cliente, "descargar_y_parsear", fuentes)

    try:
        resultado = cliente.descargar_ambas()
    finally:
        cliente.cerrar()

    assert fuentes.urls == ["http://x/1"]
    assert resultado == {"VES": {"SKU1": {"stock": 1, "predespacho": 0, "descripcion": "D"}}}


def test_descargar_ambas_source2_espacios_omite_fuente2(monkeypatch):
    """source2_url con solo espacios => se omite la fuente 2."""
    settings = Settings(source1_url="http://x/1", source2_url="   ")
    cliente = ERPClient(settings)
    fuentes = _Fuentes()
    monkeypatch.setattr(cliente, "descargar_y_parsear", fuentes)

    try:
        resultado = cliente.descargar_ambas()
    finally:
        cliente.cerrar()

    assert fuentes.urls == ["http://x/1"]
    assert resultado == {"VES": {"SKU1": {"stock": 1, "predespacho": 0, "descripcion": "D"}}}


def test_descargar_ambas_con_source2_descarga_ambas_y_fusiona(monkeypatch):
    """source2_url con URL => descarga_y_parsear se llama con source1 y source2, y se fusiona."""
    settings = Settings(source1_url="http://x/1", source2_url="http://y")
    cliente = ERPClient(settings)
    fuentes = _Fuentes()
    monkeypatch.setattr(cliente, "descargar_y_parsear", fuentes)

    try:
        resultado = cliente.descargar_ambas()
    finally:
        cliente.cerrar()

    assert fuentes.urls == ["http://x/1", "http://y"]
    # Fusion: stock 1+1=2, pred 0+0=0
    assert resultado["VES"]["SKU1"]["stock"] == 2
    assert resultado["VES"]["SKU1"]["predespacho"] == 0


def test_settings_source2_url_default_vacio():
    """S1_SOURCE2_URL default es cadena vacía."""
    s = Settings(_env_file=None)
    assert s.source2_url == ""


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


def test_fusiona_disponible_mixto_derivado_mas_real_deriva_post_suma():
    """Regla F: si A no tiene disponible real y B sí => derivar max(0, ΣS−ΣP).

    No se suma derivado_a + real_b (el clamp de A enmascararía el déficit).
    """
    # A sin clave "disponible" (faltante real), S=10 P=30 -> derivado 0.
    a_sin = {"VES": {"SKU1": {"stock": 10, "predespacho": 30, "descripcion": "D"}}}
    b = {
        "VES": {"SKU1": {"stock": 100, "predespacho": 0, "disponible": 100, "descripcion": "D"}},
    }
    resultado = _fusionar(a_sin, b)
    assert resultado["VES"]["SKU1"]["stock"] == 110
    assert resultado["VES"]["SKU1"]["predespacho"] == 30
    assert resultado["VES"]["SKU1"]["disponible"] == 80  # max(0, 110 - 30)
    assert "_disponible_derivado" not in resultado["VES"]["SKU1"]

    # Variante: A trae disponible derivado por el parser (sentinel) -> tampoco
    # se suma como real.
    a_derivado = {
        "VES": {
            "SKU1": {
                "stock": 10, "predespacho": 30, "disponible": 0,
                "_disponible_derivado": True, "descripcion": "D",
            }
        }
    }
    resultado_derivado = _fusionar(a_derivado, b)
    assert resultado_derivado["VES"]["SKU1"]["disponible"] == 80


def test_fusiona_disponible_real_y_faltante():
    """Real en A + faltante en B => derivar post-suma (no real_a + derivado_b)."""
    a = {"VES": {"SKU1": {"stock": 50, "predespacho": 10, "disponible": 70, "descripcion": "D"}}}
    b = {"VES": {"SKU1": {"stock": 40, "predespacho": 60, "descripcion": "D"}}}
    resultado = _fusionar(a, b)
    assert resultado["VES"]["SKU1"]["stock"] == 90
    assert resultado["VES"]["SKU1"]["predespacho"] == 70
    assert resultado["VES"]["SKU1"]["disponible"] == 20  # max(0, 90 - 70)


def test_fusiona_disponible_faltante_en_ambos():
    """Faltante en A y en B => derivar post-suma una sola vez."""
    a = {"VES": {"SKU1": {"stock": 30, "predespacho": 10, "descripcion": "D"}}}
    b = {"VES": {"SKU1": {"stock": 20, "predespacho": 25, "descripcion": "D"}}}
    resultado = _fusionar(a, b)
    assert resultado["VES"]["SKU1"]["stock"] == 50
    assert resultado["VES"]["SKU1"]["predespacho"] == 35
    assert resultado["VES"]["SKU1"]["disponible"] == 15  # max(0, 50 - 35)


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
