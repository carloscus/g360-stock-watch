# UI Review — Q-011 (Q-011a + Q-011b)

## Metadatos

- **Repo**: `g360-stock-watch`
- **Worktree**: `projects/.trees/g360-stock-watch/feat-ui-review-q011`
- **Rama actual del worktree**: `feat/ui-review-q011` (base `01103b4`)
- **Procedencia**: implementado inicialmente en el worktree `feat-campos-validos-almacen` y migrado el 2026-12-20 (13 archivos, ver §D.0)
- **Tarea**: Q-011 "Revisión general de UI" — Q-011a (7 fixes: A1–A7) + Q-011b (8 fixes: B1–B8) = 15 fixes, más A8 (refactor interno de `_guardar`, sin cambio de comportamiento)
- **Alcance**: solo `src/ui/*`, `tests/*` y `docs/UI_REVIEW.md`
- **Fecha**: 2026-12-20 (revisión y migración)
- **Estado de publicación**: cambio **sin commitear, sin push, sin PR** (según restricción de la tarea)

## Resumen

Se aplicaron los 15 fixes de la revisión de UI (7 en Q-011a, 8 en Q-011b)
con evidencia **headless** (pytest sin display; prohibido instanciar Tk/CTk
reales), más el refactor interno A8 (`_guardar` → `_validar_rangos`, sin
cambio de comportamiento observable). La suite pasa de **240 passed**
(baseline) a **293 passed** (`tests/test_ui_review_a.py` 27 tests,
`tests/test_ui_review_b.py` 26 tests, y 2 aserciones actualizadas en
`tests/test_mini_panel.py` conforme a H1).

**Limitación de verificación**: no hay display en el entorno de ejecución y
la tarea prohíbe crear `Tk`/`CTk`/`Toplevel` reales. Todo lo verificable se
verificó a nivel de helpers puros, `__new__` y fakes que registran argumentos
(texto, anchor, bind, botones, valores insertados). El render real, alineación
efectiva en píxeles, colores/contraste, foco/teclado, scroll, DPI y truncado
visual quedan **NO_VERIFICADO** (ver sección B).

Se respetó el contrato vigente de Q-010: `CAMPOS_VALIDOS_POR_ALMACEN`
(121 solo `disponible`; VES/40 `disponible` + `predespacho`), `stock` no es
campo válido en UI, `"—"` para campo inválido/ausente distinto de `0` y
`None`, encabezados genéricos "Variación O/D", existencias 121 y VES/40 con
sus columnas exactas, y textos canónicos de bandeja ("Configuración…",
"Resetear baseline"). No se tocaron `src/services/`, modelos, config,
database, scheduler, tray ni `main.py`.

## A. Fixes aplicados

| ID | Vista | Hallazgo | Cambio | Archivos | Test | Estado |
|---|---|---|---|---|---|---|
| A1 | `orden_tabla` (helpers) | Falta helper canónico de fecha/cantidad/etiquetas/periodo | Nuevos helpers puros: `formatear_fecha` (ISO→`dd/mm HH:MM`; inválido→original; `None`/vacío→`""`; captura `ValueError` y `TypeError`), `formatear_cantidad` (`None`→`"—"`, `0`→`"0"`, `12.0`→`"12"`), `ETIQUETAS_TIPO` + `etiqueta_tipo` (fuente única; desconocido→recorte 22), `etiqueta_periodo`, `texto_ultima_actualizacion`, `texto_vacio_alertas` | `src/ui/orden_tabla.py`, `src/ui/main_window.py`, `src/ui/mini_panel.py` | `tests/test_ui_review_a.py` (helpers, mapa exacto, re-export) | VERIFICABLE (headless) |
| A2 | `main_window` (header + filas alertas) | Header `lbl_ultima` mostraba ISO; filas de alerta mostraban `12.0`/`None` | `lbl_ultima` usa `texto_ultima_actualizacion` (`dd/mm HH:MM`, fallback `—`); `_valores_fila_alerta` formatea fecha, etiqueta, deltas y umbral con helper canónico (`None`→`"—"`, float entero sin `.0`) | `src/ui/main_window.py` | `tests/test_ui_review_a.py` (`_valores_fila_alerta`, `texto_ultima_actualizacion`) | VERIFICABLE (headless) |
| A3 | `main_window` | Sin estado vacío en tabla de alertas | Si no hay alertas, se muestra label `"Sin alertas."` (helper único `texto_vacio_alertas`, mismo literal que mini panel) | `src/ui/main_window.py`, `src/ui/orden_tabla.py` | `tests/test_ui_review_a.py` (`texto_vacio_alertas`) | VERIFICABLE (headless; render no) |
| A4 | `main_window` | Columnas numéricas de alertas alineadas a la izquierda | Ancla `"e"` solo en columnas numéricas Variación O/D (idx 5) y Umbral (idx 6); resto `"w"` (`_ancla_columna_alerta`) | `src/ui/main_window.py` | `tests/test_ui_review_a.py` (`_ancla_columna_alerta`, `COLUMNAS_ALERTAS` sin cambios) | VERIFICABLE (headless; render no) |
| A5 | `config_dialog` | Etiquetas hablaban de "stock" en vez de campo válido "disponible" | 4 etiquetas: `umbral_abs_inspeccion_ves` y `umbral_abs_apt_ves` → "(disponible mínimo origen)"; `umbral_ingreso_apt_abs` → "(absoluto, disponible 40)"; `umbral_ingreso_ves_abs` → "(absoluto, disponible VES)". Declaración movida a `CAMPOS_CONFIG` (módulo). NO se tocaron 6 no-targets: "Monitoreo de Stock CIPSA" (`main_window`), "Alertas de stock" (`main_window`), "Histórico de stock" (`history_view`), "Stock Watch — Panel rápido" (`mini_panel`), docstrings ni clases | `src/ui/config_dialog.py` | `tests/test_ui_review_a.py` (orden/claves, etiquetas sin "stock", contiene "disponible") | VERIFICABLE (headless) |
| A6 | `config_dialog` | Errores de validación mostraban claves crudas (`max_toasts_por_ciclo`, `retencion_dias`, etc.) o `str(exc)` de pydantic | Todos los mensajes de validación usan `ETIQUETAS_CAMPO` (etiqueta humana) vía `_etiqueta_campo`; error pydantic se mapea por `exc.errors()` a etiquetas humanas; si ningún campo es reconocible (p. ej. `model_validator`) → `"Datos de configuración inválidos."` + `logger.warning` | `src/ui/config_dialog.py` | `tests/test_ui_review_a.py` (`validar_valores`, mapeo y genérico+log, `_guardar` con fakes no llama `_escribir_env`) | VERIFICABLE (headless) |
| A7 | `menu_bar` | Textos inconsistentes con la bandeja | `menu_bar.py:39` "Reset baseline"→"Resetear baseline"; `:59` título askyesno "Reset baseline"→"Resetear baseline"; `:47` "Configuración"→"Configuración…". Solo esos 3 textos | `src/ui/menu_bar.py` | `tests/test_ui_review_a.py` (orden Archivo/Ver/Ayuda, labels exactos, askyesno) | VERIFICABLE (headless) |
| A8 | `config_dialog` (refactor interno, **no es fix de UI nuevo**) | `_guardar` había crecido a ~103 líneas (>80, convención de funciones chicas) | Se extrajo `_validar_rangos(valores) -> str | None` (pct, correlación, intervalo, max toasts, retención) con los mismos mensajes humanos vía `_etiqueta_campo`; `_guardar` quedó en 57 líneas. Sin cambio de comportamiento observable | `src/ui/config_dialog.py` | `tests/test_ui_review_a.py` (`_validar_rangos` valores literales por regla; `_guardar` correlación invertida e intervalo 0 no escriben) | VERIFICABLE (headless) |
| B1 | `existencias` | Header de snapshot mostraba timestamp ISO crudo | `_texto_ultimo_snapshot` usa `formatear_fecha` (`Último snapshot: dd/mm HH:MM`; `None`→`—`) | `src/ui/existencias_view.py` | `tests/test_ui_review_b.py` (`_texto_ultimo_snapshot`) | VERIFICABLE (headless) |
| B2 | `existencias` | Botón "Buscar" duplicaba a "Actualizar"; sin Enter en la búsqueda | Se quitó el botón "Buscar"; se conserva label "Buscar:" y botón "Actualizar"; `ent_buscar` bind `<Return>` ejecuta `_cargar` (misma acción) | `src/ui/existencias_view.py` | `tests/test_ui_review_b.py` (fake tk: único botón "Actualizar", label "Buscar:", bind `<Return>` registrado e invocado) | VERIFICABLE (headless; foco/teclado real no) |
| B3 | `movimientos` | Etiqueta de periodo congelada en "Últimas 24 horas" | `_actualizar_lbl_periodo` usa `etiqueta_periodo` (24h/7d/todo) y se llama en `_cargar`; label inicial también desde helper | `src/ui/movimientos_view.py`, `src/ui/orden_tabla.py` | `tests/test_ui_review_a.py` (`etiqueta_periodo`); `tests/test_ui_review_b.py` (`_actualizar_lbl_periodo`, `_cargar` con consulta fake) | VERIFICABLE (headless) |
| B4 | `history_view` | Sin estado vacío en histórico | Label `lbl_vacio` con `"Sin datos para los filtros aplicados."` cuando no hay filas; `grid_remove` con filas | `src/ui/history_view.py` | `tests/test_ui_review_b.py` (`_texto_vacio`, `_pintar` vacío/fila) | VERIFICABLE (headless; render no) |
| B5 | `history_view` | Columna Fecha/Hora mostraba ISO crudo | `_valor_celda` para `timestamp` usa `formatear_fecha` (`dd/mm HH:MM`; inválido→original; `None`→`"—"`) | `src/ui/history_view.py` | `tests/test_ui_review_b.py` (`_valor_celda`, `_pintar`) | VERIFICABLE (headless) |
| B6 | `permanencia_view` | Sin estado vacío; `_fmt_ts` solo capturaba `ValueError` | Label `lbl_vacio` con `"Sin permanencias en el periodo (X)."` cuando no hay filas; `_fmt_ts` delega en `formatear_fecha` (cubre `None`/`TypeError`); `_actualizar_lbl_periodo` delega en `etiqueta_periodo` | `src/ui/permanencia_view.py` | `tests/test_ui_review_b.py` (`_texto_vacio`, `_actualizar_lbl_periodo`, `_fmt_ts` con `None`, `_pintar`) | VERIFICABLE (headless; render no; filtrado interno no ejercitado) |
| B7 | `mini_panel` | Mostraba `alert_type` crudo, header ISO y "Sin alertas" sin punto | `_formatear_alerta` usa `etiqueta_tipo` + `formatear_fecha`; header usa `texto_ultima_actualizacion`; vacío usa `texto_vacio_alertas` ("Sin alertas."). `test_mini_panel.py` solo cambian las 2 aserciones H1 | `src/ui/mini_panel.py`, `tests/test_mini_panel.py` | `tests/test_ui_review_b.py` (mapa legible, fecha inválida/vacía, header, 5 alertas, botones, vacío); `tests/test_mini_panel.py` (2 literales actualizados) | VERIFICABLE (headless; render no) |
| B8 | `existencias`, `movimientos`, `history_view` | Columnas numéricas alineadas a la izquierda | Lista explícita de columnas numéricas por vista y `_ancla_columna` → `"e"` solo en ellas; resto `"w"`. Existencias: `disponible`, `predespacho`, `disponible_ves`, `predespacho_ves`; Movimientos: `delta_o`, `delta_d`, `ratio`, `predespacho`; Histórico: `predespacho`, `disponible`. **Permanencia: no aplica** (no tiene columnas numéricas; se documenta y no se cuenta como fix) | `src/ui/existencias_view.py`, `src/ui/movimientos_view.py`, `src/ui/history_view.py` | `tests/test_ui_review_b.py` (`_ancla_columna` por vista, anclas en Treeview fake de existencias, `permanencia_no_tiene_columnas_numericas_b8`) | VERIFICABLE (headless; render no) |

### Verificación de dependencias de tests preexistentes en el dump crudo de pydantic (2026-12-20)

Búsqueda en `tests/` (`validar_valores`, `Input should`, `validation error`,
`showerror`, mensajes de validación del diálogo). Resultado: **ningún test
preexistente dependía del dump crudo de pydantic** (`str(exc)` con
"1 validation error for Settings", "Input should…" o claves crudas). Los 4
tests de `tests/test_config.py` que llaman `validar_valores` solo asertan
`error is not None`, `isinstance(error, str)` o `is None` para defaults; los
literales nuevos solo se asertan en `tests/test_ui_review_a.py` (nuevo). No
hubo ajustes de expectativa en tests preexistentes; `tests/test_config.py`
quedó intacto.

### Literales modificados en `tests/test_mini_panel.py` (H1, solo 2 aserciones)

- `test_formatear_alerta_valido` (línea ~35):
  - antes: `"24/10 14:30 · TRANSFERENCIA_INSPECCION_VES · ABC123"`
  - ahora: `"24/10 14:30 · TRANSF. INSPEC→VES · ABC123"`
- `test_formatear_alerta_sin_timestamp` (línea ~45):
  - antes: `" · PRED_DESPACHO_QUEBRE · Y9"`
  - ahora: `" · QUIEBRE · Y9"`

El resto del archivo no se tocó. `test_formatear_alerta_timestamp_invalido_no_lanza`
sigue pasando sin cambios (`"QUIEBRE"` es etiqueta desconocida recortada igual).

### Decisiones tomadas donde el contrato dejaba margen

1. **Acentos en literales H4/H7**: se usó ortografía correcta coherente con el
   código existente: `"Sin datos para el almacén {almacen}."`,
   `"Datos de configuración inválidos."`. Para periodo se adoptó `"periodo"`
   (sin acento) siguiendo el literal exacto de H4/H12 y la etiqueta `"Periodo:"`
   ya existente; esto cambia el literal previo `"Sin movimientos en el período (X)."`
   a `"Sin movimientos en el periodo (X)."`.
2. **`formatear_cantidad`** se aplica en filas de alertas (`main_window`:
   variación O/D y umbral). No se aplicó a los `Treeview` de
   existencias/movimientos/histórico para no alterar el contrato de
   `formatear_celda` (Q-010); queda como candidato en COLA.
3. **`formatear_fecha(None)` → `""`** (H8). Cada vista decide el fallback:
   headers usan `"—"`; histórico usa `"—"` si `timestamp is None`; filas de
   alerta/mini panel quedan con segmento vacío como antes.
4. **`etiqueta_periodo`**: valores desconocidos → `"Todo"` (equivalente a la
   rama `else` previa de permanencia/movimientos).
5. **`etiqueta_tipo(None)` → `""`**; desconocidos se recortan a 22 con `"…"`
   (idéntico comportamiento previo de `_recortar`). `main_window` re-exporta
   `_ETIQUETAS_TIPO` y `_etiqueta_tipo` desde `orden_tabla` (misma identidad,
   sin duplicar mapa) para no romper `tests/test_ui_overflow.py`.
6. **Pydantic en `validar_valores`**: errores con `loc` reconocible →
   `"<etiqueta humana>: <msg>"` unidos por `"; "`; errores sin campo
   reconocible (`model_validator`, `loc=()`) → mensaje genérico
   `"Datos de configuración inválidos."` + `logger.warning` con detalle.
7. **Permanencia delega opcionalmente** en `etiqueta_periodo` y
   `formatear_fecha` (permitido por H12; dentro del presupuesto de archivos de
   Q-011b). No se le agregó alineación numérica (B8 no aplica).

## B. NO_VERIFICADO

Sin display y sin Tk/CTk/Toplevel reales (restricción de tarea), **no se
verificó**:

- Render real de ventanas, tablas y labels (main_window, existencias,
  movimientos, histórico, permanencias, mini panel, configuración, menú).
- Alineación y padding efectivos en píxeles (solo se fijó `anchor`/literal en
  los helpers y en llamadas capturadas por fakes).
- Colores y contraste reales (se conservaron tokens existentes; no se introdujo
  sistema de temas ni rediseño).
- Foco, tooltips, navegación por teclado y comportamiento real del binding
  `<Return>` (solo se verificó que se registra y ejecuta la acción).
- Scroll, DPI y truncado visual real (solo se verificó el texto recortado por
  helper y anchos/columnas existentes).
- Ejecución de `ConfigDialog`/`MenuBar` con widgets Tk reales (se ejercitó
  lógica con fakes y `__new__`).
- Filtrado interno de `PermanenciaView._cargar` (no ejercitado por regla de la
  tarea; queda en COLA).

## C. Fuera de alcance → COLA

Hallazgos iniciales derivados (no tocados por prohibición de tocar
`src/services/`, `src/config.py`, `src/tray.py`, `src/scheduler.py`,
`src/database.py`, `main.py` o por presupuesto de 15 fixes):

1. **Filtrado de permanencias en la vista**: `PermanenciaView._cargar` filtra
   por periodo en cliente (`datetime.fromisoformat` sin capturar `TypeError` si
   `ingreso` es `None`) en lugar de consultar filtrado en `services/consultas`.
2. **Límites/orden/refs VES en consultas**: `limit` fijos (500/2000/300),
   orden y referencia VES viven en `src/services/consultas.py` (p. ej.
   `obtener_existencias` con `incluir_referencia_ves`); sin paginación ni
   parámetros de orden en el servicio.
3. **Guardado de configuración/autostart**: `ConfigDialog._guardar` hace
   `setattr` (bypass pydantic) y escribe `.env` antes de
   `autostart.sincronizar`; si autostart falla, `.env` quedó escrito (estado
   parcial). Además los errores de `model_validator` ahora se muestran
   genéricos (se pierde el detalle de "correlación mínima > máxima" / dedupe).
4. **Acciones persistentes alertas/tray**: "Marcar leídas"/acciones de bandeja
   y refresco de contadores viven en `src/tray.py`/`main_window` refrescando
   todo; no se tocó lógica de negocio ni persistencia.
5. **Temas/rediseño del diálogo**: `ConfigDialog` usa colores hardcodeados y
   scroll manual con `Canvas`; no hay sistema de tokens/temas. No se rediseñó.
6. **Otros observados**:
   - `existencias`/`movimientos`/`history` muestran números vía
     `formatear_celda` (un float `12.0` se vería `12.0`); aplicar
     `formatear_cantidad` sería un cambio de contrato visual posterior.
   - Textos de menú/bandeja fuera de H11: "Acerca de", "Leídas", "Últimas 5
     alertas" no se unificaron.
   - `PermanenciaView._pintar` imprime `salida` como `"—"` si es falsy; no se
     revisó semántica de `None` vs vacío en ese campo.
   - `main_window._pintar_alertas` destruye y recrea widgets de fila en cada
     refresco (posible parpadeo/costo); no se cambió por no ser uno de los 15
     fixes.

## D. Evidencia

### D.0 Nota de migración (2026-12-20)

Los cambios de Q-011 se implementaron inicialmente en el worktree
`projects/.trees/g360-stock-watch/feat-campos-validos-almacen` (rama
`feat/campos-validos-almacen`). El 2026-12-20 el orquestador los migró al
worktree correcto `projects/.trees/g360-stock-watch/feat-ui-review-q011` (rama
`feat/ui-review-q011`, base `01103b4`): **13 archivos** movidos con parche
(9 `src/ui/*`, `tests/test_mini_panel.py`, `tests/test_ui_review_a.py`,
`tests/test_ui_review_b.py`, `docs/UI_REVIEW.md`). Verificación registrada de
la migración: **290 passed en destino** y **240 passed limpio en origen**. Las
corridas D.1–D.4 del 2026-12-19 se ejecutaron en el worktree de origen; la
verificación D.4 de abajo (2026-12-20, 293 passed) se corrió íntegra en
`feat-ui-review-q011` tras el fix A8.

### D.1 Baseline (primer paso, antes de cambios, worktree origen)

Comando: `uv sync --extra dev` + `uv run pytest`

Salida completa:

```text
Resolved 50 packages in 4ms
Checked 38 packages in 121ms
........................................................................ [ 30%]
........................................................................ [ 60%]
........................................................................ [ 90%]
........................                                                 [100%]
240 passed in 10.44s
```

### D.2 Parcial Q-011a

Comando: `uv run pytest -q tests/test_ui_review_a.py tests/test_ui_overflow.py tests/test_config.py tests/test_campos_validos.py tests/test_tray.py tests/test_mini_panel.py`

```text
101 passed in 2.64s
```

Comando: `uv run pytest -q` (tras Q-011a)

```text
264 passed in 9.22s
```

### D.3 Parcial Q-011b (tests nuevos)

Comando: `uv run pytest -q tests/test_ui_review_b.py tests/test_mini_panel.py`

```text
35 passed in 1.91s
```
(la primera ejecución falló por un fake de `Scrollbar` sin `.set`; se corrigió
el fake en `tests/test_ui_review_b.py` y quedó verde; no se tocó código de la
app por ese fallo).

### D.4 Verificación final (worktree `feat-ui-review-q011`, 2026-12-20)

Comando: `uv sync --extra dev` + `uv run pytest` (salida completa)

```text
Resolved 50 packages in 2ms
Checked 38 packages in 14ms
============================= test session starts =============================
platform win32 -- Python 3.14.6, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\ccusi\Documents\Proyect_Coder\G360-ecosystem\projects\.trees\g360-stock-watch\feat-ui-review-q011
configfile: pyproject.toml
plugins: anyio-4.16.0
collected 293 items

tests\test_autostart.py ...........                                      [  3%]
tests\test_campos_validos.py ...........................                 [ 12%]
tests\test_comparator.py .............                                   [ 17%]
tests\test_comparator_ingresos.py .....................                  [ 24%]
tests\test_config.py ..................                                  [ 30%]
tests\test_consultas.py ..................                               [ 36%]
tests\test_database.py .........                                         [ 39%]
tests\test_erp_client.py ...........                                     [ 43%]
tests\test_instancia.py ...                                              [ 44%]
tests\test_mini_panel.py .........                                       [ 47%]
tests\test_notifier.py ...........                                       [ 51%]
tests\test_notifier_nativo.py ......                                     [ 53%]
tests\test_parsers.py ....                                               [ 54%]
tests\test_rutas.py ...                                                  [ 55%]
tests\test_scheduler.py ......                                           [ 58%]
tests\test_toast_nativo.py ......                                        [ 60%]
tests\test_tray.py ......                                                [ 62%]
tests\test_ui_orden.py ..............................                    [ 72%]
tests\test_ui_overflow.py .................                              [ 78%]
tests\test_ui_review_a.py ...........................                    [ 87%]
tests\test_ui_review_b.py ..........................                     [ 96%]
tests\test_umbrales_hibridos.py ...........                              [100%]

============================ 293 passed in 18.51s =============================
```

Corrida previa al fix A8 en el mismo worktree destino (migración): `290 passed in 9.65s`.

### D.5 Estado del árbol (`git status --short`)

```text
 M src/ui/config_dialog.py
 M src/ui/existencias_view.py
 M src/ui/history_view.py
 M src/ui/main_window.py
 M src/ui/menu_bar.py
 M src/ui/mini_panel.py
 M src/ui/movimientos_view.py
 M src/ui/orden_tabla.py
 M src/ui/permanencia_view.py
 M tests/test_mini_panel.py
?? docs/
?? tests/test_ui_review_a.py
?? tests/test_ui_review_b.py
```

Archivos tocados por subentrega:

- **Q-011a** (6 archivos = 4 src/ui + 1 test nuevo + informe): `src/ui/orden_tabla.py`, `src/ui/main_window.py`, `src/ui/config_dialog.py`, `src/ui/menu_bar.py`, `tests/test_ui_review_a.py`, `docs/UI_REVIEW.md`.
- **Q-011b** (8 archivos = 5 src/ui + 2 tests + informe): `src/ui/existencias_view.py`, `src/ui/movimientos_view.py`, `src/ui/history_view.py`, `src/ui/permanencia_view.py`, `src/ui/mini_panel.py`, `tests/test_ui_review_b.py`, `tests/test_mini_panel.py` (solo 2 aserciones H1), `docs/UI_REVIEW.md`.

Sin commit, sin push, sin PR.

## E. Addendum: almacén 129 en Existencias (feat/ui-mejora-columnas)

Soporte visual para almacén 129 en la vista de Existencias (solo presentación,
sin monitoreo):

- `src/models.py`: `CAMPOS_VALIDOS_POR_ALMACEN["129"] = ("disponible",)`.
- `src/services/parsers.py`: normalización de ALMACEN `"129.0"`/`"129"`/`129` →
  `"129"` una sola vez antes de `setdefault` y clave (línea 328). No trunca
  `"129.5"`.
- `src/ui/existencias_view.py`: `_columnas_para("129")` =
  `("sku", "descripcion", "um", "disponible")` sin referencias VES. La regla
  derivada de `_mostrar_referencia_ves` se conserva intacta (no se hardcodea
  `"121"`); 129 simplemente se excluye de las refs VES en `_columnas_para`.
- No hay alertas, umbrales ni WATCH_PAIRS para 129.
- `consultas.py`, `comparator.py`, `config.py`, `config_dialog.py`,
  `history_view.py`: SIN CAMBIOS.
- `README.md`: fila 129 en tabla de campos válidos + nota "visible pero no
  monitorizado"; sección de "Ver existencias" actualizada.
- `.env.example`: SIN CAMBIOS (default `S1_ALMACEN_VISTA_DEFECTO=121`).

Tests nuevos: 13 en `tests/test_campos_validos.py` (sección 19), pasando de
321 a 334 passed.
