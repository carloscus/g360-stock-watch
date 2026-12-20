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
from dataclasses import dataclass, field

from src.services.xls_fallback import leer_xls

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


@dataclass
class _EstadoParseo:
    """Estado mutable mientras se acumulan filas del reporte por SKU/almacén."""

    resultado: dict[str, dict[str, dict]] = field(default_factory=dict)
    disponible_real: dict[tuple[str, str], int] = field(default_factory=dict)
    sin_disponible: set[tuple[str, str]] = field(default_factory=set)
    ultimo_sku: str = ""
    ultima_desc: str = ""
    linea: str = ""
    grupo: str = ""
    tipo: str = ""
    familia: str = ""
    um: str = ""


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

    tiene_categorias = _detectar_formato_con_categorias(filas, col_categoria)
    # El estado de categorías arranca vacío y lo acumula SOLO el main-loop sobre
    # la zona de datos (>= fila_datos). Antes había un pre-scan que recorría
    # TODAS las filas antes del loop: dejaba el estado en la última categoría
    # del archivo, y cualquier SKU anterior a la primera fila "LINEA:" heredaba
    # esa categoría (leak). Las filas de categoría anteriores a fila_datos se
    # ignoran: la zona de metadatos no produce registros.
    estado = _EstadoParseo()

    ancho = columnas.ancho_minimo
    # Regla F (única): por (almacén, sku) si TODAS las filas traen DISPONIBLE
    # numérico se suma el valor real; si alguna falta o no es utilizable se
    # acumulan S y P crudos y se deriva UNA vez al final D = max(0, ΣS − ΣP).
    # S/P se acumulan crudos, sin clamp por fila; el DISPONIBLE real negativo
    # sí se clampea por celda (M5) con warning (anomalía del ERP).
    for fila in filas[columnas.fila_datos :]:
        _acumular_fila(estado, fila, columnas, col_categoria, tiene_categorias, ancho)

    _resolver_disponibles(
        estado.resultado, estado.disponible_real, estado.sin_disponible
    )
    return estado.resultado


def _aplicar_categoria(estado: _EstadoParseo, cell: str) -> None:
    (estado.linea, estado.grupo, estado.tipo, estado.familia) = _extraer_categorias(
        cell, estado.linea, estado.grupo, estado.tipo, estado.familia
    )


def _leer_stock_pred(fila: list, columnas: ColumnasReporte) -> tuple[int, int] | None:
    """Lee STOCK y PREDESPACHO de la fila; None si no son parseables."""
    stock_crudo = str(fila[columnas.stock] or "0").strip()
    pred_crudo = str(fila[columnas.predespacho] or "0").strip()
    try:
        stock = int(float(stock_crudo.replace(",", "")))
        predespacho = int(float(pred_crudo.replace(",", ""))) if pred_crudo else 0
    except (ValueError, TypeError, AttributeError):
        return None
    return stock, predespacho


def _asegurar_sku(
    estado: _EstadoParseo, almacen_datos: dict[str, dict], sku: str
) -> dict:
    """Crea el dict acumulado del SKU si es su primera fila en el almacén."""
    if sku not in almacen_datos:
        almacen_datos[sku] = {
            "stock": 0,
            "predespacho": 0,
            "disponible": 0,
            "descripcion": estado.ultima_desc,
            "um": estado.um,
            "linea": estado.linea,
            "grupo": estado.grupo,
            "tipo": estado.tipo,
            "familia": estado.familia,
        }
    return almacen_datos[sku]


def _acumular_fila(
    estado: _EstadoParseo,
    fila: list,
    columnas: ColumnasReporte,
    col_categoria: int,
    tiene_categorias: bool,
    ancho: int,
) -> None:
    """Procesa una fila de datos: categorías, SKU, S/P y celda DISPONIBLE."""
    if len(fila) < ancho:
        return
    if tiene_categorias and len(fila) > col_categoria:
        cell = str(fila[col_categoria] or "").strip()
        if _es_fila_categoria(cell):
            _aplicar_categoria(estado, cell)

    raw_sku = str(fila[columnas.sku] or "").strip().lstrip("'")
    sku_mayus = raw_sku.upper()
    if sku_mayus in PALABRAS_TOTAL:
        estado.ultimo_sku = ""
        return
    if raw_sku and sku_mayus not in PALABRAS_SALTAR:
        estado.ultimo_sku = raw_sku
        estado.ultima_desc = str(fila[columnas.descripcion] or "").strip()
    if not estado.ultimo_sku:
        return

    almacen = str(fila[columnas.almacen] or "").strip().upper()
    # Normaliza ALMACEN "129.0"/"129"/129/129.0 -> "129" una sola vez antes de
    # setdefault y de usar la clave. No trunca "129.5" (solo ".0" exacto de 129).
    if almacen == "129.0":
        almacen = "129"
    if not almacen:
        return
    estado.um = str(fila[columnas.um] or "").strip()
    valores = _leer_stock_pred(fila, columnas)
    if valores is None:
        return
    stock, predespacho = valores

    almacen_datos = estado.resultado.setdefault(almacen, {})
    datos_sku = _asegurar_sku(estado, almacen_datos, estado.ultimo_sku)
    datos_sku["stock"] += stock
    datos_sku["predespacho"] += predespacho

    clave = (almacen, estado.ultimo_sku)
    disp_celda = _leer_disponible_celda(fila, columnas.disponible)
    if disp_celda is None:
        estado.sin_disponible.add(clave)
    else:
        # DISPONIBLE negativo es anomalía del ERP: se clampea a 0 con warning
        # ruidoso (misma semántica max(0, ·) que la derivación).
        if disp_celda < 0:
            logger.warning(
                "DISPONIBLE negativo en almacen %s sku=%s: %d; se clampea a 0",
                almacen, estado.ultimo_sku, disp_celda,
            )
            disp_celda = 0
        estado.disponible_real[clave] = (
            estado.disponible_real.get(clave, 0) + disp_celda
        )
    if estado.um and not datos_sku.get("um"):
        datos_sku["um"] = estado.um


def _leer_disponible_celda(fila: list, col_disponible: int | None) -> int | None:
    """Valor numérico de la celda DISPONIBLE, o None si falta/no es utilizable."""
    if col_disponible is None or col_disponible >= len(fila):
        return None
    raw = str(fila[col_disponible] or "").strip()
    if not raw:
        return None
    try:
        return int(float(raw.replace(",", "")))
    except (ValueError, TypeError, AttributeError):
        return None


def _resolver_disponibles(
    resultado: dict[str, dict[str, dict]],
    disponible_real: dict[tuple[str, str], int],
    sin_disponible: set[tuple[str, str]],
) -> None:
    """Aplica la derivación única post-acumulación y avisa en 121 si deriva.

    En 121 el XLS real trae DISPONIBLE completo; usar la derivación señala
    datos anómalos, por eso el warning es ruidoso (no se omiten SKUs).
    """
    for almacen, skus in resultado.items():
        for sku, datos in skus.items():
            clave = (almacen, sku)
            if clave in sin_disponible:
                derivado = max(0, datos["stock"] - datos["predespacho"])
                datos["disponible"] = derivado
                # Sentinel interno: permite a _fusionar distinguir un valor
                # real de uno derivado y no sumar derivados como si fueran reales.
                datos["_disponible_derivado"] = True
                if almacen == "121":
                    logger.warning(
                        "DISPONIBLE ausente/no numerico en almacen 121 sku=%s; "
                        "se deriva max(0, stock - predespacho)=%d",
                        sku, derivado,
                    )
            else:
                datos["disponible"] = disponible_real.get(clave, 0)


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
