"""Cliente ERP: descarga XLS de appweb y lo parsea a dict estructurado.

Reutiliza el parser de `g360-stock-api` (detectar_columnas / parsear_stock_desde_xls)
adaptado a este paquete. Las dos fuentes se descargan secuencialmente porque
el ERP (ASP.NET/IIS con estado de sesión) no tolera descargas paralelas.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

import httpx

from src.config import Settings

logger = logging.getLogger(__name__)


class ERPClientError(Exception):
    """Error del cliente ERP (red, XLS corrupto, formato inesperado)."""


class ERPClient:
    """Descarga reportes XLS de appweb y los parsea a
    {almacen: {sku: {stock, predespacho, descripcion, um, ...}}}.

    Se reusa el parser de g360-stock-api (anclas ARTICULO/ALMACEN/UM/STOCK/
    PREDESPACHO + filas de categoría LINEA:/GRUPO:/TIPO:/FAMILIA:).
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = httpx.Client(
            timeout=httpx.Timeout(30.0),
            headers={"User-Agent": settings.user_agent},
        )

    def descargar_y_parsear(self, url: str) -> dict[str, dict[str, dict]]:
        """Descarga un XLS a un archivo temporal, lo parsea y retorna el dict.

        Lanza ERPClientError ante fallos de red, XLS corrupto o formato
        inesperado.
        """
        try:
            resp = self._client.get(url, follow_redirects=True)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise ERPClientError(f"Error descargando XLS: {exc}") from exc

        if len(resp.content) == 0:
            raise ERPClientError("El servidor devolvió una respuesta vacía")

        # Detectar si el contenido es HTML (página de error del ERP) en vez de XLS.
        comienzo = resp.content[:16].lstrip()
        if comienzo.startswith(b"<") or comienzo.startswith(b"<!DOCTYPE"):
            raise ERPClientError(
                "El servidor devolvió HTML en lugar de XLS (posible error del ERP)"
            )

        tmp = Path(tempfile.gettempdir()) / f"stock_watch_{abs(hash(url))}.xls"
        try:
            tmp.write_bytes(resp.content)
            try:
                resultado = _parsear_archivo(tmp)
            except Exception as exc:
                raise ERPClientError(f"Error parseando XLS: {exc}") from exc
        finally:
            try:
                tmp.unlink(missing_ok=True)  # type: ignore[attr-defined]
            except OSError:
                pass
        return resultado

    def descargar_ambas(self) -> dict[str, dict[str, dict]]:
        """Descarga fuente 1 y, si se configura, fuente 2 secuencialmente y fusiona por almacén.

        La fuente 2 (`S1_SOURCE2_URL`) es opcional: si su URL está vacía o
        solo espacios se omite la descarga de sucursales y se devuelve solo
        el resultado de la fuente 1. Cuando hay URL, la fusión suma
        stock/predespacho por (almacén, SKU) cuando ambos reportes contienen
        la misma clave.
        """
        res1 = self.descargar_y_parsear(self.settings.source1_url)

        source2_url = (self.settings.source2_url or "").strip()
        if not source2_url:
            logger.info("S1_SOURCE2_URL vacía: se omite la descarga de sucursales")
            return res1

        # Pequeño desfasaje para evitar conflicto de sesión del ERP (0.2 s).
        import time

        time.sleep(0.2)
        res2 = self.descargar_y_parsear(source2_url)
        return _fusionar(res1, res2)

    def cerrar(self) -> None:
        self._client.close()


def _parsear_archivo(ruta: Path) -> dict[str, dict[str, dict]]:
    from src.services import parsers

    return parsers.parsear_stock_desde_xls(str(ruta))


def _fusionar(
    a: dict[str, dict[str, dict]],
    b: dict[str, dict[str, dict]],
) -> dict[str, dict[str, dict]]:
    """Fusiona dos reportes por (almacén, SKU) sumando stock y predespacho."""
    resultado: dict[str, dict[str, dict]] = {}
    for almacen, items in a.items():
        destino = resultado.setdefault(almacen, {})
        for sku, datos in items.items():
            destino[sku] = dict(datos)
    for almacen, items in b.items():
        destino = resultado.setdefault(almacen, {})
        for sku, datos in items.items():
            if sku in destino:
                existente = destino[sku]
                existente["stock"] = int(existente.get("stock", 0)) + int(
                    datos.get("stock", 0)
                )
                existente["predespacho"] = int(existente.get("predespacho", 0)) + int(
                    datos.get("predespacho", 0)
                )
                # Recalcular disponible tras sumar stock/pred si falta en alguno.
                if "disponible" not in existente or "disponible" not in datos:
                    existente["disponible"] = max(
                        0, existente["stock"] - existente["predespacho"]
                    )
                else:
                    existente["disponible"] = int(existente.get("disponible", 0)) + int(
                        datos.get("disponible", 0)
                    )
            else:
                destino[sku] = dict(datos)
    return resultado
