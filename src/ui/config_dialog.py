"""Diálogo de configuración: umbrales, notificaciones, retención e intervalo.

Guarda de forma atómica en `rutas.RUTA_ENV` (archivo .tmp + os.replace),
preservando comentarios y haciendo match case-insensitive de las claves `S1_`.
Los valores se aplican al objeto `settings` en memoria; surten efecto en el
próximo chequeo del scheduler.
"""

from __future__ import annotations

import logging
import os
import tkinter as tk
from tkinter import messagebox
from pathlib import Path

from pydantic import ValidationError

from src.config import Settings
from src import rutas, autostart
from src.ui import tema

logger = logging.getLogger(__name__)

# Declaración de campos del diálogo a nivel de módulo: única fuente para construir
# el formulario y para traducir claves crudas a etiquetas humanas en los errores.
# (etiqueta, clave, tipo, hint)
CAMPOS_CONFIG = [
    ("Umbral absoluto INSPECCION→VES (disponible mínimo origen)", "umbral_abs_inspeccion_ves", "int", ""),
    ("Umbral porcentual INSPECCION→VES (fracción del base origen)", "umbral_pct_inspeccion_ves", "float", "0.0 a 1.0"),
    ("Umbral absoluto APT→VES (disponible mínimo origen)", "umbral_abs_apt_ves", "int", ""),
    ("Umbral porcentual APT→VES (fracción del base origen)", "umbral_pct_apt_ves", "float", "0.0 a 1.0"),
    ("Correlación mínima", "umbral_correlacion_min", "float", "0.0 a 2.0"),
    ("Correlación máxima", "umbral_correlacion_max", "float", "0.0 a 2.0"),
    ("Umbral ingreso APT (absoluto, disponible 40)", "umbral_ingreso_apt_abs", "int", ">= 0"),
    ("Umbral ingreso APT (porcentual, fracción base 40)", "umbral_ingreso_apt_pct", "float", "0.0 a 1.0"),
    ("Umbral ingreso VES externo (absoluto, disponible VES)", "umbral_ingreso_ves_abs", "int", ">= 0"),
    ("Umbral ingreso VES externo (porcentual, fracción base VES)", "umbral_ingreso_ves_pct", "float", "0.0 a 1.0"),
    ("Umbral envío VES→121 (absoluto)", "umbral_envio_ves_121_abs", "int", ">= 0"),
    ("Umbral envío VES→121 (porcentual)", "umbral_envio_ves_121_pct", "float", "0.0 a 1.0"),
    ("Umbral predespacho alto VES", "umbral_predespacho_ves", "int", ""),
    ("Umbral predespacho alto INSPECCION", "umbral_predespacho_inspeccion", "int", "sin efecto: 121 no tiene predespacho válido"),
    ("Umbral predespacho alto APT", "umbral_predespacho_apt", "int", ""),
    ("Intervalo de chequeo (segundos)", "check_interval_seconds", "int", "600=10 min, 300=5 min"),
    ("Máx. toasts por ciclo", "max_toasts_por_ciclo", "int", "0 = sin toasts"),
    ("Notificar predespacho alto", "notificar_predespacho_alto", "bool", ""),
    ("Notificaciones nativas de Windows", "toast_nativo", "bool", "requiere reiniciar la app"),
    ("Retención de snapshots (días)", "retencion_dias", "int", "0 = sin purga"),
]

ETIQUETAS_CAMPO = {clave: etiqueta for etiqueta, clave, _tipo, _hint in CAMPOS_CONFIG}


def _etiqueta_campo(clave: str) -> str:
    """Etiqueta humana de una clave de Settings (fallback: la propia clave)."""
    return ETIQUETAS_CAMPO.get(clave, clave)


def _mensaje_error_validacion(exc: ValidationError) -> str | None:
    """Traduce los errores de pydantic a etiquetas humanas cuando el campo es
    reconocible; None si ninguno lo es (lo maneja el llamador con fallback)."""
    partes = []
    for err in exc.errors():
        loc = err.get("loc") or ()
        campo = str(loc[0]) if loc else ""
        etiqueta = ETIQUETAS_CAMPO.get(campo)
        if etiqueta:
            partes.append(f"{etiqueta}: {err.get('msg', 'Valor inválido')}")
    return "; ".join(partes) if partes else None


def _validar_rangos(valores: dict) -> str | None:
    """Valida rangos de negocio antes de pydantic; devuelve mensaje o None.

    Los mensajes usan la etiqueta humana del campo (nunca la clave cruda).
    """
    pct_claves = (
        "umbral_pct_inspeccion_ves",
        "umbral_pct_apt_ves",
        "umbral_ingreso_apt_pct",
        "umbral_ingreso_ves_pct",
        "umbral_envio_ves_121_pct",
    )
    for clave in pct_claves:
        if clave in valores and not (0.0 <= valores[clave] <= 1.0):
            return f"El porcentaje de «{_etiqueta_campo(clave)}» debe estar entre 0 y 1."

    if (
        "umbral_correlacion_min" in valores
        and "umbral_correlacion_max" in valores
        and valores["umbral_correlacion_min"] > valores["umbral_correlacion_max"]
    ):
        return "La correlación mínima no puede ser mayor que la máxima."

    if "check_interval_seconds" in valores and valores["check_interval_seconds"] < 1:
        return "El intervalo debe ser >= 1 segundo."

    if "max_toasts_por_ciclo" in valores and valores["max_toasts_por_ciclo"] < 0:
        return f"«{_etiqueta_campo('max_toasts_por_ciclo')}» debe ser >= 0."

    if "retencion_dias" in valores and valores["retencion_dias"] < 0:
        return f"«{_etiqueta_campo('retencion_dias')}» debe ser >= 0."

    return None


def validar_valores(settings: Settings, valores: dict) -> str | None:
    """Devuelve None si los valores son válidos para Settings, o un mensaje de error.

    Construye una instancia tentativa de Settings fusionando los valores actuales
    con los nuevos y valida mediante pydantic (los campos tienen ge/le etc.).
    `setattr` en _guardar hace bypass de pydantic, por eso este helper es la
    única validación real de los umbrales antes de escribir .env.
    """
    try:
        Settings(**{**settings.model_dump(), **valores}, _env_file=None)
    except ValidationError as exc:
        mensaje = _mensaje_error_validacion(exc)
        if mensaje is None:
            # Error sin campo reconocible (p. ej. model_validator): genérico + log.
            logger.warning("Configuración inválida sin campo reconocible: %s", exc)
            return "Datos de configuración inválidos."
        return mensaje
    return None


class ConfigDialog(tk.Toplevel):
    def __init__(self, parent, settings: Settings) -> None:
        super().__init__(parent)
        self.settings = settings
        self.title("Configuración — g360-stock-watch")
        self.geometry("640x680")
        self.resizable(False, False)

        self._entradas: dict[str, tk.Entry] = {}
        self._bool_vars: dict[str, tk.BooleanVar] = {}
        self._tipos: dict[str, str] = {}
        # Variable propia del checkbox de autostart (no es un campo de Settings,
        # no se guarda en .env como S1_*).
        self._var_autostart = tk.BooleanVar(value=autostart.esta_activo())
        self._construir_ui()
        self._cargar_valores()

    def _construir_ui(self) -> None:
        tk.Label(
            self, text="Ajustá los umbrales y el intervalo de chequeo.",
            font=("Segoe UI", 11, "bold"),
        ).pack(pady=(12, 8))

        frame = tk.Frame(self)
        frame.pack(padx=16, fill="both", expand=True)
        frame.grid_rowconfigure(0, weight=1)
        frame.grid_columnconfigure(0, weight=1)

        canvas = tk.Canvas(frame, highlightthickness=0)
        scrollbar = tk.Scrollbar(frame, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas)

        inner.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        hscroll = tk.Scrollbar(frame, orient="horizontal", command=canvas.xview)
        hscroll.grid(row=1, column=0, sticky="ew")
        canvas.configure(xscrollcommand=hscroll.set)

        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        campos = CAMPOS_CONFIG

        for i, (etiqueta, clave, tipo, hint) in enumerate(campos):
            tk.Label(inner, text=etiqueta, anchor="w", justify="left").grid(
                row=i, column=0, padx=4, pady=5, sticky="w"
            )

            if tipo == "bool":
                var = tk.BooleanVar(value=bool(getattr(self.settings, clave)))
                cb = tk.Checkbutton(inner, text="", variable=var)
                cb.grid(row=i, column=1, padx=4, pady=5, sticky="e")
                self._bool_vars[clave] = var
                self._tipos[clave] = "bool"
            else:
                ent = tk.Entry(inner, width=20)
                ent.grid(row=i, column=1, padx=4, pady=5, sticky="e")
                self._entradas[clave] = ent
                self._tipos[clave] = tipo

            if hint:
                tk.Label(inner, text=hint, fg=tema.color("texto_ayuda"), anchor="w").grid(
                    row=i, column=2, padx=4, pady=5, sticky="w"
                )

        # Checkbox de inicio automático con Windows. No va en _bool_vars: no es
        # un campo de Settings y no se guarda como S1_* en .env; se aplica en el
        # registro HKCU Run al guardar.
        row_autostart = len(campos)
        cb_autostart = tk.Checkbutton(
            inner,
            text="Iniciar automáticamente con Windows (al iniciar sesión)",
            variable=self._var_autostart,
            anchor="w",
            justify="left",
        )
        cb_autostart.grid(
            row=row_autostart, column=0, columnspan=3, padx=4, pady=10, sticky="w"
        )

        btn_frame = tk.Frame(self)
        btn_frame.pack(pady=16)
        tk.Button(btn_frame, text="Guardar", command=self._guardar, width=12).pack(side="left", padx=6)
        tk.Button(btn_frame, text="Cancelar", command=self.destroy, width=12).pack(side="left", padx=6)

    def _cargar_valores(self) -> None:
        for clave, ent in self._entradas.items():
            valor = getattr(self.settings, clave)
            ent.delete(0, tk.END)
            ent.insert(0, str(valor))

    def _guardar(self) -> None:
        valores: dict[str, object] = {}

        # Entradas numéricas
        for clave, ent in self._entradas.items():
            texto = ent.get().strip()
            if not texto:
                messagebox.showerror("Error", f"El campo «{_etiqueta_campo(clave)}» no puede estar vacío.")
                return
            tipo = self._tipos[clave]
            try:
                if tipo == "float":
                    valores[clave] = float(texto)
                else:
                    valores[clave] = int(texto)
            except ValueError:
                messagebox.showerror("Error", f"Valor inválido en «{_etiqueta_campo(clave)}»: {texto}")
                return

        # Checkboxes booleanos
        for clave, var in self._bool_vars.items():
            valores[clave] = bool(var.get())

        # Validaciones de rango (helper puro; _guardar <80 líneas).
        error = _validar_rangos(valores)
        if error is not None:
            messagebox.showerror("Error", error)
            return

        # Validación global vía pydantic (captura umbrales >= 0, dedupe, etc.).
        # setattr hace bypass de pydantic, por eso validamos antes de escribir .env.
        error = validar_valores(self.settings, valores)
        if error is not None:
            messagebox.showerror("Error de validación", error)
            return

        # Escribir .env atómicamente
        self._escribir_env(valores)

        # Actualizar settings en memoria
        for clave, valor in valores.items():
            setattr(self.settings, clave, valor)

        # Sincronizar el inicio automático con Windows (HKCU Run, sin .env).
        # Sin rollback transaccional: ante fallo informamos el estado parcial
        # real (config ya guardada y aplicada) y cerramos el diálogo para no
        # dejar al usuario creyendo que nada se aplicó.
        deseado = bool(self._var_autostart.get())
        try:
            aplicado = bool(autostart.sincronizar(deseado))
        except Exception as exc:  # noqa: BLE001
            self._informar_guardado_parcial(str(exc))
            return
        # El store real captura OSError y devuelve el estado vigente: una
        # discrepancia deseado≠aplicado también es un fallo parcial silencioso.
        if aplicado != deseado:
            estado = "activado" if aplicado else "desactivado"
            self._informar_guardado_parcial(
                f"el registro de Windows quedó {estado}"
            )
            return

        estado_autostart = "activado" if aplicado else "desactivado"
        messagebox.showinfo(
            "Guardado",
            "Configuración guardada en .env. Se aplica en el próximo chequeo.\n"
            f"Inicio con Windows: {estado_autostart}.",
        )
        self.destroy()

    def _informar_guardado_parcial(self, motivo: str) -> None:
        """Informa estado parcial (config guardada, autostart NO) y cierra."""
        logger.warning("Configuración guardada pero autostart no aplicado: %s", motivo)
        messagebox.showerror(
            "Guardado parcial",
            "Configuración guardada, pero el inicio automático NO se aplicó: "
            f"{motivo}",
        )
        self.destroy()

    def _escribir_env(self, valores: dict[str, object]) -> None:
        """Escribe .env de forma atómica (tmp + os.replace), preservando comentarios."""
        ruta = rutas.RUTA_ENV
        lineas: list[str] = []
        if ruta.exists():
            lineas = ruta.read_text(encoding="utf-8").splitlines()

        nuevas: list[str] = []
        for clave, valor in valores.items():
            clave_env = f"S1_{clave.upper()}"
            if isinstance(valor, bool):
                linea = f"{clave_env}={'true' if valor else 'false'}"
            else:
                linea = f"{clave_env}={valor}"
            reemplazada = False
            for i, linea_actual in enumerate(lineas):
                if linea_actual.strip().upper().startswith(clave_env + "="):
                    lineas[i] = linea
                    reemplazada = True
                    break
            if not reemplazada:
                nuevas.append(linea)

        if nuevas:
            lineas.extend(nuevas)

        contenido = "\n".join(lineas) + "\n"
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(contenido, encoding="utf-8")
        os.replace(tmp, ruta)
