"""Tests Q-SIM2: fixes MEDIA de la simulación funcional (M2-M5).

- M2: la etiqueta de periodo refleja SIEMPRE el filtro efectivo por vista.
- M3: XLS vacío conserva el último snapshot bueno + aviso ruidoso visible.
- M4: fallo de autostart tras guardar => mensaje de estado parcial honesto
  y cierre del diálogo.
- M5: DISPONIBLE negativo -> 0 + warning ruidoso (parser y fusión), y el
  déficit ahora dispara QUIEBRE en el comparator.

Offline y sin Tk real: helpers puros + fakes que registran llamadas.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import src.ui.config_dialog as cd
import src.ui.mini_panel as mp
import src.ui.movimientos_view as mv
import src.ui.orden_tabla as ot
import src.ui.permanencia_view as pv
from src.config import Settings
from src.database import Database
from src.models import Alert, StockItem
from src.scheduler import Scheduler
from src.services import consultas, parsers
from src.services.comparator import detectar
from src.services.erp_client import _fusionar


# ── helpers comunes ────────────────────────────────────────────────────

def _crear_db(tmp_path) -> Database:
    db = Database(str(tmp_path / "q_sim2_test.db"))
    db.inicializar()
    return db


class _RecLabel:
    """Label falso que registra configure/grid/grid_remove."""

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs
        self.configured = []
        self.grid_calls = 0
        self.grid_removed = 0

    def configure(self, **kwargs):
        self.configured.append(kwargs)

    def grid(self, *args, **kwargs):
        self.grid_calls += 1

    def grid_remove(self):
        self.grid_removed += 1


class _FakeTree:
    """Treeview falso: registra filas y headings."""

    def __init__(self, *args, **kwargs):
        self.headings = {}
        self.columns = {}
        self.rows = []

    def heading(self, col, **kwargs):
        self.headings[col] = kwargs

    def column(self, col, **kwargs):
        self.columns[col] = kwargs

    def grid(self, *args, **kwargs):
        pass

    def configure(self, **kwargs):
        pass

    def get_children(self):
        return ()

    def delete(self, item):
        pass

    def insert(self, parent, index, values=None):
        self.rows.append(values)


class _FakeFrameAlertas:
    def winfo_children(self):
        return []


# ── M2: etiqueta de periodo ↔ filtro efectivo ──────────────────────────

def _db_con_movimientos(tmp_path) -> Database:
    db = _crear_db(tmp_path)
    ahora = datetime.now()
    for sku, hace in (
        ("M1", timedelta(hours=2)),
        ("M2", timedelta(days=3)),
        ("M3", timedelta(days=30)),
    ):
        db.insertar_alerta(
            Alert(
                timestamp=ahora - hace,
                alert_type="TRANSFERENCIA_INSPECCION_VES",
                sku=sku,
                descripcion=sku,
                almacen_origen="121",
                almacen_destino="VES",
                delta_stock_origen=50,
                delta_stock_destino=50,
                predespacho_valor=0,
                stock_actual=100,
                umbral_usado=30.0,
            )
        )
    return db


def _vista_movimientos_sin_tk(periodo: str):
    view = mv.MovimientosView.__new__(mv.MovimientosView)
    view.db = SimpleNamespace()
    view.combo_periodo = SimpleNamespace(get=lambda: periodo)
    view.lbl_periodo = _RecLabel()
    view.lbl_vacio = _RecLabel()
    view.tree = _FakeTree()
    view._columnas = (
        "hora", "sku", "descripcion", "origen_destino",
        "delta_o", "delta_d", "ratio", "predespacho",
    )
    view._encabezados = mv.ENCABEZADOS_MOVIMIENTOS
    view._anchos = mv.ANCHOS_MOVIMIENTOS
    view._orden_col = None
    view._orden_asc = True
    view._filas = []
    return view


def _vista_permanencia_sin_tk(periodo: str):
    view = pv.PermanenciaView.__new__(pv.PermanenciaView)
    view.db = SimpleNamespace()
    view.combo_periodo = SimpleNamespace(get=lambda: periodo)
    view.lbl_periodo = _RecLabel()
    view._columnas = ("sku", "descripcion", "ingreso", "salida", "duracion", "estado")
    view._encabezados = {
        "sku": "SKU", "descripcion": "Descripción", "ingreso": "Ingreso",
        "salida": "Salida", "duracion": "Duración", "estado": "Estado",
    }
    view._orden_col = None
    view._orden_asc = True
    view.tree = _FakeTree()
    view.lbl_vacio = _RecLabel()
    return view


def test_m2_etiqueta_periodo_desconocido_refleja_fallback_24h():
    """Desconocido cae a 24h en movimientos: la etiqueta no puede decir 'Todo'."""
    assert ot.etiqueta_periodo("24h") == "Últimas 24 horas"
    assert ot.etiqueta_periodo("7d") == "Últimos 7 días"
    assert ot.etiqueta_periodo("todo") == "Todo"
    assert ot.etiqueta_periodo("desconocido") == "Últimas 24 horas"


def test_m2_movimientos_desconocido_filtra_24h_y_etiqueta_coincide(tmp_path):
    db = _db_con_movimientos(tmp_path)
    filas_desc = consultas.obtener_movimientos(db, periodo="desconocido")
    filas_24 = consultas.obtener_movimientos(db, periodo="24h")

    assert [f["sku"] for f in filas_desc] == [f["sku"] for f in filas_24]
    assert {f["sku"] for f in filas_desc} == {"M1"}  # M2/M3 quedan fuera
    efectivo = consultas.resolver_periodo(
        "desconocido", consultas.PERIODO_DEFECTO_MOVIMIENTOS
    )
    assert efectivo == "24h"
    assert ot.etiqueta_periodo(efectivo) == "Últimas 24 horas"


def test_m2_movimientos_view_etiqueta_y_consulta_coinciden_para_desconocido(
    monkeypatch,
):
    llamadas = []
    monkeypatch.setattr(
        mv.consultas,
        "obtener_movimientos",
        lambda db, periodo=None, limit=None: llamadas.append((periodo, limit)) or [],
    )
    view = _vista_movimientos_sin_tk("desconocido")

    view._cargar()

    assert llamadas == [("24h", 2000)]
    assert view.lbl_periodo.configured[-1]["text"] == "Últimas 24 horas"
    assert view.lbl_vacio.configured[-1]["text"] == (
        "Sin movimientos en el periodo (24h)."
    )


def test_m2_permanencia_view_desconocido_filtra_todo_y_etiqueta_todo(monkeypatch):
    """Permanencia tiene su propio fallback (todo): la etiqueta debe decirlo."""
    llamadas = []
    monkeypatch.setattr(
        pv.consultas,
        "obtener_permanencias_121",
        lambda db, *a, **k: llamadas.append(True) or [],
    )
    view = _vista_permanencia_sin_tk("desconocido")

    view._cargar()

    assert llamadas == [True]
    assert view.lbl_periodo.configured[-1]["text"] == "Todo"
    assert view.lbl_vacio.configured[-1]["text"] == (
        "Sin permanencias en el periodo (todo)."
    )


def test_m2_desde_de_periodo_helper_unico():
    """Helper único del corte temporal usado por consultas y permanencia."""
    ahora = datetime(2026, 12, 20, 15, 0)
    assert consultas.desde_de_periodo("24h", ahora) == ahora - timedelta(hours=24)
    assert consultas.desde_de_periodo("7d", ahora) == ahora - timedelta(days=7)
    assert consultas.desde_de_periodo("todo", ahora) is None
    # Desconocido cae al default indicado (movimientos 24h / permanencias todo).
    assert consultas.desde_de_periodo("x", ahora) == ahora - timedelta(hours=24)
    assert consultas.desde_de_periodo(
        "x", ahora, consultas.PERIODO_DEFECTO_PERMANENCIAS
    ) is None


# ── M3: XLS vacío conserva + aviso ruidoso ─────────────────────────────

def _erp_dict(d121: int, dves: int) -> dict:
    return {
        "121": {
            "SKU1": {
                "stock": 500, "predespacho": 0, "disponible": d121,
                "descripcion": "SKU1 desc",
            }
        },
        "VES": {
            "SKU1": {
                "stock": 500, "predespacho": 0, "disponible": dves,
                "descripcion": "SKU1 VES desc",
            }
        },
    }


def _scheduler_tmp(tmp_path, monkeypatch, erp_ref):
    db = _crear_db(tmp_path)
    monkeypatch.setattr(
        "src.scheduler.ERPClient.descargar_ambas", lambda self: erp_ref[0]
    )
    monkeypatch.setattr(
        "src.scheduler.notificar_lote",
        lambda alertas, settings: {"total": len(alertas), "toasts": 0, "resumen": False},
    )
    settings = Settings(
        _env_file=None,
        check_interval_seconds=600,
        dedupe_ventana_segundos=0,
        retencion_dias=0,
    )
    sched = Scheduler(settings, db)
    eventos = []
    sched.on_check_callback = lambda alertas, sembrado, resumen: eventos.append(
        (alertas, sembrado, dict(resumen))
    )
    return sched, db, eventos


def test_m3_xls_vacio_conserva_snapshot_y_avisa(tmp_path, monkeypatch, caplog):
    erp = [_erp_dict(200, 100)]
    sched, db, eventos = _scheduler_tmp(tmp_path, monkeypatch, erp)
    sched._check()  # siembra
    ts_antes = db.obtener_ultimo_timestamp()
    snap_antes = db.obtener_ultimo_snapshot()
    base_antes = db.cargar_baselines()
    assert ts_antes is not None

    erp[0] = {}  # XLS vacío
    with caplog.at_level("WARNING", logger="src.scheduler"):
        sched._check()

    assert sched.sin_datos_desde is not None
    primero = sched.sin_datos_desde
    assert db.obtener_ultimo_timestamp() == ts_antes
    assert db.obtener_ultimo_snapshot() == snap_antes
    assert db.cargar_baselines() == base_antes
    assert any(
        "XLS vacío" in r.getMessage() for r in caplog.records
    )
    assert eventos[-1][0] == []
    assert eventos[-1][1] is False
    assert "sin_datos_desde" in eventos[-1][2]

    # Segundo ciclo vacío: se conserva el PRIMER timestamp del aviso.
    sched._check()
    assert sched.sin_datos_desde == primero


def test_m3_xls_vacio_en_arranque_no_siembra_ni_persiste(tmp_path, monkeypatch):
    erp = [{}]
    sched, db, eventos = _scheduler_tmp(tmp_path, monkeypatch, erp)

    sched._check()

    assert sched.sin_datos_desde is not None
    assert db.obtener_ultimo_timestamp() is None
    assert db.obtener_ultimo_snapshot() == []
    assert db.cargar_baselines() == {}
    assert len(eventos) == 1
    assert eventos[0][0] == []
    assert eventos[0][1] is False
    assert "sin_datos_desde" in eventos[0][2]

    # Cuando vuelven los datos: siembra normal (no quedó nada a medias).
    erp[0] = _erp_dict(200, 100)
    sched._check()
    assert sched.sin_datos_desde is None
    assert eventos[-1][1] is True
    assert db.obtener_ultimo_timestamp() is not None


def test_m3_datos_vuelven_limpia_estado_y_compara_contra_ultimo_bueno(
    tmp_path, monkeypatch
):
    erp = [_erp_dict(200, 100)]
    sched, db, eventos = _scheduler_tmp(tmp_path, monkeypatch, erp)
    sched._check()  # siembra: 121=200, VES=100

    erp[0] = {}
    sched._check()  # vacío: conserva
    assert sched.sin_datos_desde is not None

    erp[0] = _erp_dict(100, 200)  # movimiento neto real durante el hueco
    sched._check()

    assert sched.sin_datos_desde is None
    alertas, sembrado, _resumen = eventos[-1]
    assert sembrado is False
    assert [a.alert_type for a in alertas] == ["TRANSFERENCIA_INSPECCION_VES"]
    snap = {f["almacen"]: f["disponible"] for f in db.obtener_ultimo_snapshot()}
    assert snap == {"121": 100, "VES": 200}


def test_m3_reset_baseline_y_luego_xls_vacio_no_re_siembra_hasta_datos(
    tmp_path, monkeypatch
):
    erp = [_erp_dict(200, 100)]
    sched, db, eventos = _scheduler_tmp(tmp_path, monkeypatch, erp)
    sched._check()  # siembra inicial
    ts_inicial = db.obtener_ultimo_timestamp()

    sched.solicitar_reset_baseline()  # borra baseline; re-siembra pendiente
    erp[0] = {}
    sched._check()  # XLS vacío: conserva snapshot, NO re-siembra

    assert sched.sin_datos_desde is not None
    assert db.cargar_baselines() == {}
    assert db.obtener_ultimo_timestamp() == ts_inicial
    snap_viejo = {f["almacen"]: f["disponible"] for f in db.obtener_ultimo_snapshot()}
    assert snap_viejo == {"121": 200, "VES": 100}

    # Vuelven datos: se ejecuta la siembra pendiente, baseline nuevo, 0 alertas.
    erp[0] = _erp_dict(100, 200)
    sched._check()

    assert sched.sin_datos_desde is None
    alertas, sembrado, _resumen = eventos[-1]
    assert sembrado is True
    assert alertas == []
    base_nueva = db.cargar_baselines()
    assert base_nueva[("SKU1", "121")]["disponible"] == 100
    assert base_nueva[("SKU1", "VES")]["disponible"] == 200
    assert db.obtener_ultimo_timestamp() != ts_inicial
    assert db.obtener_alertas(limit=50) == []


def test_m3_texto_sin_datos_formato_coherente():
    ahora = datetime(2026, 12, 20, 15, 0)
    assert (
        ot.texto_sin_datos(datetime(2026, 12, 20, 9, 3), ahora=ahora)
        == "Sin datos desde 09:03"
    )
    assert (
        ot.texto_sin_datos("2026-12-19T09:03:00", ahora=ahora)
        == "Sin datos desde 19/12 09:03"
    )
    assert ot.texto_sin_datos(None, ahora=ahora) == ""
    assert ot.texto_sin_datos("", ahora=ahora) == ""
    assert ot.texto_sin_datos("basura", ahora=ahora) == ""


def test_m3_mini_panel_aviso_sin_datos_y_se_oculta_al_volver():
    ahora = datetime(2026, 12, 20, 15, 0)
    sched = SimpleNamespace(sin_datos_desde=datetime(2026, 12, 20, 9, 3))
    assert mp._texto_sin_datos_scheduler(sched, ahora=ahora) == (
        "Sin datos desde 09:03"
    )
    assert mp._texto_sin_datos_scheduler(
        SimpleNamespace(sin_datos_desde=None), ahora=ahora
    ) == ""
    assert mp._texto_sin_datos_scheduler(None, ahora=ahora) == ""

    panel = mp.MiniPanel.__new__(mp.MiniPanel)
    panel.winfo_exists = lambda: True
    panel.tray = SimpleNamespace(scheduler=sched)
    panel.db = SimpleNamespace(
        contar_alertas_no_leidas=lambda: 0,
        obtener_ultimo_timestamp=lambda: None,
        obtener_alertas=lambda limit=None: [],
    )
    panel.lbl_estado = _RecLabel()
    panel.lbl_no_leidas = _RecLabel()
    panel.lbl_ultima = _RecLabel()
    panel.lbl_sin_datos = _RecLabel()
    panel.frame_alertas = _FakeFrameAlertas()
    panel._refrescar_lista_alertas = lambda: None

    panel.refrescar(ahora=ahora)
    texto = panel.lbl_sin_datos.configured[-1]["text"]
    assert texto == "Sin datos desde 09:03"
    assert panel.lbl_sin_datos.grid_calls >= 1

    panel.tray = SimpleNamespace(scheduler=SimpleNamespace(sin_datos_desde=None))
    panel.refrescar(ahora=ahora)
    assert panel.lbl_sin_datos.grid_removed >= 1


# ── M4: _guardar con fallo de autostart => estado parcial honesto ──────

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


def _dialogo_fake(overrides: dict[str, str] | None = None):
    d = cd.ConfigDialog.__new__(cd.ConfigDialog)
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
    d._var_autostart = _FakeVar(True)
    return d


def _preparar_guardar(monkeypatch, dialog):
    errores, infos, escritos, destroyed = [], [], [], []
    fake_mb = SimpleNamespace(
        showerror=lambda titulo, mensaje: errores.append((titulo, mensaje)),
        showinfo=lambda titulo, mensaje: infos.append((titulo, mensaje)),
    )
    monkeypatch.setattr(cd, "messagebox", fake_mb)
    dialog._escribir_env = lambda valores: escritos.append(valores)
    dialog.destroy = lambda: destroyed.append(True)
    return errores, infos, escritos, destroyed


def test_m4_guardar_autostart_falla_informa_parcial_y_cierra(monkeypatch):
    dialog = _dialogo_fake()
    errores, infos, escritos, destroyed = _preparar_guardar(monkeypatch, dialog)

    def _falla(_valor):
        raise RuntimeError("registro HKCU bloqueado")

    monkeypatch.setattr(cd.autostart, "sincronizar", _falla)

    dialog._guardar()

    assert len(escritos) == 1  # .env quedó guardado (no hay rollback)
    assert dialog.settings.max_toasts_por_ciclo == 1  # y aplicado en memoria
    assert errores == [
        (
            "Guardado parcial",
            "Configuración guardada, pero el inicio automático NO se aplicó: "
            "registro HKCU bloqueado",
        )
    ]
    assert infos == []
    assert destroyed == [True]  # cierre honesto del diálogo


def test_m4_guardar_autostart_retorna_false_con_casilla_activa_informa_parcial(
    monkeypatch,
):
    """Store real captura OSError y devuelve False: discrepancia = fallo parcial."""
    dialog = _dialogo_fake()
    dialog._var_autostart = _FakeVar(True)
    errores, infos, escritos, destroyed = _preparar_guardar(monkeypatch, dialog)
    monkeypatch.setattr(cd.autostart, "sincronizar", lambda _valor: False)

    dialog._guardar()

    assert len(escritos) == 1
    assert infos == []
    assert len(errores) == 1
    titulo, mensaje = errores[0]
    assert titulo == "Guardado parcial"
    assert mensaje.startswith(
        "Configuración guardada, pero el inicio automático NO se aplicó: "
    )
    assert "quedó desactivado" in mensaje
    assert destroyed == [True]


def test_m4_guardar_autostart_retorna_true_con_casilla_inactiva_informa_parcial(
    monkeypatch,
):
    """La discrepancia en el otro sentido (no se pudo borrar) también avisa."""
    dialog = _dialogo_fake()
    dialog._var_autostart = _FakeVar(False)
    errores, infos, escritos, destroyed = _preparar_guardar(monkeypatch, dialog)
    monkeypatch.setattr(cd.autostart, "sincronizar", lambda _valor: True)

    dialog._guardar()

    assert len(escritos) == 1
    assert infos == []
    assert errores[0][0] == "Guardado parcial"
    assert "quedó activado" in errores[0][1]
    assert destroyed == [True]


def test_m4_guardar_autostart_ok_muestra_info_y_cierra(monkeypatch):
    dialog = _dialogo_fake()
    errores, infos, escritos, destroyed = _preparar_guardar(monkeypatch, dialog)
    monkeypatch.setattr(cd.autostart, "sincronizar", lambda _valor: True)

    dialog._guardar()

    assert len(escritos) == 1
    assert errores == []
    assert infos == [
        (
            "Guardado",
            "Configuración guardada en .env. Se aplica en el próximo chequeo.\n"
            "Inicio con Windows: activado.",
        )
    ]
    assert destroyed == [True]


# ── M5: DISPONIBLE negativo => 0 + warning ─────────────────────────────

def _fila(ancho=20):
    return [""] * ancho


def _cabecera():
    cab = _fila()
    cab[2] = "ARTICULO"
    cab[9] = "ALMACEN"
    cab[12] = "UM"
    cab[13] = "STOCK"
    cab[16] = "PREDESPACHO"
    cab[18] = "DISPONIBLE"
    return cab


def _fila_dato(sku, almacen, stock, pred, disp):
    fila = _fila()
    fila[1] = sku
    fila[2] = f"desc {sku}"
    fila[9] = almacen
    fila[12] = "UND"
    fila[13] = str(stock)
    fila[16] = str(pred)
    fila[18] = str(disp)
    return fila


def _reporte(filas_datos):
    return [_fila() for _ in range(9)] + [_cabecera()] + filas_datos


def _parsear(monkeypatch, filas):
    monkeypatch.setattr(parsers, "leer_xls", lambda ruta: filas)
    return parsers.parsear_stock_desde_xls("sintetico.xls")


def test_m5_parser_disponible_negativo_clamp_cero_con_warning(monkeypatch, caplog):
    filas = _reporte([
        _fila_dato("70006", "VES", 10, 0, -10),
        _fila_dato("70007", "VES", 10, 0, 3),
        _fila_dato("70007", "VES", 10, 0, -2),
    ])
    with caplog.at_level("WARNING", logger="src.services.parsers"):
        resultado = _parsear(monkeypatch, filas)

    assert resultado["VES"]["70006"]["disponible"] == 0
    assert resultado["VES"]["70007"]["disponible"] == 3  # 3 + clamp(-2)
    assert any(
        "DISPONIBLE negativo" in r.getMessage() and "70006" in r.getMessage()
        for r in caplog.records
    )


def test_m5_fusion_real_mas_real_negativos_clamp_cero_con_warning(caplog):
    a = {"VES": {"S1": {"stock": 10, "predespacho": 30, "disponible": -20, "descripcion": "D"}}}
    b = {"VES": {"S1": {"stock": 0, "predespacho": 10, "disponible": -5, "descripcion": "D"}}}
    with caplog.at_level("WARNING", logger="src.services.erp_client"):
        resultado = _fusionar(a, b)

    assert resultado["VES"]["S1"]["disponible"] == 0
    assert any(
        "DISPONIBLE negativo" in r.getMessage() for r in caplog.records
    )


def test_m5_fusion_negativo_se_trata_como_cero_no_resta():
    a = {"VES": {"S1": {"stock": 1, "predespacho": 0, "disponible": -20, "descripcion": "D"}}}
    b = {"VES": {"S1": {"stock": 1, "predespacho": 0, "disponible": 100, "descripcion": "D"}}}
    resultado = _fusionar(a, b)
    assert resultado["VES"]["S1"]["disponible"] == 100


def test_m5_fusion_fuente_unica_negativo_clamp_cero_con_warning(caplog):
    a = {"VES": {"S1": {"stock": 10, "predespacho": 0, "disponible": -7, "descripcion": "D"}}}
    with caplog.at_level("WARNING", logger="src.services.erp_client"):
        resultado = _fusionar(a, {})

    assert resultado["VES"]["S1"]["disponible"] == 0
    assert any(
        "DISPONIBLE negativo" in r.getMessage() for r in caplog.records
    )


def test_m5_deficit_con_disponible_negativo_dispara_quiebre(tmp_path, monkeypatch):
    """Beneficio colateral intencional: con clamp D=0 y P>0 => QUIEBRE."""
    filas = _reporte([_fila_dato("50001", "VES", 15, 5, -3)])
    parsed = _parsear(monkeypatch, filas)
    assert parsed["VES"]["50001"]["disponible"] == 0
    stock_actual = {
        (sku, almacen): datos
        for almacen, skus in parsed.items()
        for sku, datos in skus.items()
    }
    db = _crear_db(tmp_path)
    db.guardar_baseline(
        [StockItem(sku="50001", almacen="VES", stock=15, predespacho=5, disponible=10)],
        datetime.now(),
    )
    stock_previo = {
        ("50001", "VES"): {
            "stock": 15, "predespacho": 5, "disponible": 10, "descripcion": "Q"
        }
    }
    alertas = detectar(db, stock_actual, stock_previo)
    assert [a.alert_type for a in alertas] == ["PRED_DESPACHO_QUEBRE"]
