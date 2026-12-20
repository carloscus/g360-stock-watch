"""Tests de src.services.consultas: movimientos y existencias sobre temp DB."""
from __future__ import annotations

from datetime import datetime, timedelta

from src.database import Database
from src.models import StockItem
from src.services import consultas


def _crear_db_tmp(tmp_path) -> Database:
    db = Database(str(tmp_path / "stock_watch_test.db"))
    db.inicializar()
    return db


def _item(sku, almacen, stock, predespacho=0, descripcion="ITEM", disponible=None) -> StockItem:
    return StockItem(
        sku=sku,
        almacen=almacen,
        stock=stock,
        predespacho=predespacho,
        disponible=stock if disponible is None else disponible,
        descripcion=descripcion,
        um="UND",
    )


def _insertar_alerta(db, alert_type, sku, timestamp, origen="121", destino="VES", predespacho=0, stock_actual=0):
    from src.models import Alert

    a = Alert(
        timestamp=timestamp,
        alert_type=alert_type,
        sku=sku,
        descripcion=f"desc {sku}",
        almacen_origen=origen,
        almacen_destino=destino,
        delta_stock_origen=50,
        delta_stock_destino=50,
        predespacho_valor=predespacho,
        stock_actual=stock_actual,
        umbral_usado=30.0,
    )
    db.insertar_alerta(a)


def test_movimientos_24h_solo_reciente(tmp_path):
    """Movimientos 24h: solo incluye la transferencia reciente."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    reciente = ahora - timedelta(hours=1)
    vieja = ahora - timedelta(hours=48)

    _insertar_alerta(db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", reciente)
    _insertar_alerta(db, "TRANSFERENCIA_APT_VES", "SKU2", vieja)

    movs = consultas.obtener_movimientos(db, periodo="24h", limit=2000)
    skus = {m["sku"] for m in movs}
    assert "SKU1" in skus
    assert "SKU2" not in skus


def test_movimientos_todo_incluye_vieja(tmp_path):
    """Movimientos 'todo': incluye reciente y vieja."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    reciente = ahora - timedelta(hours=1)
    vieja = ahora - timedelta(days=2)

    _insertar_alerta(db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", reciente)
    _insertar_alerta(db, "TRANSFERENCIA_APT_VES", "SKU2", vieja)

    movs = consultas.obtener_movimientos(db, periodo="todo", limit=2000)
    skus = {m["sku"] for m in movs}
    assert "SKU1" in skus
    assert "SKU2" in skus


def test_existencias_filtra_almacen_y_busqueda_case_insensitive(tmp_path):
    """Existencias filtra por almacén y busca por SKU/descripción case-insensitive."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_snapshot(
        ahora,
        [
            _item("SKU1", "VES", 100, 0, "Producto Uno"),
            _item("sku2", "VES", 50, 0, "Producto Dos"),
            _item("SKU3", "121", 200, 0, "Producto Tres"),
        ],
    )

    ts, filas = consultas.obtener_existencias(db, almacen="VES", limit=500)
    assert ts == ahora.isoformat()
    skus = {f["sku"] for f in filas}
    assert skus == {"SKU1", "sku2"}

    # Búsqueda case-insensitive por SKU
    _, filas_sku = consultas.obtener_existencias(db, almacen="VES", busqueda="sku2", limit=500)
    assert len(filas_sku) == 1
    assert filas_sku[0]["sku"] == "sku2"

    # Búsqueda case-insensitive por descripción
    _, filas_desc = consultas.obtener_existencias(db, almacen="VES", busqueda="UNO", limit=500)
    assert len(filas_desc) == 1
    assert filas_desc[0]["sku"] == "SKU1"

    # No coincide almacen 121
    _, filas_121 = consultas.obtener_existencias(db, almacen="121", limit=500)
    assert len(filas_121) == 1
    assert filas_121[0]["sku"] == "SKU3"


def test_existencias_incluir_referencia_ves_sku_en_ves_y_121(tmp_path):
    """Cuando incluir_referencia_ves=True, se agrega disponible_ves y predespacho_ves."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    # SKU X está en ambos almacenes: 121 (disponible 40) y VES (disponible 500, predespacho 300)
    # SKU Y está solo en 121 (sin VES)
    db.guardar_snapshot(
        ahora,
        [
            _item("SKU_X", "121", 40, 0, "Producto X"),
            _item("SKU_X", "VES", 500, 300, "Producto X"),
            _item("SKU_Y", "121", 25, 0, "Producto Y"),
        ],
    )

    ts, filas = consultas.obtener_existencias(db, almacen="121", incluir_referencia_ves=True)
    assert ts == ahora.isoformat()
    # Ordenar por SKU para verificar
    filas.sort(key=lambda f: f["sku"])
    assert len(filas) == 2

    # SKU_X: tiene referencia VES
    assert filas[0]["sku"] == "SKU_X"
    assert filas[0]["disponible_ves"] == 500
    assert filas[0]["predespacho_ves"] == 300

    # SKU_Y: no existe en VES -> None (la UI muestra "—", no se inventa 0)
    assert filas[1]["sku"] == "SKU_Y"
    assert filas[1]["disponible_ves"] is None
    assert filas[1]["predespacho_ves"] is None


def test_existencias_incluir_referencia_ves_default_false_sin_nuevas_claves(tmp_path):
    """Con default incluir_referencia_ves=False, no aparecen claves nuevas."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_snapshot(
        ahora,
        [
            _item("SKU_X", "121", 40, 0, "Producto X"),
            _item("SKU_X", "VES", 500, 300, "Producto X"),
        ],
    )

    ts, filas = consultas.obtener_existencias(db, almacen="121", incluir_referencia_ves=False)
    assert ts == ahora.isoformat()
    assert len(filas) == 1
    assert "disponible_ves" not in filas[0]
    assert "predespacho_ves" not in filas[0]


def test_existencias_incluir_referencia_ves_solo_ves_sin_121(tmp_path):
    """Si el SKU de 121 no está en VES, las referencias VES son None."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    db.guardar_snapshot(
        ahora,
        [
            _item("SKU_A", "121", 100, 10, "Producto A"),
            _item("SKU_B", "VES", 200, 50, "Producto B"),  # SKU distinto
        ],
    )

    ts, filas = consultas.obtener_existencias(db, almacen="121", incluir_referencia_ves=True)
    assert ts == ahora.isoformat()
    assert len(filas) == 1
    assert filas[0]["sku"] == "SKU_A"
    assert filas[0]["disponible_ves"] is None
    assert filas[0]["predespacho_ves"] is None


def test_timestamp_devuelto_es_el_ultimo(tmp_path):
    """El timestamp devuelto es el último (MAX) de los snapshots."""
    db = _crear_db_tmp(tmp_path)
    t1 = datetime.now() - timedelta(days=1)
    t2 = datetime.now()

    db.guardar_snapshot(t1, [_item("SKU1", "VES", 10, 0, "A")])
    db.guardar_snapshot(t2, [_item("SKU1", "VES", 20, 0, "B")])

    ts, filas = consultas.obtener_existencias(db, almacen="VES", limit=500)
    assert ts == t2.isoformat()
    assert filas[0]["stock"] == 20


# ── formatear_duracion ──────────────────────────────────────────────────

def test_formatear_duracion_none_devuelve_guion():
    assert consultas.formatear_duracion(None) == "—"


def test_formatear_duracion_menos_de_una_hora():
    from datetime import timedelta

    assert consultas.formatear_duracion(timedelta(minutes=45)) == "45m"


def test_formatear_duracion_horas_y_minutos():
    from datetime import timedelta

    assert consultas.formatear_duracion(timedelta(hours=2, minutes=30)) == "2h 30m"


def test_formatear_duracion_dias_y_horas():
    from datetime import timedelta

    assert consultas.formatear_duracion(timedelta(days=1, hours=4)) == "1d 4h"


# ── obtener_permanencias_121 ────────────────────────────────────────────

def _insertar_alerta_con_ts(db, alert_type, sku, timestamp, origen="", destino="", descripcion="desc"):
    from src.models import Alert

    a = Alert(
        timestamp=timestamp,
        alert_type=alert_type,
        sku=sku,
        descripcion=descripcion,
        almacen_origen=origen,
        almacen_destino=destino,
        delta_stock_origen=50,
        delta_stock_destino=50,
        predespacho_valor=0,
        stock_actual=0,
        umbral_usado=30.0,
    )
    db.insertar_alerta(a)


def test_permanencia_abierta_estado_en_inspeccion(tmp_path):
    """ENVIO_VES_121 sin salida => estado 'En inspección', duración ahora-ingreso."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(hours=3, minutes=20)

    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU1", ingreso, origen="VES", destino="121")

    perms = consultas.obtener_permanencias_121(db, ahora=ahora, limit=2000)
    assert len(perms) == 1
    assert perms[0]["sku"] == "SKU1"
    assert perms[0]["estado"] == "En inspección"
    assert perms[0]["salida"] is None
    assert perms[0]["duracion"] is not None
    assert perms[0]["texto"] == "3h 20m"
    assert perms[0]["ingreso"] == ingreso.isoformat()


def test_permanencia_cerrada_estado_retornado(tmp_path):
    """ENVIO_VES_121 + TRANSFERENCIA_INSPECCION_VES => 'Retornado' con duración."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(hours=5)
    salida = ahora - timedelta(hours=2)

    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU1", ingreso, origen="VES", destino="121")
    _insertar_alerta_con_ts(
        db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", salida, origen="121", destino="VES"
    )

    perms = consultas.obtener_permanencias_121(db, ahora=ahora, limit=2000)
    assert len(perms) == 1
    assert perms[0]["estado"] == "Retornado"
    assert perms[0]["salida"] == salida.isoformat()
    assert perms[0]["texto"] == "3h 0m"


def test_permanencia_dos_ingresos_antes_de_salida_usa_el_primero(tmp_path):
    """Dos ENVIO_VES_121 antes de salida => se conserva el PRIMER ingreso."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso1 = ahora - timedelta(hours=10)
    ingreso2 = ahora - timedelta(hours=8)
    salida = ahora - timedelta(hours=2)

    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU1", ingreso1, origen="VES", destino="121")
    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU1", ingreso2, origen="VES", destino="121")
    _insertar_alerta_con_ts(
        db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", salida, origen="121", destino="VES"
    )

    perms = consultas.obtener_permanencias_121(db, ahora=ahora, limit=2000)
    assert len(perms) == 1
    assert perms[0]["ingreso"] == ingreso1.isoformat()  # primer ingreso
    assert perms[0]["salida"] == salida.isoformat()
    assert perms[0]["texto"] == "8h 0m"


def test_permanencia_salida_sin_ingreso_descartada(tmp_path):
    """TRANSFERENCIA_INSPECCION_VES sin ciclo abierto => descartada."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    salida = ahora - timedelta(hours=2)

    _insertar_alerta_con_ts(
        db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", salida, origen="121", destino="VES"
    )

    perms = consultas.obtener_permanencias_121(db, ahora=ahora, limit=2000)
    assert perms == []


def test_permanencia_reingreso_tras_cierre_nuevo_ciclo(tmp_path):
    """Cierre + nuevo ENVIO_VES_121 => segundo ciclo abierto."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso1 = ahora - timedelta(hours=10)
    salida1 = ahora - timedelta(hours=8)
    ingreso2 = ahora - timedelta(hours=3)

    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU1", ingreso1, origen="VES", destino="121")
    _insertar_alerta_con_ts(
        db, "TRANSFERENCIA_INSPECCION_VES", "SKU1", salida1, origen="121", destino="VES"
    )
    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU1", ingreso2, origen="VES", destino="121")

    perms = consultas.obtener_permanencias_121(db, ahora=ahora, limit=2000)
    assert len(perms) == 2
    # Orden: ingreso descendente => ingreso2 (más reciente) primero.
    assert perms[0]["ingreso"] == ingreso2.isoformat()
    assert perms[0]["estado"] == "En inspección"
    assert perms[1]["ingreso"] == ingreso1.isoformat()
    assert perms[1]["estado"] == "Retornado"
    assert perms[1]["salida"] == salida1.isoformat()


def test_permanencia_timestamps_iguales_se_ordenan_por_id(tmp_path):
    """Mismo timestamp: orden por id (inserción)."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ts = ahora - timedelta(hours=5)

    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU1", ts, origen="VES", destino="121")
    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU2", ts, origen="VES", destino="121")

    perms = consultas.obtener_permanencias_121(db, ahora=ahora, limit=2000)
    skus = [p["sku"] for p in perms]
    assert skus == ["SKU1", "SKU2"]  # SKU1 insertado antes (id menor... orden desc por ingreso, igual -> id)


def test_permanencia_timestamp_invalido_se_ignora(tmp_path):
    """Evento con timestamp inválido => se ignora, no lanza."""
    db = _crear_db_tmp(tmp_path)
    ahora = datetime.now()
    ingreso = ahora - timedelta(hours=3)

    _insertar_alerta_con_ts(db, "ENVIO_VES_121", "SKU2", ingreso, origen="VES", destino="121")

    # Inserto directamente en SQL una fila con timestamp inválido (bypasseando Alert).
    with db.transaccion():
        db._conn.execute(
            """
            INSERT INTO alerts
            (timestamp, alert_type, sku, descripcion, almacen_origen, almacen_destino,
             delta_stock_origen, delta_stock_destino, predespacho_valor, stock_actual,
             umbral_usado, leida)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            ("NO-ES-ISO", "ENVIO_VES_121", "SKU1", "desc invalida", "VES", "121", 50, 50, 0, 0, 0.0),
        )

    # No debe lanzar.
    perms = consultas.obtener_permanencias_121(db, ahora=ahora, limit=2000)
    assert len(perms) == 1
    assert perms[0]["sku"] == "SKU2"

