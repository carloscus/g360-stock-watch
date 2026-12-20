"""Parser de reportes XLS de stock (S1/appweb).

Adaptado de `g360-stock-api/app/core/parsers.py`. Ubica columnas por anclas
(ARTICULO, ALMACEN, UM, STOCK, PREDESPACHO), maneja filas de categoría
(LINEA:, GRUPO:, TIPO:, FAMILIA:) y retorna
{almacen: {sku: {stock, predespacho, descripcion, um, linea, grupo, tipo, familia}}}.

Soporta .xls (xlrd) y .xlsx (openpyxl) a través de `leer_xls`.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass

from src.services.xls_fallback import leer_xls
from src.models import campo_valido

logger = logging.getLogger(__name__)

PATRON_CATEGORIA = re.compile(
    r"^(LINEA|GRUPO|TIPO|FAMILIA):\s*([\dA-Za-z]+)(?:\s*-\s*(.+))?$"
)
PATRON_SKU = re.compile(r"^[0-9A-Z]{5,8}$")

# ── Anclas de columnas ───────────────────────────────────────────────
COLUMNA_SKU: int = 1
COLUMNA_DESCRIPCION: int = 2
COLUMNA_ALMACEN: int = 9
COLUMNA_UM: int = 12
COLUMNA_STOCK: int = 13
COLUMNA_PREDESPACHO: int = 16

ANCLAS_COLUMNAS: dict[str, tuple[str, ...]] = {
    "descripcion": ("ARTICULO", "DESCRIPCION", "NOMBRE"),
    "almacen": ("ALMACEN",),
    "um": ("UM", "UNIDAD DE MEDIDA", "U.M."),
    "stock": ("STOCK",),
    "predespacho": ("PREDESPACHO", "COMPROMISO", "PEDIDO"),
    "disponible": ("DISPONIBLE",),
}

COLUMNAS_OBLIGATORIAS: tuple[str, ...] = (
    "descripcion",
    "almacen",
    "um",
    "stock",
    "predespacho",
)

MAX_FILAS_BUSQUEDA: int = 60
FILAS_METADATA: int = 10
COLUMNA_CATEGORIA: int = 1

PREFIJOS_CATEGORIA: tuple[str, ...] = ("LINEA:", "GRUPO:", "TIPO:", "FAMILIA:")
PALABRAS_TOTAL: tuple[str, ...] = ("TOTAL", "SUBTOTAL", "TOTAL GENERAL")
PALABRAS_SALTAR: tuple[str, ...] = (".", "ARTICULO")


@dataclass(frozen=True)
class ColumnasReporte:
    fila_datos: int
    sku: int
    descripcion: int
    almacen: int
    um: int
    stock: int
    predespacho: int
    disponible: int | None = None
    detectado: bool = True

    @property
    def ancho_minimo(self) -> int:
        columnas = [self.sku, self.descripcion, self.almacen, self.um, self.stock, self.predespacho]
        if self.disponible is not None:
            columnas.append(self.disponible)
        return max(columnas) + 1


COLUMNAS_POR_DEFECTO = ColumnasReporte(
    fila_datos=FILAS_METADATA,
    sku=COLUMNA_SKU,
    descripcion=COLUMNA_DESCRIPCION,
    almacen=COLUMNA_ALMACEN,
    um=COLUMNA_UM,
    stock=COLUMNA_STOCK,
    predespacho=COLUMNA_PREDESPACHO,
    disponible=None,
    detectado=False,
)


def _normalizar(valor) -> str:
    texto = str(valor or "").replace("\ufeff", "").replace("\xa0", " ")
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(texto.split()).strip().upper()


def _parece_sku(valor) -> bool:
    texto = str(valor or "").strip().lstrip("'").upper()
    texto = texto.removesuffix(".0")
    if not texto or texto in PALABRAS_SALTAR or texto in PALABRAS_TOTAL:
        return False
    return bool(PATRON_SKU.match(texto))


def _buscar_columna_sku(filas_datos: list[list], idx_desc: int) -> int | None:
    ancho = max((len(f) for f in filas_datos), default=0)
    mejor: tuple[int, int] | None = None
    elegido: int | None = None
    for col in range(ancho):
        if col == idx_desc:
            continue
        aciertos = sum(
            1 for fila in filas_datos if col < len(fila) and _parece_sku(fila[col])
        )
        if not aciertos:
            continue
        candidato = (aciertos, -abs(col - (idx_desc - 1)))
        if mejor is None or candidato > mejor:
            mejor = candidato
            elegido = col
    return elegido


def detectar_columnas(filas: list[list]) -> ColumnasReporte | None:
    """Ubica la fila de encabezado y las columnas por ancla.

    Devuelve None si no encuentra el encabezado.
    """
    limite = min(len(filas), MAX_FILAS_BUSQUEDA)
    for r in range(limite):
        normalizados = [_normalizar(c) for c in filas[r]]
        indices: dict[str, int] = {}
        for campo, alias in ANCLAS_COLUMNAS.items():
            for a in alias:
                buscado = _normalizar(a)
                if buscado in normalizados:
                    indices[campo] = normalizados.index(buscado)
                    break
        if not all(c in indices for c in COLUMNAS_OBLIGATORIAS):
            continue

        idx_desc = indices["descripcion"]
        idx_sku = idx_desc - 1 if idx_desc > 0 else -1
        muestra = filas[r + 1 : r + 11]
        if idx_sku < 0 or not any(
            _parece_sku(fila[idx_sku]) for fila in muestra if len(fila) > idx_sku
        ):
            alternativo = _buscar_columna_sku(muestra, idx_desc)
            if alternativo is None:
                logger.warning(
                    "encabezado en fila %d pero no encuentro la columna SKU", r + 1
                )
                return None
            logger.warning(
                "la columna SKU no es 'descripcion - 1'; se detecto la columna %d por contenido",
                alternativo + 1,
            )
            idx_sku = alternativo

        columnas = ColumnasReporte(
            fila_datos=r + 1,
            sku=idx_sku,
            descripcion=idx_desc,
            almacen=indices["almacen"],
            um=indices["um"],
            stock=indices["stock"],
            predespacho=indices["predespacho"],
            disponible=indices.get("disponible"),
        )
        logger.info(
            "encabezado fila %d; sku=%d desc=%d almacen=%d um=%d stock=%d pred=%d",
            r + 1,
            columnas.sku,
            columnas.descripcion,
            columnas.almacen,
            columnas.um,
            columnas.stock,
            columnas.predespacho,
        )
        return columnas
    return None


def detectar_columna_categoria(filas: list[list]) -> int | None:
    """Columna donde viven las filas 'LINEA: 0101' / 'GRUPO: ...'.

    Elige la columna con MÁS filas de categoría (no la primera).
    """
    conteo: dict[int, int] = {}
    for fila in filas:
        for i, valor in enumerate(fila):
            if _es_fila_categoria(str(valor or "").strip()):
                conteo[i] = conteo.get(i, 0) + 1
    if not conteo:
        return None
    return max(conteo, key=lambda i: (conteo[i], -i))


def parsear_stock_desde_xls(ruta: str) -> dict[str, dict[str, dict]]:
    """Parsea un archivo XLS/XLSX y retorna {almacen: {sku: {datos}}}."""
    filas = leer_xls(ruta)
    if not filas:
        return {}

    columnas = detectar_columnas(filas)
    if columnas is None:
        columnas = COLUMNAS_POR_DEFECTO
        logger.warning(
            "no pude ubicar el encabezado por anclas; uso el layout posicional "
            "historico (sku=%d, almacen=%d, stock=%d). Revisar el reporte.",
            columnas.sku + 1,
            columnas.almacen + 1,
            columnas.stock + 1,
        )

    col_categoria = detectar_columna_categoria(filas)
    if col_categoria is None:
        col_categoria = COLUMNA_CATEGORIA

    resultado: dict[str, dict[str, dict]] = {}
    ultimo_sku = ""
    ultima_desc = ""

    linea_actual = ""
    grupo_actual = ""
    tipo_actual = ""
    familia_actual = ""
    um_actual = ""

    tiene_categorias = _detectar_formato_con_categorias(filas, col_categoria)

    if tiene_categorias:
        for fila in filas:
            if len(fila) > col_categoria:
                cell = str(fila[col_categoria] or "").strip()
                if _es_fila_categoria(cell):
                    (
                        linea_actual,
                        grupo_actual,
                        tipo_actual,
                        familia_actual,
                    ) = _extraer_categorias(
                        cell, linea_actual, grupo_actual, tipo_actual, familia_actual
                    )

    ancho = columnas.ancho_minimo
    # 121: si un SKU tiene ALGUNA fila sin DISPONIBLE numerico real, queda
    # incompleto y al final se le quita la clave "disponible" (nunca 0 fabricado).
    incompletos_121: set[tuple[str, str]] = set()
    for fila in filas[columnas.fila_datos :]:
        if len(fila) < ancho:
            continue

        if tiene_categorias and len(fila) > col_categoria:
            cell = str(fila[col_categoria] or "").strip()
            if _es_fila_categoria(cell):
                (
                    linea_actual,
                    grupo_actual,
                    tipo_actual,
                    familia_actual,
                ) = _extraer_categorias(
                    cell, linea_actual, grupo_actual, tipo_actual, familia_actual
                )

        raw_sku = str(fila[columnas.sku] or "").strip().lstrip("'")
        sku_mayus = raw_sku.upper()

        if sku_mayus in PALABRAS_TOTAL:
            ultimo_sku = ""
            continue

        if raw_sku and sku_mayus not in PALABRAS_SALTAR:
            ultimo_sku = raw_sku
            ultima_desc = str(fila[columnas.descripcion] or "").strip()

        if not ultimo_sku:
            continue

        almacen = str(fila[columnas.almacen] or "").strip().upper()
        if not almacen:
            continue

        um_actual = str(fila[columnas.um] or "").strip()

        stock_crudo = str(fila[columnas.stock] or "0").strip()
        pred_crudo = str(fila[columnas.predespacho] or "0").strip()

        try:
            stock = int(float(stock_crudo.replace(",", "")))
            predespacho = int(float(pred_crudo.replace(",", ""))) if pred_crudo else 0
        except (ValueError, TypeError, AttributeError):
            continue

        almacen_datos = resultado.setdefault(almacen, {})
        # Para 121 (no campo valido "predespacho") no se fabrica disponible:
        # no se inicializa la clave; solo aparece si hay valores reales numericos
        # en la columna DISPONIBLE. VES/40 y desconocidos conservan el fallback.
        permite_fallback_disponible = campo_valido(almacen, "predespacho")
        if ultimo_sku not in almacen_datos:
            inicial = {
                "stock": 0,
                "predespacho": 0,
                "descripcion": ultima_desc,
                "um": um_actual,
                "linea": linea_actual,
                "grupo": grupo_actual,
                "tipo": tipo_actual,
                "familia": familia_actual,
            }
            if permite_fallback_disponible:
                inicial["disponible"] = 0
            almacen_datos[ultimo_sku] = inicial
        almacen_datos[ultimo_sku]["stock"] += stock
        almacen_datos[ultimo_sku]["predespacho"] += predespacho

        tiene_dato_disponible_real = False
        if columnas.disponible is not None:
            raw_disp = (
                str(fila[columnas.disponible] or "").strip()
                if columnas.disponible < len(fila)
                else ""
            )
            if raw_disp:
                try:
                    disponible_fila = int(float(raw_disp.replace(",", "")))
                    tiene_dato_disponible_real = True
                except (ValueError, TypeError, AttributeError):
                    # Celda no numerica.
                    if permite_fallback_disponible:
                        # VES/40/desconocidos: fallback de la fila.
                        disponible_fila = max(0, stock - predespacho)
                        tiene_dato_disponible_real = True
                    else:
                        # 121: celda invalida -> SKU incompleto.
                        disponible_fila = 0
                        incompletos_121.add((almacen, ultimo_sku))
            else:
                # Celda vacia.
                if permite_fallback_disponible:
                    # VES/40/desconocidos: fallback de la fila.
                    disponible_fila = max(0, stock - predespacho)
                    tiene_dato_disponible_real = True
                else:
                    # 121: celda vacia -> SKU incompleto.
                    disponible_fila = 0
                    incompletos_121.add((almacen, ultimo_sku))

            if permite_fallback_disponible:
                almacen_datos[ultimo_sku]["disponible"] += disponible_fila
            elif tiene_dato_disponible_real:
                # 121 con valor real numerico en la columna: acumular.
                almacen_datos[ultimo_sku]["disponible"] = (
                    almacen_datos[ultimo_sku].get("disponible", 0) + disponible_fila
                )
        else:
            # Columna ausente: para VES/40/desconocidos se recalcula tras acumular;
            # para 121 no se fabrica disponible (SKU incompleto).
            if permite_fallback_disponible:
                almacen_datos[ultimo_sku]["disponible"] = max(
                    0,
                    almacen_datos[ultimo_sku]["stock"]
                    - almacen_datos[ultimo_sku]["predespacho"],
                )
            else:
                incompletos_121.add((almacen, ultimo_sku))

        if um_actual and not almacen_datos[ultimo_sku].get("um"):
            almacen_datos[ultimo_sku]["um"] = um_actual

    # 121: SKUs con alguna fila sin DISPONIBLE numerico real quedan sin la clave.
    for almacen, sku in incompletos_121:
        sku_datos = resultado.get(almacen, {}).get(sku)
        if sku_datos is not None:
            sku_datos.pop("disponible", None)
            logger.warning(
                "SKU %s en almacen %s sin DISPONIBLE completo; se omite la clave 'disponible'",
                sku,
                almacen,
            )

    return resultado


def _detectar_formato_con_categorias(filas: list[list], col: int) -> bool:
    for fila in filas:
        if len(fila) <= col:
            continue
        texto = str(fila[col] or "").strip().upper()
        if any(texto.startswith(p) for p in PREFIJOS_CATEGORIA):
            return True
    return False


def _es_fila_categoria(texto: str) -> bool:
    if not texto:
        return False
    return any(texto.upper().startswith(p) for p in PREFIJOS_CATEGORIA)


def _extraer_categorias(
    texto: str,
    linea_actual: str,
    grupo_actual: str,
    tipo_actual: str,
    familia_actual: str,
) -> tuple[str, str, str, str]:
    coincide = PATRON_CATEGORIA.match(texto)
    if not coincide:
        return linea_actual, grupo_actual, tipo_actual, familia_actual

    nivel = coincide.group(1).upper()
    codigo = coincide.group(2).strip()
    nombre = (coincide.group(3) or "").strip()

    if nombre.upper() == "TODOS":
        nombre = ""

    if nivel == "LINEA":
        valor = f"{codigo} - {nombre}" if nombre else codigo
        return valor, "", "", ""
    elif nivel == "GRUPO":
        valor = f"{codigo} - {nombre}" if nombre else codigo
        return linea_actual, valor, "", ""
    elif nivel == "TIPO":
        valor = f"{codigo} - {nombre}" if nombre else codigo
        return linea_actual, grupo_actual, valor, ""
    elif nivel == "FAMILIA":
        valor = f"{codigo} - {nombre}" if nombre else codigo
        return linea_actual, grupo_actual, tipo_actual, valor

    return linea_actual, grupo_actual, tipo_actual, familia_actual
