"""Genera assets/icon.ico (icono de bandeja) con Pillow.

Crea un icono cuadrado azul con una letra "S" blanca y lo guarda en varios
tamaños comunes dentro de un archivo .ico multiresolución.

Uso:
    python scripts/gen_icon.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ICON_PATH = Path(__file__).resolve().parents[1] / "assets" / "icon.ico"
SIZES = (16, 20, 24, 32, 48, 64, 128, 256)
COLOR_FONDO = "#0078d7"  # azul Windows
COLOR_TEXTO = "#ffffff"


def _dibujar_icono(tamano: int) -> Image.Image:
    """Dibuja un icono cuadrado con una 'S' centrada."""
    img = Image.new("RGBA", (tamano, tamano), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    draw.rectangle([0, 0, tamano - 1, tamano - 1], fill=COLOR_FONDO)

    try:
        fuente_tamano = int(tamano * 0.65)
        fuente = ImageFont.truetype("arial.ttf", fuente_tamano)
    except Exception:
        fuente = ImageFont.load_default()

    texto = "S"
    bbox = draw.textbbox((0, 0), texto, font=fuente)
    ancho_texto = bbox[2] - bbox[0]
    alto_texto = bbox[3] - bbox[1]
    x = (tamano - ancho_texto) / 2 - bbox[0]
    y = (tamano - alto_texto) / 2 - bbox[1]
    draw.text((x, y), texto, font=fuente, fill=COLOR_TEXTO)

    return img


def main() -> None:
    ICON_PATH.parent.mkdir(parents=True, exist_ok=True)

    base = _dibujar_icono(max(SIZES))
    base.save(
        str(ICON_PATH),
        format="ICO",
        sizes=[(s, s) for s in SIZES],
    )
    print(f"Icono generado: {ICON_PATH} ({len(SIZES)} resoluciones)")


if __name__ == "__main__":
    main()
