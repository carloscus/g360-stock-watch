# g360-stock-watch

App desktop Python + customtkinter para monitoreo de stock CIPSA.

Descarga el reporte XLS de appweb cada 10 minutos, lo compara contra un
baseline y detecta:

- **Transferencias reales**: INSPECCION(121) → VES y APT(40) → VES, con
  **umbrales híbridos** (absoluto + porcentual) y correlación de ratio
  0.7–1.3 entre origen y destino.
- **Alertas predespacho**: stock alto en VES/APT (y cruce predespacho >
  disponible). En INSPECCION(121) `predespacho` no es campo valido: no genera
  PREDESPACHO_ALTO ni QUIEBRE (supresión derivada de `CAMPOS_VALIDOS_POR_ALMACEN`).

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
│   ├── tray.py               # System tray + menú + badge + ciclo de vida
│   ├── services/
│   │   ├── __init__.py
│   │   ├── erp_client.py     # Descarga XLS + parseo (httpx, xlrd/openpyxl)
│   │   ├── comparator.py     # Detección de transferencias (umbrales híbridos) y predespacho
│   │   ├── notifier.py       # Toast Windows (plyer) + sonido (winsound) + fallback
│   │   └── consultas.py      # Consultas de lectura: movimientos y existencias
│   ├── scheduler.py          # Loop de chequeo cada N segundos (thread daemon)
│   └── ui/
│       ├── __init__.py
│       ├── main_window.py    # Ventana principal CTk (withdraw/deiconify, a demanda)
│       ├── menu_bar.py       # Archivo / Ver / Ayuda (integrada con tray)
│       ├── history_view.py   # Histórico modal con tabla filtrable
│       ├── movimientos_view.py  # Vista de transferencias significativas
│       ├── existencias_view.py  # Vista de existencias por almacén
│       └── config_dialog.py  # Diálogo de umbrales e intervalo, guarda .env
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
- `Ver existencias en almacén 121`: último snapshot filtrado por almacén.
- `Activar con Windows`: checkable, escribe en `HKCU\...\Run` (sin admin).
- `Más ▸`:
  - `Configuración…`: umbrales híbridos, correlación, predespacho e intervalo;
    se guarda atómicamente en `.env`.
  - `Resetear baseline`: borra el baseline y re-siembre en el próximo check.
  - `Ver alertas`: ventana de alertas (transferencias, predespacho, quiebre).
  - `Histórico`: tabla filtrable de todo el histórico de stock.
- `Salir`: detiene scheduler → detiene tray → cierra root → cierra DB.

Cerrar la ventana (X) la oculta (withdraw), no la cierra. La app sigue en bandeja.

### Comportamiento de alertas

- **Transferencia**: se detecta por movimiento entre snapshots o por cruce
  acumulado contra baseline (umbrales híbridos absoluto + porcentual,
  correlación 0.7–1.3). Un movimiento persistente no se re-alerta; uno nuevo sí.
- **Predespacho alto**: solo en cruce (predespacho supera umbral y antes no).
  Solo aplica a almacenes donde `predespacho` es campo valido (VES/40 y
  desconocidos); en 121 se suprime aunque exista umbral.
  Por defecto **no genera toast** (solo tabla y badge); configurable con
  `S1_NOTIFICAR_PREDESPACHO_ALTO=true`.
- **Quiebre** (predespacho > disponible): solo en cruce; `stock_actual` de la
  alerta es el disponible actual; genera toast + sonido. En 121 se suprime.
- **Cap de toasts**: `S1_MAX_TOASTS_POR_CICLO` limita los toasts por ciclo; si
  se supera, se envía un resumen "N alertas más". Sonido una sola vez por ciclo.
- **Retención de snapshots**: `S1_RETENCION_DIAS` purga snapshots antiguos
  (siempre conserva el último; 0 = sin purga).
- `disponible`: se lee de la columna DISPONIBLE del XLS. En 121 es obligatorio:
  si falta/no es numerico para un SKU, se omite ese sku del ciclo (warning) y
  no se persiste su snapshot; si reaparece con prev=0 puede disparar cruce
  (contrato existente). En VES/40 y desconocidos aplica fallback
  `max(0, stock - predespacho)` cuando falta.
- `stock`: referencia cruda persistida; **no es campo valido** en 121/VES/40 y
  no participa en senales. `stock_actual` en alertas = disponible en todos los
  tipos de alerta. Umbrales absolutos/porcentuales de transferencia se evalúan
  sobre base `disponible`.
- `S1_UMBRAL_PREDESPACHO_INSPECCION` (config/Control de configuración): **sin
  efecto** en 121. La supresión de predespacho/quiebre en 121 deriva de
  `CAMPOS_VALIDOS_POR_ALMACEN`, no de una segunda lista de almacenes.
- **Logging**: `data/app.log` (app) y `data/notificaciones.log` (una línea por
  alerta notificada).
- **Instancia única**: mutex (Windows) / lockfile (no-Windows) para evitar
  múltiples procesos. **Autostart**: registro `HKCU\...\Run` con `wscript.exe`
  ejecutando `start.vbs` (arranque silencioso).

### Campos validos por almacen

| Almacén | Campos validos | Señal sobre `disponible` | `stock` |
|---|---|---|---|
| `121` (INSPECCION) | `disponible` | Única fuente de verdad para transferencias y alertas. Si falta/no es numerico para un SKU: warning, se omite ese sku del ciclo y no se persiste su snapshot. | Referencia cruda persistida, no valida, no se muestra |
| `VES` | `disponible`, `predespacho` | `disponible` con fallback `max(0, stock - predespacho)` | Referencia cruda persistida, no valida |
| `40` (APT) | `disponible`, `predespacho` | Igual a VES | Referencia cruda persistida, no valida |
| Desconocido | `stock`, `predespacho`, `disponible` | Comportamiento historico | Campo valido (legado) |

- `stock_actual` en alertas = **disponible actual** en todos los tipos de alerta.
- Umbrales absolutos/porcentuales de transferencia se evalúan sobre base `disponible`.
- `PREDESPACHO_ALTO`/`QUIEBRE`: cruce sobre `disponible`; se suprimen en 121 aunque se inyecte umbral (deriva de `CAMPOS_VALIDOS_POR_ALMACEN`, no de una segunda lista).
- `S1_UMBRAL_PREDESPACHO_INSPECCION`: se lee pero no tiene efecto (121 no usa predespacho).
- Consecuencia de omitir un 121 sin `disponible`: warning + no persiste ese ciclo; si hay reset mientras esta omitido pierde su baseline (delta_cum vs 0 al volver); si reaparece con prev=0 puede disparar cruce (contrato existente).
- Despliegue sobre datos historicos: los snapshots/baselines previos de 121 traen `disponible` fabricado con el fallback viejo (`max(0, stock - pred)`). El primer ciclo post-cambio compara `disponible` real vs fabricado, lo que puede disparar una `TRANSFERENCIA` espuria y sesgar `delta_cum` hasta re-sembrar. **Recomendación: ejecutar "Resetear baseline" tras desplegar** para re-siembre con valores reales.
- `alerts.stock_actual`: filas historicas guardan el `stock` de esa fecha; filas nuevas guardan el `disponible` actual. La UI ahora rotula ese campo como "Disponible".

## Variables de entorno (prefijo `S1_`)

Copiá `.env.example` a `.env` y ajustá:

| Variable | Default | Descripción |
|---|---|---|
| `S1_SOURCE1_URL` | URL appweb | Fuente general de stock |
| `S1_SOURCE2_URL` | URL appweb | Fuente de sucursales |
| `S1_USER_AGENT` | Mozilla/5.0 … | User-Agent para descargas |
| `S1_UMBRAL_ABS_INSPECCION_VES` | 30 | Umbral absoluto origen INSPECCION→VES |
| `S1_UMBRAL_PCT_INSPECCION_VES` | 0.15 | Umbral porcentual origen INSPECCION→VES |
| `S1_UMBRAL_ABS_APT_VES` | 100 | Umbral absoluto origen APT→VES |
| `S1_UMBRAL_PCT_APT_VES` | 0.20 | Umbral porcentual origen APT→VES |
| `S1_UMBRAL_CORRELACION_MIN` | 0.7 | Ratio mínimo correlación |
| `S1_UMBRAL_CORRELACION_MAX` | 1.3 | Ratio máximo correlación |
| `S1_UMBRAL_PREDESPACHO_VES` | 150 | Predespacho alto en VES |
| `S1_UMBRAL_PREDESPACHO_INSPECCION` | 100 | Predespacho alto en INSPECCION (**sin efecto** en 121: `predespacho` no es campo valido ahí) |
| `S1_UMBRAL_PREDESPACHO_APT` | 200 | Predespacho alto en APT |
| `S1_CHECK_INTERVAL_SECONDS` | 600 | Intervalo de chequeo (segundos; 600 = 10 min, 300 = 5 min) |
| `S1_NOTIFICAR_PREDESPACHO_ALTO` | false | ¿Toast para predespacho alto? |
| `S1_MAX_TOASTS_POR_CICLO` | 5 | Máx. toasts por ciclo (0 = sin toasts) |
| `S1_DEDUPE_VENTANA_SEGUNDOS` | 0 | Dedupe de alertas en segundos (0 = deshabilitado) |
| `S1_RETENCION_DIAS` | 7 | Días de snapshots a conservar (0 = sin purga) |
| `S1_ALMACEN_VISTA_DEFECTO` | 121 | Almacén de la vista "Ver existencias" |
| `S1_LOG_NIVEL` | INFO | DEBUG / INFO / WARNING / ERROR / CRITICAL |
| `S1_DB_PATH` | data/stock_watch.db | Ruta de la base SQLite |

## Limitaciones conocidas

- Un movimiento que ocurre y revierte entre dos muestras no es detectable.
- Predespacho alto preexistente al sembrar no genera alerta (visible en el
  snapshot/histórico y en la vista del almacén; alertará en un cruce futuro).
- "Ver movimientos" muestra transferencias; quiebre/predespacho quedan en
  "Ver alertas".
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

