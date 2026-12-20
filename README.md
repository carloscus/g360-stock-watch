# g360-stock-watch

App desktop Python + customtkinter para monitoreo de stock CIPSA.

Descarga el reporte XLS de appweb cada 10 minutos, lo compara contra un
baseline y detecta:

- **Transferencias reales**: INSPECCION(121) → VES y APT(40) → VES, con
  **umbrales híbridos** (absoluto + porcentual) y correlación de ratio
  0.7–1.3 entre origen y destino.
- **Alertas predespacho**: stock alto en VES/INSPECCION/APT, y predespacho >
  stock (riesgo de quiebre).

Histórico completo en SQLite. **App de bandeja del sistema** (system tray)
con ventana de alertas a demanda, badge de no leídas y cierre ordenado.

## ¿Cómo está organizado el proyecto?

```
g360-stock-watch/
├── assets/
│   └── icon.ico              # Icono de bandeja (generado con scripts/gen_icon.py)
├── scripts/
│   └── gen_icon.py           # Genera assets/icon.ico con Pillow
├── src/
│   ├── __init__.py
│   ├── config.py             # Pydantic Settings (prefijo S1_, umbrales híbridos)
│   ├── models.py             # Dataclasses: StockItem, Snapshot, Alert, WatchPair
│   ├── database.py           # SQLite: snapshots, baselines, alerts (+ lock compartido)
│   ├── rutas.py              # Rutas absolutas del proyecto (resolución en tiempo de llamada)
│   ├── logs.py               # Configuración de logging
│   ├── instancia.py          # Garantía de instancia única (mutex / lockfile)
│   ├── autostart.py          # Autostart de Windows (HKCU Run, store inyectable)
│   ├── tray.py               # System tray + menú + badge + ciclo de vida + Mini panel
│   ├── services/
│   │   ├── __init__.py
│   │   ├── erp_client.py     # Descarga XLS + parseo (httpx, xlrd/openpyxl)
│   │   ├── notifier.py       # Toast Windows (nativo + plyer) + sonido + fallback
│   │   ├── toast_nativo.py   # Toast nativo de Windows (windows-toasts) + fallback a plyer
│   │   ├── comparator.py     # Detección de transferencias (umbrales híbridos) y predespacho
│   │   └── consultas.py      # Consultas de lectura: movimientos y existencias
│   └── ui/
│       ├── __init__.py
│       ├── main_window.py    # Ventana principal CTk (withdraw/deiconify, a demanda)
│       ├── menu_bar.py       # Archivo / Ver / Ayuda (integrada con tray)
│       ├── history_view.py   # Histórico modal con tabla filtrable
│       ├── movimientos_view.py  # Vista de transferencias significativas
│       ├── existencias_view.py  # Vista de existencias por almacén
│       ├── permanencia_view.py  # Vista de permanencia en almacén 121 (ciclos de inspección)
│       ├── config_dialog.py  # Diálogo de umbrales e intervalo, guarda .env
│       └── mini_panel.py     # Panel rápido compacto desde el tray (estado, alertas, accesos)
├── tests/
│   ├── __init__.py
│   ├── test_comparator.py
│   ├── test_database.py
│   ├── test_erp_client.py
│   ├── test_parsers.py
│   ├── test_umbrales_hibridos.py
│   ├── test_tray.py
│   ├── test_scheduler.py
│   ├── test_notifier.py
│   ├── test_notifier_nativo.py   # Notificador + toast nativo (nativo/plyer/ninguno)
│   ├── test_toast_nativo.py      # Backend nativo de toasts (offline, fake backend)
│   ├── test_mini_panel.py        # MiniPanel y ítem "Mini panel" del tray
│   ├── test_consultas.py
│   ├── test_config.py
│   ├── test_autostart.py
│   ├── test_instancia.py
│   └── test_rutas.py
├── data/
├── .env.example
├── .gitignore
├── AGENTS.md
├── main.py                   # Punto de entrada: scheduler + tray (sin ventana inicial)
├── pyproject.toml
├── requirements.txt
├── README.md
└── uv.lock
```

## Inicio rapido

Doble click en start.bat (ventana de consola) o start.vbs (silencioso, sin ventana).

## Instalación

```powershell
# Clonar (si aún no tenés el repo)
git clone <repo>
cd g360-stock-watch

# Instalar dependencias (versiones fijas del lock)
uv sync --extra dev

# Copiar configuración de ejemplo
copy .env.example .env

# Ejecutar la app (vive en la bandeja del sistema; no abre ventana al inicio)
uv run python main.py
```

### Inicio con Windows

Desde el menú de bandeja (click derecho ▸ `Activar con Windows`, checkable) o
desde Configuración (menú `Más ▸ Configuración…`, check
"Iniciar automáticamente con Windows (al iniciar sesión)"), se escribe en
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` el valor `G360StockWatch`
que lanza `wscript.exe start.vbs` al iniciar sesión (sin admin).
`start.vbs` ejecuta `.venv\Scripts\python.exe main.py` directamente (sin red ni
`uv`). Si movés el repo, volvé a activar la opción (el comando almacena la ruta
absoluta del `start.vbs`).

## Uso

1. Ejecutá `uv run python main.py`. La app se aloja en la bandeja del sistema
   (no abre ventana al inicio).
2. El scheduler descarga el XLS de appweb cada 10 min (configurable a 5 min con
   `S1_CHECK_INTERVAL_SECONDS=300`) y compara el stock actual contra el
   baseline y contra el snapshot anterior.
3. **Primer arranque**: solo siembra baseline + snapshot (0 alertas, 0 toasts).
   A partir del segundo check detecta transferencias y cruces de predespacho/quiebre.
4. Click izquierdo en el icono de bandeja / **Ver movimientos significativos**:
   abre la tabla de transferencias (24h / 7d / todo).
5. Click derecho: menú contextual de bandeja.

### Menú de bandeja

- **Click izquierdo** / `Ver movimientos significativos`: transferencias detectadas
  (filtrables por 24h, 7d o todo).
- `Ver existencias en almacén 121`: último snapshot filtrado por almacén. Para el almacén 121 incluye referencia comparativa: Disponible VES y Predespacho VES del mismo SKU (útil para evaluar transferencias).
- `Mini panel`: ventana rápida (400x300) con estado del scheduler, no leídas,
  últimas 5 alertas y accesos a alertas / movimientos / existencias.
- `Activar con Windows`: checkable. Escribe (o borra) en `HKCU\...\Run` (sin
  admin) el valor `G360StockWatch` que lanza `wscript.exe start.vbs`.
  `start.vbs` usa `.venv\Scripts\python.exe` directamente (sin red ni `uv`);
  si movés el repo, volvé a activarlo. El mismo check se expone en
  Configuración (menú `Más ▸ Configuración…`), donde también se guarda el .env.
- `Más ▸`:
  - `Configuración…`: umbrales híbridos, correlación, ingresos, envío VES→121,
    predespacho e intervalo; se guarda atómicamente en `.env`. Incluye el check
    "Iniciar automáticamente con Windows (al iniciar sesión)" que aplica el
    autostart al guardar.
  - `Resetear baseline`: borra el baseline y re-siembre en el próximo check.
  - `Ver alertas`: ventana de alertas (transferencias, ingresos, predespacho, quiebre).
  - `Permanencia en 121`: ciclos de inspección en almacén 121 (ENVIO_VES_121 abre
    ciclo, TRANSFERENCIA_INSPECCION_VES lo cierra como "Retornado"; abiertos se
    muestran como "En inspección" con duración acumulada). Filtrable por 24h / 7d / todo.
  - `Histórico`: tabla filtrable de todo el histórico de stock.
- `Salir`: detiene scheduler → detiene tray → cierra root → cierra DB.

Cerrar la ventana (X) la oculta (withdraw), no la cierra. La app sigue en bandeja.

### Comportamiento de alertas

- **Transferencia**: se detecta por movimiento entre snapshots o por cruce
  acumulado contra baseline (umbrales híbridos absoluto + porcentual,
  correlación 0.7–1.3). Incluye `ENVIO_VES_121` (VES → 121, envío a inspección).
  Un movimiento persistente no se re-alerta; uno nuevo sí.
- **Ingreso APT** (`INGRESO_APT`): SKU presente en almacén "40" cuyo stock
  sube contra el previo o contra el baseline (umbral híbrido absoluto +
  porcentual de la base 40). Genera toast + sonido.
- **Ingreso VES externo** (`INGRESO_VES_EXTERNO`): SKU presente en almacén
  "VES" cuyo incremento neto no se explica por caídas en 40 y/o 121
  (residual = ΔVES − máx(0, −Δ40) − máx(0, −Δ121), mismo criterio contra el
  baseline). Si el incremento de VES se explica totalmente por una caída en
  40 o 121 (merma interna), no alerta. Genera toast + sonido.
- **ENVÍO VES→121** (`ENVIO_VES_121`): origen VES, destino 121 (inspección).
  Se detecta como transferencia (origen VES → destino 121) pero **no genera
  toast** (solo registro/log). Alimenta la vista "Permanencia en 121".
- **Predespacho alto**: solo en cruce (predespacho supera umbral y antes no).
  Por defecto **no genera toast** (solo tabla y badge); configurable con
  `S1_NOTIFICAR_PREDESPACHO_ALTO=true`.
- **Quiebre** (predespacho > stock): solo en cruce; genera toast + sonido.
- **Cap de toasts**: `S1_MAX_TOASTS_POR_CICLO` limita los toasts por ciclo; si
  se supera, se envía un resumen "N alertas más". Sonido una sola vez por ciclo.
- **Retención de snapshots**: `S1_RETENCION_DIAS` purga snapshots antiguos
  (siempre conserva el último; 0 = sin purga).
- `disponible`: se lee de la columna DISPONIBLE del XLS; fallback
  `max(0, stock - predespacho)`.
- **Logging**: `data/app.log` (app) y `data/notificaciones.log` (una línea por
  alerta notificada).
- **Instancia única**: mutex (Windows) / lockfile (no-Windows) para evitar
  múltiples procesos. **Autostart**: registro `HKCU\...\Run` con `wscript.exe`
  ejecutando `start.vbs` (arranque silencioso).

## Variables de entorno (prefijo `S1_`)

Copiá `.env.example` a `.env` y ajustá:

| Variable | Default | Descripción |
|---|---|---|
| `S1_SOURCE1_URL` | URL appweb | Fuente general de stock (necesaria) |
| `S1_SOURCE2_URL` | (vacío) | Fuente de sucursales. Opcional: vacío = no se descarga sucursales (por ahora solo la fuente 1 tiene los almacenes VES/121/40) |
| `S1_USER_AGENT` | Mozilla/5.0 … | User-Agent para descargas |
| `S1_UMBRAL_ABS_INSPECCION_VES` | 30 | Umbral absoluto origen INSPECCION→VES |
| `S1_UMBRAL_PCT_INSPECCION_VES` | 0.15 | Umbral porcentual origen INSPECCION→VES |
| `S1_UMBRAL_ABS_APT_VES` | 100 | Umbral absoluto origen APT→VES |
| `S1_UMBRAL_PCT_APT_VES` | 0.20 | Umbral porcentual origen APT→VES |
| `S1_UMBRAL_CORRELACION_MIN` | 0.7 | Ratio mínimo correlación |
| `S1_UMBRAL_CORRELACION_MAX` | 1.3 | Ratio máximo correlación |
| `S1_UMBRAL_ENVIO_VES_121_ABS` | 30 | Umbral absoluto envío VES→121 |
| `S1_UMBRAL_ENVIO_VES_121_PCT` | 0.15 | Umbral porcentual envío VES→121 |
| `S1_UMBRAL_INGRESO_APT_ABS` | 100 | Umbral absoluto ingreso APT (almacén 40) |
| `S1_UMBRAL_INGRESO_APT_PCT` | 0.20 | Umbral porcentual ingreso APT (fracción base 40) |
| `S1_UMBRAL_INGRESO_VES_ABS` | 150 | Umbral absoluto ingreso VES externo |
| `S1_UMBRAL_INGRESO_VES_PCT` | 0.20 | Umbral porcentual ingreso VES externo (fracción base VES) |
| `S1_UMBRAL_PREDESPACHO_VES` | 150 | Predespacho alto en VES |
| `S1_UMBRAL_PREDESPACHO_INSPECCION` | 100 | Predespacho alto en INSPECCION |
| `S1_UMBRAL_PREDESPACHO_APT` | 200 | Predespacho alto en APT |
| `S1_CHECK_INTERVAL_SECONDS` | 600 | Intervalo de chequeo (segundos; 600 = 10 min, 300 = 5 min) |
| `S1_NOTIFICAR_PREDESPACHO_ALTO` | false | ¿Toast para predespacho alto? |
| `S1_MAX_TOASTS_POR_CICLO` | 5 | Máx. toasts por ciclo (0 = sin toasts) |
| `S1_DEDUPE_VENTANA_SEGUNDOS` | 0 | Dedupe de alertas en segundos (0 = deshabilitado) |
| `S1_TOAST_NATIVO` | true | Toast nativo de Windows (click en el cuerpo abre alertas). Requiere Windows + Python >= 3.11; en otro caso se usa plyer. Requiere reiniciar la app. |
| `S1_RETENCION_DIAS` | 7 | Días de snapshots a conservar (0 = sin purga) |
| `S1_ALMACEN_VISTA_DEFECTO` | 121 | Almacén de la vista "Ver existencias" |
| `S1_LOG_NIVEL` | INFO | DEBUG / INFO / WARNING / ERROR / CRITICAL |
| `S1_DB_PATH` | data/stock_watch.db | Ruta de la base SQLite |

### Notificaciones

- **Toast nativo de Windows** (`windows-toasts`): si `S1_TOAST_NATIVO=true` (default)
  y se corre en Windows con Python >= 3.11, las alertas se muestran como toast
  nativo. Hacer click en el **cuerpo del toast** abre la ventana de alertas.
  Limitaciones: Windows puede tener notificaciones apagadas (el toast puede no
  verse) y el click solo se recibe mientras la app está corriendo
  (WindowsToaster sin activator/AUMID, sin tocar el registro). No hay botones
  ni acciones interactivas más allá del click en el cuerpo.
- **Fallback a plyer**: si no hay Windows / Python < 3.11 o el backend nativo
  falla, se usa `plyer.notification.notify` (sin click en el cuerpo).
- **Cap de toasts**: `S1_MAX_TOASTS_POR_CICLO` limita los toasts por ciclo; si
  se supera, se envía un resumen "N alertas más". Sonido una sola vez por ciclo.

## Permanencia en 121

La vista **Permanencia en 121** (menú de bandeja `Más ▸ Permanencia en 121`)
muestra los ciclos de inspección del almacén 121:

- `ENVIO_VES_121` abre un ciclo de permanencia para un SKU (ingreso).
- `TRANSFERENCIA_INSPECCION_VES` cierra el ciclo abierto más antiguo de ese
  SKU como "Retornado" (ingreso → salida con duración).
- Si llegan dos ingresos antes de una salida, se conserva el PRIMER ingreso.
- Una salida sin ingreso previo se descarta.
- Al final de cada consulta, los ciclos aún abiertos se muestran como
  "En inspección" con duración acumulada desde el ingreso hasta ahora.
- La duración se formatea como `Xd Xh` (≥1 día), `Xh Xm` (≥1 hora) o `Xm`.
- Se filtra por período (24h / 7d / todo) según la fecha de ingreso.
- Las alertas no se purga; `limit` (default 2000) aplica a las alertas más
  recientes leídas de la base de datos.

## Limitaciones conocidas

- Un movimiento que ocurre y revierte entre dos muestras no es detectable.
- Predespacho alto preexistente al sembrar no genera alerta (visible en el
  snapshot/histórico y en la vista del almacén; alertará en un cruce futuro).
- "Ver movimientos" muestra transferencias; quiebre/predespacho quedan en
  "Ver alertas".
- El residual de `INGRESO_VES_EXTERNO` es una heurística: se asume que una
  caída en 40 o 121 explica una caída en VES (merma interna). Ventas en VES
  reducen el neto y pueden enmascarar o atenuar un ingreso real.
- Solo se registran envíos VES→121 que superan el umbral híbrido configurado.
- Las alertas de permanencia no se purga; `limit` (default 2000) acota las
  alertas más recientes leídas.
- El primer `uv sync` requiere red; el repo debe ser escribible o
  `S1_DB_PATH` debe apuntar a otra ruta.
- Si pystray falla, la app sigue en modo scheduler-only.

## Verificación

```powershell
uv sync --extra dev
uv run pytest -q
```

Los tests corren **sin red** (usan fixtures locales) y verifican el parser,
el comparator (incluidos umbrales híbridos), la base de datos, el scheduler,
el notificador, las consultas, la configuración, el autostart, la instancia
única y las rutas (sin tocar el registro real).

## Ecosistema G360

Este proyecto forma parte del ecosistema **G360** para apoyo CRM y gestión de
datos en CIPSA. Reutiliza el parser de `g360-stock-api` para leer los
reportes XLS del ERP.



## Licencia

Este proyecto se distribuye bajo la licencia [MIT](LICENSE).

