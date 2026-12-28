"""Tokens semánticos de color (pares light/dark) para la UI de stock-watch.

Import-time puro: solo stdlib. No importa tkinter, customtkinter ni src.* a
nivel de módulo, así que se puede importar en procesos sin pantalla y no
trae dependencias gráficas al cargar.

`color(token, modo)` resuelve el hex oscuro (render actual) por defecto y
respetando `modo_actual()` (appearance mode de CTk) cuando modo es None.
`color_ctk(widget, subclave, ...)` lee defensivamente `ctk.ThemeManager.theme`
sin lanzar nunca (devuelve `fallback`).
"""

from __future__ import annotations

# ── Tokens semánticos (light, dark) ──────────────────────────────────────
# Los valores dark reproducen literalmente los literales hex de la UI actual,
# por lo que el render en modo oscuro es IDÉNTICO al de antes del cambio.
TOKENS: dict[str, tuple[str, str]] = {
    "fondo_neutro": ("#eeeeee", "#2b2b2b"),
    "fondo_encabezado": ("#d9d9d9", "#1f1f1f"),
    "fondo_no_leida": ("#d6e6f7", "#243447"),
    "texto_primario": ("#1a1a1a", "#ffffff"),
    "texto_secundario": ("#4d4d4d", "#aaaaaa"),
    "texto_tenue": ("#595959", "#888888"),
    "texto_ayuda": ("#525252", "#666666"),
    "exito": ("#0e7a3e", "#00cc66"),
    "error": ("#c62828", "#ff4444"),
    "naranja_estado": ("#a34d00", "#ff8800"),
    "ambar": ("#8a5a00", "#ffaa00"),
    "amarillo_aviso": ("#7d6200", "#ffcc00"),
    "seleccion": ("#0067b8", "#0078d7"),
    "badge_fondo": ("#d32f2f", "#d32f2f"),
}

# Índice del par (light, dark) por modo resuelto.
_IDX_LIGHT = 0
_IDX_DARK = 1


def _modulo_ctk():
    """Devuelve el módulo `customtkinter` si está importado, o None.

    La importación se hace dentro de la función (no a nivel de módulo) para
    respetar `sys.modules` en cada llamada y permitir monkeypatchear
    `tema._modulo_ctk` en tests sin romper el import-time de `tema.py`.
    """
    try:
        import customtkinter  # noqa: WPS433 - import condicional intencional

        return customtkinter
    except Exception:
        return None


def _resolver_modo(modo: str | None) -> str:
    """Resuelve `modo` a "light" o "dark".

    - modo None -> modo_actual()
    - modo str -> strip().lower(); "light" -> light, cualquier otro valor -> dark
    - modo no-str (int, etc.) -> dark
    """
    if modo is None:
        return modo_actual()
    if isinstance(modo, str):
        modo_normalizado = modo.strip().lower()
        if modo_normalizado == "light":
            return "light"
    return "dark"


def modo_actual() -> str:
    """Modo de apariencia actual: "light" solo si CTk dice "light" (case-insensitive).

    Cualquier otro valor ("Dark", "System", None, excepción, CTk ausente) -> "dark".
    """
    ctk = _modulo_ctk()
    if ctk is None:
        return "dark"
    getter = getattr(ctk, "get_appearance_mode", None)
    if getter is None:
        return "dark"
    try:
        resultado = getter()
    except Exception:
        return "dark"
    if isinstance(resultado, str) and resultado.strip().lower() == "light":
        return "light"
    return "dark"


def color(token: str, modo: str | None = None) -> str:
    """Devuelve el hex del `token` para el `modo` dado.

    - token inexistente -> KeyError descriptivo (incluye el token pedido).
    - modo None -> modo_actual().
    - modo "light" -> par[0]; cualquier otro valor -> par[1] (dark por defecto).
    - Nunca llama a _modulo_ctk/ modo_actual cuando modo es explícito.
    """
    if token not in TOKENS:
        raise KeyError(f"token de color desconocido: {token!r}")
    par = TOKENS[token]
    modo_resuelto = _resolver_modo(modo)
    if modo_resuelto == "light":
        return par[_IDX_LIGHT]
    return par[_IDX_DARK]


def color_ctk(
    widget: str,
    subclave: str,
    modo: str | None = None,
    fallback: str | None = None,
) -> str | None:
    """Lee defensivamente `ctk.ThemeManager.theme[widget][subclave]`.

    - list/tuple de largo exactamente 2 -> elige índice 0 (light) o 1 (dark)
      según el modo resuelto; si el elemento elegido es str lo devuelve, si no fallback.
    - valor directo str (ej. "transparent") -> lo devuelve tal cual.
    - cualquier otra cosa -> fallback (default None), sin lanzar nunca.
    """
    modo_resuelto = _resolver_modo(modo)
    indice = _IDX_LIGHT if modo_resuelto == "light" else _IDX_DARK

    try:
        ctk = _modulo_ctk()
        if ctk is None:
            return fallback
        theme_manager = getattr(ctk, "ThemeManager", None)
        if theme_manager is None:
            return fallback
        theme = getattr(theme_manager, "theme", None)
        if not isinstance(theme, dict):
            return fallback
        widget_theme = theme.get(widget)
        if not isinstance(widget_theme, dict):
            return fallback
        valor = widget_theme.get(subclave)
    except Exception:
        return fallback

    if isinstance(valor, (list, tuple)) and len(valor) == 2:
        elegido = valor[indice]
        return elegido if isinstance(elegido, str) else fallback
    if isinstance(valor, str):
        return valor
    return fallback
