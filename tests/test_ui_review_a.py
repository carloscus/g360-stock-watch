"""Tests de los fixes Q-011a (revisión de UI: helpers, alertas, config y menú).

Offline, sin Tk real: helpers puros + instancias vía __new__ y fakes que
registran los argumentos recibidos.
"""

from __future__ import annotations

from types import SimpleNamespace

import src.ui.config_dialog as cd
import src.ui.main_window as mw
import src.ui.menu_bar as mb_mod
import src.ui.orden_tabla as ot
from src.config import Settings
from src.ui.config_dialog import ConfigDialog
from src.ui.menu_bar import MenuBar


# ── orden_tabla: helpers canónicos (A1) ────────────────────────────────

def test_formatear_fecha_iso_valido():
    assert ot.formatear_fecha("2026-10-24T14:30:00") == "24/10 14:30"


def test_formatear_fecha_invalida_devuelve_original():
    assert ot.formatear_fecha("no-es-una-fecha") == "no-es-una-fecha"


def test_formatear_fecha_none_y_vacio_devuelven_vacio():
    # fromisoformat(None) lanza TypeError: debe capturarse sin explotar.
    assert ot.formatear_fecha(None) == ""
    assert ot.formatear_fecha("") == ""


def test_formatear_cantidad_none_cero_y_float_entero():
    assert ot.formatear_cantidad(None) == "—"
    assert ot.formatear_cantidad(0) == "0"
    assert ot.formatear_cantidad(12.0) == "12"
    assert ot.formatear_cantidad(12.5) == "12.5"


def test_mapa_etiquetas_tipo_es_unico_y_completo():
    esperado = {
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
    assert ot.ETIQUETAS_TIPO == esperado
    # main_window re-exporta los mismos objetos (no duplica el mapa).
    assert mw._ETIQUETAS_TIPO is ot.ETIQUETAS_TIPO
    assert mw._etiqueta_tipo is ot.etiqueta_tipo


def test_etiqueta_tipo_conocido_desconocido_y_none():
    assert ot.etiqueta_tipo("PRED_DESPACHO_QUEBRE") == "QUIEBRE"
    assert ot.etiqueta_tipo("PREDESPACHO_ALTO") == "PREDESPACHO ALTO"
    assert ot.etiqueta_tipo("CORTO") == "CORTO"
    largo = ot.etiqueta_tipo("ALGO_MUY_LARGO_DESCONOCIDO")
    assert largo.endswith("…")
    assert len(largo) <= 22
    assert ot.etiqueta_tipo(None) == ""


def test_etiqueta_periodo_los_tres_valores():
    assert ot.etiqueta_periodo("24h") == "Últimas 24 horas"
    assert ot.etiqueta_periodo("7d") == "Últimos 7 días"
    assert ot.etiqueta_periodo("todo") == "Todo"


def test_texto_vacio_alertas_literal():
    assert ot.texto_vacio_alertas() == "Sin alertas."
    assert mw.texto_vacio_alertas() == "Sin alertas."


def test_texto_ultima_actualizacion_canonico():
    assert (
        ot.texto_ultima_actualizacion("2026-10-24T14:30:00")
        == "Última actualización: 24/10 14:30"
    )
    assert ot.texto_ultima_actualizacion(None) == "Última actualización: —"
    assert ot.texto_ultima_actualizacion("") == "Última actualización: —"
    assert (
        ot.texto_ultima_actualizacion("basura")
        == "Última actualización: basura"
    )


# ── main_window: fila de alerta, anclas y estado vacío (A2/A3/A4) ──────

def _alerta(**extra):
    base = {
        "id": 1,
        "timestamp": "2026-10-24T14:30:00",
        "alert_type": "TRANSFERENCIA_INSPECCION_VES",
        "sku": "ABC123",
        "descripcion": "x" * 40,
        "almacen_origen": "VES",
        "almacen_destino": "VES",
        "delta_stock_origen": 12.0,
        "delta_stock_destino": 5,
        "predespacho_valor": 40,
        "stock_actual": 100,
        "umbral_usado": 30.0,
        "leida": 0,
    }
    base.update(extra)
    return base


def test_valores_fila_alerta_literales_canonicos():
    valores = mw._valores_fila_alerta(_alerta())
    assert valores == [
        "24/10 14:30",
        "TRANSF. INSPEC→VES",
        "ABC123",
        mw._recortar("x" * 40, 22),
        "VES",
        "12 / 5",
        "100 / 40",
        "30",
    ]


def test_valores_fila_alerta_none_muestra_guion():
    valores = mw._valores_fila_alerta(
        _alerta(
            delta_stock_origen=None,
            delta_stock_destino=None,
            umbral_usado=None,
            predespacho_valor=None,
            stock_actual=None,
        )
    )
    # disponible None (stock_actual None), predespacho None (predespacho_valor=None, VES válido).
    assert valores[5] == "—"
    assert valores[6] == "— / —"
    assert valores[7] == "—"


def test_valores_fila_alerta_predespacho_no_aplicable_guion():
    # INGRESO_APT no tiene predespacho aplicable -> pred "—".
    valores = mw._valores_fila_alerta(_alerta(alert_type="INGRESO_APT", almacen_origen="", almacen_destino="40"))
    # disponible del destino 40 (100 del fixture), pred "—".
    assert valores[6] == "100 / —"
    # origen 121: disponible válido (100 del fixture), pred no válido -> "—".
    valores = mw._valores_fila_alerta(_alerta(almacen_origen="121", almacen_destino="VES"))
    assert valores[6] == "100 / —"


def test_ancla_columna_alerta_solo_numericas_a_la_derecha():
    anclas = [mw._ancla_columna_alerta(i) for i in range(9)]
    assert anclas == ["w", "w", "w", "w", "w", "e", "e", "e", "e"]


def test_columnas_alertas_contrato_q041():
    assert mw.COLUMNAS_ALERTAS == [
        ("Hora", 64),
        ("Tipo", 104),
        ("SKU", 44),
        ("Descripción", 204),
        ("Almacén", 64),
        ("Variación O/D", 92),
        ("Disp. / Pred.", 112),
        ("Umbral", 54),
        ("", 46),
    ]


# ── config_dialog: declaración, etiquetas y validaciones (A5/A6) ───────

CLAVES_CAMPOS_ESPERADAS = [
    "umbral_abs_inspeccion_ves",
    "umbral_pct_inspeccion_ves",
    "umbral_abs_apt_ves",
    "umbral_pct_apt_ves",
    "umbral_correlacion_min",
    "umbral_correlacion_max",
    "umbral_ingreso_apt_abs",
    "umbral_ingreso_apt_pct",
    "umbral_ingreso_ves_abs",
    "umbral_ingreso_ves_pct",
    "umbral_envio_ves_121_abs",
    "umbral_envio_ves_121_pct",
    "umbral_predespacho_ves",
    "umbral_predespacho_inspeccion",
    "umbral_predespacho_apt",
    "check_interval_seconds",
    "max_toasts_por_ciclo",
    "notificar_predespacho_alto",
    "toast_nativo",
    "retencion_dias",
]


def test_declaracion_campos_a_nivel_modulo_orden_y_claves():
    assert [clave for _e, clave, _t, _h in cd.CAMPOS_CONFIG] == CLAVES_CAMPOS_ESPERADAS
    assert all(len(c) == 4 for c in cd.CAMPOS_CONFIG)
    assert cd.ETIQUETAS_CAMPO == {
        clave: etiqueta for etiqueta, clave, _t, _h in cd.CAMPOS_CONFIG
    }


def test_etiquetas_h6_hablan_de_disponible_y_no_de_stock():
    assert cd.ETIQUETAS_CAMPO["umbral_abs_inspeccion_ves"] == (
        "Umbral absoluto INSPECCION→VES (disponible mínimo origen)"
    )
    assert cd.ETIQUETAS_CAMPO["umbral_abs_apt_ves"] == (
        "Umbral absoluto APT→VES (disponible mínimo origen)"
    )
    assert "disponible 40" in cd.ETIQUETAS_CAMPO["umbral_ingreso_apt_abs"]
    assert "disponible VES" in cd.ETIQUETAS_CAMPO["umbral_ingreso_ves_abs"]
    for etiqueta, _clave, _tipo, _hint in cd.CAMPOS_CONFIG:
        assert "stock" not in etiqueta.casefold()


def test_validar_valores_error_pydantic_usa_etiqueta_humana():
    settings = Settings(_env_file=None)
    error = cd.validar_valores(settings, {"umbral_abs_apt_ves": -1})
    assert error is not None
    assert cd.ETIQUETAS_CAMPO["umbral_abs_apt_ves"] in error
    assert "umbral_abs_apt_ves" not in error


def test_validar_valores_error_sin_campo_usa_generico_y_loguea(caplog):
    settings = Settings(_env_file=None)
    with caplog.at_level("WARNING", logger=cd.__name__):
        error = cd.validar_valores(
            settings,
            {"umbral_correlacion_min": 0.9, "umbral_correlacion_max": 0.7},
        )
    assert error == "Datos de configuración inválidos."
    assert any("Configuración inválida" in r.message for r in caplog.records)


# ── config_dialog: _guardar con fakes (sin Tk) ─────────────────────────

class _FakeEntry:
    def __init__(self, texto: str) -> None:
        self.texto = texto

    def get(self) -> str:
        return self.texto


class _FakeVar:
    def __init__(self, valor: bool) -> None:
        self.valor = valor

    def get(self) -> bool:
        return self.valor


def _dialogo_fake(overrides: dict[str, str] | None = None) -> ConfigDialog:
    d = ConfigDialog.__new__(ConfigDialog)
    d.settings = Settings(_env_file=None)
    d._entradas = {}
    d._bool_vars = {}
    d._tipos = {}
    overrides = overrides or {}
    for _etiqueta, clave, tipo, _hint in cd.CAMPOS_CONFIG:
        if tipo == "bool":
            d._bool_vars[clave] = _FakeVar(False)
        else:
            por_defecto = "0.5" if tipo == "float" else "1"
            d._entradas[clave] = _FakeEntry(overrides.get(clave, por_defecto))
            d._tipos[clave] = tipo
    d._var_autostart = _FakeVar(False)
    return d


def _ejecutar_guardar(monkeypatch, dialog):
    errores = []
    fake_mb = SimpleNamespace(
        showerror=lambda titulo, mensaje: errores.append((titulo, mensaje)),
        showinfo=lambda *a, **k: None,
    )
    monkeypatch.setattr(cd, "messagebox", fake_mb)
    escritos = []
    dialog._escribir_env = lambda valores: escritos.append(valores)
    dialog._guardar()
    return errores, escritos


def test_guardar_entrada_vacia_muestra_etiqueta_y_no_escribe(monkeypatch):
    dialog = _dialogo_fake({"umbral_abs_apt_ves": ""})
    errores, escritos = _ejecutar_guardar(monkeypatch, dialog)
    etiqueta = cd.ETIQUETAS_CAMPO["umbral_abs_apt_ves"]
    assert errores == [
        ("Error", f"El campo «{etiqueta}» no puede estar vacío.")
    ]
    assert "umbral_abs_apt_ves" not in errores[0][1]
    assert escritos == []


def test_guardar_valor_no_numerico_muestra_etiqueta_y_no_escribe(monkeypatch):
    dialog = _dialogo_fake({"max_toasts_por_ciclo": "abc"})
    errores, escritos = _ejecutar_guardar(monkeypatch, dialog)
    etiqueta = cd.ETIQUETAS_CAMPO["max_toasts_por_ciclo"]
    assert errores == [("Error", f"Valor inválido en «{etiqueta}»: abc")]
    assert "max_toasts_por_ciclo" not in errores[0][1]
    assert escritos == []


def test_guardar_rango_porcentual_muestra_etiqueta_y_no_escribe(monkeypatch):
    dialog = _dialogo_fake({"umbral_pct_inspeccion_ves": "1.5"})
    errores, escritos = _ejecutar_guardar(monkeypatch, dialog)
    etiqueta = cd.ETIQUETAS_CAMPO["umbral_pct_inspeccion_ves"]
    assert errores == [
        ("Error", f"El porcentaje de «{etiqueta}» debe estar entre 0 y 1.")
    ]
    assert escritos == []


def test_guardar_max_toasts_negativo_muestra_etiqueta_y_no_escribe(monkeypatch):
    dialog = _dialogo_fake({"max_toasts_por_ciclo": "-1"})
    errores, escritos = _ejecutar_guardar(monkeypatch, dialog)
    etiqueta = cd.ETIQUETAS_CAMPO["max_toasts_por_ciclo"]
    assert errores == [("Error", f"«{etiqueta}» debe ser >= 0.")]
    assert escritos == []


def test_guardar_retencion_negativa_muestra_etiqueta_y_no_escribe(monkeypatch):
    dialog = _dialogo_fake({"retencion_dias": "-2"})
    errores, escritos = _ejecutar_guardar(monkeypatch, dialog)
    etiqueta = cd.ETIQUETAS_CAMPO["retencion_dias"]
    assert errores == [("Error", f"«{etiqueta}» debe ser >= 0.")]
    assert escritos == []


def test_validar_rangos_puro_devuelve_literal_por_regla():
    etiqueta_pct = cd.ETIQUETAS_CAMPO["umbral_pct_inspeccion_ves"]
    assert cd._validar_rangos({"umbral_pct_inspeccion_ves": 1.5}) == (
        f"El porcentaje de «{etiqueta_pct}» debe estar entre 0 y 1."
    )
    assert cd._validar_rangos(
        {"umbral_correlacion_min": 0.9, "umbral_correlacion_max": 0.7}
    ) == "La correlación mínima no puede ser mayor que la máxima."
    assert cd._validar_rangos({"check_interval_seconds": 0}) == (
        "El intervalo debe ser >= 1 segundo."
    )
    etiqueta_toasts = cd.ETIQUETAS_CAMPO["max_toasts_por_ciclo"]
    assert cd._validar_rangos({"max_toasts_por_ciclo": -1}) == (
        f"«{etiqueta_toasts}» debe ser >= 0."
    )
    etiqueta_ret = cd.ETIQUETAS_CAMPO["retencion_dias"]
    assert cd._validar_rangos({"retencion_dias": -1}) == (
        f"«{etiqueta_ret}» debe ser >= 0."
    )
    assert cd._validar_rangos({"umbral_pct_inspeccion_ves": 0.5}) is None


def test_guardar_correlacion_invertida_muestra_mensaje_y_no_escribe(monkeypatch):
    dialog = _dialogo_fake(
        {"umbral_correlacion_min": "1.5", "umbral_correlacion_max": "0.5"}
    )
    errores, escritos = _ejecutar_guardar(monkeypatch, dialog)
    assert errores == [
        ("Error", "La correlación mínima no puede ser mayor que la máxima.")
    ]
    assert escritos == []


def test_guardar_intervalo_cero_muestra_mensaje_y_no_escribe(monkeypatch):
    dialog = _dialogo_fake({"check_interval_seconds": "0"})
    errores, escritos = _ejecutar_guardar(monkeypatch, dialog)
    assert errores == [("Error", "El intervalo debe ser >= 1 segundo.")]
    assert escritos == []


# ── menu_bar: textos canónicos H11 (A7) ────────────────────────────────

class _FakeMenu:
    def __init__(self, parent=None, tearoff=0):
        self.parent = parent
        self.tearoff = tearoff
        self.commands = []
        self.separators = 0
        self.cascades = []

    def add_command(self, label=None, command=None):
        self.commands.append((label, command))

    def add_separator(self):
        self.separators += 1

    def add_cascade(self, label=None, menu=None):
        self.cascades.append((label, menu))


def _construir_menu_bar(monkeypatch):
    monkeypatch.setattr(mb_mod, "tk", SimpleNamespace(Menu=_FakeMenu))
    mb = MenuBar.__new__(MenuBar)
    mb.settings = Settings(_env_file=None)
    mb.db = SimpleNamespace()
    mb.scheduler = SimpleNamespace()
    mb.tray = None
    top_cascades = []
    mb.add_cascade = lambda label=None, menu=None: top_cascades.append((label, menu))
    mb._construir()
    return mb, top_cascades


def test_menu_bar_textos_y_orden(monkeypatch):
    _mb, cascadas = _construir_menu_bar(monkeypatch)
    assert [etiqueta for etiqueta, _menu in cascadas] == ["Archivo", "Ver", "Ayuda"]
    menus = dict(cascadas)

    archivo = menus["Archivo"]
    assert [label for label, _cmd in archivo.commands] == [
        "Resetear baseline",
        "Salir",
    ]
    assert archivo.separators == 1

    ver = menus["Ver"]
    assert [label for label, _cmd in ver.commands] == [
        "Histórico",
        "Configuración…",
    ]

    ayuda = menus["Ayuda"]
    assert [label for label, _cmd in ayuda.commands] == ["Acerca de"]


def test_menu_bar_reset_baseline_askyesno_titulo(monkeypatch):
    mb, _cascadas = _construir_menu_bar(monkeypatch)
    llamadas = []
    fake_mb = SimpleNamespace(
        askyesno=lambda titulo, mensaje: llamadas.append((titulo, mensaje)) or False
    )
    monkeypatch.setattr(mb_mod, "messagebox", fake_mb)
    mb.scheduler = SimpleNamespace(
        solicitar_reset_baseline=lambda: llamadas.append(("RESET", None))
    )

    mb._reset_baseline()

    assert llamadas[0][0] == "Resetear baseline"
    assert [c[0] for c in llamadas] == ["Resetear baseline"]
