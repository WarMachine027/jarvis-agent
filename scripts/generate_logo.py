"""Genera el emblema abstracto tipo mandala/caleidoscopio dorado para Jarvis Studio (.png + .ico)."""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = PROJECT_ROOT / "jarvis" / "ui"


def generate_mandala_logo(size: int = 512) -> Image.Image:
    """Renderiza un núcleo holográfico abstracto con simetría radial dorado/ámbar."""
    rng = random.Random(42)
    base = Image.new("RGBA", (size, size), (9, 11, 16, 255))
    cx = cy = size / 2.0
    max_r = size * 0.44

    # 1. Resplandor radial de fondo
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    for i in range(42, 0, -1):
        frac = i / 42.0
        r = max_r * frac * 1.12
        alpha = int((1.0 - frac) ** 2.1 * 90)
        col = (245, int(130 + 95 * (1.0 - frac)), int(20 + 60 * (1.0 - frac)), alpha)
        gdraw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=size * 0.025))
    base = Image.alpha_composite(base, glow)

    # 2. Capa de líneas y geometría fina (se difumina ligeramente para efecto holográfico)
    sharp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sharp)

    # Anillos concéntricos técnicos con arcos discontínuos
    ring_specs = [
        (0.95, 10, 120, 2, (217, 130, 35, 150)),
        (0.84, 16, 155, 2, (245, 165, 50, 185)),
        (0.71, 12, 180, 2, (251, 191, 36, 200)),
        (0.56, 8, 210, 2, (253, 210, 90, 215)),
        (0.39, 6, 235, 2, (254, 235, 150, 235)),
    ]
    for frac, segs, _a, width, color in ring_specs:
        r = max_r * frac
        step = 360.0 / segs
        for k in range(segs):
            start = k * step + rng.uniform(-3.0, 4.0)
            span = step * rng.uniform(0.45, 0.78)
            bbox = (cx - r, cy - r, cx + r, cy + r)
            draw.arc(bbox, start=start, end=start + span, fill=color, width=max(1, int(width * size / 512)))

    # Simetría tipo caleidoscopio (12 pétalos/filamentos entrelazados)
    sym = 12
    for layer_idx, (r_in_f, r_out_f, spread, col) in enumerate([
        (0.22, 0.90, 0.28, (234, 130, 28, 160)),
        (0.16, 0.74, 0.42, (251, 191, 36, 190)),
        (0.10, 0.54, 0.58, (254, 230, 138, 220)),
    ]):
        for k in range(sym):
            ang = (2.0 * math.pi * k) / sym + layer_idx * (math.pi / sym)
            r0 = max_r * r_in_f
            r1 = max_r * r_out_f
            p0 = (cx + math.cos(ang) * r0, cy + math.sin(ang) * r0)
            p1 = (cx + math.cos(ang + spread) * (r0 + r1) * 0.48, cy + math.sin(ang + spread) * (r0 + r1) * 0.48)
            p2 = (cx + math.cos(ang) * r1, cy + math.sin(ang) * r1)
            p3 = (cx + math.cos(ang - spread) * (r0 + r1) * 0.48, cy + math.sin(ang - spread) * (r0 + r1) * 0.48)
            lw = max(1, int(1.8 * size / 512))
            draw.line([p0, p1, p2, p3, p0], fill=col, width=lw)

            # Pequeñas ramas radiales exteriores (efecto circuitos/mandala)
            r_mid = r1 * rng.uniform(0.86, 0.96)
            r_tip = r1 * rng.uniform(1.02, 1.12)
            a_branch = ang + rng.uniform(-0.08, 0.08)
            b0 = (cx + math.cos(a_branch) * r_mid, cy + math.sin(a_branch) * r_mid)
            b1 = (cx + math.cos(a_branch) * r_tip, cy + math.sin(a_branch) * r_tip)
            draw.line([b0, b1], fill=(255, 200, 95, 195), width=max(1, int(1.5 * size / 512)))
            nr = max(1.5, 3.0 * size / 512)
            draw.ellipse((b1[0] - nr, b1[1] - nr, b1[0] + nr, b1[1] + nr), fill=(255, 232, 165, 235))

    # Puntos luminosos aleatorios con simetría radial (partículas de energía)
    for _ in range(28):
        rf = rng.uniform(0.28, 0.98)
        af = rng.uniform(0, 2.0 * math.pi / sym)
        pr = max(1.0, rng.uniform(1.4, 3.4) * size / 512)
        col = (255, rng.randint(185, 245), rng.randint(75, 175), rng.randint(160, 245))
        for k in range(sym):
            a = af + (2.0 * math.pi * k) / sym
            px = cx + math.cos(a) * max_r * rf
            py = cy + math.sin(a) * max_r * rf
            draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=col)

    # Núcleo central brillante con gradiente radial suave (sin anillos duros)
    core_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(core_layer)
    core_r = max_r * 0.24
    for i in range(36, 0, -1):
        frac = i / 36.0
        rr = core_r * frac
        alpha = int((1.0 - frac) ** 1.6 * 255)
        r_c = 255
        g_c = int(140 + 115 * (1.0 - frac))
        b_c = int(35 + 190 * (1.0 - frac) ** 1.8)
        cdraw.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(r_c, g_c, b_c, alpha))
    core_layer = core_layer.filter(ImageFilter.GaussianBlur(radius=size * 0.015))

    # Halo bloom
    bloom = sharp.filter(ImageFilter.GaussianBlur(radius=size * 0.012))
    base = Image.alpha_composite(base, bloom)
    base = Image.alpha_composite(base, sharp)
    base = Image.alpha_composite(base, core_layer)

    # Recorte circular suave para iconos/emblema limpio
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    pad = int(size * 0.03)
    mdraw.ellipse((pad, pad, size - pad, size - pad), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(base, (0, 0), mask=mask)
    return out


def main() -> None:
    UI_DIR.mkdir(parents=True, exist_ok=True)
    img = generate_mandala_logo(512)
    png_path = UI_DIR / "jarvis_logo.png"
    ico_path = UI_DIR / "jarvis_chat.ico"
    img.save(png_path, format="PNG")
    img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Logo generado: {png_path} ({png_path.stat().st_size} bytes)")
    print(f"Icono generado: {ico_path} ({ico_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
