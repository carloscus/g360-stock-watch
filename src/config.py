"""Configuración de la app mediante Pydantic Settings.

Todas las variables usan el prefijo ``S1_`` y se leen de ``.env`` (o del
entorno). Los valores por defecto coinciden con los de ``.env.example``.

Umbrales híbridos (absoluto + porcentual) por par vigilado:
- salida significativa  = (delta_o >= abs_origen) AND (delta_o >= pct_origen * stock_base_o)
- entrada significativa = (delta_d >= abs_destino) AND (delta_d >= pct_destino * stock_base_d)
- correlación OK        = ratio_min <= ratio <= ratio_max
"""

from __future__ import annotations

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings

from src.rutas import RAIZ, RUTA_ENV, resolver


class Settings(BaseSettings):
    # ── Fuentes de datos (appweb CIPSA) ──────────────────────────────
    source1_url: str = (
        "http://appweb.cipsa.com.pe:8054/AlmacenStock/DownLoadFiles"
        '?value={"linea":"","porLinea":"tbLinea","grupo":"","porGrupo":"tbGrupo",'
        '"tipo":"","porTipo":"tbTipo","familia":"","porFamilia":"tbFamilia",'
        '"parametroX2":"","parametroX1":"0"}'
    )
    source2_url: str = ""
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )

    # ── Umbrales híbridos: INSPECCION(121) → VES ─────────────────────
    umbral_abs_inspeccion_ves: int = Field(30, ge=0)
    umbral_pct_inspeccion_ves: float = Field(0.15, ge=0.0, le=1.0)

    # ── Umbrales híbridos: APT(40) → VES ─────────────────────────────
    umbral_abs_apt_ves: int = Field(100, ge=0)
    umbral_pct_apt_ves: float = Field(0.20, ge=0.0, le=1.0)

    # ── Umbrales híbridos de salida no explicada (Q-042) ─────────────
    # Caída de disponible en 121/40 no compensada por suba en VES.
    umbral_salida_121_abs: int = Field(30, ge=0)
    umbral_salida_121_pct: float = Field(0.15, ge=0.0, le=1.0)
    umbral_salida_40_abs: int = Field(100, ge=0)
    umbral_salida_40_pct: float = Field(0.20, ge=0.0, le=1.0)

    # ── Correlación entre origen y destino ───────────────────────────
    umbral_correlacion_min: float = Field(0.7, ge=0.0, le=2.0)
    umbral_correlacion_max: float = Field(1.3, ge=0.0, le=2.0)

    # ── Umbrales híbridos de ingresos (señales nuevas) ───────────────
    # INGRESO_APT: stock que entra a almacén 40.
    umbral_ingreso_apt_abs: int = Field(100, ge=0)
    umbral_ingreso_apt_pct: float = Field(0.20, ge=0.0, le=1.0)
    # INGRESO_VES_EXTERNO: stock que entra a VES (externo, no explicado por caída 40/121).
    umbral_ingreso_ves_abs: int = Field(150, ge=0)
    umbral_ingreso_ves_pct: float = Field(0.20, ge=0.0, le=1.0)

    # ── Umbrales de envío a inspección VES → 121 ─────────────────────
    umbral_envio_ves_121_abs: int = Field(30, ge=0)
    umbral_envio_ves_121_pct: float = Field(0.15, ge=0.0, le=1.0)

    # ── Umbrales de permanencia en 121 (Q-043) ───────────────────────
    # Alerta PERMANENCIA_121_EXCEDIDA cuando un ciclo abierto en 121 supera
    # N días (ámbar en base, crítico → rojo). Sin toast, dedupe fijo 86400 s.
    umbral_permanencia_121_dias: int = Field(7, ge=1)
    umbral_permanencia_121_dias_critico: int = Field(14, ge=1)

    # ── Umbrales de predespacho alto por almacén ─────────────────────
    umbral_predespacho_ves: int = Field(150, ge=0)
    # SIN EFECTO en 121: "predespacho" no es campo válido en 121 según
    # CAMPOS_VALIDOS_POR_ALMACEN y PREDESPACHO_ALTO/QUEBRE se suprimen.
    # Se conserva por compatibilidad con .env existentes.
    umbral_predespacho_inspeccion: int = Field(100, ge=0)
    umbral_predespacho_apt: int = Field(200, ge=0)

    # ── Scheduler ─────────────────────────────────────────────────────
    check_interval_seconds: int = Field(600, ge=1)

    # ── Notificaciones ────────────────────────────────────────────────
    notificar_predespacho_alto: bool = Field(False)
    max_toasts_por_ciclo: int = Field(5, ge=0)
    dedupe_ventana_segundos: int = Field(0, ge=0)
    toast_nativo: bool = Field(True)

    # ── Retención ─────────────────────────────────────────────────────
    retencion_dias: int = Field(7, ge=0)

    # ── Vistas ────────────────────────────────────────────────────────
    almacen_vista_defecto: str = Field("121", min_length=1)

    # ── Logging ───────────────────────────────────────────────────────
    log_nivel: str = Field("INFO")

    # ── Base de datos ─────────────────────────────────────────────────
    db_path: str = "data/stock_watch.db"

    model_config = {"env_file": str(RUTA_ENV), "env_prefix": "S1_", "env_file_encoding": "utf-8"}

    @field_validator("log_nivel")
    @classmethod
    def _validar_log_nivel(cls, valor: str) -> str:
        """El nivel de log debe ser uno de DEBUG/INFO/WARNING/ERROR/CRITICAL."""
        niveles = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if valor.upper() not in niveles:
            raise ValueError(
                f"S1_LOG_NIVEL debe ser uno de {sorted(niveles)}, recibido: {valor}"
            )
        return valor.upper()

    @model_validator(mode="after")
    def _validar_dedupe_vs_intervalo(self) -> "Settings":
        """La ventana de dedupe no puede superar el intervalo de chequeo."""
        if (
            self.dedupe_ventana_segundos > 0
            and self.dedupe_ventana_segundos >= self.check_interval_seconds
        ):
            raise ValueError(
                "S1_DEDUPE_VENTANA_SEGUNDOS debe ser menor que "
                "S1_CHECK_INTERVAL_SECONDS"
            )
        return self

    @model_validator(mode="after")
    def _validar_correlacion_rango(self) -> "Settings":
        """La correlación mínima no puede superar la máxima."""
        if self.umbral_correlacion_min > self.umbral_correlacion_max:
            raise ValueError(
                "S1_UMBRAL_CORRELACION_MIN debe ser <= S1_UMBRAL_CORRELACION_MAX"
            )
        return self

    @model_validator(mode="after")
    def _validar_permanencia_121_umbrales(self) -> "Settings":
        """El umbral crítico de permanencia en 121 no puede ser menor que el base."""  # noqa: E501
        if self.umbral_permanencia_121_dias_critico < self.umbral_permanencia_121_dias:
            raise ValueError(
                "S1_UMBRAL_PERMANENCIA_121_DIAS_CRITICO no puede ser menor que "
                "S1_UMBRAL_PERMANENCIA_121_DIAS"
            )
        return self

    @field_validator("db_path")
    @classmethod
    def _resolver_db_path(cls, valor: str) -> str:
        """Ruta absoluta tal cual; relativa se resuelve contra RAIZ."""
        return str(resolver(valor))
