"""Tests de los helpers puros de desborde visual (overflow) en main_window.

Offline, sin Tk real. Solo ejercita `_recortar` y `_etiqueta_tipo`.
"""

from __future__ import annotations

import src.ui.main_window as mw


# ── _recortar ──────────────────────────────────────────────────────────

def test_recortar_texto_corto_devuelve_igual():
    assert mw._recortar("Hola", 10) == "Hola"


def test_recortar_texto_largo_termina_en_punto_suspensivo():
    resultado = mw._recortar("Esta descripcion es demasiado larga para la celda", 30)
    assert resultado.endswith("…")
    assert len(resultado) <= 30


def test_recortar_respeta_largo_maximo_exacto():
    assert len(mw._recortar("abcdefghij", 5)) == 5


def test_recortar_texto_vacio_devuelve_vacio():
    assert mw._recortar("", 10) == ""


def test_recortar_none_devuelve_vacio():
    assert mw._recortar(None, 10) == ""


def test_recortar_no_str_devuelve_vacio():
    assert mw._recortar(123, 10) == ""


# ── _etiqueta_tipo ─────────────────────────────────────────────────────

def test_etiqueta_tipo_transferencia_inspeccion_ves():
    assert mw._etiqueta_tipo("TRANSFERENCIA_INSPECCION_VES") == "TRANSF. INSPEC→VES"


def test_etiqueta_tipo_transferencia_apt_ves():
    assert mw._etiqueta_tipo("TRANSFERENCIA_APT_VES") == "TRANSF. APT→VES"


def test_etiqueta_tipo_quiebre():
    assert mw._etiqueta_tipo("PRED_DESPACHO_QUEBRE") == "QUIEBRE"


def test_etiqueta_tipo_predespacho_alto():
    assert mw._etiqueta_tipo("PREDESPACHO_ALTO") == "PREDESPACHO ALTO"


def test_etiqueta_tipo_ingreso_apt():
    assert mw._etiqueta_tipo("INGRESO_APT") == "INGRESO APT(40)"


def test_etiqueta_tipo_ingreso_ves_externo():
    assert mw._etiqueta_tipo("INGRESO_VES_EXTERNO") == "INGRESO VES (ext.)"


def test_etiqueta_tipo_envio_ves_121():
    assert mw._etiqueta_tipo("ENVIO_VES_121") == "ENVÍO VES→121"


def test_etiqueta_tipo_desconocido_recortado():
    resultado = mw._etiqueta_tipo("ALGO_MUY_LARGO_DESNOCIDO")
    assert resultado.endswith("…")
    assert len(resultado) <= 22


def test_etiqueta_tipo_none_devuelve_vacio():
    assert mw._etiqueta_tipo(None) == ""


# ── COLUMNAS_ALERTAS ────────────────────────────────────────────────────

def test_columnas_alertas_existe_y_tiene_11_entradas():
    assert hasattr(mw, "COLUMNAS_ALERTAS")
    assert len(mw.COLUMNAS_ALERTAS) == 11


def test_columnas_alertas_anchos_dentro_del_limite():
    total = sum(ancho for _, ancho in mw.COLUMNAS_ALERTAS)
    assert total <= 850
    total_con_padx = total + 2 * mw.PADX_FILA_ALERTA * len(mw.COLUMNAS_ALERTAS)
    assert total_con_padx <= mw.ANCHO_UTIL_ALERTAS
    for _texto, ancho in mw.COLUMNAS_ALERTAS:
        assert ancho > 0
