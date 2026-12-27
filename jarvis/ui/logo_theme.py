"""Generación y recoloración dinámica del emblema Matriz Neural Jarvis / Ultron según la paleta del usuario."""

from __future__ import annotations

import colorsys
import logging
import math
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

logger = logging.getLogger(__name__)

_UI_DIR = Path(__file__).resolve().parent
BASE_LOGO_PNG = _UI_DIR / "jarvis_logo.png"
BASE_MANDALA_ICO = _UI_DIR / "jarvis_mandala.ico"
BASE_CHAT_ICO = _UI_DIR / "jarvis_chat.ico"
THEMED_ICO_PATH = _UI_DIR / "jarvis_mandala_themed.ico"
THEMED_STAMP_PATH = _UI_DIR / "jarvis_mandala_themed.accent"
DEFAULT_AMBER_HEX = "#f59e0b"

_LOGO_CACHE: dict[tuple[str, int], Image.Image] = {}


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (245, 158, 11)) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return fallback


def _derive_emblem_rgba_palette(accent_hex: str) -> dict[str, tuple[int, int, int]]:
    """Deriva tonos armónicos RGB (núcleo incandescente, primario, secundario plasma y profundo) desde el color del usuario."""
    r, g, b = _hex_to_rgb(accent_hex)
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)

    # Si el usuario eligió un tono neutro (blanco/gris), conservar baja saturación elegante
    is_neutral = s < 0.08
    cr, cg, cb = colorsys.hsv_to_rgb(h, 0.0 if is_neutral else max(0.14, s * 0.36), min(1.0, v * 1.18 + 0.25))
    h2 = (h + 0.082) % 1.0
    sr, sg, sb = colorsys.hsv_to_rgb(
        h if is_neutral else h2,
        0.0 if is_neutral else min(1.0, s * 0.92 + 0.08),
        min(1.0, v * 1.06 + 0.08),
    )
    h3 = (h - 0.065) % 1.0
    dr, dg, db = colorsys.hsv_to_rgb(
        h if is_neutral else h3,
        0.0 if is_neutral else min(1.0, s * 1.04),
        max(0.32, v * 0.74),
    )
    return {
        "core": (round(cr * 255), round(cg * 255), round(cb * 255)),
        "primary": (r, g, b),
        "secondary": (round(sr * 255), round(sg * 255), round(sb * 255)),
        "deep": (round(dr * 255), round(dg * 255), round(db * 255)),
    }


def _build_emblem_fibonacci_network(n_points: int = 34) -> tuple[np.ndarray, list[tuple[int, int]]]:
    pts = np.zeros((n_points, 3), dtype=np.float32)
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(n_points):
        y = 1.0 - (i / float(max(1, n_points - 1))) * 2.0
        rad = math.sqrt(max(0.0, 1.0 - y * y))
        th = golden * i
        pts[i, 0] = math.cos(th) * rad
        pts[i, 1] = y
        pts[i, 2] = math.sin(th) * rad

    # Rotar ligeramente en 3D para dar perspectiva holográfica rica
    ax, ay, az = 0.48, 0.72, 0.26
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
    x1 = x * cy + z * sy
    z1 = -x * sy + z * cy
    y2 = y * cx - z1 * sx
    z2 = y * sx + z1 * cx
    x3 = x1 * cz - y2 * sz
    y3 = x1 * sz + y2 * cz
    rot = np.stack([x3, y3, z2], axis=1)

    edges: list[tuple[int, int]] = []
    for i in range(n_points):
        dists = np.sum((rot - rot[i]) ** 2, axis=1)
        dists[i] = 999.0
        for j in np.argsort(dists)[:2]:
            a, b = (i, int(j)) if i < int(j) else (int(j), i)
            if (a, b) not in edges:
                edges.append((a, b))
    return rot, edges


_EMBLEM_PTS, _EMBLEM_EDGES = _build_emblem_fibonacci_network(36)


def render_jarvis_ultron_emblem(accent_hex: str = DEFAULT_AMBER_HEX, size: int = 512) -> Image.Image:
    """Renderiza con supersampling 3x el nuevo emblema Matriz Neural Jarvis / Ultron con el color activo del usuario."""
    clean_hex = (accent_hex or DEFAULT_AMBER_HEX).strip().lower()
    target_sz = max(16, int(size))
    cache_key = (clean_hex, target_sz)
    cached = _LOGO_CACHE.get(cache_key)
    if cached is not None:
        return cached.copy()

    # Renderizar siempre sobre lienzo maestro de alta resolución para nitidez perfecta desde 16px hasta 512px
    ss = 1024 if target_sz >= 256 else 512
    pal = _derive_emblem_rgba_palette(clean_hex)
    c_core = pal["core"]
    c_pri = pal["primary"]
    c_sec = pal["secondary"]
    c_deep = pal["deep"]

    base = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base, "RGBA")
    cx = cy = ss * 0.5
    disc_r = ss * 0.475

    # 1. Disco circular obsidiana profundo con borde sutil
    draw.ellipse(
        (cx - disc_r, cy - disc_r, cx + disc_r, cy + disc_r),
        fill=(9, 11, 16, 255),
        outline=(*c_deep, 170),
        width=max(2, ss // 150),
    )

    # 2. Resplandor radial suave de plasma en el corazón del núcleo
    glow_layer = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer, "RGBA")
    for frac, col, al in (
        (0.36, c_deep, 65),
        (0.24, c_pri, 115),
        (0.14, c_sec, 175),
        (0.075, c_core, 240),
    ):
        rr = ss * frac
        gdraw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(*col, al))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=ss * 0.038))
    base = Image.alpha_composite(base, glow_layer)
    draw = ImageDraw.Draw(base, "RGBA")

    r = ss * 0.335
    lw_thin = max(2, round(ss * 0.0042))
    lw_med = max(3, round(ss * 0.0072))
    lw_bold = max(4, round(ss * 0.0110))

    # 3. Anillos concéntricos y arcos HUD segmentados contrarrotantes
    for mul, col, al in ((1.22, c_deep, 95), (0.98, c_pri, 130), (0.56, c_sec, 95)):
        rr = r * mul
        draw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(*col, al), width=lw_thin)

    for q in range(4):
        rr1 = r * 1.02
        a0 = 18 + q * 90
        draw.arc(
            (cx - rr1, cy - rr1, cx + rr1, cy + rr1),
            start=a0,
            end=a0 + 46,
            fill=(*c_pri, 235),
            width=lw_bold,
        )
        rr2 = r * 0.81
        b0 = 52 + q * 90
        draw.arc(
            (cx - rr2, cy - rr2, cx + rr2, cy + rr2),
            start=b0,
            end=b0 + 50,
            fill=(*c_sec, 215),
            width=lw_med,
        )

    # 4. Ecualizador circular de 48 barras armónicas (firma visual del modelo Jarvis/Ultron)
    n_bars = 48
    for i in range(n_bars):
        ang = (i / n_bars) * math.tau
        # Envolvente espectral estética simétrica
        wave = 0.42 + 0.34 * abs(math.sin(ang * 3.0)) + 0.24 * abs(math.cos(ang * 6.0 + 0.4))
        ca, sa = math.cos(ang), math.sin(ang)
        r_in = r * 1.05
        r_out = r_in + r * (0.055 + 0.20 * wave)
        col_bar = (*c_core, 240) if wave > 0.72 else (*c_pri, 205)
        draw.line(
            (cx + ca * r_in, cy + sa * r_in, cx + ca * r_out, cy + sa * r_out),
            fill=col_bar,
            width=lw_med,
        )

    # 5. Curvas paramétricas sagradas Rodonea / Hipotrocoide (simetrías D_12, D_8 y D_6)
    for k_sym, rad_mul, ph, col, al, w in (
        (12, 0.90, 0.15, c_sec, 195, lw_thin),
        (8, 0.68, -0.32, c_pri, 225, lw_med),
        (6, 0.45, 0.50, c_core, 245, lw_med),
    ):
        pts: list[tuple[float, float]] = []
        steps = 160
        for s in range(steps + 1):
            th = (s / steps) * math.tau
            mod = 0.76 + 0.16 * math.cos(k_sym * th + ph * 2.0) + 0.08 * math.sin(2 * k_sym * th - ph * 1.5)
            rr = r * rad_mul * mod
            pts.append((cx + math.cos(th + ph * 0.4) * rr, cy + math.sin(th + ph * 0.4) * rr))
        draw.line(pts, fill=(*col, al), width=w, joint="curve")

    # 6. Red sináptica 3D Fibonacci proyectada (filamentos y nodos neuronales luminosos)
    net_r = r * 0.78
    px = cx + _EMBLEM_PTS[:, 0] * net_r
    py = cy + _EMBLEM_PTS[:, 1] * net_r
    pz = _EMBLEM_PTS[:, 2]

    for idx_e, (i, j) in enumerate(_EMBLEM_EDGES):
        z_avg = 0.5 * (float(pz[i]) + float(pz[j]))
        is_fire = idx_e % 5 == 0
        col_e = (*c_core, 235) if is_fire else ((*c_pri, 175) if z_avg > 0.05 else (*c_deep, 105))
        draw.line((float(px[i]), float(py[i]), float(px[j]), float(py[j])), fill=col_e, width=lw_med if is_fire else lw_thin)

    for i in range(len(_EMBLEM_PTS)):
        z = float(pz[i])
        nr = max(2.0, ss * (0.0085 if z > 0.2 else 0.0058))
        ncol = (*c_core, 255) if z > 0.22 else ((*c_sec, 225) if z > -0.15 else (*c_deep, 150))
        draw.ellipse((float(px[i]) - nr, float(py[i]) - nr, float(px[i]) + nr, float(py[i]) + nr), fill=ncol)

    # 7. Núcleo central incandescente de alta definición (legible incluso a 16x16 px)
    core_outer = r * 0.19
    core_inner = r * 0.095
    draw.ellipse(
        (cx - core_outer, cy - core_outer, cx + core_outer, cy + core_outer),
        fill=(*c_pri, 165),
        outline=(*c_core, 245),
        width=lw_med,
    )
    draw.ellipse(
        (cx - core_inner, cy - core_inner, cx + core_inner, cy + core_inner),
        fill=(255, 252, 245, 255),
    )

    out = base.resize((target_sz, target_sz), Image.Resampling.LANCZOS)
    if len(_LOGO_CACHE) > 32:
        _LOGO_CACHE.clear()
    _LOGO_CACHE[cache_key] = out
    return out.copy()


def recolor_logo_image(accent_hex: str, size: Optional[int] = None) -> Optional[Image.Image]:
    """Devuelve el emblema Matriz Neural Jarvis / Ultron coloreado dinámicamente con el acento del usuario."""
    target_sz = int(size) if size is not None else 512
    try:
        return render_jarvis_ultron_emblem(accent_hex or DEFAULT_AMBER_HEX, size=target_sz)
    except Exception as exc:
        logger.debug("Fallo renderizando emblema dinámico: %s", exc)
        if BASE_LOGO_PNG.exists():
            im = Image.open(BASE_LOGO_PNG).convert("RGBA")
            return im.resize((target_sz, target_sz), Image.Resampling.LANCZOS) if size else im
        return None


def regenerate_base_logo_assets() -> None:
    """Actualiza jarvis_logo.png, jarvis_mandala.ico y jarvis_chat.ico en disco con el nuevo emblema Jarvis/Ultron."""
    im512 = render_jarvis_ultron_emblem(DEFAULT_AMBER_HEX, size=512)
    im512.save(str(BASE_LOGO_PNG), format="PNG")
    im256 = im512.resize((256, 256), Image.Resampling.LANCZOS)
    ico_sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    im256.save(str(BASE_MANDALA_ICO), format="ICO", sizes=ico_sizes)
    im256.save(str(BASE_CHAT_ICO), format="ICO", sizes=ico_sizes)


def ensure_themed_icon_file(accent_hex: str, force: bool = False) -> Path:
    """Genera y guarda jarvis_mandala_themed.ico con el nuevo emblema Jarvis/Ultron en el color elegido."""
    clean_hex = (accent_hex or DEFAULT_AMBER_HEX).strip().lower()
    stamp_val = f"ultron_v2:{clean_hex}"

    if not force and THEMED_ICO_PATH.exists() and THEMED_STAMP_PATH.exists():
        try:
            if THEMED_STAMP_PATH.read_text(encoding="utf-8").strip().lower() == stamp_val:
                return THEMED_ICO_PATH
        except Exception:
            pass

    im = recolor_logo_image(clean_hex, size=256)
    if im is None:
        return BASE_MANDALA_ICO

    try:
        sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
        im.save(str(THEMED_ICO_PATH), format="ICO", sizes=sizes)
        THEMED_STAMP_PATH.write_text(stamp_val, encoding="utf-8")
        return THEMED_ICO_PATH
    except Exception as exc:
        logger.debug("No se pudo generar ícono temático: %s", exc)
        return BASE_MANDALA_ICO
