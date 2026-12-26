"""Recoloración dinámica del emblema mandala según la paleta de colores del usuario."""

from __future__ import annotations

import colorsys
import logging
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

_UI_DIR = Path(__file__).resolve().parent
BASE_LOGO_PNG = _UI_DIR / "jarvis_logo.png"
BASE_MANDALA_ICO = _UI_DIR / "jarvis_mandala.ico"
THEMED_ICO_PATH = _UI_DIR / "jarvis_mandala_themed.ico"
THEMED_STAMP_PATH = _UI_DIR / "jarvis_mandala_themed.accent"
DEFAULT_AMBER_HEX = "#f59e0b"


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (
                int(s[0:2], 16) / 255.0,
                int(s[2:4], 16) / 255.0,
                int(s[4:6], 16) / 255.0,
            )
        except ValueError:
            pass
    return (245 / 255.0, 158 / 255.0, 11 / 255.0)


def recolor_logo_image(accent_hex: str, size: Optional[int] = None) -> Optional[Image.Image]:
    """Recolorea jarvis_logo.png hacia el color de acento elegido preservando luminancia y transparencia."""
    if not BASE_LOGO_PNG.exists():
        return None
    try:
        im = Image.open(BASE_LOGO_PNG).convert("RGBA")
    except Exception as exc:
        logger.debug("No se pudo abrir jarvis_logo.png: %s", exc)
        return None

    clean_hex = (accent_hex or DEFAULT_AMBER_HEX).strip().lower()
    if clean_hex != DEFAULT_AMBER_HEX:
        tr, tg, tb = _hex_to_rgb01(clean_hex)
        th, ts, _tv = colorsys.rgb_to_hsv(tr, tg, tb)
        # Matiz ámbar original aproximado (~38° / 360°)
        base_h = colorsys.rgb_to_hsv(245 / 255.0, 158 / 255.0, 11 / 255.0)[0]

        arr = np.asarray(im, dtype=np.float32) / 255.0
        rgb = arr[..., :3]
        alpha = arr[..., 3:4]

        r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
        cmax = np.maximum(np.maximum(r, g), b)
        cmin = np.minimum(np.minimum(r, g), b)
        delta = cmax - cmin

        # Conversión vectorizada RGB -> HSV
        hue = np.zeros_like(cmax)
        mask = delta > 1e-6
        rm = mask & (cmax == r)
        gm = mask & (cmax == g)
        bm = mask & (cmax == b)
        hue[rm] = np.mod((g[rm] - b[rm]) / delta[rm], 6.0) / 6.0
        hue[gm] = (((b[gm] - r[gm]) / delta[gm]) + 2.0) / 6.0
        hue[bm] = (((r[bm] - g[bm]) / delta[bm]) + 4.0) / 6.0

        sat = np.zeros_like(cmax)
        sat[cmax > 1e-6] = delta[cmax > 1e-6] / cmax[cmax > 1e-6]
        val = cmax

        # Desplazar matiz manteniendo variación natural del mandala
        new_h = np.mod(hue + (th - base_h), 1.0)
        # Si el color elegido es casi neutro (blanco/gris), desaturar suavemente
        sat_scale = min(1.35, max(0.0, ts / 0.85))
        new_s = np.clip(sat * sat_scale, 0.0, 1.0)
        new_v = val

        # HSV -> RGB vectorizado
        h6 = new_h * 6.0
        hi = np.floor(h6).astype(np.int32) % 6
        f = h6 - np.floor(h6)
        p = new_v * (1.0 - new_s)
        q = new_v * (1.0 - f * new_s)
        t = new_v * (1.0 - (1.0 - f) * new_s)

        nr = np.select([hi == 0, hi == 1, hi == 2, hi == 3, hi == 4, hi == 5], [new_v, q, p, p, t, new_v])
        ng = np.select([hi == 0, hi == 1, hi == 2, hi == 3, hi == 4, hi == 5], [t, new_v, new_v, q, p, p])
        nb = np.select([hi == 0, hi == 1, hi == 2, hi == 3, hi == 4, hi == 5], [p, p, t, new_v, new_v, q])

        out_rgb = np.stack([nr, ng, nb], axis=-1)
        # Dejar píxeles muy oscuros (fondo obsidian) intactos para no ensuciar el contraste
        lum_mask = (val > 0.06)[..., None]
        final_rgb = np.where(lum_mask, out_rgb, rgb)
        out = np.concatenate([final_rgb, alpha], axis=-1)
        im = Image.fromarray(np.clip(out * 255.0, 0, 255).astype(np.uint8), mode="RGBA")

    if size is not None:
        im = im.resize((size, size), Image.Resampling.LANCZOS)
    return im


def ensure_themed_icon_file(accent_hex: str, force: bool = False) -> Path:
    """Genera y guarda jarvis_mandala_themed.ico con el color de acento elegido (multi-resolución)."""
    clean_hex = (accent_hex or DEFAULT_AMBER_HEX).strip().lower()
    if clean_hex == DEFAULT_AMBER_HEX and BASE_MANDALA_ICO.exists():
        return BASE_MANDALA_ICO

    if not force and THEMED_ICO_PATH.exists() and THEMED_STAMP_PATH.exists():
        try:
            if THEMED_STAMP_PATH.read_text(encoding="utf-8").strip().lower() == clean_hex:
                return THEMED_ICO_PATH
        except Exception:
            pass

    im = recolor_logo_image(clean_hex, size=256)
    if im is None:
        return BASE_MANDALA_ICO

    try:
        sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
        im.save(str(THEMED_ICO_PATH), format="ICO", sizes=sizes)
        THEMED_STAMP_PATH.write_text(clean_hex, encoding="utf-8")
        return THEMED_ICO_PATH
    except Exception as exc:
        logger.debug("No se pudo generar ícono temático: %s", exc)
        return BASE_MANDALA_ICO
