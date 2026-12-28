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
    """Alerta detectada por el comparator.

    Los nombres de columnas son legacy:
    - `stock_actual` = DISPONIBLE del almacén relevante (origen en
      transferencias, destino en ingresos, almacén en predespacho/quiebre).
    - `delta_stock_origen` / `delta_stock_destino` = variación de DISPONIBLE
      reportada por la señal.
    - `predespacho_valor` = predespacho del origen en transferencias (si es
      campo válido allí; 0 si no), 0 en ingresos, predespacho del almacén en
      predespacho/quiebre.
    Las filas históricas (previas al cambio) guardan stock; no se migran ni
    reetiquetan.
    """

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


# Campos válidos por almacén (tabla declarativa, fuente única de verdad).
# Toda decisión de lógica o UI sobre campos aplicables consulta esta tabla
# (o helpers que solo deleguen en ella). `stock` NO es campo válido en ningún
# almacén conocido: solo se parsea/persiste para derivación y trazabilidad.
# Almacén desconocido => comportamiento conservador (sin campos de negocio).
CAMPOS_VALIDOS_POR_ALMACEN: dict[str, tuple[str, ...]] = {
    "121": ("disponible",),
    "VES": ("disponible", "predespacho"),
    "40": ("disponible", "predespacho"),
    "129": ("disponible",),
}


def campos_validos(almacen: str) -> tuple[str, ...]:
    """Campos válidos de `almacen`; desconocido => tupla vacía (conservador)."""
    return CAMPOS_VALIDOS_POR_ALMACEN.get(str(almacen), ())


def campo_valido(almacen: str, campo: str) -> bool:
    """True si `campo` es válido en `almacen` según la tabla declarativa."""
    return campo in campos_validos(almacen)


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

# Almacenes con umbral de predespacho alto.
# 121 no figura: la supresión de PREDESPACHO_ALTO/QUIEBRE se deriva de
# CAMPOS_VALIDOS_POR_ALMACEN (predespacho no es campo válido en 121), no de
# una lista paralela de almacenes.
UMBRALES_PREDESPACHO: dict[str, int] = {
    "VES": 150,
    "40": 200,
}


@dataclass(frozen=True)
class UmbralIngreso:
    """Umbral híbrido (absoluto + porcentual) para detectar ingresos de stock.

    `firma(d, ref, abs_u, pct_u)` = d > 0 AND d >= abs_u AND (ref <= 0 OR d >= pct_u * ref).
    Dispara cuando el incremento supera el absoluto y, si hay referencia positiva,
    también el porcentual de esa referencia.
    """

    absoluto: int
    pct: float


# Umbrales híbridos por señal de ingreso (absoluto, fracción de referencia).
UMBRALES_INGRESO: dict[str, UmbralIngreso] = {
    "ingreso_apt": UmbralIngreso(100, 0.20),
    "ingreso_ves_externo": UmbralIngreso(150, 0.20),
}
