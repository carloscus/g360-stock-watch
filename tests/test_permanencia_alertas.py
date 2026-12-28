"""Tests de Q-043: alerta PERMANENCIA_121_EXCEDIDA (ciclo abierto en 121).

Offline, DB temporal, `ahora` inyectable. No usa red ni Tk.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from pydantic import ValidationError

from src.config import Settings
from src.database import Database
from src.models import Alert, StockItem
from src.scheduler import Scheduler
from src.services.comparator import evaluar_permanencia_121
from src.services import consultas


def _crear_db_tmp(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def _item(sku, almacen, disponible, predespacho=0, descripcion="ITEM") -> StockItem:
    return StockItem(
        sku=sku,
        almacen=almacen,
        stock=disponible + 1000,
        predespacho=predespacho,
        disponible=disponible,
        descripcion=descripcion,
        um="UND",
    )


def _insertar_envio_121(db, sku, timestamp, descripcion="Producto X") -> int:
    """Inserta una alerta ENVIO_VES_121 y devuelve su id."""
    a = Alert(
        timestamp=timestamp,
        alert_type="ENVIO_VES_121",
        sku=sku,
        descripcion=descripcion,
        almacen_origen="VES",
        almacen_destino="121",
        delta_stock_origen=0,
        delta_stock_destino=0,
        predespacho_valor=0,
        stock_actual=0,
        umbral_usado=30.0,
    )
    return db.insertar_alerta(a)


def _insertar_alerta_permanencia(db, sku, timestamp):
    """Inserta una alerta PERMANENCIA_121_EXCEDIDA previa (para dedupe)."""
    a = Alert(
        timestamp=timestamp,
        alert_type="PERMANENCIA_121_EXCEDIDA",
        sku=sku,
        descripcion="desc",
        almacen_origen="121",
        almacen_destino="",
        delta_stock_origen=0,
        delta_stock_destino=0,
        predespacho_valor=0,
        stock_actual=0,
        umbral_usado=7.0,
    )
    return db.insertar_alerta(a)


def _stock_con_disponible_121(sku, disponible=100):
    return {
        (sku, "121"): {
            "stock": disponible + 1000,
            "predespacho": 0,
            "disponible": disponible,
            "descripcion": "ITEM",
        }
    }


# ── evaluar_permanencia_121 ──────────────────────────────────────────

def test_7_dias_exactos_alerta_umbral_7(tmp_path):
    """Ciclo abierto de exactamente 7 días => 1 alerta, umbral_usado=7.0."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=7)
    _insertar_envio_121(db, "SKU1", ingreso)

    stock_actual = _stock_con_disponible_121("SKU1", 100)
    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), stock_actual, ahora=ahora)
    assert len(alertas) == 1
    a = alertas[0]
    assert a.alert_type == "PERMANENCIA_121_EXCEDIDA"
    assert a.sku == "SKU1"
    assert a.almacen_origen == "121"
    assert a.almacen_destino == ""
    assert a.delta_stock_origen == 0
    assert a.delta_stock_destino == 0
    assert a.predespacho_valor == 0
    assert a.stock_actual == 100  # disponible real de 121
    assert a.umbral_usado == 7.0


def test_14_dias_exactos_alerta_umbral_14(tmp_path):
    """Ciclo abierto de exactamente 14 días => 1 alerta, umbral_usado=14.0."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=14)
    _insertar_envio_121(db, "SKU1", ingreso)

    stock_actual = _stock_con_disponible_121("SKU1", 100)
    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), stock_actual, ahora=ahora)
    assert len(alertas) == 1
    assert alertas[0].umbral_usado == 14.0


def test_6d23h_sin_alerta(tmp_path):
    """6 días 23 h (< base 7) => ninguna alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=6, hours=23)
    _insertar_envio_121(db, "SKU1", ingreso)

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert alertas == []


def test_cerrado_sin_alerta(tmp_path):
    """Ciclo cerrado (ENVIO_VES_121 + TRANSFERENCIA_INSPECCION_VES) => ninguna."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=20)
    salida = ahora - timedelta(days=10)
    _insertar_envio_121(db, "SKU1", ingreso)
    from src.models import Alert

    a = Alert(
        timestamp=salida,
        alert_type="TRANSFERENCIA_INSPECCION_VES",
        sku="SKU1",
        descripcion="desc",
        almacen_origen="121",
        almacen_destino="VES",
        delta_stock_origen=0,
        delta_stock_destino=0,
        predespacho_valor=0,
        stock_actual=0,
        umbral_usado=30.0,
    )
    db.insertar_alerta(a)

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert alertas == []


def test_duracion_none_sin_alerta(tmp_path):
    """Sin eventos => obtener_permanencias_121 devuelve [], sin alertas."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert alertas == []


def test_stock_actual_ausente_devuelve_0(tmp_path):
    """SKU sin registro en stock_actual => stock_actual=0."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=8)
    _insertar_envio_121(db, "SKU1", ingreso)

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert len(alertas) == 1
    assert alertas[0].stock_actual == 0


# ── dedupe (reloj real, documentado) ─────────────────────────────────

def test_dedupe_mismo_sku_menos_24h_no_alerta(tmp_path):
    """Alerta previa <24h => no re-alerta (dedupe fijo 86400 s)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=8)
    _insertar_envio_121(db, "SKU1", ingreso)
    _insertar_alerta_permanencia(db, "SKU1", ahora - timedelta(hours=1))

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert alertas == []


def test_dedupe_mas_24h_sí_alerta(tmp_path):
    """Alerta previa >24h => sí re-alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=8)
    _insertar_envio_121(db, "SKU1", ingreso)
    _insertar_alerta_permanencia(db, "SKU1", ahora - timedelta(hours=25))

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert len(alertas) == 1


def test_dedupe_otro_sku_sí_alerta(tmp_path):
    """Otro SKU con alerta previa reciente no bloquea este SKU."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=8)
    _insertar_envio_121(db, "SKU1", ingreso)
    _insertar_envio_121(db, "SKU2", ahora - timedelta(days=8))
    _insertar_alerta_permanencia(db, "SKU2", ahora - timedelta(hours=1))

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    skus = {a.sku for a in alertas}
    assert skus == {"SKU1"}


def test_alerta_nivel_7_reciente_cruce_14_sin_alerta(tmp_path):
    """Alerta previa nivel 7 reciente + cruce a 14 => sin alerta (escalado diferido)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=15)
    _insertar_envio_121(db, "SKU1", ingreso)
    _insertar_alerta_permanencia(db, "SKU1", ahora - timedelta(hours=1))

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert alertas == []


# ── settings ─────────────────────────────────────────────────────────

def test_settings_defaults_7_y_14():
    s = Settings(_env_file=None)
    assert s.umbral_permanencia_121_dias == 7
    assert s.umbral_permanencia_121_dias_critico == 14


def test_settings_base_menor_1_rechazado():
    try:
        Settings(_env_file=None, umbral_permanencia_121_dias=0)
    except ValidationError:
        return
    raise AssertionError("esperaba ValidationError por <1")


def test_settings_critico_menor_base_rechazado():
    try:
        Settings(
            _env_file=None,
            umbral_permanencia_121_dias=14,
            umbral_permanencia_121_dias_critico=7,
        )
    except ValidationError:
        return
    raise AssertionError("esperaba ValidationError por critico < base")


def test_settings_critico_igual_base_aceptado():
    s = Settings(
        _env_file=None,
        umbral_permanencia_121_dias=7,
        umbral_permanencia_121_dias_critico=7,
    )
    assert s.umbral_permanencia_121_dias == 7
    assert s.umbral_permanencia_121_dias_critico == 7


def test_env_example_activo():
    """.env.example declara ambas variables activas."""
    from pathlib import Path

    raiz = Path(__file__).resolve().parent.parent
    contenido = (raiz / ".env.example").read_text(encoding="utf-8")
    assert "S1_UMBRAL_PERMANENCIA_121_DIAS=7" in contenido
    assert "S1_UMBRAL_PERMANENCIA_121_DIAS_CRITICO=14" in contenido


# ── siembra ──────────────────────────────────────────────────────────

def test_siembra_inserta_alerta_permanencia_y_callback_sembrado(tmp_path, monkeypatch):
    """Siembra con ciclo abierto de 8 días inserta la alerta y callback recibe sembrado=True."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=8)
    _insertar_envio_121(db, "SKU1", ingreso)

    erp_dict = {
        "121": {
            "SKU1": {
                "stock": 1100,
                "predespacho": 0,
                "disponible": 100,
                "descripcion": "SKU1 desc",
            }
        },
        "VES": {
            "SKU1": {
                "stock": 500,
                "predespacho": 0,
                "disponible": 100,
                "descripcion": "SKU1 VES desc",
            }
        },
    }
    monkeypatch.setattr("src.scheduler.ERPClient.descargar_ambas", lambda self: erp_dict)

    llamadas = []
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: llamadas.append(alertas)
        or {"total": 0, "toasts": 0, "resumen": False},
    )

    callback_recibido = []
    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    sched.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )

    sched._check()

    # Callback con las alertas de permanencia y sembrado=True.
    assert len(callback_recibido) == 1
    alertas_cb, sembrado, _resumen = callback_recibido[0]
    assert sembrado is True
    perm = [a for a in alertas_cb if a.alert_type == "PERMANENCIA_121_EXCEDIDA"]
    assert len(perm) == 1
    assert perm[0].sku == "SKU1"
    assert perm[0].umbral_usado == 7.0


def test_registrar_sin_datos_no_inserta_permanencia(tmp_path, monkeypatch):
    """_registrar_sin_datos no inserta alertas de permanencia."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(days=8)
    _insertar_envio_121(db, "SKU1", ingreso)

    erp_dict = {}
    monkeypatch.setattr("src.scheduler.ERPClient.descargar_ambas", lambda self: erp_dict)

    callback_recibido = []
    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    sched.on_check_callback = lambda alertas, sembrado, resumen: callback_recibido.append(
        (alertas, sembrado, resumen)
    )

    sched._registrar_sin_datos(ahora)

    alertas_perm = db.obtener_alertas(tipos=["PERMANENCIA_121_EXCEDIDA"])
    assert alertas_perm == []


# ── tag_por_dias ─────────────────────────────────────────────────────

def test_tag_por_dias_valores():
    from src.ui.permanencia_view import tag_por_dias

    assert tag_por_dias(None) == ""
    assert tag_por_dias(6.9) == ""
    assert tag_por_dias(7) == "permanencia_ambar"
    assert tag_por_dias(13.9) == "permanencia_ambar"
    assert tag_por_dias(14) == "permanencia_rojo"
    assert tag_por_dias(20) == "permanencia_rojo"


def test_tag_por_dias_base_y_critico_custom():
    from src.ui.permanencia_view import tag_por_dias

    assert tag_por_dias(5, base=5, critico=10) == "permanencia_ambar"
    assert tag_por_dias(9.9, base=5, critico=10) == "permanencia_ambar"
    assert tag_por_dias(10, base=5, critico=10) == "permanencia_rojo"
    assert tag_por_dias(4, base=5, critico=10) == ""


# ── _pintar con Treeview fake ────────────────────────────────────────

def _vista_permanencia_sin_tk():
    from types import SimpleNamespace
    import src.ui.permanencia_view as pv

    view = pv.PermanenciaView.__new__(pv.PermanenciaView)
    view.db = None
    view.settings = None
    view.base = 7
    view.critico = 14
    view._columnas = ("sku", "descripcion", "ingreso", "salida", "duracion", "estado")
    view._encabezados = {
        "sku": "SKU", "descripcion": "Descripción", "ingreso": "Ingreso",
        "salida": "Salida", "duracion": "Duración", "estado": "Estado",
    }
    view._orden_col = None
    view._orden_asc = True
    view.tree = _FakeTreePintar()
    view.lbl_vacio = _RecLabel()
    return view


class _RecLabel:
    def __init__(self, *args, **kwargs):
        self.configured = []
        self.grid_calls = []
        self.grid_removed = 0

    def configure(self, **kwargs):
        self.configured.append(kwargs)

    def grid(self, *args, **kwargs):
        self.grid_calls.append((args, kwargs))

    def grid_remove(self):
        self.grid_removed += 1


class _FakeTreePintar:
    def __init__(self):
        self.rows = []

    def insert(self, parent, index, values=None, tags=None):
        self.rows.append((values, tags))

    def get_children(self):
        return ()

    def delete(self, item):
        pass

    def heading(self, col, **kwargs):
        pass

    def column(self, col, **kwargs):
        pass

    def grid(self, *args, **kwargs):
        pass

    def configure(self, **kwargs):
        pass

    def yview(self, *args):
        pass

    def xview(self, *args):
        pass


def test_pintar_abierta_ambar_y_rojo_y_cerrada_sin_tag():
    from src.ui.permanencia_view import tag_por_dias
    ahora = datetime.now()
    view = _vista_permanencia_sin_tk()
    filas = [
        {
            "sku": "A", "descripcion": "d", "ingreso": "2026-10-24T10:00:00",
            "salida": None, "texto": "8d", "estado": "En inspección",
            "duracion": timedelta(days=8),
        },
        {
            "sku": "B", "descripcion": "d", "ingreso": "2026-10-24T10:00:00",
            "salida": None, "texto": "15d", "estado": "En inspección",
            "duracion": timedelta(days=15),
        },
        {
            "sku": "C", "descripcion": "d", "ingreso": "2026-10-24T10:00:00",
            "salida": "2026-10-24T12:00:00", "texto": "2h", "estado": "Retornado",
            "duracion": timedelta(hours=2),
        },
        {
            "sku": "D", "descripcion": "d", "ingreso": "2026-10-24T10:00:00",
            "salida": None, "texto": "—", "estado": "En inspección",
            "duracion": None,
        },
    ]
    view._pintar(filas)
    valores = [r[0] for r in view.tree.rows]
    tags = [r[1] for r in view.tree.rows]
    assert valores[0][:5] == ("A", "d", "24/10 10:00", "—", "8d")
    assert tags[0] == ("permanencia_ambar",)
    assert valores[1][:5] == ("B", "d", "24/10 10:00", "—", "15d")
    assert tags[1] == ("permanencia_rojo",)
    # Cerrada: sin tag aunque tenga duracion.
    assert tags[2] == ()
    # Sin duracion: sin tag.
    assert tags[3] == ()


# ── guarda duracion None y duracion negativa ─────────────────────────

def test_duracion_none_no_excepcion(tmp_path, monkeypatch):
    """duracion=None => se salta sin excepción (guarda duracion is None)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()

    def _fake_permanencias(db, ahora=None):
        return [
            {"sku": "SKU1", "descripcion": "d", "estado": "En inspección", "duracion": None}
        ]

    monkeypatch.setattr("src.services.comparator.consultas.obtener_permanencias_121", _fake_permanencias)

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert alertas == []


def test_duracion_negativa_no_alerta(tmp_path):
    """ENVIO_VES_121 con timestamp futuro => duracion negativa => sin alerta."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    futuro = ahora + timedelta(days=2)
    _insertar_envio_121(db, "SKU1", futuro)

    alertas = evaluar_permanencia_121(db, Settings(_env_file=None), {}, ahora=ahora)
    assert alertas == []


# ── settings: critico rechazado ──────────────────────────────────────

def test_settings_critico_menor_1_rechazado():
    try:
        Settings(_env_file=None, umbral_permanencia_121_dias_critico=0)
    except ValidationError:
        return
    raise AssertionError("esperaba ValidationError por critico < 1")


# ── regresión: señales existentes intactas ───────────────────────────

def test_permanencia_regresion_senales_existentes(tmp_path):
    """ejecutar_check no emite PERMANENCIA_121_EXCEDIDA; Q-042/ingresos intactos."""
    from src.services.comparator import ejecutar_check

    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    baseline_items = [
        _item("SKU1", "121", 200, 0),
        _item("SKU1", "VES", 50, 0),
    ]
    db.guardar_baseline(baseline_items, ahora)
    prev = {
        (i.sku, i.almacen): {"stock": i.stock, "predespacho": i.predespacho, "disponible": i.disponible}
        for i in baseline_items
    }
    stock_actual = {
        ("SKU1", "121"): {"stock": 1100, "disponible": 100, "predespacho": 0, "descripcion": "ITEM"},
        ("SKU1", "VES"): {"stock": 1150, "disponible": 150, "predespacho": 0, "descripcion": "ITEM"},
    }
    settings = Settings(_env_file=None, dedupe_ventana_segundos=0)
    alertas = ejecutar_check(db, stock_actual, prev, settings)
    tipos = {a.alert_type for a in alertas}
    assert "TRANSFERENCIA_INSPECCION_VES" in tipos
    assert "PERMANENCIA_121_EXCEDIDA" not in tipos


# ── ETIQUETAS_TIPO ───────────────────────────────────────────────────

def test_etiquetas_tipo_incluye_permanencia_121():
    import src.ui.orden_tabla as ot

    assert ot.ETIQUETAS_TIPO["PERMANENCIA_121_EXCEDIDA"] == "PERMANENCIA 121"
    etiqueta = ot.etiqueta_tipo("PERMANENCIA_121_EXCEDIDA")
    assert etiqueta == "PERMANENCIA 121"
    assert len(etiqueta) <= ot._LARGO_ETIQUETA_TIPO
