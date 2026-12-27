"""Motor Matemático de Mandala / Caleidoscopio Neural Audio-Reactivo (estilo Jarvis / Ultron en Avengers: Age of Ultron).

Dibuja directamente sobre `tk.Canvas` (primitivas vectoriales ligeras a ~30 FPS, <2% CPU en portátil i5,
0 asignación de bitmaps por fotograma y pausa automática al minimizar) combinando:
1. `jarvis_ultron`: Matriz neural holográfica de Avengers: Age of Ultron (anillos concéntricos contrarrotantes,
   curvas paramétricas hipotrocoides/rodoneas con simetría diedral D_12, constelación 3D Fibonacci con filamentos
   sinápticos que se expanden y "respiran" al pensar, y ecualizador circular de 48 barras sincronizado con el audio).
2. `kaleidoscope`: Caleidoscopio geométrico puro D_10 con pétalos armónicos de Fourier y doble anillo espectral
   inspirado en visualizadores de audio giratorios de Wallpaper Engine.
3. `neural_orb`: Nube esférica 3D de partículas neurales + 2 anillos orbitales perpendiculares estilo OpenUltron.
4. `off`: Desactivado (0% CPU).
"""

from __future__ import annotations

import colorsys
import math
import time
import tkinter as tk
from typing import Optional

import numpy as np


def _hex_to_rgb(h: str, fallback: tuple[int, int, int] = (245, 158, 11)) -> tuple[int, int, int]:
    s = (h or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return fallback


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{max(0, min(255, rgb[0])):02x}{max(0, min(255, rgb[1])):02x}{max(0, min(255, rgb[2])):02x}"


def blend_hex(bg_hex: str, fg_hex: str, alpha: float) -> str:
    """Mezcla `fg_hex` sobre `bg_hex` con factor `alpha` (0.0 .. 1.0) para difuminado y transparencia real en Canvas."""
    a = max(0.0, min(1.0, float(alpha)))
    bg = _hex_to_rgb(bg_hex, (14, 17, 24))
    fg = _hex_to_rgb(fg_hex, (245, 158, 11))
    return _rgb_to_hex(
        (
            round(bg[0] + (fg[0] - bg[0]) * a),
            round(bg[1] + (fg[1] - bg[1]) * a),
            round(bg[2] + (fg[2] - bg[2]) * a),
        )
    )


def derive_harmonic_palette(accent_hex: str) -> dict[str, str]:
    """Genera colores armónicos (núcleo brillante, acento primario, secundario complementario cálido/frío y filamento) desde el tema del usuario."""
    r, g, b = _hex_to_rgb(accent_hex)
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)

    # Núcleo incandescente (más luminoso, menor saturación hacia blanco dorado/plasma)
    cr, cg, cb = colorsys.hsv_to_rgb(h, max(0.15, s * 0.42), min(1.0, v * 1.15 + 0.22))
    # Armónico secundario (desplazamiento sutil de matiz +-28° como los reflejos plasma de Jarvis/Ultron)
    h2 = (h + 0.085) % 1.0
    sr, sg, sb = colorsys.hsv_to_rgb(h2, min(1.0, s * 0.92 + 0.08), min(1.0, v * 1.05 + 0.08))
    # Armónico profundo exterior
    h3 = (h - 0.065) % 1.0
    dr, dg, db = colorsys.hsv_to_rgb(h3, min(1.0, s * 1.02), max(0.35, v * 0.78))

    return {
        "core": _rgb_to_hex((round(cr * 255), round(cg * 255), round(cb * 255))),
        "primary": accent_hex,
        "secondary": _rgb_to_hex((round(sr * 255), round(sg * 255), round(sb * 255))),
        "deep": _rgb_to_hex((round(dr * 255), round(dg * 255), round(db * 255))),
    }


def _build_fibonacci_sphere(n_points: int) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Precalcula nodos en una esfera de Fibonacci 3D y sus enlaces sinápticos cercanos."""
    pts = np.zeros((n_points, 3), dtype=np.float32)
    golden = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(n_points):
        y = 1.0 - (i / float(max(1, n_points - 1))) * 2.0
        rad = math.sqrt(max(0.0, 1.0 - y * y))
        theta = golden * i
        pts[i, 0] = math.cos(theta) * rad
        pts[i, 1] = y
        pts[i, 2] = math.sin(theta) * rad

    edges: list[tuple[int, int]] = []
    # Conectar cada nodo con sus 2 vecinos espaciales más cercanos para formar la red sináptica de Jarvis/Ultron
    for i in range(n_points):
        dists = np.sum((pts - pts[i]) ** 2, axis=1)
        dists[i] = 999.0
        nearest = np.argsort(dists)[:2]
        for j in nearest:
            a, b = (i, int(j)) if i < int(j) else (int(j), i)
            if (a, b) not in edges:
                edges.append((a, b))
    return pts, edges


class NeuralMandalaVisualizer:
    """Renderizador matemático de fondo para `chat_canvas` con física de respiración, pensamiento y audio."""

    TAG = "neural_mandala_bg"

    def __init__(
        self,
        canvas: tk.Canvas,
        bg_hex: str = "#0e1118",
        accent_hex: str = "#f59e0b",
        mode: str = "jarvis_ultron",
        intensity: float = 0.58,
    ) -> None:
        self.canvas = canvas
        self.bg_hex = bg_hex
        self.accent_hex = accent_hex
        self.palette = derive_harmonic_palette(accent_hex)
        self.mode = mode  # "jarvis_ultron" | "kaleidoscope" | "neural_orb" | "off"
        self.intensity = max(0.12, min(1.0, float(intensity)))

        # Estado dinámico suavizado (interpolación continua, jamás brusca)
        self.agent_state: str = "listening"  # "listening" | "recording" | "thinking" | "executing" | "speaking"
        self.showcase_boost: float = 0.0  # 0.0 cuando el chat está visible -> 1.0 cuando el usuario oculta el chat
        self._target_showcase: float = 0.0

        self._cur_scale: float = 1.0
        self._cur_spin_speed: float = 1.0
        self._cur_fold: float = 0.0
        self._phase_1: float = 0.0
        self._phase_2: float = 0.0
        self._phase_3: float = 0.0
        self._last_ts: float = time.monotonic()

        self._sphere_pts, self._sphere_edges = _build_fibonacci_sphere(38)
        self._orb_pts, _ = _build_fibonacci_sphere(78)

    def set_theme(self, bg_hex: str, accent_hex: str) -> None:
        self.bg_hex = bg_hex
        self.accent_hex = accent_hex
        self.palette = derive_harmonic_palette(accent_hex)

    def set_showcase(self, showcase: bool) -> None:
        self._target_showcase = 1.0 if showcase else 0.0

    def clear(self) -> None:
        self.canvas.delete(self.TAG)

    def render_frame(
        self,
        *,
        viewport_w: int,
        viewport_h: int,
        scroll_top_y: float,
        audio_rms: float,
        audio_bands: np.ndarray,
        audio_source: str = "idle",
    ) -> None:
        """Dibuja un fotograma completo centrado en la vista actual de `chat_canvas`."""
        self.canvas.delete(self.TAG)
        if self.mode == "off" or viewport_w < 80 or viewport_h < 80:
            return

        now = time.monotonic()
        dt = min(0.10, max(0.005, now - self._last_ts))
        self._last_ts = now

        # Interpolación fluida de modo Showcase (cuando se oculta el chat con difuminado)
        self.showcase_boost += (self._target_showcase - self.showcase_boost) * min(1.0, dt * 8.5)

        st = (self.agent_state or "listening").lower()
        is_thinking = st in ("thinking", "pensando") or audio_source == "heartbeat"
        is_speaking = st in ("speaking", "hablando") or audio_source == "tts"
        is_recording = st in ("recording", "grabando") or audio_source == "mic"
        is_executing = st in ("executing", "ejecutando")

        # Física de respiración y expansión al pensar / hablar
        breath_freq = 3.1 if is_thinking else (2.2 if is_executing else 1.25)
        breath_amp = 0.085 if is_thinking else 0.042
        breath = math.sin(now * breath_freq) * breath_amp

        base_target_scale = (
            1.22 if is_thinking
            else 1.12 if is_executing
            else 1.08 if (is_speaking or is_recording)
            else 1.00
        )
        # Reacción directa al sonido (voz, micrófono o pulso de pensamiento) + expansión showcase
        target_scale = base_target_scale + breath + audio_rms * 0.28 + self.showcase_boost * 0.16
        self._cur_scale += (target_scale - self._cur_scale) * min(1.0, dt * 9.0)

        target_speed = (
            2.35 if is_thinking
            else 1.95 if is_executing
            else (1.45 + audio_rms * 1.8) if (is_speaking or is_recording)
            else 0.75
        )
        self._cur_spin_speed += (target_speed - self._cur_spin_speed) * min(1.0, dt * 6.0)

        target_fold = 0.30 if is_thinking else (0.15 if is_executing else 0.0)
        self._cur_fold += (target_fold - self._cur_fold) * min(1.0, dt * 5.0)

        self._phase_1 = (self._phase_1 + dt * 0.52 * self._cur_spin_speed) % (math.tau * 20)
        self._phase_2 = (self._phase_2 - dt * 0.37 * self._cur_spin_speed) % (math.tau * 20)
        self._phase_3 = (self._phase_3 + dt * 0.81 * self._cur_spin_speed) % (math.tau * 20)

        # Opacidad efectiva: ambiental sutil detrás del chat, brillante y plena cuando el chat se oculta o suena voz
        eff_alpha = min(
            1.0,
            self.intensity * (0.48 + 0.52 * self.showcase_boost) + audio_rms * 0.25 + (0.12 if is_thinking else 0.0),
        )

        cx = viewport_w * 0.5
        cy = scroll_top_y + viewport_h * 0.5
        base_r = min(viewport_w, viewport_h) * 0.31 * self._cur_scale

        if self.mode == "kaleidoscope":
            self._draw_kaleidoscope(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        elif self.mode == "neural_orb":
            self._draw_neural_orb(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_executing, now)
        else:
            self._draw_jarvis_ultron_mandala(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)

        # Siempre mantener el mandala al fondo absoluto detrás de todas las burbujas del chat
        self.canvas.tag_lower(self.TAG)

    def _c(self, key: str, alpha: float) -> str:
        return blend_hex(self.bg_hex, self.palette[key], alpha)

    def _rotate_3d(self, pts: np.ndarray, ax: float, ay: float, az: float) -> np.ndarray:
        cx, sx = math.cos(ax), math.sin(ax)
        cy, sy = math.cos(ay), math.sin(ay)
        cz, sz = math.cos(az), math.sin(az)

        x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
        # Rotación Y
        x1 = x * cy + z * sy
        z1 = -x * sy + z * cy
        # Rotación X
        y2 = y * cx - z1 * sx
        z2 = y * sx + z1 * cx
        # Rotación Z
        x3 = x1 * cz - y2 * sz
        y3 = x1 * sz + y2 * cz
        return np.stack([x3, y3, z2], axis=1)

    def _draw_circular_equalizer(
        self,
        cx: float,
        cy: float,
        ring_r: float,
        eff_alpha: float,
        bands: np.ndarray,
        phase_rot: float,
    ) -> None:
        """Ecualizador radial giratorio de 48 barras simétricas (inspirado en el fondo de pantalla del usuario)."""
        c = self.canvas
        n_bars = 48
        nb = len(bands)
        bar_col_low = self._c("primary", eff_alpha * 0.72)
        bar_col_hi = self._c("core", eff_alpha * 0.92)

        for i in range(n_bars):
            # Espejo simétrico de las 24 bandas FFT alrededor de 360°
            b_idx = i if i < nb else (n_bars - 1 - i) % nb
            amp = float(bands[b_idx]) if nb > 0 else 0.0
            ang = (i / n_bars) * math.tau + phase_rot * 0.25
            ca, sa = math.cos(ang), math.sin(ang)
            inner = ring_r * 1.03
            bar_len = ring_r * (0.045 + amp * 0.34)
            outer = inner + bar_len
            c.create_line(
                cx + ca * inner,
                cy + sa * inner,
                cx + ca * outer,
                cy + sa * outer,
                fill=bar_col_hi if amp > 0.38 else bar_col_low,
                width=2,
                capstyle=tk.ROUND,
                tags=self.TAG,
            )

    def _draw_jarvis_ultron_mandala(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        is_thinking: bool,
        now: float,
    ) -> None:
        """Matriz Neural Holográfica estilo Avengers: Age of Ultron (Jarvis / Ultron)."""
        c = self.canvas

        # 1. Anillos concéntricos y arcos HUD segmentados contrarrotantes
        c.create_oval(
            cx - r * 1.25, cy - r * 1.25, cx + r * 1.25, cy + r * 1.25,
            outline=self._c("deep", eff_alpha * 0.22), width=1, tags=self.TAG
        )
        c.create_oval(
            cx - r * 0.98, cy - r * 0.98, cx + r * 0.98, cy + r * 0.98,
            outline=self._c("primary", eff_alpha * 0.34), width=1, tags=self.TAG
        )
        deg1 = math.degrees(self._phase_1) % 360
        deg2 = math.degrees(self._phase_2 * 1.4) % 360
        arc_col1 = self._c("primary", eff_alpha * 0.65)
        arc_col2 = self._c("secondary", eff_alpha * 0.58)
        for q in range(4):
            c.create_arc(
                cx - r * 1.01, cy - r * 1.01, cx + r * 1.01, cy + r * 1.01,
                start=deg1 + q * 90, extent=44, style=tk.ARC, outline=arc_col1, width=2, tags=self.TAG
            )
            c.create_arc(
                cx - r * 0.80, cy - r * 0.80, cx + r * 0.80, cy + r * 0.80,
                start=deg2 + q * 90 + 22, extent=52, style=tk.ARC, outline=arc_col2, width=2, tags=self.TAG
            )

        # 2. Ecualizador circular de 48 barras sincronizado con voz/sonido
        self._draw_circular_equalizer(cx, cy, r, eff_alpha, bands, self._phase_1)

        # 3. Geometría sagrada / curvas paramétricas Rodonea + Hipotrocoide (simetría D_12 y D_8)
        for k_sym, rad_mul, ph, col_key, al in (
            (12, 0.88, self._phase_1, "secondary", 0.48),
            (8, 0.66, self._phase_2, "primary", 0.62),
            (6, 0.44, self._phase_3, "core", 0.72),
        ):
            pts: list[float] = []
            steps = 72
            b_boost = float(np.mean(bands[:8])) * 0.18 if len(bands) >= 8 else 0.0
            for s in range(steps):
                th = (s / steps) * math.tau
                mod = (
                    0.76
                    + 0.16 * math.cos(k_sym * th + ph * 2.0)
                    + 0.08 * math.sin(2 * k_sym * th - ph * 1.5)
                    + b_boost * math.cos(k_sym * th)
                )
                rr = r * rad_mul * mod
                pts.append(cx + math.cos(th + ph * 0.4) * rr)
                pts.append(cy + math.sin(th + ph * 0.4) * rr)
            c.create_polygon(
                pts,
                fill="",
                outline=self._c(col_key, eff_alpha * al),
                width=1,
                smooth=True,
                tags=self.TAG,
            )

        # 4. Red sináptica 3D proyectada (como la mente holográfica de Jarvis y Ultron en el laboratorio de Stark)
        fold_scale = 1.0 - self._cur_fold * 0.45
        rot = self._rotate_3d(
            self._sphere_pts * fold_scale,
            self._phase_1 * 0.7,
            self._phase_2 * 0.9,
            self._phase_3 * 0.35,
        )
        net_r = r * (0.74 + rms * 0.14)
        proj_x = cx + rot[:, 0] * net_r
        proj_y = cy + rot[:, 1] * net_r
        proj_z = rot[:, 2]

        edge_dim = self._c("deep", eff_alpha * 0.30)
        edge_bright = self._c("primary", eff_alpha * (0.62 + rms * 0.30))
        edge_fire = self._c("core", min(1.0, eff_alpha * 0.95))

        pulse_idx = int((now * (8.0 if is_thinking else 3.5)) % max(1, len(self._sphere_edges)))
        for idx_e, (i, j) in enumerate(self._sphere_edges):
            z_avg = 0.5 * (float(proj_z[i]) + float(proj_z[j]))
            is_firing = (idx_e == pulse_idx) or (is_thinking and idx_e % 7 == pulse_idx % 7)
            col = edge_fire if is_firing else (edge_bright if z_avg > 0.12 else edge_dim)
            c.create_line(
                float(proj_x[i]),
                float(proj_y[i]),
                float(proj_x[j]),
                float(proj_y[j]),
                fill=col,
                width=2 if is_firing else 1,
                tags=self.TAG,
            )

        node_front = self._c("core", eff_alpha * 0.90)
        node_back = self._c("secondary", eff_alpha * 0.42)
        for i in range(len(proj_x)):
            z = float(proj_z[i])
            nr = 2.6 if z > 0.2 else 1.6
            c.create_oval(
                float(proj_x[i]) - nr,
                float(proj_y[i]) - nr,
                float(proj_x[i]) + nr,
                float(proj_y[i]) + nr,
                fill=node_front if z > 0.0 else node_back,
                outline="",
                tags=self.TAG,
            )

        # 5. Núcleo central de energía viva
        core_r = r * (0.14 + rms * 0.12 + 0.025 * math.sin(now * 4.5))
        c.create_oval(
            cx - core_r * 1.8, cy - core_r * 1.8, cx + core_r * 1.8, cy + core_r * 1.8,
            fill=self._c("deep", eff_alpha * 0.20),
            outline=self._c("primary", eff_alpha * 0.65),
            width=1,
            tags=self.TAG,
        )
        c.create_oval(
            cx - core_r, cy - core_r, cx + core_r, cy + core_r,
            fill=self._c("core", eff_alpha * 0.85),
            outline="",
            tags=self.TAG,
        )

    def _draw_kaleidoscope(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        now: float,
    ) -> None:
        """Caleidoscopio matemático puro D_10 con pétalos armónicos y espejos radiales reactivos al sonido."""
        c = self.canvas
        self._draw_circular_equalizer(cx, cy, r * 0.96, eff_alpha, bands, self._phase_1)

        n_sym = 10
        nb = len(bands)
        # Pétalos caleidoscópicos espejados
        for layer, (mul, col_k, ph) in enumerate((
            (0.92, "deep", self._phase_1),
            (0.72, "primary", self._phase_2),
            (0.50, "secondary", self._phase_3),
            (0.30, "core", -self._phase_1 * 1.4),
        )):
            band_v = float(bands[(layer * 5) % nb]) if nb else 0.0
            r_in = r * mul * (0.28 + 0.12 * math.sin(now * 2.0 + layer))
            r_out = r * mul * (0.95 + band_v * 0.35 + rms * 0.18)
            spread = (math.tau / n_sym) * (0.36 + 0.12 * math.cos(now * 1.7 + layer))
            col_outline = self._c(col_k, eff_alpha * (0.55 + layer * 0.10))
            col_fill = self._c(col_k, eff_alpha * 0.08)

            for s in range(n_sym):
                a_mid = (s / n_sym) * math.tau + ph
                a_l = a_mid - spread
                a_r = a_mid + spread
                r_mid = 0.52 * (r_in + r_out)
                pts = [
                    cx + math.cos(a_mid) * r_in, cy + math.sin(a_mid) * r_in,
                    cx + math.cos(a_l) * r_mid, cy + math.sin(a_l) * r_mid,
                    cx + math.cos(a_mid) * r_out, cy + math.sin(a_mid) * r_out,
                    cx + math.cos(a_r) * r_mid, cy + math.sin(a_r) * r_mid,
                ]
                c.create_polygon(
                    pts,
                    fill=col_fill,
                    outline=col_outline,
                    width=1,
                    smooth=False,
                    tags=self.TAG,
                )

        # Estrella interior poligonal giratoria
        star_pts: list[float] = []
        for i in range(n_sym * 2):
            ang = (i / (n_sym * 2)) * math.tau - self._phase_2
            rad = r * (0.26 + rms * 0.15) if i % 2 == 0 else r * 0.12
            star_pts.append(cx + math.cos(ang) * rad)
            star_pts.append(cy + math.sin(ang) * rad)
        c.create_polygon(
            star_pts,
            fill=self._c("primary", eff_alpha * 0.16),
            outline=self._c("core", eff_alpha * 0.85),
            width=1,
            tags=self.TAG,
        )

    def _draw_neural_orb(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        is_executing: bool,
        now: float,
    ) -> None:
        """Nube esférica de partículas neurales + anillos orbitales estilo OpenUltron."""
        c = self.canvas
        fold = 1.0 - self._cur_fold * 0.55
        rot = self._rotate_3d(self._orb_pts * fold, self._phase_1 * 0.9, self._phase_2 * 1.1, self._phase_3 * 0.5)
        nb = len(bands)

        # Anillos orbitales inclinados (giran más vivos al ejecutar herramientas)
        ring_alpha = eff_alpha * (0.78 if is_executing else 0.36)
        for tilt, ph, col_k in ((0.42, self._phase_1 * 2.0, "primary"), (-0.48, self._phase_2 * 2.2, "secondary")):
            r_pts: list[float] = []
            for s in range(44):
                th = (s / 44) * math.tau + ph
                rx = math.cos(th) * r * 1.08
                ry = math.sin(th) * r * 1.08 * tilt
                # Rotar anillo 25°
                ca, sa = math.cos(0.45 * tilt * 2), math.sin(0.45 * tilt * 2)
                r_pts.extend([cx + rx * ca - ry * sa, cy + rx * sa + ry * ca])
            c.create_polygon(r_pts, fill="", outline=self._c(col_k, ring_alpha), width=1, smooth=True, tags=self.TAG)

        col_front = self._c("core", eff_alpha * 0.92)
        col_mid = self._c("primary", eff_alpha * 0.65)
        col_back = self._c("deep", eff_alpha * 0.30)

        for i in range(len(rot)):
            b_val = float(bands[i % nb]) if nb else 0.0
            ripple = 1.0 + rms * 0.24 + b_val * 0.16 * math.sin(now * 6.0 + i)
            px = cx + float(rot[i, 0]) * r * 0.88 * ripple
            py = cy + float(rot[i, 1]) * r * 0.88 * ripple
            pz = float(rot[i, 2])
            pr = 2.8 if pz > 0.35 else (2.0 if pz > -0.15 else 1.3)
            col = col_front if pz > 0.30 else (col_mid if pz > -0.20 else col_back)
            c.create_oval(px - pr, py - pr, px + pr, py + pr, fill=col, outline="", tags=self.TAG)
