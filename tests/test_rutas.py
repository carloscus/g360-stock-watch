"""Tests del módulo rutas: resolución de rutas del proyecto.

Tests puros: no dependen del directorio de trabajo ni de red.
"""
from __future__ import annotations

from pathlib import Path

from src import rutas


def test_raiz_contiene_archivos_del_proyecto():
    """RAIZ apunta al directorio padre de src/ (raíz del repo)."""
    assert (rutas.RAIZ / "main.py").exists()
    assert (rutas.RAIZ / "src").is_dir()
    assert (rutas.RAIZ / "assets").is_dir()


def test_resolver_relativa_contra_raiz():
    """Una ruta relativa se resuelve contra RAIZ."""
    resultado = rutas.resolver("data/x.db")
    assert resultado == rutas.RAIZ / "data" / "x.db"


def test_resolver_absoluta_tal_cual():
    """Una ruta absoluta se devuelve sin modificar."""
    absoluta = Path("C:/tmp/otro.db")
    assert rutas.resolver(absoluta) == absoluta
    assert rutas.resolver(str(absoluta)) == absoluta
