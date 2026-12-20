"""Modelos de dominio (dataclasses) de g360-stock-watch."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class StockItem:
    """Un ítem de stock de un SKU en un almacén, parseado del XLS."""

    sku: str
    almacen: str
    stock: int
    predespacho: int
    disponible: int
    descripcion: str = ""
    um: str = ""
    linea: str = ""
    grupo: str = ""
    tipo: str = ""
    familia: str = ""

    @property
    def clave(self) -> tuple[str, str]:
        """Clave única (sku, almacen) usada como PK en snapshots/baselines."""
        return (self.sku, self.almacen)


@dataclass
class Snapshot:
    """Captura completa de stock en un momento dado."""

    timestamp: datetime
    stock_items: list[StockItem] = field(default_factory=list)


@dataclass
class Alert:
    """Alerta detectada por el comparator."""

    id: int | None = None
    timestamp: datetime | None = None
    alert_type: str = ""
    sku: str = ""
    descripcion: str = ""
    almacen_origen: str = ""
    almacen_destino: str = ""
    delta_stock_origen: int = 0
    delta_stock_destino: int = 0
    predespacho_valor: int = 0
    stock_actual: int = 0
    umbral_usado: float = 0.0
    leida: bool = False


@dataclass
class WatchPair:
    """Par origen→destino vigilado para detección de transferencia.

    Umbrales híbridos (absoluto + porcentual):
    - salida significativa  = (delta_o >= umbral_abs_origen)
                             AND (delta_o >= umbral_pct_origen * stock_base_o)
    - entrada significativa = (delta_d >= umbral_abs_destino)
                             AND (delta_d >= umbral_pct_destino * stock_base_d)
    - correlación OK        = ratio_min <= delta_d/delta_o <= ratio_max
    """

    origen: str
    destino: str
    nombre_origen: str
    nombre_destino: str
    alerta_tipo: str
    descripcion: str

    # Umbral absoluto del origen (stock mínimo que debe salir).
    umbral_abs_origen: int = 30
    # Umbral porcentual del origen (fracción del stock base que debe salir).
    umbral_pct_origen: float = 0.15

    # Umbral absoluto del destino (stock mínimo que debe entrar).
    umbral_abs_destino: int = 30
    # Umbral porcentual del destino (fracción del stock base destino que debe entrar).
    umbral_pct_destino: float = 0.15

    # Límites del ratio de correlación destino/origen.
    correlacion_min: float = 0.7
    correlacion_max: float = 1.3


# Campos validos por almacen (declarativo, fuente unica).
# Almacenes conocidos (121, VES, 40): "stock" NO es campo valido (queda como
# referencia cruda persistida, no se muestra ni participa en senales).
# Almacenes desconocidos -> comportamiento historico (stock, predespacho, disponible).
CAMPOS_VALIDOS_POR_ALMACEN: dict[str, tuple[str, ...]] = {
    "121": ("disponible",),
    "VES": ("disponible", "predespacho"),
    "40": ("disponible", "predespacho"),
}

CAMPOS_VALIDOS_POR_DEFECTO: tuple[str, ...] = ("stock", "predespacho", "disponible")


def campos_validos(almacen: str) -> tuple[str, ...]:
    """Tupla de campos validos para `almacen` (copia; desconocido -> defecto)."""
    return CAMPOS_VALIDOS_POR_ALMACEN.get(almacen, CAMPOS_VALIDOS_POR_DEFECTO)


def campo_valido(almacen: str, campo: str) -> bool:
    """Pertenencia exacta de `campo` a los campos validos de `almacen`."""
    return campo in campos_validos(almacen)


def valor_disponible(datos: dict, almacen: str, sku: str = "") -> int:
    """Valor numerico de `disponible` para `almacen`/`sku`.

    - Si `datos` trae "disponible" numerico -> int(valor).
    - Si ausente/vacio/None:
        * si `stock` y `predespacho` son validos (VES/40/desconocidos) ->
          fallback max(0, stock - predespacho).
        * si no (121) -> ValueError (nunca 0 silencioso).
    - Valor no numerico -> ValueError.
    """
    if "disponible" in datos and datos["disponible"] not in (None, ""):
        valor = datos["disponible"]
        try:
            return int(valor)
        except (TypeError, ValueError):
            raise ValueError(
                f"disponible no numerico en almacen {almacen} sku {sku}: {valor!r}"
            )

    # "disponible" ausente / vacio / None.
    if campo_valido(almacen, "predespacho"):
        # VES/40/desconocidos: stock y predespacho son datos crudos persistidos;
        # disponible se deriva como fallback cuando falta.
        stock = datos.get("stock", 0)
        predespacho = datos.get("predespacho", 0)
        try:
            stock_int = int(stock) if stock not in (None, "") else 0
        except (TypeError, ValueError):
            stock_int = 0
        try:
            pred_int = int(predespacho) if predespacho not in (None, "") else 0
        except (TypeError, ValueError):
            pred_int = 0
        return max(0, stock_int - pred_int)

    raise ValueError(f"disponible ausente en almacen {almacen} sku {sku}")


# Almacenes con umbral de predespacho alto.
# NOTA: 121 ya NO figura aqui. La supresion de PREDESPACHO_ALTO/QUEBRE en 121
# se deriva de CAMPOS_VALIDOS_POR_ALMACEN (campo_valido(almacen,"predespacho")
# es False para 121), no de una segunda lista de almacenes.
UMBRALES_PREDESPACHO: dict[str, int] = {
    "VES": 150,
    "40": 200,
}


# Pares vigilados por defecto: INSPECCION(121) → VES y APT(40) → VES.
# Los umbrales se leen de Settings (pydantic) y se inyectan al construir
# los pares desde la configuración efectiva.
WATCH_PAIRS: list[WatchPair] = [
    WatchPair(
        origen="121",
        destino="VES",
        nombre_origen="INSPECCION",
        nombre_destino="VES",
        alerta_tipo="TRANSFERENCIA_INSPECCION_VES",
        descripcion="Transferencia detectada: INSPECCION(121) → VES",
        umbral_abs_origen=30,
        umbral_pct_origen=0.15,
        umbral_abs_destino=30,
        umbral_pct_destino=0.15,
        correlacion_min=0.7,
        correlacion_max=1.3,
    ),
    WatchPair(
        origen="40",
        destino="VES",
        nombre_origen="APT",
        nombre_destino="VES",
        alerta_tipo="TRANSFERENCIA_APT_VES",
        descripcion="Transferencia detectada: APT(40) → VES",
        umbral_abs_origen=100,
        umbral_pct_origen=0.20,
        umbral_abs_destino=100,
        umbral_pct_destino=0.20,
        correlacion_min=0.7,
        correlacion_max=1.3,
    ),
]
