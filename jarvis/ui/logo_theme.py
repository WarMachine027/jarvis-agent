"""Generación y recoloración dinámica del emblema del proyecto según el MODELO MATEMÁTICO y la PALETA elegidos por el usuario.

Todos los 17 modelos activos de `jarvis/ui/neural_mandala.py` son 100% compatibles como logo/ícono de:
- Cabecera de Studio
- Ventana y barra de tareas de Windows 11
- Los 17 modales
- Ícono 24/7 de la bandeja del sistema
- Acceso directo único del Escritorio (`Asistente de IA Local.lnk`)
"""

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
_PROJECT_ROOT = _UI_DIR.parent.parent
BASE_LOGO_PNG = _UI_DIR / "jarvis_logo.png"
BASE_MANDALA_ICO = _UI_DIR / "jarvis_mandala.ico"
BASE_CHAT_ICO = _UI_DIR / "jarvis_chat.ico"
THEMED_ICO_PATH = _UI_DIR / "jarvis_mandala_themed.ico"
THEMED_STAMP_PATH = _UI_DIR / "jarvis_mandala_themed.accent"
DEFAULT_AMBER_HEX = "#f59e0b"
DEFAULT_MODE = "jarvis_ultron"

_LOGO_CACHE: dict[tuple[str, str, int], Image.Image] = {}


def get_active_mandala_mode_from_config() -> str:
    """Lee `ui.mandala_mode` desde `config.yaml` si existe (para tray y scripts externos)."""
    cfg_path = _PROJECT_ROOT / "config.yaml"
    if not cfg_path.exists():
        return DEFAULT_MODE
    try:
        import yaml

        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        mode = str((data.get("ui") or {}).get("mandala_mode") or DEFAULT_MODE).strip().lower()
        return DEFAULT_MODE if mode in ("", "off") else mode
    except Exception:
        return DEFAULT_MODE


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


def _rot3d(pts: np.ndarray, ax: float, ay: float, az: float) -> np.ndarray:
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
    x1, z1 = x * cy + z * sy, -x * sy + z * cy
    y2, z2 = y * cx - z1 * sx, y * sx + z1 * cx
    x3, y3 = x1 * cz - y2 * sz, x1 * sz + y2 * cz
    return np.stack([x3, y3, z2], axis=1)


def _fib_sphere(n_points: int = 36) -> tuple[np.ndarray, list[tuple[int, int]]]:
    pts = np.zeros((n_points, 3), dtype=np.float32)
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(n_points):
        y = 1.0 - (i / float(max(1, n_points - 1))) * 2.0
        rad = math.sqrt(max(0.0, 1.0 - y * y))
        th = golden * i
        pts[i] = (math.cos(th) * rad, y, math.sin(th) * rad)
    rot = _rot3d(pts, 0.48, 0.72, 0.26)
    edges: list[tuple[int, int]] = []
    for i in range(n_points):
        dists = np.sum((rot - rot[i]) ** 2, axis=1)
        dists[i] = 999.0
        for j in np.argsort(dists)[:2]:
            a, b = (i, int(j)) if i < int(j) else (int(j), i)
            if (a, b) not in edges:
                edges.append((a, b))
    return rot, edges


_EMBLEM_PTS, _EMBLEM_EDGES = _fib_sphere(36)
_ORB_PTS, _ = _fib_sphere(76)


def _lorenz_pts(n_steps: int = 360) -> np.ndarray:
    sigma, rho, beta, dt = 10.0, 28.0, 8.0 / 3.0, 0.011
    x, y, z = 0.1, 0.0, 0.0

    def _d(px: float, py: float, pz: float) -> tuple[float, float, float]:
        return sigma * (py - px), px * (rho - pz) - py, px * py - beta * pz

    for _ in range(220):
        k = _d(x, y, z)
        x, y, z = x + k[0] * dt, y + k[1] * dt, z + k[2] * dt
    arr = np.zeros((n_steps, 3), dtype=np.float32)
    for i in range(n_steps):
        k1 = _d(x, y, z)
        k2 = _d(x + 0.5 * dt * k1[0], y + 0.5 * dt * k1[1], z + 0.5 * dt * k1[2])
        k3 = _d(x + 0.5 * dt * k2[0], y + 0.5 * dt * k2[1], z + 0.5 * dt * k2[2])
        k4 = _d(x + dt * k3[0], y + dt * k3[1], z + dt * k3[2])
        x += (dt / 6.0) * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0])
        y += (dt / 6.0) * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1])
        z += (dt / 6.0) * (k1[2] + 2 * k2[2] + 2 * k3[2] + k4[2])
        arr[i] = (x, y, z)
    arr -= np.mean(arr, axis=0, keepdims=True)
    return arr / (float(np.max(np.linalg.norm(arr, axis=1))) or 1.0)


_LORENZ_PTS = _lorenz_pts(360)


def _draw_core(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, c_pri: tuple[int, int, int], c_core: tuple[int, int, int], lw_med: int) -> None:
    co, ci = r * 0.17, r * 0.085
    draw.ellipse((cx - co, cy - co, cx + co, cy + co), fill=(*c_pri, 165), outline=(*c_core, 245), width=lw_med)
    draw.ellipse((cx - ci, cy - ci, cx + ci, cy + ci), fill=(255, 252, 245, 255))


def _draw_eq_ring(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, c_pri: tuple[int, int, int], c_core: tuple[int, int, int], lw_med: int, n_bars: int = 48) -> None:
    for i in range(n_bars):
        ang = (i / n_bars) * math.tau
        wave = 0.42 + 0.34 * abs(math.sin(ang * 3.0)) + 0.24 * abs(math.cos(ang * 6.0 + 0.4))
        ca, sa = math.cos(ang), math.sin(ang)
        ri = r * 1.05
        ro = ri + r * (0.05 + 0.19 * wave)
        draw.line((cx + ca * ri, cy + sa * ri, cx + ca * ro, cy + sa * ro), fill=(*c_core, 240) if wave > 0.72 else (*c_pri, 200), width=lw_med)


def render_emblem_for_mode(mode: str = DEFAULT_MODE, accent_hex: str = DEFAULT_AMBER_HEX, size: int = 512) -> Image.Image:
    """Renderiza con supersampling de alta resolución cualquiera de los 17 modelos matemáticos como logo/ícono."""
    clean_hex = (accent_hex or DEFAULT_AMBER_HEX).strip().lower()
    clean_mode = (mode or DEFAULT_MODE).strip().lower()
    if clean_mode == "off":
        clean_mode = DEFAULT_MODE
    target_sz = max(16, int(size))
    cache_key = (clean_mode, clean_hex, target_sz)
    cached = _LOGO_CACHE.get(cache_key)
    if cached is not None:
        return cached.copy()

    ss = 768 if target_sz >= 256 else 384
    pal = _derive_emblem_rgba_palette(clean_hex)
    c_core, c_pri, c_sec, c_deep = pal["core"], pal["primary"], pal["secondary"], pal["deep"]

    base = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base, "RGBA")
    cx = cy = ss * 0.5
    disc_r = ss * 0.475

    # Disco circular obsidiana base + aro sutil del tema
    draw.ellipse((cx - disc_r, cy - disc_r, cx + disc_r, cy + disc_r), fill=(9, 11, 16, 255), outline=(*c_deep, 175), width=max(2, ss // 140))

    # Resplandor radial suave
    glow = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow, "RGBA")
    for frac, col, al in ((0.35, c_deep, 65), (0.23, c_pri, 110), (0.13, c_sec, 170), (0.07, c_core, 235)):
        rr = ss * frac
        gdraw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(*col, al))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=ss * 0.036))
    base = Image.alpha_composite(base, glow)
    draw = ImageDraw.Draw(base, "RGBA")

    r = ss * 0.34
    lw_thin = max(2, round(ss * 0.0046))
    lw_med = max(3, round(ss * 0.0078))
    lw_bold = max(4, round(ss * 0.0115))

    m = clean_mode
    if m == "classic_logo":
        for mul, col, al in ((1.14, c_deep, 120), (1.02, c_pri, 165)):
            rr = r * mul
            for s in range(12):
                a0 = s * 30 + (8 if mul > 1.05 else 0)
                draw.arc((cx - rr, cy - rr, cx + rr, cy + rr), start=a0, end=a0 + 18, fill=(*col, al), width=lw_med)

        def _star_poly(n_pts: int, step_k: int, rad: float, rot: float, col: tuple[int, int, int], al: int, w: int) -> None:
            g = math.gcd(n_pts, step_k)
            per = n_pts // g
            for comp in range(g):
                pts = [(cx + math.cos(((comp + mi * step_k) % n_pts) / n_pts * math.tau + rot) * rad,
                        cy + math.sin(((comp + mi * step_k) % n_pts) / n_pts * math.tau + rot) * rad) for mi in range(per + 1)]
                draw.line(pts, fill=(*col, al), width=w)

        _star_poly(12, 5, r * 1.02, 0.0, c_deep, 195, lw_thin)
        _star_poly(12, 5, r * 0.94, 0.14, c_pri, 225, lw_med)
        _star_poly(12, 4, r * 0.76, 0.25, c_sec, 220, lw_med)
        _star_poly(12, 3, r * 0.56, 0.12, c_core, 240, lw_thin)
        lotus = [(cx + math.cos(i / 24.0 * math.tau) * (r * (0.37 if i % 2 == 0 else 0.19)),
                  cy + math.sin(i / 24.0 * math.tau) * (r * (0.37 if i % 2 == 0 else 0.19))) for i in range(25)]
        draw.polygon(lotus, fill=(*c_pri, 45), outline=(*c_core, 245), width=lw_med)
        for i in range(60):
            ang = i * 2.39996
            rad = r * (0.28 + 0.72 * math.sqrt((i + 0.5) / 60.0))
            pr = max(2.0, ss * (0.004 + (i % 3) * 0.002))
            px, py = cx + math.cos(ang) * rad, cy + math.sin(ang) * rad
            draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(*(c_core if i % 2 == 0 else c_sec), 225))
        _draw_core(draw, cx, cy, r, c_pri, c_core, lw_med)

    elif m == "kaleidoscope":
        _draw_eq_ring(draw, cx, cy, r, c_pri, c_core, lw_med)
        for layer, (mul, col, ph) in enumerate(((0.92, c_deep, 0.0), (0.72, c_pri, 0.22), (0.50, c_sec, -0.18), (0.30, c_core, 0.35))):
            ri, ro = r * mul * 0.30, r * mul * 0.96
            sp = (math.tau / 10.0) * 0.38
            rm = 0.52 * (ri + ro)
            for s in range(10):
                am = (s / 10.0) * math.tau + ph
                pts = [(cx + math.cos(am) * ri, cy + math.sin(am) * ri),
                       (cx + math.cos(am - sp) * rm, cy + math.sin(am - sp) * rm),
                       (cx + math.cos(am) * ro, cy + math.sin(am) * ro),
                       (cx + math.cos(am + sp) * rm, cy + math.sin(am + sp) * rm)]
                draw.polygon(pts, fill=(*col, 32), outline=(*col, 175 + layer * 20), width=lw_thin)
        _draw_core(draw, cx, cy, r * 0.9, c_pri, c_core, lw_med)

    elif m == "neural_orb":
        for tilt, col in ((0.42, c_pri), (-0.48, c_sec)):
            pts = []
            for s in range(65):
                th = (s / 64.0) * math.tau
                rx, ry = math.cos(th) * r * 1.12, math.sin(th) * r * 1.12 * math.sin(tilt)
                pts.append((cx + rx * math.cos(tilt * 0.7) - ry * math.sin(tilt * 0.7),
                            cy + rx * math.sin(tilt * 0.7) + ry * math.cos(tilt * 0.7)))
            draw.line(pts, fill=(*col, 215), width=lw_med)
        order = np.argsort(_ORB_PTS[:, 2])
        for idx in order:
            dt = (float(_ORB_PTS[idx, 2]) + 1.0) * 0.5
            px = cx + float(_ORB_PTS[idx, 0]) * r * 0.92
            py = cy + float(_ORB_PTS[idx, 1]) * r * 0.92
            pr = max(2.0, ss * (0.004 + dt * 0.009))
            col = c_core if dt > 0.72 else (c_pri if dt > 0.38 else c_deep)
            draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(*col, int(110 + dt * 145)))
        _draw_core(draw, cx, cy, r * 0.8, c_pri, c_core, lw_med)

    elif m == "arc_reactor":
        for mul, col, w in ((1.14, c_deep, lw_bold), (1.01, c_pri, lw_bold), (0.68, c_sec, lw_med)):
            rr = r * mul
            draw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(*col, 225), width=w)
        for i in range(10):
            ang = (i / 10.0) * math.tau
            ri, ro = r * 0.70, r * 0.99
            al_a, ar_a = ang - 0.15, ang + 0.15
            pts = [(cx + math.cos(al_a) * ri, cy + math.sin(al_a) * ri),
                   (cx + math.cos(al_a) * ro, cy + math.sin(al_a) * ro),
                   (cx + math.cos(ar_a) * ro, cy + math.sin(ar_a) * ro),
                   (cx + math.cos(ar_a) * ri, cy + math.sin(ar_a) * ri)]
            draw.polygon(pts, fill=(*c_pri, 110), outline=(*c_core, 235), width=lw_thin)
        for mul, ph, col, w in ((0.62, 0.0, c_core, lw_bold), (0.45, math.pi / 3.0, c_sec, lw_med)):
            tri = [(cx + math.cos(k / 3.0 * math.tau + math.pi / 2.0 + ph) * r * mul,
                    cy + math.sin(k / 3.0 * math.tau + math.pi / 2.0 + ph) * r * mul) for k in range(3)]
            draw.polygon(tri, fill=(*col, 35), outline=(*col, 245), width=w)
        _draw_core(draw, cx, cy, r * 1.05, c_pri, c_core, lw_med)

    elif m == "hypercube_tesseract":
        verts = np.array([[x, y, z, w] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1) for w in (-1, 1)], dtype=np.float32)
        edges = [(i, j) for i in range(16) for j in range(i + 1, 16) if int(np.sum(np.abs(verts[i] - verts[j]) > 0.1)) == 1]
        a_xw, a_yz = 0.55, 0.42
        px, py, pw = [], [], []
        for i in range(16):
            x, y, z, w = [float(v) for v in verts[i]]
            x1, w1 = x * math.cos(a_xw) - w * math.sin(a_xw), x * math.sin(a_xw) + w * math.cos(a_xw)
            y1, z1 = y * math.cos(a_yz) - z * math.sin(a_yz), y * math.sin(a_yz) + z * math.cos(a_yz)
            f = 2.0 / max(1.2, 2.9 - w1) * (2.5 / max(1.2, 3.4 - z1))
            px.append(cx + x1 * f * r * 0.72)
            py.append(cy + y1 * f * r * 0.72)
            pw.append(w1)
        for i, j in edges:
            wa = 0.5 * (pw[i] + pw[j])
            col = c_core if wa > 0.4 else (c_pri if wa > 0.0 else c_sec)
            draw.line((px[i], py[i], px[j], py[j]), fill=(*col, 235 if wa > 0.1 else 150), width=lw_med if wa > 0.1 else lw_thin)
        for i in range(16):
            vr = ss * 0.009
            draw.ellipse((px[i] - vr, py[i] - vr, px[i] + vr, py[i] + vr), fill=(*c_core, 255))
        _draw_core(draw, cx, cy, r * 0.55, c_pri, c_core, lw_med)

    elif m == "lorenz_attractor":
        rot = _rot3d(_LORENZ_PTS, 0.65, 0.35, 0.25)
        n = len(rot)
        for i in range(0, n - 1, 2):
            col = c_core if i > n * 0.75 else (c_pri if float(rot[i, 2]) > 0 else c_sec)
            draw.line((cx + float(rot[i, 0]) * r * 1.15, cy + float(rot[i, 1]) * r * 1.15,
                       cx + float(rot[min(n - 1, i + 2), 0]) * r * 1.15, cy + float(rot[min(n - 1, i + 2), 1]) * r * 1.15),
                      fill=(*col, 230 if i > n * 0.4 else 160), width=lw_med)
        _draw_core(draw, cx, cy, r * 0.55, c_pri, c_core, lw_med)

    elif m == "lissajous":
        draw.ellipse((cx - r * 1.08, cy - r * 1.08, cx + r * 1.08, cy + r * 1.08), outline=(*c_deep, 145), width=lw_thin)
        for fa, fb, dl, mul, col, w in ((3, 2, 0.4, 0.96, c_deep, lw_thin), (5, 4, 0.9, 0.84, c_pri, lw_med), (7, 6, 1.3, 0.66, c_core, lw_med)):
            pts = [(cx + math.sin(fa * (s / 240.0) * math.tau + dl) * r * mul,
                    cy + math.sin(fb * (s / 240.0) * math.tau) * r * mul) for s in range(241)]
            draw.line(pts, fill=(*col, 235), width=w)
        _draw_core(draw, cx, cy, r * 0.68, c_pri, c_core, lw_med)

    elif m == "fourier_spirograph":
        for R_b, r_s, d_a, col in ((1.0, 3.0 / 11.0, 0.40, c_pri), (0.76, 2.0 / 9.0, 0.34, c_sec)):
            ratio = (R_b - r_s) / r_s
            norm = R_b - r_s + d_a
            pts = [(cx + ((R_b - r_s) * math.cos(t) + d_a * math.cos(ratio * t)) / norm * r * 1.04,
                    cy + ((R_b - r_s) * math.sin(t) - d_a * math.sin(ratio * t)) / norm * r * 1.04)
                   for t in ((s / 300.0) * math.tau * 3.0 for s in range(301))]
            draw.line(pts, fill=(*col, 225), width=lw_med)
        draw.ellipse((cx - r * 0.42, cy - r * 0.42, cx + r * 0.42, cy + r * 0.42), outline=(*c_core, 210), width=lw_thin)
        _draw_core(draw, cx, cy, r * 0.72, c_pri, c_core, lw_med)

    elif m == "clifford_torus":
        inv_s2 = 1.0 / math.sqrt(2.0)
        for iu in range(12):
            u = (iu / 12.0) * math.tau
            pts = []
            for iv in range(37):
                v = (iv / 36.0) * math.tau
                x0, y0, z0, w0 = math.cos(u) * inv_s2, math.sin(u) * inv_s2, math.cos(v) * inv_s2, math.sin(v) * inv_s2
                x1, w1 = x0 * math.cos(0.6) - w0 * math.sin(0.6), x0 * math.sin(0.6) + w0 * math.cos(0.6)
                y1, z1 = y0 * math.cos(0.5) - z0 * math.sin(0.5), y0 * math.sin(0.5) + z0 * math.cos(0.5)
                sc = r * 1.24 / max(0.75, 2.05 - w1)
                pts.append((cx + x1 * sc, cy + y1 * sc))
            draw.line(pts, fill=(*(c_core if iu % 3 == 0 else c_pri), 215), width=lw_thin)
        _draw_core(draw, cx, cy, r * 0.65, c_pri, c_core, lw_med)

    elif m == "fibonacci_spiral":
        golden = math.pi * (3.0 - math.sqrt(5.0))
        pts_xy = []
        for n in range(1, 133):
            frac = math.sqrt(n / 132.0)
            rad = r * 1.12 * frac
            th = n * golden
            px, py = cx + math.cos(th) * rad, cy + math.sin(th) * rad
            pts_xy.append((px, py))
            sr = max(2.2, ss * (0.004 + frac * 0.008))
            draw.ellipse((px - sr, py - sr, px + sr, py + sr), fill=(*(c_core if n < 24 else (c_pri if n % 2 == 0 else c_sec)), 235))
        for start in range(13):
            line = [pts_xy[k] for k in range(start, 132, 13)]
            draw.line(line, fill=(*c_pri, 140), width=lw_thin)
        _draw_core(draw, cx, cy, r * 0.68, c_pri, c_core, lw_med)

    elif m == "chladni_cymatics":
        for rad_k, n1, n2, col, w in ((1.10, 6, 12, c_deep, lw_thin), (0.92, 8, 16, c_pri, lw_med),
                                      (0.72, 5, 10, c_sec, lw_med), (0.50, 10, 20, c_core, lw_thin), (0.30, 4, 8, c_core, lw_med)):
            pts = [(cx + math.cos(s / 140.0 * math.tau) * r * rad_k * (1.0 + 0.12 * math.cos(n1 * s / 140.0 * math.tau) + 0.06 * math.cos(n2 * s / 140.0 * math.tau)),
                    cy + math.sin(s / 140.0 * math.tau) * r * rad_k * (1.0 + 0.12 * math.cos(n1 * s / 140.0 * math.tau) + 0.06 * math.cos(n2 * s / 140.0 * math.tau)))
                   for s in range(141)]
            draw.line(pts, fill=(*col, 230), width=w)
        _draw_core(draw, cx, cy, r * 0.72, c_pri, c_core, lw_med)

    elif m == "sacred_merkaba":
        rs = r * 0.50
        draw.ellipse((cx - rs, cy - rs, cx + rs, cy + rs), outline=(*c_deep, 175), width=lw_thin)
        for k in range(6):
            ang = (k / 6.0) * math.tau
            px, py = cx + math.cos(ang) * rs, cy + math.sin(ang) * rs
            draw.ellipse((px - rs, py - rs, px + rs, py + rs), outline=(*c_deep, 155), width=lw_thin)
        draw.ellipse((cx - rs * 2, cy - rs * 2, cx + rs * 2, cy + rs * 2), outline=(*c_pri, 185), width=lw_thin)
        s3 = 1.0 / math.sqrt(3.0)
        ta = _rot3d(np.array([[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]], dtype=np.float32) * s3, 0.5, 0.7, 0.2)
        tb = _rot3d(-np.array([[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]], dtype=np.float32) * s3, -0.5, -0.7, 0.2)
        for pts3, col in ((ta, c_pri), (tb, c_sec)):
            for i, j in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)):
                draw.line((cx + float(pts3[i, 0]) * r * 0.94, cy + float(pts3[i, 1]) * r * 0.94,
                           cx + float(pts3[j, 0]) * r * 0.94, cy + float(pts3[j, 1]) * r * 0.94), fill=(*col, 240), width=lw_med)
        _draw_core(draw, cx, cy, r * 0.78, c_pri, c_core, lw_med)

    elif m == "sierpinski_fractal":
        rad = r * 1.12
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=(*c_deep, 160), width=lw_thin)
        p1 = (cx + math.cos(-math.pi / 2.0) * rad, cy + math.sin(-math.pi / 2.0) * rad)
        p2 = (cx + math.cos(-math.pi / 2.0 + math.tau / 3.0) * rad, cy + math.sin(-math.pi / 2.0 + math.tau / 3.0) * rad)
        p3 = (cx + math.cos(-math.pi / 2.0 + 2 * math.tau / 3.0) * rad, cy + math.sin(-math.pi / 2.0 + 2 * math.tau / 3.0) * rad)

        def _sub(a: tuple[float, float], b: tuple[float, float], d: tuple[float, float], depth: int, sd: int) -> None:
            if depth == 0:
                col = c_core if sd % 3 == 0 else (c_pri if sd % 2 == 0 else c_sec)
                draw.polygon([a, b, d], fill=(*col, 55), outline=(*col, 235), width=lw_thin)
                return
            ab = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
            bc = ((b[0] + d[0]) * 0.5, (b[1] + d[1]) * 0.5)
            ca = ((d[0] + a[0]) * 0.5, (d[1] + a[1]) * 0.5)
            _sub(a, ab, ca, depth - 1, sd * 3 + 1)
            _sub(ab, b, bc, depth - 1, sd * 3 + 2)
            _sub(ca, bc, d, depth - 1, sd * 3 + 3)

        _sub(p1, p2, p3, 3, 1)
        _draw_core(draw, cx, cy, r * 0.52, c_pri, c_core, lw_med)

    elif m == "rose_maurer":
        pts_w = [(cx + math.cos(math.radians(k * 71)) * r * 1.06 * math.sin(6 * math.radians(k * 71)),
                  cy + math.sin(math.radians(k * 71)) * r * 1.06 * math.sin(6 * math.radians(k * 71))) for k in range(121)]
        draw.line(pts_w, fill=(*c_sec, 170), width=lw_thin)
        pts_r = [(cx + math.cos(s / 240.0 * math.tau) * r * 1.06 * math.sin(6 * s / 240.0 * math.tau),
                  cy + math.sin(s / 240.0 * math.tau) * r * 1.06 * math.sin(6 * s / 240.0 * math.tau)) for s in range(241)]
        draw.line(pts_r, fill=(*c_core, 245), width=lw_med)
        _draw_core(draw, cx, cy, r * 0.65, c_pri, c_core, lw_med)

    elif m == "quantum_orbitals":
        draw.ellipse((cx - r * 1.12, cy - r * 1.12, cx + r * 1.12, cy + r * 1.12), outline=(*c_deep, 130), width=lw_thin)
        for deg, col in ((0.0, c_pri), (60.0, c_sec), (120.0, c_core)):
            tilt = math.radians(deg)
            ct, st = math.cos(tilt), math.sin(tilt)
            pts = [(cx + (math.cos(s / 96.0 * math.tau) * r * 1.08) * ct - (math.sin(s / 96.0 * math.tau) * r * 0.40) * st,
                    cy + (math.cos(s / 96.0 * math.tau) * r * 1.08) * st + (math.sin(s / 96.0 * math.tau) * r * 0.40) * ct) for s in range(97)]
            draw.line(pts, fill=(*col, 235), width=lw_med)
            ex, ey = math.cos(0.9 + deg) * r * 1.08, math.sin(0.9 + deg) * r * 0.40
            px, py = cx + ex * ct - ey * st, cy + ex * st + ey * ct
            er = ss * 0.016
            draw.ellipse((px - er, py - er, px + er, py + er), fill=(*c_core, 255))
        _draw_core(draw, cx, cy, r * 0.85, c_pri, c_core, lw_med)

    elif m == "mobius_ribbon":
        n_u = 48
        pts_a = np.zeros((n_u, 2, 3), dtype=np.float32)
        for i in range(n_u):
            u = (i / float(n_u)) * math.tau
            for j, v in enumerate((-0.38, 0.38)):
                pts_a[i, j] = ((1.0 + v * math.cos(u * 0.5)) * math.cos(u),
                               (1.0 + v * math.cos(u * 0.5)) * math.sin(u),
                               v * math.sin(u * 0.5))
        rot = _rot3d(pts_a.reshape(-1, 3), 0.72, 0.48, 0.25).reshape(n_u, 2, 3)
        px, py, pz = cx + rot[:, :, 0] * r * 0.94, cy + rot[:, :, 1] * r * 0.94, rot[:, :, 2]
        for i in range(n_u):
            za = float(0.5 * (pz[i, 0] + pz[i, 1]))
            draw.line((float(px[i, 0]), float(py[i, 0]), float(px[i, 1]), float(py[i, 1])),
                      fill=(*(c_pri if za > 0 else c_deep), 185 if za > 0 else 110), width=lw_thin)
        for side, col in ((0, c_core), (1, c_sec)):
            line = [(float(px[i, side]), float(py[i, side])) for i in range(n_u)] + [(float(px[0, 1 - side]), float(py[0, 1 - side]))]
            draw.line(line, fill=(*col, 240), width=lw_med)
        _draw_core(draw, cx, cy, r * 0.58, c_pri, c_core, lw_med)

    else:
        # Matriz Neural Jarvis / Ultron (predeterminado)
        for mul, col, al in ((1.22, c_deep, 95), (0.98, c_pri, 130), (0.56, c_sec, 95)):
            rr = r * mul
            draw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(*col, al), width=lw_thin)
        for q in range(4):
            rr1, rr2 = r * 1.02, r * 0.81
            draw.arc((cx - rr1, cy - rr1, cx + rr1, cy + rr1), start=18 + q * 90, end=64 + q * 90, fill=(*c_pri, 235), width=lw_bold)
            draw.arc((cx - rr2, cy - rr2, cx + rr2, cy + rr2), start=52 + q * 90, end=102 + q * 90, fill=(*c_sec, 215), width=lw_med)
        _draw_eq_ring(draw, cx, cy, r, c_pri, c_core, lw_med)
        for k_sym, rad_mul, ph, col, al, w in ((12, 0.90, 0.15, c_sec, 195, lw_thin), (8, 0.68, -0.32, c_pri, 225, lw_med), (6, 0.45, 0.50, c_core, 245, lw_med)):
            pts = []
            for s in range(161):
                th = (s / 160.0) * math.tau
                mod = 0.76 + 0.16 * math.cos(k_sym * th + ph * 2.0) + 0.08 * math.sin(2 * k_sym * th - ph * 1.5)
                pts.append((cx + math.cos(th + ph * 0.4) * r * rad_mul * mod, cy + math.sin(th + ph * 0.4) * r * rad_mul * mod))
            draw.line(pts, fill=(*col, al), width=w)
        px = cx + _EMBLEM_PTS[:, 0] * r * 0.78
        py = cy + _EMBLEM_PTS[:, 1] * r * 0.78
        pz = _EMBLEM_PTS[:, 2]
        for idx_e, (i, j) in enumerate(_EMBLEM_EDGES):
            za = 0.5 * (float(pz[i]) + float(pz[j]))
            is_f = idx_e % 5 == 0
            draw.line((float(px[i]), float(py[i]), float(px[j]), float(py[j])),
                      fill=(*c_core, 235) if is_f else ((*c_pri, 175) if za > 0.05 else (*c_deep, 105)),
                      width=lw_med if is_f else lw_thin)
        for i in range(len(_EMBLEM_PTS)):
            z = float(pz[i])
            nr = max(2.0, ss * (0.0085 if z > 0.2 else 0.0058))
            col = (*c_core, 255) if z > 0.22 else ((*c_sec, 225) if z > -0.15 else (*c_deep, 150))
            draw.ellipse((float(px[i]) - nr, float(py[i]) - nr, float(px[i]) + nr, float(py[i]) + nr), fill=col)
        _draw_core(draw, cx, cy, r * 1.05, c_pri, c_core, lw_med)

    out = base.resize((target_sz, target_sz), Image.Resampling.LANCZOS)
    if len(_LOGO_CACHE) > 48:
        _LOGO_CACHE.clear()
    _LOGO_CACHE[cache_key] = out
    return out.copy()


def render_jarvis_ultron_emblem(accent_hex: str = DEFAULT_AMBER_HEX, size: int = 512) -> Image.Image:
    """Alias retrocompatible para renderizar la Matriz Neural Jarvis / Ultron."""
    return render_emblem_for_mode(DEFAULT_MODE, accent_hex=accent_hex, size=size)


def recolor_logo_image(accent_hex: str, size: Optional[int] = None, mode: Optional[str] = None) -> Optional[Image.Image]:
    """Devuelve el logo correspondiente al modelo matemático elegido y al color de acento del usuario."""
    target_sz = int(size) if size is not None else 512
    chosen_mode = mode if mode else get_active_mandala_mode_from_config()
    try:
        return render_emblem_for_mode(chosen_mode, accent_hex or DEFAULT_AMBER_HEX, size=target_sz)
    except Exception as exc:
        logger.debug("Fallo renderizando emblema dinámico (%s): %s", chosen_mode, exc)
        if BASE_LOGO_PNG.exists():
            im = Image.open(BASE_LOGO_PNG).convert("RGBA")
            return im.resize((target_sz, target_sz), Image.Resampling.LANCZOS) if size else im
        return None


def regenerate_base_logo_assets(mode: str = DEFAULT_MODE) -> None:
    """Actualiza jarvis_logo.png, jarvis_mandala.ico y jarvis_chat.ico en disco."""
    im512 = render_emblem_for_mode(mode, DEFAULT_AMBER_HEX, size=512)
    im512.save(str(BASE_LOGO_PNG), format="PNG")
    im256 = im512.resize((256, 256), Image.Resampling.LANCZOS)
    ico_sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    im256.save(str(BASE_MANDALA_ICO), format="ICO", sizes=ico_sizes)
    im256.save(str(BASE_CHAT_ICO), format="ICO", sizes=ico_sizes)


def ensure_themed_icon_file(accent_hex: str, force: bool = False, mode: Optional[str] = None) -> Path:
    """Genera y guarda jarvis_mandala_themed.ico combinando el modelo matemático Y el color activos."""
    clean_hex = (accent_hex or DEFAULT_AMBER_HEX).strip().lower()
    clean_mode = (mode if mode else get_active_mandala_mode_from_config()).strip().lower()
    if clean_mode == "off":
        clean_mode = DEFAULT_MODE
    stamp_val = f"v3:{clean_mode}:{clean_hex}"

    if not force and THEMED_ICO_PATH.exists() and THEMED_STAMP_PATH.exists():
        try:
            if THEMED_STAMP_PATH.read_text(encoding="utf-8").strip().lower() == stamp_val:
                return THEMED_ICO_PATH
        except Exception:
            pass

    im = recolor_logo_image(clean_hex, size=256, mode=clean_mode)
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
