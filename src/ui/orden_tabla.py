"""Helpers puros y testables para ordenar tablas por click en encabezados.

- `clave_ordenable`: clave comparable y determinista para cualquier valor
  (números, strings numéricos, ISO datetimes, texto, None/vacío). Los tipos
  mixtos se ordenan sin lanzar TypeError.
- `ordenar_filas`: devuelve una nueva lista ordenada; no muta la original.
- `siguiente_orden`: alterna ascendente/descendente por columna.
- `texto_encabezado`: agrega flecha ▲/▼ al encabezado activo.

Ninguna de estas funciones depende de Tk ni de customtkinter; se pueden
testear offline sin pantalla.
"""

from __future__ import annotations

from datetime import datetime
from typing import Callable

# Tupla de desempate por tipo, para que valores de distinto tipo siempre sean
# comparables entre sí (ord: 1 numero, 2 datetime, 3 texto, 4 vacio/None al final en asc).
# En orden descendente (reverse=True) los vacios suben al inicio.
_TIPO_ORDEN = {
    "numero": 1,
    "datetime": 2,
    "texto": 3,
    "vacio": 4,
}


def _es_numerico(valor: str) -> bool:
    """True si `valor` es un string que representa un número (int o float)."""
    if not isinstance(valor, str):
        return False
    try:
        float(valor)
        return True
    except ValueError:
        return False


def _parsear_iso(valor: str) -> float | None:
    """Intenta parsear `valor` como ISO datetime y devuelve su timestamp, o None."""
    if not isinstance(valor, str):
        return None
    try:
        return datetime.fromisoformat(valor).timestamp()
    except (ValueError, TypeError):
        return None


def clave_ordenable(valor: object) -> tuple:
    """Devuelve una clave comparable y determinista para `valor`.

    Reglas de clasificación (vacíos van al final en orden ascendente, al
    inicio en descendente):

    - None o "" -> (4, 0, "")  → al final en asc, al inicio en desc
    - int/float -> (1, 0, numero)
    - string numérico ("123", "45.5") -> (1, 0, numero)
    - ISO datetime string -> (2, 0, timestamp)
    - texto -> (3, 0, texto.casefold())
    - cualquier otro tipo -> (3, 0, str(valor).casefold())

    La segunda posición del tuple es 0 para evitar comparar elementos de
    distintos tipos cuando la clave primaria coincide; así no hay TypeError
    con tipos mixtos.
    """
    if valor is None or valor == "":
        return (_TIPO_ORDEN["vacio"], 0, "")
    # Nota: _TIPO_ORDEN["vacio"] = 4, mayor que texto (3), por lo que en orden
    # ascendente los vacíos quedan al final y en descendente al inicio.
    if isinstance(valor, bool):
        # bool es subclase de int en Python; tratarlo como número pero
        # separarlo para no mezclar con int/float puros.
        return (_TIPO_ORDEN["numero"], 0, float(int(valor)))
    if isinstance(valor, (int, float)):
        return (_TIPO_ORDEN["numero"], 0, float(valor))
    if isinstance(valor, str):
        if _es_numerico(valor):
            return (_TIPO_ORDEN["numero"], 0, float(valor))
        ts = _parsear_iso(valor)
        if ts is not None:
            return (_TIPO_ORDEN["datetime"], 0, ts)
        return (_TIPO_ORDEN["texto"], 0, valor.casefold())
    # Cualquier otro tipo: comparable por su representación de texto.
    return (_TIPO_ORDEN["texto"], 0, str(valor).casefold())


def ordenar_filas(
    filas: list[dict],
    valor_de: Callable[[dict], object],
    inverso: bool = False,
) -> list[dict]:
    """Devuelve una copia de `filas` ordenada por `clave_ordenable(valor_de(f))`.

    No muta la lista original. `inverso=True` ordena descendente (los vacíos
    suben al inicio).
    """
    return sorted(filas, key=lambda f: clave_ordenable(valor_de(f)), reverse=inverso)


def siguiente_orden(col_actual: str | None, asc_actual: bool, col: str) -> tuple[str, bool]:
    """Calcula el siguiente estado de orden al hacer click en `col`.

    - Nueva columna -> (col, True)  (siempre empieza ascendente)
    - Misma columna -> (col, not asc_actual)  (alterna)
    """
    if col_actual != col:
        return col, True
    return col, not asc_actual


def texto_encabezado(base: str, activa: bool, asc: bool) -> str:
    """Devuelve el texto del encabezado con flecha si está activo.

    - activa y asc -> base + " ▲"
    - activa y no asc -> base + " ▼"
    - no activa -> base
    """
    if not activa:
        return base
    return f"{base} {'▲' if asc else '▼'}"


def formatear_celda(valor):
    """Valor para celda: None (campo inválido/ausente) -> "—"; 0 real se conserva."""
    return "—" if valor is None else valor


# ── helpers canónicos de la revisión de UI (Q-011) ─────────────────────

def formatear_fecha(ts) -> str:
    """Timestamp ISO -> "dd/mm HH:MM"; inválido -> texto original.

    - None o "" -> "" (fromisoformat(None) lanza TypeError: se captura también)
    - ISO válido -> "dd/mm HH:MM"
    - cualquier otro texto -> se devuelve tal cual
    """
    if not ts:
        return ""
    try:
        return datetime.fromisoformat(ts).strftime("%d/%m %H:%M")
    except (ValueError, TypeError):
        return ts


def formatear_cantidad(valor) -> str:
    """Cantidad para celda: None -> "—"; float entero (12.0) -> "12"; resto str."""
    if valor is None:
        return "—"
    if isinstance(valor, bool):
        return str(valor)
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor)


# Etiquetas cortas legibles por alert_type (única fuente de verdad para
# main_window, alertas y mini_panel; antes vivía duplicada en main_window).
ETIQUETAS_TIPO = {
    "TRANSFERENCIA_INSPECCION_VES": "TRANSF. INSPEC→VES",
    "TRANSFERENCIA_APT_VES": "TRANSF. APT→VES",
    "INGRESO_APT": "INGRESO APT(40)",
    "INGRESO_VES_EXTERNO": "INGRESO VES (ext.)",
    "ENVIO_VES_121": "ENVÍO VES→121",
    "PERMANENCIA_121_EXCEDIDA": "PERMANENCIA 121",
    "PRED_DESPACHO_QUEBRE": "QUIEBRE",
    "PREDESPACHO_ALTO": "PREDESPACHO ALTO",
    "SALIDA_NO_EXPLICADA": "SALIDA NO EXPLICADA",
}

_LARGO_ETIQUETA_TIPO = 22


def etiqueta_tipo(alert_type) -> str:
    """Mapea alert_type a etiqueta legible; desconocido se recorta a 22 chars."""
    if not isinstance(alert_type, str):
        return ""
    if alert_type in ETIQUETAS_TIPO:
        return ETIQUETAS_TIPO[alert_type]
    if len(alert_type) <= _LARGO_ETIQUETA_TIPO:
        return alert_type
    return alert_type[: _LARGO_ETIQUETA_TIPO - 1] + "…"


def etiqueta_periodo(periodo: str) -> str:
    """Etiqueta humana del periodo de filtro: 24h / 7d / todo.

    Los periodos desconocidos caen al filtro por defecto de movimientos
    (24h); antes devolvía "Todo" y la etiqueta mentía sobre el filtro real.
    Las vistas con otro fallback (p. ej. permanencia = todo) resuelven su
    periodo efectivo antes de pedir la etiqueta.
    """
    if periodo == "7d":
        return "Últimos 7 días"
    if periodo == "todo":
        return "Todo"
    return "Últimas 24 horas"


def texto_ultima_actualizacion(ts) -> str:
    """Texto del header "Última actualización:" con fecha canónica dd/mm HH:MM."""
    if not ts:
        return "Última actualización: —"
    return f"Última actualización: {formatear_fecha(ts)}"


def texto_vacio_alertas() -> str:
    """Literal único de estado vacío para tabla de alertas y mini panel."""
    return "Sin alertas."


def texto_sin_datos(ts, ahora: datetime | None = None) -> str:
    """Aviso visible de XLS vacío: "Sin datos desde HH:MM".

    - Mismo día que `ahora` -> solo HH:MM (lo habitual en un corte transitorio).
    - Otro día -> dd/mm HH:MM (coherente con `formatear_fecha`).
    - Vacío / inválido -> "" (no inventa un aviso).
    """
    if not ts:
        return ""
    if isinstance(ts, datetime):
        dt = ts
    else:
        try:
            dt = datetime.fromisoformat(ts)
        except (ValueError, TypeError):
            return ""
    referencia = ahora.date() if ahora is not None else datetime.now().date()
    if dt.date() == referencia:
        return f"Sin datos desde {dt.strftime('%H:%M')}"
    return f"Sin datos desde {dt.strftime('%d/%m %H:%M')}"
