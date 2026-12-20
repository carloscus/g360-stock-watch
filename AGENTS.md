<!-- g360:agents:begin -->
# AGENTS.md — g360-stock-watch

App desktop Python + customtkinter para monitoreo de stock CIPSA. Descarga XLS de appweb cada 10 min, compara vs baseline, detecta transferencias y alertas predespacho. SQLite histórico. App de **bandeja del sistema** (system tray) con umbrales híbridos (absoluto + porcentual).

## Verificación

Un solo comando deja el repo listo y verifica que todo esté en verde:

```powershell
uv sync --extra dev
uv run pytest
```

- Stack: python (pip) + customtkinter, pystray + Pillow (bandeja)
- Tests: pytest en `tests/`
- Requiere Windows para `plyer` toast y `winsound` (en Linux/macOS usa fallback de log)

## Instalación

```powershell
uv sync --extra dev
uv run python main.py
```

## Estructura

- `src/` — código fuente (config, models, database, services, scheduler, ui, tray)
- `scripts/gen_icon.py` — generación del icono de bandeja (assets/icon.ico)
- `assets/icon.ico` — icono de bandeja versionado
- `tests/` — tests de unidad con fixtures locales
- `data/` — base de datos SQLite (creada al correr)
- `main.py` — punto de entrada (scheduler + tray, sin ventana inicial)
- `.env.example` — variables de entorno (prefijo `S1_`)

## Comportamiento de bandeja (v2)

- Al ejecutar `main.py`, la app **no abre ventana**: vive en la bandeja del sistema.
- El inicio con Windows se expone como check "Activar con Windows" en el menú de
  bandeja y como check "Iniciar automáticamente con Windows (al iniciar sesión)"
  en Configuración; escribe en `HKCU\...\Run` (sin admin) y lanza
  `wscript.exe start.vbs`, que usa `.venv\Scripts\python.exe` directamente
  (sin red ni `uv`).
- Icono en bandeja con tooltip "Stock Watch — Monitoreo de almacenes" y badge de alertas no leídas.
- Click izquierdo en el icono: abre la ventana de alertas.
- Click derecho: menú contextual (Más ▸ Configuración / Resetear baseline / Ver alertas / Histórico / Permanencia en 121, Salir).
- Cerrar ventana (X): withdraw (oculta), no destroy. La app sigue en bandeja.
- Salir (menú): detiene scheduler → detiene tray → cierra root → cierra DB.
- Si pystray no está disponible, la app funciona en modo scheduler-only.
- Click en el cuerpo de un toast nativo de Windows abre la ventana de alertas
  (`tray.abrir_alertas()`). Si el backend nativo no está disponible, se usa
  plyer (sin click en el cuerpo).
- **Señales nuevas**: `INGRESO_APT` (stock entra a 40), `INGRESO_VES_EXTERNO`
  (stock entra a VES no explicado por caída 40/121) y `ENVIO_VES_121` (envío a
  inspección VES→121, sin toast). Los 2 ingresos generan toast + sonido;
  ENVIO_VES_121 solo se registra.
- **Mini panel**: ítem "Mini panel" en el menú del tray abre una ventana
  compacta (400x300) con estado del scheduler, contador de no leídas, última
  actualización, últimas 5 alertas y botones de acceso a alertas / movimientos
  / existencias. Cerrar (X) la oculta (withdraw), no la destruye.

## Convenciones

- Tests con `pytest` en `tests/`.
- Dependencias declaradas en `pyproject.toml` / `requirements.txt`, fijadas en `uv.lock`.
- Comentarios que expliquen el *por qué*, no el *qué*.
- Tests honestos: nada de `it.skip`, `pytest.mark.skip`, `xfail` ni `assert true` para forzar verde.

## Reglas de este repo

- **Autosuficiente**: `git clone` + el comando de verificación debe dejar los tests en verde, sin red y sin intervención humana.
- **Tests honestos**: nada de `it.skip`, `pytest.mark.skip`, `xfail` ni `assert true` para forzar verde.
- **Entorno declarativo**: toda variable de entorno va en `.env.example` con un default seguro.
- **Sin paths de tu máquina**: nada de rutas absolutas locales ni secretos en el código.
- **Evidencia**: al entregar, reportá el comando que corriste y su salida. Si no pudiste verificar, decilo.
<!-- g360:agents:end -->
