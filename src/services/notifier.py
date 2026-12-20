"""Notifier: toast Windows vía plyer, sonido opcional vía winsound.

`notificar_lote(alertas, settings)`:
- Escribe TODAS las alertas a `rutas.RUTA_NOTIFICACIONES` (ts/tipo/sku/desc);
  si falla el log, loguea y continúa.
- Toastables: quiebre, transferencias (INSPECCION→VES, APT→VES) e ingresos
  (INGRESO_APT, INGRESO_VES_EXTERNO). Predespacho solo si
  `settings.notificar_predespacho_alto`. ENVIO_VES_121 NO es toastable.
- Prioridad: quiebre, transferencia, ingreso APT, ingreso VES, predespacho.
  Hasta `max_toasts_por_ciclo`; si hay más, UN resumen "N alertas más".
  Si max=0, sin toasts ni resumen.
- Sonido una sola vez si algún toast emitido es quiebre/transferencia/ingreso
  (solo los toasts que realmente se emitieron dentro del cap suenan).
- Mensaje truncado a 200 chars.
- Devuelve resumen (total, toasts, resumen bool) para el callback.

Se mantiene `notificar(alerta)` por compatibilidad.
Las rutas se leen vía `src.rutas` en tiempo de llamada (testeable con monkeypatch).
"""
from __future__ import annotations

import logging
from pathlib import Path

from src.config import Settings
from src.models import Alert
from src import rutas
from src.services import toast_nativo

logger = logging.getLogger(__name__)

# Tipos que generan toast (son "movimiento real").
# INGRESO_APT e INGRESO_VES_EXTERNO generan toast + sonido. ENVIO_VES_121 NO.
TIPOS_TOAST = {
    "TRANSFERENCIA_INSPECCION_VES",
    "TRANSFERENCIA_APT_VES",
    "PRED_DESPACHO_QUEBRE",
    "INGRESO_APT",
    "INGRESO_VES_EXTERNO",
}
# Orden de prioridad para toasts (índice menor = más prioritario).
PRIORIDAD = {
    "PRED_DESPACHO_QUEBRE": 0,
    "TRANSFERENCIA_INSPECCION_VES": 1,
    "TRANSFERENCIA_APT_VES": 2,
    "INGRESO_APT": 3,
    "INGRESO_VES_EXTERNO": 4,
    "PREDESPACHO_ALTO": 5,
}

_MENSAJE_MAX = 200


def _mensaje_alerta(alerta: Alert) -> str:
    partes = [f"[{alerta.alert_type}] SKU: {alerta.sku}"]
    if alerta.descripcion:
        partes.append(f"Desc: {alerta.descripcion}")
    if alerta.almacen_origen:
        partes.append(f"Origen: {alerta.almacen_origen}")
    if alerta.almacen_destino:
        partes.append(f"Destino: {alerta.almacen_destino}")
    if alerta.predespacho_valor:
        partes.append(f"Predespacho: {alerta.predespacho_valor}")
    if alerta.stock_actual:
        # stock_actual ahora es el DISPONIBLE del almacén relevante.
        partes.append(f"Disponible: {alerta.stock_actual}")
    if alerta.umbral_usado:
        partes.append(f"Umbral: {alerta.umbral_usado}")
    return " | ".join(partes)


def _truncar(mensaje: str, max_chars: int = _MENSAJE_MAX) -> str:
    if len(mensaje) <= max_chars:
        return mensaje
    return mensaje[: max_chars - 3].rstrip() + "..."


def _guardar_todas(alertas: list[Alert]) -> None:
    """Escribe todas las alertas al archivo de notificaciones.

    Si no hay alertas, no escribe nada (evita líneas en blanco).
    """
    if not alertas:
        return
    ruta = rutas.RUTA_NOTIFICACIONES
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        lineas = []
        for a in alertas:
            ts = a.timestamp.isoformat() if a.timestamp else ""
            lineas.append(f"{ts} | {a.alert_type} | {a.sku} | {a.descripcion}")
        with ruta.open("a", encoding="utf-8") as f:
            f.write("\n".join(lineas) + "\n")
    except OSError as exc:  # noqa: BLE001 - no romper el ciclo por un log
        logger.warning("No se pudo escribir el archivo de notificaciones: %s", exc)


def _intentar_plyer(titulo: str, mensaje: str) -> bool:
    """Intenta mostrar un toast vía plyer.

    Devuelve True si notificó (o el monkeypatch devuelve algo distinto de
    False, para contar como éxito en tests), False si falló. Nunca lanza.
    """
    try:
        from plyer import notification  # type: ignore

        notification.notify(
            title=titulo,
            message=mensaje,
            app_name="Stock Watch",
            timeout=5,
        )
        return True
    except Exception as exc:  # noqa: BLE001 - fallback intencional
        logger.debug("plyer no disponible o falló: %s", exc)
        return False


def _emitir_toast(mensaje: str) -> str:
    """Emite un toast: nativo si está configurado, si no plyer, si no ninguno.

    Devuelve "nativo", "plyer" o "ninguno". Nunca lanza.
    """
    if toast_nativo.esta_configurado():
        if toast_nativo.mostrar_toast(mensaje):
            return "nativo"
        # Nativo falló: probar plyer como fallback.
    ok = _intentar_plyer("Stock Watch", mensaje)
    return "plyer" if ok else "ninguno"


def _reproducir_sonido() -> None:
    """Emite un beep de Windows (winsound). Solo en Windows, nunca bloquea."""
    try:
        import winsound  # type: ignore

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception as exc:  # noqa: BLE001 - no disponible en este SO
        logger.debug("winsound no disponible o falló: %s", exc)


def notificar_lote(
    alertas: list[Alert], settings: Settings
) -> dict[str, object]:
    """Notifica un lote de alertas y devuelve un resumen para el callback.

    Resumen: {"total": int, "toasts": int, "resumen": bool}.
    """
    _guardar_todas(alertas)

    max_toasts = settings.max_toasts_por_ciclo
    notificar_pred = settings.notificar_predespacho_alto

    # Filtrar toastables según configuración.
    toastables: list[Alert] = []
    for a in alertas:
        if a.alert_type == "PREDESPACHO_ALTO" and not notificar_pred:
            continue
        if a.alert_type not in TIPOS_TOAST and a.alert_type != "PREDESPACHO_ALTO":
            continue
        toastables.append(a)

    # Ordenar por prioridad.
    toastables.sort(key=lambda a: PRIORIDAD.get(a.alert_type, 99))

    toasts_emitidos = 0
    hay_sonido = False
    if max_toasts > 0:
        for a in toastables[:max_toasts]:
            mensaje = _truncar(_mensaje_alerta(a))
            _emitir_toast(mensaje)
            logger.info("Toast: %s", mensaje)
            toasts_emitidos += 1
            if a.alert_type in TIPOS_TOAST:
                hay_sonido = True

    resumen_bool = False
    if max_toasts > 0 and len(toastables) > max_toasts:
        sobrantes = len(toastables) - max_toasts
        mensaje_resumen = f"{sobrantes} alertas más (abrí Stock Watch)"
        _emitir_toast(_truncar(mensaje_resumen))
        logger.info("Resumen: %s", mensaje_resumen)
        resumen_bool = True

    if hay_sonido and toasts_emitidos > 0:
        _reproducir_sonido()

    return {"total": len(alertas), "toasts": toasts_emitidos, "resumen": resumen_bool}


def notificar(alerta: Alert, sound: bool = False) -> None:
    """Muestra un toast Windows y registra la notificación (compatibilidad)."""
    titulo = "Stock Watch"
    mensaje = _truncar(_mensaje_alerta(alerta))
    _intentar_plyer(titulo, mensaje)
    if sound:
        _reproducir_sonido()
    logger.info("Notificación: %s", mensaje)
    _guardar_todas([alerta])
