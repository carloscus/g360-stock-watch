"""Captura de render de la tabla de alertas (Q-041) para verificación visual.

Genera un PNG de la ventana `MainWindow` con 8 alertas canónicas + 1 fila
sintética de almacén 129, y escribe `layout.json` con mediciones del layout
cuando se pasa `--introspect`.

Es un script de diagnóstico, NO un test: no se ejecuta bajo pytest (no empieza
con `test_` y `testpaths` no lo incluye).

Uso:
    python scripts/ui_render_check.py [--out data/ui_render_check] [--introspect]

Requisitos: Windows (salida temprana en otro SO) y un display activo.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime

# ── Guardia de plataforma: solo Windows ───────────────────────────────────
if sys.platform != "win32":
    print("ui_render_check: solo se ejecuta en Windows (captura nativa de ventana).", file=sys.stderr)
    sys.exit(2)

# Agregar la raíz del repo a sys.path para importar src.* sin instalar.
RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import tkinter as tk  # noqa: E402  (después de ajustar sys.path)
import customtkinter as ctk  # noqa: E402
import ctypes
from ctypes import wintypes

from src.config import Settings  # noqa: E402
from src.database import Database  # noqa: E402
from src.models import Alert  # noqa: E402
from src.rutas import RAIZ as RUTAS_RAIZ  # noqa: E402
from src.ui.main_window import (  # noqa: E402
    COLUMNAS_ALERTAS,
    MainWindow,
)

# ── constantes ────────────────────────────────────────────────────────────
PNG_NOMBRE = "alertas_q041.png"
LAYOUT_NOMBRE = "layout.json"
ESPERA_SEGUNDOS = 1.2
REINTENTOS = 3
COLOR_UMBRADO_MAX_UNICOS = 8  # si la imagen tiene <= 8 colores únicos -> uniforme

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


class _BITMAPINFOHEADER(ctypes.Structure):
    """BITMAPINFOHEADER propio (wintypes no lo expone de forma confiable)."""

    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


# ── utilidades de captura nativa (PrintWindow + GetDIBits) ────────────────

def _capturar_ventana(hwnd: int) -> object:
    """Captura el cliente de `hwnd` con PrintWindow y devuelve una PIL.Image.

    Nunca toca Tk: recibe solo el identificador de ventana (entero), por lo que
    se invoca desde un hilo aparte. Receta:
      GetWindowDC -> CreateCompatibleDC -> CreateCompatibleBitmap -> SelectObject
      -> PrintWindow(PW_RENDERFULLCONTENT) -> GetDIBits -> PIL.Image.
    """
    from PIL import Image

    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise RuntimeError("GetWindowRect falló")
    ancho = rect.right - rect.left
    alto = rect.bottom - rect.top
    if ancho <= 0 or alto <= 0:
        raise RuntimeError(f"ventana sin tamaño válido: {ancho}x{alto}")

    hdc = user32.GetWindowDC(hwnd)
    if not hdc:
        raise RuntimeError("GetWindowDC falló")
    try:
        mdc = gdi32.CreateCompatibleDC(hdc)
        if not mdc:
            raise RuntimeError("CreateCompatibleDC falló")
        try:
            bmp = gdi32.CreateCompatibleBitmap(hdc, ancho, alto)
            if not bmp:
                raise RuntimeError("CreateCompatibleBitmap falló")
            try:
                gdi32.SelectObject(mdc, bmp)
                if not user32.PrintWindow(hwnd, mdc, 2):  # PW_RENDERFULLCONTENT
                    raise RuntimeError("PrintWindow falló")

                bi = _BITMAPINFOHEADER()
                bi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
                bi.biWidth = ancho
                bi.biHeight = -alto  # top-down
                bi.biPlanes = 1
                bi.biBitCount = 32
                bi.biCompression = 0  # BI_RGB

                buf = ctypes.create_string_buffer(ancho * alto * 4)
                res = gdi32.GetDIBits(
                    mdc, bmp, 0, alto, buf, ctypes.byref(bi), 0,  # DIB_RGB_COLORS=0
                )
                if res == 0:
                    raise RuntimeError("GetDIBits falló")

                img = Image.frombuffer("RGB", (ancho, alto), buf, "raw", "BGRX", 0, 1)
                return img
            finally:
                gdi32.DeleteObject(bmp)
        finally:
            gdi32.DeleteDC(mdc)
    finally:
        user32.ReleaseDC(hwnd, hdc)


def _es_uniforme(img: object) -> bool:
    """True si la imagen parece uniforme (pocos colores únicos).

    `getcolors(maxcolors)` devuelve None si hay MÁS de `maxcolors` colores ->
    por definición NO uniforme. Devuelve True solo si la lista de colores tiene
    <= COLOR_UMBRADO_MAX_UNICOS entradas.
    """
    try:
        colores = img.convert("RGB").getcolors(maxcolors=10_000)
    except Exception:
        return True
    if colores is None:
        return False  # más de 10.000 colores -> no es uniforme
    return len(colores) <= COLOR_UMBRADO_MAX_UNICOS


def _introspectar(app: MainWindow, out_dir: Path) -> None:
    """Escribe `layout.json` con mediciones del layout de la tabla.

    Se ejecuta en el hilo principal de Tk (thread-safe).
    """
    contenedor = app.tabla_container
    app.update_idletasks()  # asegurar medidas reales antes de leer winfo_*

    layout = {
        "ancho_contenedor": contenedor.winfo_width(),
        "ancho_fila": None,
        "chk_solo_no_leidas_height": app.chk_solo_no_leidas.winfo_height(),
        "chk_solo_no_leidas_reqheight": app.chk_solo_no_leidas.winfo_reqheight(),
        "ancho_header_por_columna": [],
        "celda_compuesta_primera_fila": None,
    }

    # Ancho de la primera fila pintada (si la hay).
    hijos = contenedor.winfo_children()
    filas = [w for w in hijos if int(w.grid_info().get("row", 0)) > 0]
    if filas:
        layout["ancho_fila"] = filas[0].winfo_width()

    # Ancho de cada encabezado.
    for i, lbl in enumerate(app._header_labels):
        etiqueta, _ancho = COLUMNAS_ALERTAS[i]
        layout["ancho_header_por_columna"].append({
            "columna": i,
            "etiqueta": etiqueta,
            "ancho": lbl.winfo_width(),
            "reqwidth": lbl.winfo_reqwidth(),
        })

    # Estructura de la celda compuesta de la primera fila (columna Disp. / Pred.).
    if filas:
        fila = filas[0]
        celdas = []
        for w in fila.winfo_children():
            info = w.grid_info()
            texto = None
            color_texto = None
            if isinstance(w, ctk.CTkLabel):
                try:
                    texto = w.cget("text")
                except Exception:
                    texto = None
                try:
                    color_texto = w.cget("text_color")
                except Exception:
                    color_texto = None
            celdas.append({
                "columna": int(info.get("column", -1)),
                "tipo": type(w).__name__,
                "width": w.winfo_width(),
                "reqwidth": w.winfo_reqwidth(),
                "text": texto,
                "text_color": color_texto,
            })
        layout["celda_compuesta_primera_fila"] = celdas

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / LAYOUT_NOMBRE).write_text(json.dumps(layout, indent=2), encoding="utf-8")


def _construir_alertas() -> list[dict]:
    """Construye las 8 alertas canónicas + 1 fila sintética de almacén 129."""
    ahora = datetime.now()
    alertas = [
        # 0: TRANSFERENCIA_INSPECCION_VES (121→VES, predesp 0, leída 0)
        {
            "id": 1, "timestamp": ahora.isoformat(), "alert_type": "TRANSFERENCIA_INSPECCION_VES",
            "sku": "SKU-001", "descripcion": "Transferencia inspección 121→VES",
            "almacen_origen": "121", "almacen_destino": "VES",
            "delta_stock_origen": -100, "delta_stock_destino": 100,
            "predespacho_valor": 0, "stock_actual": 100, "umbral_usado": 30.0, "leida": 0,
        },
        # 1: TRANSFERENCIA_APT_VES (40→VES, predesp 180, leída 0)
        {
            "id": 2, "timestamp": ahora.isoformat(), "alert_type": "TRANSFERENCIA_APT_VES",
            "sku": "SKU-002", "descripcion": "Transferencia APT 40→VES",
            "almacen_origen": "40", "almacen_destino": "VES",
            "delta_stock_origen": -200, "delta_stock_destino": 200,
            "predespacho_valor": 180, "stock_actual": 300, "umbral_usado": 100.0, "leida": 0,
        },
        # 2: INGRESO_APT (destino 40, leída 0)
        {
            "id": 3, "timestamp": ahora.isoformat(), "alert_type": "INGRESO_APT",
            "sku": "SKU-003", "descripcion": "Ingreso a almacén 40",
            "almacen_origen": "", "almacen_destino": "40",
            "delta_stock_origen": 0, "delta_stock_destino": 250,
            "predespacho_valor": 0, "stock_actual": 250, "umbral_usado": 100.0, "leida": 0,
        },
        # 3: INGRESO_VES_EXTERNO (destino VES, leída 1)
        {
            "id": 4, "timestamp": ahora.isoformat(), "alert_type": "INGRESO_VES_EXTERNO",
            "sku": "SKU-004", "descripcion": "Ingreso externo a VES",
            "almacen_origen": "", "almacen_destino": "VES",
            "delta_stock_origen": 0, "delta_stock_destino": 300,
            "predespacho_valor": 0, "stock_actual": 500, "umbral_usado": 150.0, "leida": 1,
        },
        # 5: ENVIO_VES_121 (VES→121, predesp 60, leída 1)
        {
            "id": 5, "timestamp": ahora.isoformat(), "alert_type": "ENVIO_VES_121",
            "sku": "SKU-005", "descripcion": "Envío a inspección VES→121",
            "almacen_origen": "VES", "almacen_destino": "121",
            "delta_stock_origen": -50, "delta_stock_destino": 50,
            "predespacho_valor": 60, "stock_actual": 100, "umbral_usado": 30.0, "leida": 1,
        },
        # 6: PREDESPACHO_ALTO (origen VES, destino "", predesp 210, leída 0)
        {
            "id": 6, "timestamp": ahora.isoformat(), "alert_type": "PREDESPACHO_ALTO",
            "sku": "SKU-006", "descripcion": "Predespacho alto en VES",
            "almacen_origen": "VES", "almacen_destino": "",
            "delta_stock_origen": 0, "delta_stock_destino": 0,
            "predespacho_valor": 210, "stock_actual": 100, "umbral_usado": 150.0, "leida": 0,
        },
        # 7: PRED_DESPACHO_QUEBRE (origen 40, destino "", umbral 0, leída 1)
        {
            "id": 7, "timestamp": ahora.isoformat(), "alert_type": "PRED_DESPACHO_QUEBRE",
            "sku": "SKU-007", "descripcion": "Quiebre de predespacho en 40",
            "almacen_origen": "40", "almacen_destino": "",
            "delta_stock_origen": 0, "delta_stock_destino": 0,
            "predespacho_valor": 0, "stock_actual": 0, "umbral_usado": 0, "leida": 1,
        },
        # Fila sintética: almacen_origen="129" (el comparator no genera alertas
        # de 129; es fixture para la celda disp / — porque 129 solo tiene
        # disponible válido, no predespacho).
        {
            "id": 8, "timestamp": ahora.isoformat(), "alert_type": "TRANSFERENCIA_INSPECCION_VES",
            "sku": "SKU-129", "descripcion": "Fila sintética almacén 129",
            "almacen_origen": "129", "almacen_destino": "VES",
            "delta_stock_origen": -40, "delta_stock_destino": 40,
            "predespacho_valor": 0, "stock_actual": 80, "umbral_usado": 30.0, "leida": 0,
        },
    ]
    return alertas


def main() -> int:
    parser = argparse.ArgumentParser(description="Captura render de tabla de alertas (Q-041).")
    parser.add_argument(
        "--out", default="data/ui_render_check",
        help="Carpeta de salida (relativa a la raíz del repo). Default: data/ui_render_check",
    )
    parser.add_argument(
        "--introspect", action="store_true",
        help="Además escribe layout.json con mediciones del layout.",
    )
    args = parser.parse_args()

    out_dir = (RUTAS_RAIZ / args.out).resolve()

    # DB temporal isolada.
    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "stock_watch_check.db"
        db = Database(str(db_path))
        db.inicializar()

        for a in _construir_alertas():
            alerta = Alert(
                id=a["id"],
                timestamp=datetime.fromisoformat(a["timestamp"]),
                alert_type=a["alert_type"],
                sku=a["sku"],
                descripcion=a["descripcion"],
                almacen_origen=a["almacen_origen"],
                almacen_destino=a["almacen_destino"],
                delta_stock_origen=a["delta_stock_origen"],
                delta_stock_destino=a["delta_stock_destino"],
                predespacho_valor=a["predespacho_valor"],
                stock_actual=a["stock_actual"],
                umbral_usado=a["umbral_usado"],
                leida=bool(a["leida"]),
            )
            db.insertar_alerta(alerta)

        settings = Settings(_env_file=None)
        scheduler = SimpleNamespace(
            ultimo_error=None,
            ultimo_exito=datetime.now(),
            sin_datos_desde=None,
        )

        # La ventana SÍ abre en este entorno; si no hay display, el constructor
        # lanza TclError y salimos con 2 y mensaje claro.
        try:
            app = MainWindow(settings, db, scheduler, mostrar_inicio=True)
        except tk.TclError:
            print("ui_render_check: no hay display activo (TclError al crear la ventana).", file=sys.stderr)
            db.cerrar()
            return 2
        app.geometry("900x650+60+40")

        # FIX 1: hwnd se lee en el hilo principal ANTES de lanzar el worker;
        # nada de Tk desde el hilo worker.
        hwnd = int(app.winfo_id())

        resultado = {"exit": 1, "mensaje": "", "imagen": None}
        TIEMPO_LIMITE_SEGUNDOS = 25

        def worker(hwnd_param: int):
            """Hilo worker: espera a que se dibuje y captura la ventana (sin tocar Tk)."""
            try:
                time.sleep(ESPERA_SEGUNDOS)
                hwnd = hwnd_param
                img = None
                ultimo_error = ""
                for intento in range(1, REINTENTOS + 1):
                    try:
                        img = _capturar_ventana(hwnd)
                        if not _es_uniforme(img):
                            break
                        ultimo_error = "imagen uniforme (posiblemente sin dibujar)"
                        img = None
                    except Exception as exc:  # noqa: BLE001
                        ultimo_error = str(exc)
                    time.sleep(0.3)
                if img is None:
                    resultado["mensaje"] = (
                        f"No se pudo capturar la ventana no uniforme tras {REINTENTOS} intentos. "
                        f"Último error: {ultimo_error}"
                    )
                    return
                out_dir.mkdir(parents=True, exist_ok=True)
                png_path = out_dir / PNG_NOMBRE
                img.save(str(png_path), format="PNG")
                resultado["exit"] = 0
                resultado["mensaje"] = f"PNG guardado en {png_path}"
                resultado["imagen"] = png_path
            except Exception as exc:  # noqa: BLE001
                resultado["mensaje"] = f"Error en captura: {exc}"

        hilo = threading.Thread(target=worker, args=(hwnd,), daemon=True)
        hilo.start()

        inicio = time.time()

        # Bucle de revisión en el hilo principal de Tk (thread-safe para introspect/destruir).
        def revisar():
            if hilo.is_alive():
                if time.time() - inicio > TIEMPO_LIMITE_SEGUNDOS:
                    # Timeout de seguridad: forzar cierre sin éxito.
                    resultado["mensaje"] = (
                        f"Tiempo límite agotado ({TIEMPO_LIMITE_SEGUNDOS}s) esperando la captura."
                    )
                    db.cerrar()
                    app.destroy()
                    app.quit()
                    return
                app.after(200, revisar)
                return
            if args.introspect and resultado["exit"] == 0:
                _introspectar(app, out_dir)
            db.cerrar()
            app.destroy()
            app.quit()

        app.after(200, revisar)
        app.mainloop()

        if resultado["exit"] != 0:
            print(resultado["mensaje"], file=sys.stderr)
            sys.exit(1)

        print(resultado["mensaje"])
        return 0


if __name__ == "__main__":
    sys.exit(main())
