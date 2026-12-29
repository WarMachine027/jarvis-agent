"""Motor Matemático de Modelos Visuales Audio-Reactivos (estilo Jarvis / Ultron, Mandala Clásico y Geometría Dinámica).

Dibuja directamente sobre `tk.Canvas` (primitivas vectoriales ligeras a ~30 FPS, <2% CPU en portátil i5,
0 asignación de bitmaps por fotograma y pausa automática al minimizar) con 12 modos seleccionables:
1.  `jarvis_ultron`: Matriz neural holográfica de Avengers: Age of Ultron (ahora también logo oficial del proyecto).
2.  `classic_logo`: Mandala Estrella Clásico de 12 puntas (el emblema original del proyecto, animado y reactivo al audio).
3.  `kaleidoscope`: Caleidoscopio geométrico puro D_10 con pétalos armónicos de Fourier y doble anillo espectral.
4.  `neural_orb`: Nube esférica 3D de partículas neurales + anillos orbitales perpendiculares estilo OpenUltron.
5.  `lorenz_attractor`: Atractor Caótico de Lorenz 3D (sistema diferencial mariposa girando en 3D con pulsos luminosos).
6.  `lissajous`: Armonógrafo Cuántico de Lissajous (mallas de fase armónica 3:2, 5:4 y 7:5 moduladas por voz).
7.  `fourier_spirograph`: Epiciclos Armónicos de Fourier y Espirógrafo planetario (hipotrocoides + engranajes orbitales).
8.  `clifford_torus`: Toroide Hiperbólico 4D de Clifford proyectado estereográficamente desde S^3 a R^2.
9.  `fibonacci_spiral`: Espiral Áurea de Fibonacci (filotaxis a 137.50776° con ondas estacionarias acústicas).
10. `chladni_cymatics`: Cimática Resonante y Patrones Nodales de Chladni excitados por graves, medios y agudos.
11. `sacred_merkaba`: Merkaba 3D (doble tetraedro estrellado contrarrotante) + celosía sagrada Flor de la Vida.
12. `arc_reactor`: Reactor Arc Stark (núcleo de plasma, turbinas triangulares/radiales y bobinas electromagnéticas).
13. `hypercube_tesseract`: Hipercubo 4D (Teseracto giratorio en planos XW/YZ proyectado en perspectiva).
14. `sierpinski_fractal`: Fractal Triángulo de Sierpinski recursivo girando con simetría triangular viva.
15. `rose_maurer`: Rosa Polar de Maurer (geometría armónica de alta precisión con pétalos y cuerdas).
16. `quantum_orbitals`: Orbitales Cuánticos de Hidrógeno (núcleo atómico y 3 elipses de probabilidad en 3D).
17. `mobius_ribbon`: Banda de Möbius 3D (topología infinita de una sola cara rotando suavemente).
18. `off`: Desactivado (0% CPU).
"""

from __future__ import annotations

import colorsys
import math
import time
import tkinter as tk

import numpy as np

MANDALA_MODES: dict[str, str] = {
    "jarvis_ultron": "Matriz Neural Jarvis / Ultron (Avengers)",
    "classic_logo": "Mandala Estrella Clásico (12 Puntas)",
    "kaleidoscope": "Caleidoscopio Sagrado D10 (Espejos)",
    "neural_orb": "Núcleo de Partículas 3D (OpenUltron)",
    "arc_reactor": "Reactor Arc (Turbinas y Bobinas)",
    "hypercube_tesseract": "Hipercubo 4D (Teseracto Giratorio)",
    "lorenz_attractor": "Atractor Caótico de Lorenz 3D",
    "lissajous": "Armonógrafo Cuántico de Lissajous",
    "fourier_spirograph": "Epiciclos de Fourier y Espirógrafo",
    "clifford_torus": "Toroide Hiperbólico 4D (Clifford)",
    "fibonacci_spiral": "Espiral Áurea de Fibonacci (Phi)",
    "chladni_cymatics": "Cimática Resonante y Ondas de Chladni",
    "sacred_merkaba": "Merkaba 3D y Flor de la Vida",
    "sierpinski_fractal": "Fractal Triángulo de Sierpinski",
    "rose_maurer": "Rosa Polar de Maurer (Armónica)",
    "quantum_orbitals": "Orbitales Cuánticos (Modelo Atómico)",
    "mobius_ribbon": "Banda de Möbius 3D (Infinito)",
    "off": "Desactivado (Fondo limpio 0% CPU)",
}

MANDALA_LABEL_TO_MODE: dict[str, str] = {v: k for k, v in MANDALA_MODES.items()}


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
    """Genera colores armónicos (núcleo brillante, acento primario, secundario plasma y profundo) desde el tema del usuario."""
    r, g, b = _hex_to_rgb(accent_hex)
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    is_neutral = s < 0.08

    cr, cg, cb = colorsys.hsv_to_rgb(h, 0.0 if is_neutral else max(0.15, s * 0.42), min(1.0, v * 1.15 + 0.22))
    h2 = (h + 0.085) % 1.0
    sr, sg, sb = colorsys.hsv_to_rgb(
        h if is_neutral else h2,
        0.0 if is_neutral else min(1.0, s * 0.92 + 0.08),
        min(1.0, v * 1.05 + 0.08),
    )
    h3 = (h - 0.065) % 1.0
    dr, dg, db = colorsys.hsv_to_rgb(
        h if is_neutral else h3,
        0.0 if is_neutral else min(1.0, s * 1.02),
        max(0.35, v * 0.78),
    )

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
    for i in range(n_points):
        dists = np.sum((pts - pts[i]) ** 2, axis=1)
        dists[i] = 999.0
        nearest = np.argsort(dists)[:2]
        for j in nearest:
            a, b = (i, int(j)) if i < int(j) else (int(j), i)
            if (a, b) not in edges:
                edges.append((a, b))
    return pts, edges


def _build_lorenz_trajectory(n_steps: int = 360) -> np.ndarray:
    """Integra con RK4 el atractor diferencial de Lorenz (sigma=10, rho=28, beta=8/3) normalizado a radio unitario."""
    sigma, rho, beta = 10.0, 28.0, 8.0 / 3.0
    dt = 0.011
    x, y, z = 0.1, 0.0, 0.0

    def _deriv(px: float, py: float, pz: float) -> tuple[float, float, float]:
        return sigma * (py - px), px * (rho - pz) - py, px * py - beta * pz

    # Descartar transitorio inicial para quedar directamente sobre el atractor extraño
    for _ in range(220):
        dx1, dy1, dz1 = _deriv(x, y, z)
        x += dx1 * dt
        y += dy1 * dt
        z += dz1 * dt

    pts = np.zeros((n_steps, 3), dtype=np.float32)
    for i in range(n_steps):
        k1 = _deriv(x, y, z)
        k2 = _deriv(x + 0.5 * dt * k1[0], y + 0.5 * dt * k1[1], z + 0.5 * dt * k1[2])
        k3 = _deriv(x + 0.5 * dt * k2[0], y + 0.5 * dt * k2[1], z + 0.5 * dt * k2[2])
        k4 = _deriv(x + dt * k3[0], y + dt * k3[1], z + dt * k3[2])
        x += (dt / 6.0) * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0])
        y += (dt / 6.0) * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1])
        z += (dt / 6.0) * (k1[2] + 2 * k2[2] + 2 * k3[2] + k4[2])
        pts[i] = (x, y, z)

    pts -= np.mean(pts, axis=0, keepdims=True)
    max_norm = float(np.max(np.linalg.norm(pts, axis=1))) or 1.0
    return (pts / max_norm) * 1.15


def _build_classic_logo_sparkles(n_dots: int = 84) -> list[tuple[float, float, float, str]]:
    """Genera partículas deterministas en anillos estelares que recrean fielmente el logo mandala original."""
    sparkles: list[tuple[float, float, float, str]] = []
    golden = 2.399963229728653
    keys = ("core", "primary", "secondary", "core")
    for i in range(n_dots):
        ang = i * golden
        rad = 0.28 + 0.72 * math.sqrt((i + 0.5) / n_dots)
        sz = 1.4 + (i % 4) * 0.65
        sparkles.append((ang, rad, sz, keys[i % len(keys)]))
    return sparkles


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
        self.mode = mode if mode in MANDALA_MODES else "jarvis_ultron"
        self.intensity = max(0.12, min(1.0, float(intensity)))

        self.agent_state: str = "listening"
        self.showcase_boost: float = 0.0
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
        self._lorenz_pts = _build_lorenz_trajectory(340)
        self._classic_sparkles = _build_classic_logo_sparkles(84)
        # Caché de colores pre-mezclados (acelera el render en Tkinter eliminando cientos de parseos hex/frame)
        self._blend_cache: dict[tuple[str, int], str] = {}
        # Estado táctil / cursor para paralaje, brillo local y ondas expansivas
        self._ptr_tx: float = 0.0
        self._ptr_ty: float = 0.0
        self._ptr_x: float = 0.0
        self._ptr_y: float = 0.0
        self._ptr_boost: float = 0.0
        self._ptr_target_boost: float = 0.0
        self._ripples: list[tuple[float, float, float]] = []  # (nx, ny, birth_ts)

    def set_theme(self, bg_hex: str, accent_hex: str) -> None:
        self.bg_hex = bg_hex
        self.accent_hex = accent_hex
        self.palette = derive_harmonic_palette(accent_hex)
        self._blend_cache.clear()

    def set_showcase(self, showcase: bool) -> None:
        self._target_showcase = 1.0 if showcase else 0.0

    def on_pointer_move(self, nx: float, ny: float, is_drag: bool = False) -> None:
        """Registra movimiento de dedo o puntero normalizado (-1..1) para paralaje y estela suave."""
        self._ptr_tx = max(-1.0, min(1.0, float(nx)))
        self._ptr_ty = max(-1.0, min(1.0, float(ny)))
        self._ptr_target_boost = 1.0 if is_drag else 0.55
        if is_drag:
            now = time.monotonic()
            if not self._ripples or (now - self._ripples[-1][2]) >= 0.14:
                self._ripples.append((self._ptr_tx, self._ptr_ty, now))
                if len(self._ripples) > 6:
                    self._ripples.pop(0)

    def on_pointer_tap(self, nx: float, ny: float) -> None:
        """Emite una onda armónica expansiva donde tocó el usuario."""
        self._ptr_tx = max(-1.0, min(1.0, float(nx)))
        self._ptr_ty = max(-1.0, min(1.0, float(ny)))
        self._ptr_target_boost = 1.0
        self._ripples.append((self._ptr_tx, self._ptr_ty, time.monotonic()))
        if len(self._ripples) > 6:
            self._ripples.pop(0)

    def on_pointer_leave(self) -> None:
        self._ptr_tx = 0.0
        self._ptr_ty = 0.0
        self._ptr_target_boost = 0.0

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

        self.showcase_boost += (self._target_showcase - self.showcase_boost) * min(1.0, dt * 8.5)

        st = (self.agent_state or "listening").lower()
        is_thinking = st in ("thinking", "pensando") or audio_source == "heartbeat"
        is_speaking = st in ("speaking", "hablando") or audio_source == "tts"
        is_recording = st in ("recording", "grabando") or audio_source == "mic"
        is_executing = st in ("executing", "ejecutando")

        breath_freq = 3.1 if is_thinking else (2.2 if is_executing else 1.25)
        breath_amp = 0.085 if is_thinking else 0.042
        breath = math.sin(now * breath_freq) * breath_amp

        base_target_scale = (
            1.22 if is_thinking
            else 1.12 if is_executing
            else 1.08 if (is_speaking or is_recording)
            else 1.00
        )
        target_scale = base_target_scale + breath + audio_rms * 0.28 + self.showcase_boost * 0.16
        self._cur_scale += (target_scale - self._cur_scale) * min(1.0, dt * 9.0)

        self._ptr_x += (self._ptr_tx - self._ptr_x) * min(1.0, dt * 8.0)
        self._ptr_y += (self._ptr_ty - self._ptr_y) * min(1.0, dt * 8.0)
        self._ptr_boost += (self._ptr_target_boost - self._ptr_boost) * min(1.0, dt * 5.0)
        self._ptr_target_boost = max(0.0, self._ptr_target_boost - dt * 0.55)

        target_speed = (
            2.35 if is_thinking
            else 1.95 if is_executing
            else (1.45 + audio_rms * 1.8) if (is_speaking or is_recording)
            else 0.75
        ) + self._ptr_boost * 0.85
        self._cur_spin_speed += (target_speed - self._cur_spin_speed) * min(1.0, dt * 6.0)

        target_fold = 0.30 if is_thinking else (0.15 if is_executing else 0.0)
        self._cur_fold += (target_fold - self._cur_fold) * min(1.0, dt * 5.0)

        self._phase_1 = (self._phase_1 + dt * 0.52 * self._cur_spin_speed) % (math.tau * 20)
        self._phase_2 = (self._phase_2 - dt * 0.37 * self._cur_spin_speed) % (math.tau * 20)
        self._phase_3 = (self._phase_3 + dt * 0.81 * self._cur_spin_speed) % (math.tau * 20)

        eff_alpha = min(
            1.0,
            self.intensity * (0.48 + 0.52 * self.showcase_boost)
            + audio_rms * 0.25
            + (0.12 if is_thinking else 0.0)
            + self._ptr_boost * 0.16,
        )

        # Paralaje suave hacia el dedo o puntero
        cx = viewport_w * 0.5 + self._ptr_x * min(viewport_w * 0.045, 28.0)
        cy = scroll_top_y + viewport_h * 0.5 + self._ptr_y * min(viewport_h * 0.045, 28.0)
        base_r = min(viewport_w, viewport_h) * 0.31 * self._cur_scale

        m = self.mode
        if m == "classic_logo":
            self._draw_classic_logo_mandala(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)
        elif m == "kaleidoscope":
            self._draw_kaleidoscope(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        elif m == "neural_orb":
            self._draw_neural_orb(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_executing, now)
        elif m == "lorenz_attractor":
            self._draw_lorenz_attractor(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)
        elif m == "lissajous":
            self._draw_lissajous_harmonograph(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        elif m == "fourier_spirograph":
            self._draw_fourier_spirograph(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        elif m == "clifford_torus":
            self._draw_clifford_torus(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        elif m == "fibonacci_spiral":
            self._draw_fibonacci_spiral(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)
        elif m == "chladni_cymatics":
            self._draw_chladni_cymatics(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        elif m == "sacred_merkaba":
            self._draw_sacred_merkaba(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)
        elif m == "arc_reactor":
            self._draw_arc_reactor(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)
        elif m == "hypercube_tesseract":
            self._draw_hypercube_tesseract(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)
        elif m == "sierpinski_fractal":
            self._draw_sierpinski_fractal(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        elif m == "rose_maurer":
            self._draw_rose_maurer(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        elif m == "quantum_orbitals":
            self._draw_quantum_orbitals(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)
        elif m == "mobius_ribbon":
            self._draw_mobius_ribbon(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, now)
        else:
            self._draw_jarvis_ultron_mandala(cx, cy, base_r, eff_alpha, audio_rms, audio_bands, is_thinking, now)

        # Ondas armónicas táctiles al tocar o deslizar sobre el mandala
        if self._ripples:
            alive: list[tuple[float, float, float]] = []
            max_rad = min(viewport_w, viewport_h) * 0.42
            for rnx, rny, birth in self._ripples:
                age = now - birth
                if age < 0.95:
                    alive.append((rnx, rny, birth))
                    t = age / 0.95
                    rad = 14.0 + max_rad * (1.0 - (1.0 - t) ** 2.4)
                    rx = viewport_w * 0.5 + rnx * viewport_w * 0.46
                    ry = scroll_top_y + viewport_h * 0.5 + rny * viewport_h * 0.46
                    col = self._c("core" if t < 0.35 else "primary", (1.0 - t) * 0.65)
                    self.canvas.create_oval(
                        rx - rad, ry - rad, rx + rad, ry + rad,
                        outline=col, width=max(1, int(round((1.0 - t) * 3.0))),
                        tags=self.TAG,
                    )
            self._ripples = alive

        self.canvas.tag_lower(self.TAG)

    def _c(self, key: str, alpha: float) -> str:
        # Cuantizar alpha en 64 pasos para acertar casi siempre en caché (~3x menos strings/frame)
        q = int(max(0.0, min(1.0, float(alpha))) * 64.0 + 0.5)
        ck = (key, q)
        hit = self._blend_cache.get(ck)
        if hit is not None:
            return hit
        col = blend_hex(self.bg_hex, self.palette[key], q / 64.0)
        self._blend_cache[ck] = col
        return col

    def _rotate_3d(self, pts: np.ndarray, ax: float, ay: float, az: float) -> np.ndarray:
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
        return np.stack([x3, y3, z2], axis=1)

    def _draw_glowing_core(self, cx: float, cy: float, r: float, eff_alpha: float, rms: float, now: float) -> None:
        c = self.canvas
        core_pulse = 1.0 + rms * 0.45 + 0.12 * math.sin(now * 4.5)
        for rad_k, col_k, al in (
            (0.28 * core_pulse, "deep", 0.15),
            (0.18 * core_pulse, "primary", 0.28),
            (0.095 * core_pulse, "secondary", 0.52),
            (0.042 * core_pulse, "core", 0.92),
        ):
            rr = r * rad_k
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=self._c(col_k, eff_alpha * al), outline="", tags=self.TAG)

    def _draw_circular_equalizer(
        self,
        cx: float,
        cy: float,
        ring_r: float,
        eff_alpha: float,
        bands: np.ndarray,
        phase_rot: float,
    ) -> None:
        """Ecualizador radial giratorio de 48 barras simétricas."""
        c = self.canvas
        n_bars = 48
        nb = len(bands)
        bar_col_low = self._c("primary", eff_alpha * 0.72)
        bar_col_hi = self._c("core", eff_alpha * 0.92)

        for i in range(n_bars):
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

    # ------------------------------------------------------------------
    # 1. Matriz Neural Jarvis / Ultron (Avengers: Age of Ultron)
    # ------------------------------------------------------------------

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
        c = self.canvas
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

        self._draw_circular_equalizer(cx, cy, r, eff_alpha, bands, self._phase_1)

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
            c.create_polygon(pts, fill="", outline=self._c(col_key, eff_alpha * al), width=1, smooth=True, tags=self.TAG)

        fold_scale = 1.0 - self._cur_fold * 0.45
        rot = self._rotate_3d(self._sphere_pts * fold_scale, self._phase_1 * 0.7, self._phase_2 * 0.9, self._phase_3 * 0.35)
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
                float(proj_x[i]), float(proj_y[i]), float(proj_x[j]), float(proj_y[j]),
                fill=col, width=2 if is_firing else 1, tags=self.TAG,
            )

        node_front = self._c("core", min(1.0, eff_alpha * 0.92))
        node_back = self._c("secondary", eff_alpha * 0.40)
        for i in range(len(self._sphere_pts)):
            z = float(proj_z[i])
            nr = 2.6 if z > 0.25 else 1.5
            c.create_oval(
                float(proj_x[i]) - nr, float(proj_y[i]) - nr, float(proj_x[i]) + nr, float(proj_y[i]) + nr,
                fill=node_front if z > 0.15 else node_back, outline="", tags=self.TAG,
            )

        self._draw_glowing_core(cx, cy, r, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 2. Mandala Estrella Clásico (Logo Original de 12 puntas animado)
    # ------------------------------------------------------------------

    def _draw_classic_logo_mandala(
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
        """Recrea el Mandala Estrella de 12 puntas del logo original con arcos rotos y constelación de chispas."""
        c = self.canvas
        nb = len(bands)

        # 1. Arcos orbitales finos discontinuos exteriores e intermedios (como en el logo original)
        for ring_mul, n_seg, ph, col_k, al in (
            (1.16, 12, self._phase_1 * 0.5, "deep", 0.58),
            (1.04, 9, -self._phase_2 * 0.65, "primary", 0.66),
            (0.84, 12, self._phase_1 * 0.8, "secondary", 0.52),
        ):
            rr = r * ring_mul
            deg_base = math.degrees(ph)
            span = (360.0 / n_seg) * 0.54
            col = self._c(col_k, eff_alpha * al)
            for s in range(n_seg):
                b_val = float(bands[(s * 2) % nb]) if nb else 0.0
                rr_dyn = rr * (1.0 + b_val * 0.06)
                c.create_arc(
                    cx - rr_dyn, cy - rr_dyn, cx + rr_dyn, cy + rr_dyn,
                    start=deg_base + s * (360.0 / n_seg),
                    extent=span,
                    style=tk.ARC,
                    outline=col,
                    width=2 if ring_mul > 1.0 else 1,
                    tags=self.TAG,
                )

        # 2. Polígonos estrellados entrelazados {12/5}, {12/4} y {12/3} + estrella loto interior de 12 puntas
        def _draw_star_polygon(n_pts: int, step_k: int, rad: float, rot: float, col: str, w: int = 1) -> None:
            g = math.gcd(n_pts, step_k)
            per = n_pts // g
            for comp in range(g):
                coords: list[float] = []
                for m_i in range(per + 1):
                    idx = (comp + m_i * step_k) % n_pts
                    ang = (idx / n_pts) * math.tau + rot
                    coords.append(cx + math.cos(ang) * rad)
                    coords.append(cy + math.sin(ang) * rad)
                c.create_line(coords, fill=col, width=w, tags=self.TAG)

        bass = float(np.mean(bands[:6])) if nb >= 6 else 0.0
        mid = float(np.mean(bands[6:15])) if nb >= 15 else 0.0
        treb = float(np.mean(bands[15:])) if nb >= 16 else 0.0

        _draw_star_polygon(12, 5, r * (1.05 + bass * 0.14), self._phase_1 * 0.35, self._c("deep", eff_alpha * 0.72), 1)
        _draw_star_polygon(12, 5, r * (0.96 + mid * 0.12), -self._phase_2 * 0.35 + 0.13, self._c("primary", eff_alpha * 0.85), 1)
        _draw_star_polygon(12, 4, r * (0.78 + mid * 0.10), self._phase_1 * 0.55, self._c("secondary", eff_alpha * 0.78), 1)
        _draw_star_polygon(12, 3, r * (0.56 + treb * 0.10), -self._phase_3 * 0.35, self._c("core", eff_alpha * 0.82), 1)

        # Estrella central de 12 puntas alrededor del núcleo dorado
        lotus_pts: list[float] = []
        for i in range(24):
            ang = (i / 24.0) * math.tau + self._phase_1 * 0.45
            rr = r * (0.36 + rms * 0.10) if i % 2 == 0 else r * 0.19
            lotus_pts.append(cx + math.cos(ang) * rr)
            lotus_pts.append(cy + math.sin(ang) * rr)
        c.create_polygon(
            lotus_pts,
            fill=self._c("primary", eff_alpha * 0.10),
            outline=self._c("core", eff_alpha * 0.92),
            width=1,
            tags=self.TAG,
        )

        # 3. Constelación de partículas y chispas orbitales
        spin_sp = self._phase_1 * 0.30
        for idx_s, (ang0, rad0, sz0, ck) in enumerate(self._classic_sparkles):
            b_amp = float(bands[idx_s % nb]) if nb else 0.0
            ang = ang0 + spin_sp * (1.0 if idx_s % 2 == 0 else -0.7)
            rr = r * rad0 * (0.96 + b_amp * 0.16)
            px = cx + math.cos(ang) * rr
            py = cy + math.sin(ang) * rr
            twinkle = 0.55 + 0.45 * math.sin(now * (3.5 if is_thinking else 2.0) + idx_s)
            dr = sz0 * (0.85 + b_amp * 0.65)
            c.create_oval(
                px - dr, py - dr, px + dr, py + dr,
                fill=self._c(ck, eff_alpha * (0.45 + 0.50 * twinkle)),
                outline="",
                tags=self.TAG,
            )

        self._draw_glowing_core(cx, cy, r * 1.15, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 3. Caleidoscopio Sagrado D_10
    # ------------------------------------------------------------------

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
        c = self.canvas
        self._draw_circular_equalizer(cx, cy, r * 0.96, eff_alpha, bands, self._phase_1)
        n_sym = 10
        nb = len(bands)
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
                c.create_polygon(pts, fill=col_fill, outline=col_outline, width=1, smooth=False, tags=self.TAG)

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

    # ------------------------------------------------------------------
    # 4. Núcleo Neural 3D (OpenUltron)
    # ------------------------------------------------------------------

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
        c = self.canvas
        fold = 1.0 - self._cur_fold * 0.55
        rot = self._rotate_3d(self._orb_pts * fold, self._phase_1 * 0.9, self._phase_2 * 1.1, self._phase_3 * 0.5)
        nb = len(bands)

        ring_alpha = eff_alpha * (0.78 if is_executing else 0.36)
        for tilt, ph, col_k in ((0.42, self._phase_1 * 2.0, "primary"), (-0.48, self._phase_2 * 2.2, "secondary")):
            r_pts: list[float] = []
            for s in range(44):
                th = (s / 44) * math.tau + ph
                rx = math.cos(th) * r * 1.12
                ry = math.sin(th) * r * 1.12 * math.sin(tilt)
                rot_x = rx * math.cos(tilt * 0.7) - ry * math.sin(tilt * 0.7)
                rot_y = rx * math.sin(tilt * 0.7) + ry * math.cos(tilt * 0.7)
                r_pts.extend([cx + rot_x, cy + rot_y])
            c.create_polygon(r_pts, fill="", outline=self._c(col_k, ring_alpha), width=1, smooth=True, tags=self.TAG)

        order = np.argsort(rot[:, 2])
        for idx in order:
            b_amp = float(bands[int(idx) % nb]) if nb else 0.0
            rad_dyn = r * (0.86 + b_amp * 0.28 + rms * 0.14)
            px = cx + float(rot[idx, 0]) * rad_dyn
            py = cy + float(rot[idx, 1]) * rad_dyn
            pz = float(rot[idx, 2])
            depth_t = (pz + 1.0) * 0.5
            pr = 1.4 + depth_t * 2.6 + b_amp * 1.5
            col_k = "core" if depth_t > 0.72 else ("primary" if depth_t > 0.38 else "deep")
            c.create_oval(
                px - pr, py - pr, px + pr, py + pr,
                fill=self._c(col_k, eff_alpha * (0.28 + depth_t * 0.68)),
                outline="",
                tags=self.TAG,
            )

        self._draw_glowing_core(cx, cy, r * 0.85, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 5. Atractor Caótico de Lorenz 3D
    # ------------------------------------------------------------------

    def _draw_lorenz_attractor(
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
        """Proyección 3D del sistema diferencial de Lorenz (sigma=10, rho=28, beta=8/3) con pulsos viajeros."""
        c = self.canvas
        self._draw_circular_equalizer(cx, cy, r * 1.05, eff_alpha * 0.82, bands, -self._phase_2)

        scale_dyn = r * (1.02 + rms * 0.22)
        rot = self._rotate_3d(self._lorenz_pts, self._phase_1 * 0.65, self._phase_2 * 0.85, self._phase_3 * 0.30)
        px = cx + rot[:, 0] * scale_dyn
        py = cy + rot[:, 1] * scale_dyn
        pz = rot[:, 2]

        n_pts = len(self._lorenz_pts)
        chunk = 14
        head_idx = int((now * (110.0 if is_thinking else 55.0)) % n_pts)
        nb = len(bands)

        for start in range(0, n_pts - 1, chunk):
            end = min(n_pts, start + chunk + 1)
            seg_coords: list[float] = []
            b_amp = float(bands[(start // chunk) % nb]) if nb else 0.0
            for k in range(start, end):
                wobble = 1.0 + b_amp * 0.08 * math.sin(k * 0.3 + now * 4.0)
                seg_coords.append(cx + (float(px[k]) - cx) * wobble)
                seg_coords.append(cy + (float(py[k]) - cy) * wobble)
            z_mean = float(np.mean(pz[start:end]))
            dist_head = min(abs(start - head_idx), n_pts - abs(start - head_idx))
            is_pulse = dist_head < chunk * 2
            col_k = "core" if is_pulse else ("primary" if z_mean > 0.0 else "secondary")
            al = 0.96 if is_pulse else (0.72 if z_mean > 0.0 else 0.38)
            c.create_line(
                seg_coords,
                fill=self._c(col_k, eff_alpha * al),
                width=2 if is_pulse else 1,
                smooth=True,
                tags=self.TAG,
            )

        # Dos partículas viajeras luminosas sobre las alas de la mariposa de Lorenz
        for offset, ck in ((0, "core"), (n_pts // 2, "secondary")):
            idx = (head_idx + offset) % n_pts
            hx, hy = float(px[idx]), float(py[idx])
            for rr, al in ((7.0 + rms * 5.0, 0.28), (3.5, 0.95)):
                c.create_oval(hx - rr, hy - rr, hx + rr, hy + rr, fill=self._c(ck, eff_alpha * al), outline="", tags=self.TAG)

    # ------------------------------------------------------------------
    # 6. Armonógrafo Cuántico de Lissajous
    # ------------------------------------------------------------------

    def _draw_lissajous_harmonograph(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        now: float,
    ) -> None:
        """Curvas paramétricas de Lissajous entrelazadas x=A*sin(a*t+delta), y=B*sin(b*t) con deriva de fase."""
        c = self.canvas
        nb = len(bands)
        bass = float(np.mean(bands[:6])) if nb >= 6 else 0.0
        mid = float(np.mean(bands[6:15])) if nb >= 15 else 0.0
        treb = float(np.mean(bands[15:])) if nb >= 16 else 0.0

        # Marco circular de osciloscopio cuántico con marcas graduadas
        c.create_oval(cx - r * 1.08, cy - r * 1.08, cx + r * 1.08, cy + r * 1.08, outline=self._c("deep", eff_alpha * 0.32), width=1, tags=self.TAG)
        for t_i in range(24):
            ang = (t_i / 24.0) * math.tau + self._phase_1 * 0.15
            b_v = float(bands[t_i % nb]) if nb else 0.0
            r0 = r * 1.08
            r1 = r * (1.13 + b_v * 0.20)
            c.create_line(
                cx + math.cos(ang) * r0, cy + math.sin(ang) * r0,
                cx + math.cos(ang) * r1, cy + math.sin(ang) * r1,
                fill=self._c("primary", eff_alpha * 0.65), width=2, tags=self.TAG,
            )

        harmonics = (
            (3, 2, self._phase_1 * 1.3, 0.96 + bass * 0.14, "deep", 0.55, 1, 140),
            (5, 4, -self._phase_2 * 1.5, 0.84 + mid * 0.16, "primary", 0.78, 2, 180),
            (7, 6, self._phase_3 * 1.1, 0.66 + treb * 0.18, "core", 0.88, 1, 200),
        )
        rot_g = self._phase_1 * 0.22
        cg, sg = math.cos(rot_g), math.sin(rot_g)

        for fa, fb, delta, amp_mul, col_k, al, lw, n_s in harmonics:
            pts: list[float] = []
            rr = r * amp_mul
            for s in range(n_s + 1):
                t = (s / n_s) * math.tau
                lx = math.sin(fa * t + delta) * rr
                ly = math.sin(fb * t) * rr * (0.86 + 0.14 * math.cos(now * 1.4))
                rx = lx * cg - ly * sg
                ry = lx * sg + ly * cg
                pts.extend([cx + rx, cy + ry])
            c.create_line(pts, fill=self._c(col_k, eff_alpha * al), width=lw, smooth=True, tags=self.TAG)

        self._draw_glowing_core(cx, cy, r * 0.75, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 7. Epiciclos Armónicos de Fourier y Espirógrafo
    # ------------------------------------------------------------------

    def _draw_fourier_spirograph(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        now: float,
    ) -> None:
        """Hipotrocoides/Epitrocoides planetarias + tren en vivo de epiciclos de Fourier giratorios."""
        c = self.canvas
        self._draw_circular_equalizer(cx, cy, r * 1.04, eff_alpha * 0.75, bands, self._phase_1)
        nb = len(bands)
        bass = float(np.mean(bands[:8])) if nb >= 8 else 0.0
        treb = float(np.mean(bands[14:])) if nb >= 15 else 0.0

        # Dos curvas espirógrafas hipotrocoides contrarrotantes: z(t) = (R-r)e^{it} + d*e^{-i((R-r)/r)t}
        for R_big, r_sm, d_arm, rot_ph, col_k, al in (
            (1.0, 3.0 / 11.0, 0.36 + bass * 0.16, self._phase_1 * 0.4, "primary", 0.78),
            (0.76, 2.0 / 9.0, 0.30 + treb * 0.18, -self._phase_2 * 0.5, "secondary", 0.68),
        ):
            pts: list[float] = []
            n_steps = 220
            max_t = math.tau * 3.0
            ratio = (R_big - r_sm) / r_sm
            norm = R_big - r_sm + d_arm
            for s in range(n_steps + 1):
                t = (s / n_steps) * max_t
                x = ((R_big - r_sm) * math.cos(t) + d_arm * math.cos(ratio * t)) / norm
                y = ((R_big - r_sm) * math.sin(t) - d_arm * math.sin(ratio * t)) / norm
                ca, sa = math.cos(rot_ph), math.sin(rot_ph)
                rx = (x * ca - y * sa) * r * 0.94
                ry = (x * sa + y * ca) * r * 0.94
                pts.extend([cx + rx, cy + ry])
            c.create_line(pts, fill=self._c(col_k, eff_alpha * al), width=1, smooth=True, tags=self.TAG)

        # Tren mecánico de 4 epiciclos de Fourier girando en vivo desde el centro
        ex, ey = cx, cy
        epicycles = (
            (0.42, 1.0, self._phase_1 * 1.6, "secondary"),
            (0.24 + bass * 0.10, -3.0, self._phase_2 * 2.0, "primary"),
            (0.14 + treb * 0.08, 5.0, self._phase_3 * 1.8, "core"),
            (0.07 + rms * 0.06, -7.0, self._phase_1 * 3.0, "core"),
        )
        for rad_f, freq, ph0, ck in epicycles:
            er = r * rad_f
            c.create_oval(ex - er, ey - er, ex + er, ey + er, outline=self._c(ck, eff_alpha * 0.42), width=1, tags=self.TAG)
            ang = freq * now * 0.9 + ph0
            nx = ex + math.cos(ang) * er
            ny = ey + math.sin(ang) * er
            c.create_line(ex, ey, nx, ny, fill=self._c(ck, eff_alpha * 0.85), width=2, tags=self.TAG)
            c.create_oval(nx - 2.5, ny - 2.5, nx + 2.5, ny + 2.5, fill=self._c("core", eff_alpha * 0.95), outline="", tags=self.TAG)
            ex, ey = nx, ny

        # Punta trazadora incandescente
        c.create_oval(ex - 6, ey - 6, ex + 6, ey + 6, fill=self._c("core", eff_alpha * 0.35), outline="", tags=self.TAG)
        self._draw_glowing_core(cx, cy, r * 0.65, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 8. Toroide Hiperbólico 4D de Clifford (S^3 -> R^2)
    # ------------------------------------------------------------------

    def _draw_clifford_torus(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        now: float,
    ) -> None:
        """Proyección estereográfica desde 4D de un Toro de Clifford (x,y,z,w) rotando en los planos XW e YZ."""
        c = self.canvas
        n_u, n_v = 12, 18
        nb = len(bands)
        a_xw = self._phase_1 * 0.65
        a_yz = self._phase_2 * 0.55
        a_xy = self._phase_3 * 0.25
        cxw, sxw = math.cos(a_xw), math.sin(a_xw)
        cyz, syz = math.cos(a_yz), math.sin(a_yz)
        cxy, sxy = math.cos(a_xy), math.sin(a_xy)

        inv_s2 = 1.0 / math.sqrt(2.0)
        grid_x = np.zeros((n_u, n_v), dtype=np.float32)
        grid_y = np.zeros((n_u, n_v), dtype=np.float32)
        grid_w = np.zeros((n_u, n_v), dtype=np.float32)

        for iu in range(n_u):
            u = (iu / n_u) * math.tau
            b_u = float(bands[(iu * 2) % nb]) if nb else 0.0
            ru = inv_s2 * (1.0 + b_u * 0.14)
            cu, su = math.cos(u) * ru, math.sin(u) * ru
            for iv in range(n_v):
                v = (iv / n_v) * math.tau
                rv = inv_s2 * (1.0 + rms * 0.10 * math.sin(3 * v + now * 4.0))
                x0, y0 = cu, su
                z0, w0 = math.cos(v) * rv, math.sin(v) * rv

                # Rotación 4D en planos XW e YZ
                x1 = x0 * cxw - w0 * sxw
                w1 = x0 * sxw + w0 * cxw
                y1 = y0 * cyz - z0 * syz
                z1 = y0 * syz + z0 * cyz

                # Rotación suave 2D en XY
                x2 = x1 * cxy - y1 * sxy
                y2 = x1 * sxy + y1 * cxy

                # Proyección estereográfica acotada desde 4D
                denom = max(0.75, 2.05 - w1)
                scale = r * 1.18 / denom
                grid_x[iu, iv] = cx + x2 * scale
                grid_y[iu, iv] = cy + y2 * scale
                grid_w[iu, iv] = z1 + w1

        for iu in range(n_u):
            pts: list[float] = []
            for iv in range(n_v):
                pts.extend([float(grid_x[iu, iv]), float(grid_y[iu, iv])])
            w_avg = float(np.mean(grid_w[iu, :]))
            ck = "core" if w_avg > 0.35 else ("primary" if w_avg > -0.1 else "deep")
            c.create_polygon(pts, fill="", outline=self._c(ck, eff_alpha * 0.56), width=1, smooth=True, tags=self.TAG)

        for iv in range(0, n_v, 2):
            pts = []
            for iu in range(n_u):
                pts.extend([float(grid_x[iu, iv]), float(grid_y[iu, iv])])
            c.create_polygon(pts, fill="", outline=self._c("secondary", eff_alpha * 0.44), width=1, smooth=True, tags=self.TAG)

        self._draw_glowing_core(cx, cy, r * 0.72, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 9. Espiral Áurea de Fibonacci (Filotaxis Phi)
    # ------------------------------------------------------------------

    def _draw_fibonacci_spiral(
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
        """Semillas de filotaxis al ángulo áureo 137.50776° con espirales parásticas F_7=13 y F_8=21."""
        c = self.canvas
        n_seeds = 132
        golden_angle = math.pi * (3.0 - math.sqrt(5.0))
        nb = len(bands)

        xs = np.zeros(n_seeds, dtype=np.float32)
        ys = np.zeros(n_seeds, dtype=np.float32)
        amps = np.zeros(n_seeds, dtype=np.float32)

        rot = self._phase_1 * 0.45
        wave_speed = 6.5 if is_thinking else 3.2
        for n in range(1, n_seeds + 1):
            idx = n - 1
            frac = math.sqrt(n / float(n_seeds))
            b_v = float(bands[int(frac * (nb - 1))]) if nb > 0 else 0.0
            ripple = 1.0 + 0.08 * math.sin(frac * 12.0 - now * wave_speed) + b_v * 0.18
            rad = r * 1.08 * frac * ripple
            th = n * golden_angle + rot
            xs[idx] = cx + math.cos(th) * rad
            ys[idx] = cy + math.sin(th) * rad
            amps[idx] = b_v

        # Conectar espirales parásticas de Fibonacci (pasos 13 y 21)
        for step_fib, ck, al in ((13, "primary", 0.48), (21, "secondary", 0.36)):
            for start in range(step_fib):
                pts: list[float] = []
                k = start
                while k < n_seeds:
                    pts.extend([float(xs[k]), float(ys[k])])
                    k += step_fib
                if len(pts) >= 6:
                    c.create_line(pts, fill=self._c(ck, eff_alpha * al), width=1, smooth=True, tags=self.TAG)

        # Semillas luminosas escaladas según proporción áurea y espectro
        for i in range(n_seeds):
            frac = (i + 1) / float(n_seeds)
            sr = 1.4 + frac * 2.4 + float(amps[i]) * 2.2
            ck = "core" if float(amps[i]) > 0.35 or i < 18 else ("primary" if i % 2 == 0 else "secondary")
            c.create_oval(
                float(xs[i]) - sr, float(ys[i]) - sr, float(xs[i]) + sr, float(ys[i]) + sr,
                fill=self._c(ck, eff_alpha * (0.50 + 0.45 * (1.0 - frac * 0.4))),
                outline="",
                tags=self.TAG,
            )

        self._draw_glowing_core(cx, cy, r * 0.70, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 10. Cimática Resonante y Ondas Nodales de Chladni
    # ------------------------------------------------------------------

    def _draw_chladni_cymatics(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        now: float,
    ) -> None:
        """Anillos acústicos estacionarios tipo placa vibrante de Chladni excitados por graves, medios y agudos."""
        c = self.canvas
        nb = len(bands)
        bass = float(np.mean(bands[:6])) if nb >= 6 else 0.0
        mid = float(np.mean(bands[6:15])) if nb >= 15 else 0.0
        treb = float(np.mean(bands[15:])) if nb >= 16 else 0.0

        modes = (
            (1.08, 6, 12, bass, "deep", 0.48, 1),
            (0.92, 8, 16, mid, "primary", 0.72, 2),
            (0.75, 5, 10, bass * 0.7 + mid * 0.5, "secondary", 0.68, 1),
            (0.58, 10, 20, treb, "primary", 0.78, 1),
            (0.40, 4, 8, rms, "core", 0.88, 2),
            (0.24, 6, 12, treb, "core", 0.92, 1),
        )
        steps = 96
        for rad_k, n1, n2, amp, ck, al, lw in modes:
            pts: list[float] = []
            a1 = (0.055 + amp * 0.16) * math.cos(now * 3.4 + rad_k * 4.0)
            a2 = (0.035 + amp * 0.11) * math.sin(now * 2.6 - rad_k * 3.0)
            rot = self._phase_1 * (0.25 if n1 % 2 == 0 else -0.25)
            for s in range(steps):
                th = (s / steps) * math.tau
                rr = r * rad_k * (1.0 + a1 * math.cos(n1 * th) + a2 * math.cos(n2 * th))
                pts.append(cx + math.cos(th + rot) * rr)
                pts.append(cy + math.sin(th + rot) * rr)
            c.create_polygon(pts, fill="", outline=self._c(ck, eff_alpha * al), width=lw, smooth=True, tags=self.TAG)

        # Líneas nodales radiales sutiles
        for k in range(12):
            ang = (k / 12.0) * math.tau + self._phase_2 * 0.15
            b_v = float(bands[(k * 2) % nb]) if nb else 0.0
            c.create_line(
                cx + math.cos(ang) * r * 0.18,
                cy + math.sin(ang) * r * 0.18,
                cx + math.cos(ang) * r * (1.05 + b_v * 0.18),
                cy + math.sin(ang) * r * (1.05 + b_v * 0.18),
                fill=self._c("deep", eff_alpha * 0.26),
                width=1,
                tags=self.TAG,
            )

        self._draw_glowing_core(cx, cy, r * 0.75, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 11. Merkaba 3D y Flor de la Vida (Geometría Sagrada)
    # ------------------------------------------------------------------

    def _draw_sacred_merkaba(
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
        """Celosía sagrada Semilla/Flor de la Vida + Merkaba 3D (dos tetraedros regulares interpenetrados contrarrotantes)."""
        c = self.canvas
        self._draw_circular_equalizer(cx, cy, r * 1.02, eff_alpha * 0.78, bands, self._phase_1)

        # 1. Semilla / Flor de la Vida (1 círculo central + 6 pétalos a radio R_s + anillo exterior)
        rs = r * 0.48
        fl_col = self._c("deep", eff_alpha * 0.40)
        c.create_oval(cx - rs, cy - rs, cx + rs, cy + rs, outline=fl_col, width=1, tags=self.TAG)
        for k in range(6):
            ang = (k / 6.0) * math.tau + self._phase_2 * 0.22
            px = cx + math.cos(ang) * rs
            py = cy + math.sin(ang) * rs
            c.create_oval(px - rs, py - rs, px + rs, py + rs, outline=fl_col, width=1, tags=self.TAG)
        c.create_oval(cx - rs * 2.0, cy - rs * 2.0, cx + rs * 2.0, cy + rs * 2.0, outline=self._c("primary", eff_alpha * 0.36), width=1, tags=self.TAG)

        # 2. Dos tetraedros regulares 3D contrarrotantes (Estrella Tetraédrica / Merkaba)
        s3 = 1.0 / math.sqrt(3.0)
        tet_a = np.array(
            [[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]],
            dtype=np.float32,
        ) * s3
        tet_b = -tet_a
        tet_edges = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))

        scale_m = r * (0.86 + rms * 0.18 + (0.06 if is_thinking else 0.0))
        rot_a = self._rotate_3d(tet_a, self._phase_1 * 0.85, self._phase_2 * 1.1, self._phase_3 * 0.4)
        rot_b = self._rotate_3d(tet_b, -self._phase_1 * 0.85, -self._phase_2 * 1.05, self._phase_3 * 0.5)

        for pts_3d, col_k, al in ((rot_a, "primary", 0.90), (rot_b, "secondary", 0.86)):
            px = cx + pts_3d[:, 0] * scale_m
            py = cy + pts_3d[:, 1] * scale_m
            for i, j in tet_edges:
                c.create_line(
                    float(px[i]), float(py[i]), float(px[j]), float(py[j]),
                    fill=self._c(col_k, eff_alpha * al),
                    width=2,
                    tags=self.TAG,
                )
            for i in range(4):
                vr = 3.2 + rms * 2.0
                c.create_oval(
                    float(px[i]) - vr, float(py[i]) - vr, float(px[i]) + vr, float(py[i]) + vr,
                    fill=self._c("core", eff_alpha * 0.96),
                    outline="",
                    tags=self.TAG,
                )

        self._draw_glowing_core(cx, cy, r * 0.80, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 12. Reactor Arc (Turbinas, Bobinas y Núcleo Triangular)
    # ------------------------------------------------------------------

    def _draw_arc_reactor(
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
        c = self.canvas
        nb = len(bands)
        c.create_oval(
            cx - r * 1.15, cy - r * 1.15, cx + r * 1.15, cy + r * 1.15,
            outline=self._c("deep", eff_alpha * 0.55), width=2, tags=self.TAG,
        )
        c.create_oval(
            cx - r * 1.02, cy - r * 1.02, cx + r * 1.02, cy + r * 1.02,
            outline=self._c("primary", eff_alpha * 0.72), width=2, tags=self.TAG,
        )
        c.create_oval(
            cx - r * 0.68, cy - r * 0.68, cx + r * 0.68, cy + r * 0.68,
            outline=self._c("secondary", eff_alpha * 0.68), width=2, tags=self.TAG,
        )

        # 10 bobinas radiales tipo turbina luminosas sincronizadas con el audio
        n_coils = 10
        rot_c = self._phase_1 * 0.25
        for i in range(n_coils):
            ang = (i / n_coils) * math.tau + rot_c
            b_v = float(bands[(i * 2) % nb]) if nb else 0.0
            a_l = ang - 0.14
            a_r = ang + 0.14
            ri = r * 0.70
            ro = r * (0.98 + b_v * 0.16)
            pts = [
                cx + math.cos(a_l) * ri, cy + math.sin(a_l) * ri,
                cx + math.cos(a_l) * ro, cy + math.sin(a_l) * ro,
                cx + math.cos(a_r) * ro, cy + math.sin(a_r) * ro,
                cx + math.cos(a_r) * ri, cy + math.sin(a_r) * ri,
            ]
            col = self._c("core" if b_v > 0.35 or is_thinking else "primary", eff_alpha * (0.58 + b_v * 0.38))
            c.create_polygon(pts, fill=self._c("primary", eff_alpha * (0.14 + b_v * 0.25)), outline=col, width=1, tags=self.TAG)

        # Triángulo inverso icónico de paladio/plasma giratorio + haz interior
        for mul, ph, ck, lw in (
            (0.62 + rms * 0.08, -self._phase_2 * 0.45, "core", 2),
            (0.46 + rms * 0.05, self._phase_1 * 0.6, "secondary", 1),
        ):
            tri: list[float] = []
            for k in range(3):
                ang = (k / 3.0) * math.tau + math.pi / 2.0 + ph
                tri.extend([cx + math.cos(ang) * r * mul, cy + math.sin(ang) * r * mul])
            c.create_polygon(tri, fill=self._c(ck, eff_alpha * 0.08), outline=self._c(ck, eff_alpha * 0.90), width=lw, tags=self.TAG)

        self._draw_glowing_core(cx, cy, r * 0.95, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 13. Hipercubo 4D (Teseracto Giratorio)
    # ------------------------------------------------------------------

    def _draw_hypercube_tesseract(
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
        c = self.canvas
        self._draw_circular_equalizer(cx, cy, r * 1.05, eff_alpha * 0.62, bands, -self._phase_2)

        verts = np.array(
            [[x, y, z, w] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1) for w in (-1, 1)],
            dtype=np.float32,
        )
        # 32 aristas: dos vértices que difieren exactamente en 1 coordenada
        edges = [
            (i, j) for i in range(16) for j in range(i + 1, 16)
            if int(np.sum(np.abs(verts[i] - verts[j]) > 0.1)) == 1
        ]

        a_xw = self._phase_1 * 0.72
        a_yz = self._phase_2 * 0.58
        a_xz = self._phase_3 * 0.30
        cxw, sxw = math.cos(a_xw), math.sin(a_xw)
        cyz, syz = math.cos(a_yz), math.sin(a_yz)
        cxz, sxz = math.cos(a_xz), math.sin(a_xz)

        proj_x = np.zeros(16, dtype=np.float32)
        proj_y = np.zeros(16, dtype=np.float32)
        proj_w = np.zeros(16, dtype=np.float32)
        sc = r * (0.98 + rms * 0.18 + (0.06 if is_thinking else 0.0))

        for i in range(16):
            x, y, z, w = [float(v) for v in verts[i]]
            x1, w1 = x * cxw - w * sxw, x * sxw + w * cxw
            y1, z1 = y * cyz - z * syz, y * syz + z * cyz
            x2, z2 = x1 * cxz - z1 * sxz, x1 * sxz + z1 * cxz
            dw = max(1.2, 3.0 - w1)
            dz = max(1.2, 3.6 - z2 * (1.8 / dw))
            f = (2.1 / dw) * (2.6 / dz)
            proj_x[i] = cx + x2 * f * sc * 0.72
            proj_y[i] = cy + y1 * f * sc * 0.72
            proj_w[i] = w1

        for idx_e, (i, j) in enumerate(edges):
            w_avg = 0.5 * (float(proj_w[i]) + float(proj_w[j]))
            is_inner = w_avg > 0.25
            ck = "core" if w_avg > 0.55 else ("primary" if is_inner else "secondary")
            al = 0.92 if w_avg > 0.55 else (0.72 if is_inner else 0.42)
            c.create_line(
                float(proj_x[i]), float(proj_y[i]), float(proj_x[j]), float(proj_y[j]),
                fill=self._c(ck, eff_alpha * al), width=2 if is_inner else 1, tags=self.TAG,
            )

        for i in range(16):
            vr = 3.0 if proj_w[i] > 0.2 else 2.0
            ck = "core" if proj_w[i] > 0.25 else "primary"
            c.create_oval(
                float(proj_x[i]) - vr, float(proj_y[i]) - vr, float(proj_x[i]) + vr, float(proj_y[i]) + vr,
                fill=self._c(ck, eff_alpha * 0.94), outline="", tags=self.TAG,
            )
        self._draw_glowing_core(cx, cy, r * 0.55, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 14. Fractal Triángulo de Sierpinski (Recursivo)
    # ------------------------------------------------------------------

    def _draw_sierpinski_fractal(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        now: float,
    ) -> None:
        c = self.canvas
        nb = len(bands)
        rot = self._phase_1 * 0.35
        rad = r * (1.06 + rms * 0.14)

        p1 = (cx + math.cos(rot - math.pi / 2.0) * rad, cy + math.sin(rot - math.pi / 2.0) * rad)
        p2 = (cx + math.cos(rot - math.pi / 2.0 + math.tau / 3.0) * rad, cy + math.sin(rot - math.pi / 2.0 + math.tau / 3.0) * rad)
        p3 = (cx + math.cos(rot - math.pi / 2.0 + 2 * math.tau / 3.0) * rad, cy + math.sin(rot - math.pi / 2.0 + 2 * math.tau / 3.0) * rad)

        c.create_oval(cx - rad, cy - rad, cx + rad, cy + rad, outline=self._c("deep", eff_alpha * 0.42), width=1, tags=self.TAG)

        def _subdivide(a: tuple[float, float], b: tuple[float, float], d: tuple[float, float], depth: int, idx_seed: int) -> None:
            if depth == 0:
                b_v = float(bands[idx_seed % nb]) if nb else 0.0
                ck = "core" if b_v > 0.42 else ("primary" if idx_seed % 2 == 0 else "secondary")
                c.create_polygon(
                    a[0], a[1], b[0], b[1], d[0], d[1],
                    fill=self._c(ck, eff_alpha * (0.08 + b_v * 0.22)),
                    outline=self._c(ck, eff_alpha * (0.58 + b_v * 0.35)),
                    width=1,
                    tags=self.TAG,
                )
                return
            ab = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
            bc = ((b[0] + d[0]) * 0.5, (b[1] + d[1]) * 0.5)
            ca = ((d[0] + a[0]) * 0.5, (d[1] + a[1]) * 0.5)
            _subdivide(a, ab, ca, depth - 1, idx_seed * 3 + 1)
            _subdivide(ab, b, bc, depth - 1, idx_seed * 3 + 2)
            _subdivide(ca, bc, d, depth - 1, idx_seed * 3 + 3)

        _subdivide(p1, p2, p3, 3, 1)
        self._draw_glowing_core(cx, cy, r * 0.58, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 15. Rosa Polar de Maurer (Geometría Armónica)
    # ------------------------------------------------------------------

    def _draw_rose_maurer(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        now: float,
    ) -> None:
        c = self.canvas
        nb = len(bands)
        bass = float(np.mean(bands[:6])) if nb >= 6 else 0.0
        n_petals = 6
        d_deg = 71.0 + math.sin(self._phase_1 * 0.25) * 4.0 + bass * 8.0
        rad = r * (1.02 + rms * 0.14)
        rot = self._phase_1 * 0.22

        # Telaraña armónica de Maurer (cuerdas)
        pts_web: list[float] = []
        for k in range(121):
            ang = math.radians(k * d_deg)
            rr = rad * math.sin(n_petals * ang)
            pts_web.extend([cx + math.cos(ang + rot) * rr, cy + math.sin(ang + rot) * rr])
        c.create_line(pts_web, fill=self._c("secondary", eff_alpha * 0.52), width=1, tags=self.TAG)

        # Contorno puro de la rosa polar r = sin(n * theta)
        pts_rose: list[float] = []
        for s in range(181):
            ang = (s / 180.0) * math.tau
            rr = rad * math.sin(n_petals * ang)
            pts_rose.extend([cx + math.cos(ang + rot) * rr, cy + math.sin(ang + rot) * rr])
        c.create_line(pts_rose, fill=self._c("core", eff_alpha * 0.88), width=2, smooth=True, tags=self.TAG)

        self._draw_glowing_core(cx, cy, r * 0.60, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 16. Orbitales Cuánticos (Modelo Atómico 3D)
    # ------------------------------------------------------------------

    def _draw_quantum_orbitals(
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
        c = self.canvas
        nb = len(bands)
        c.create_oval(
            cx - r * 1.12, cy - r * 1.12, cx + r * 1.12, cy + r * 1.12,
            outline=self._c("deep", eff_alpha * 0.30), width=1, tags=self.TAG,
        )

        # 3 orbitales elípticos inclinados a 60° con electrones brillantes en tránsito
        for idx_o, (tilt_deg, ck, speed_mul) in enumerate((
            (0.0, "primary", 1.0),
            (60.0, "secondary", -1.35),
            (120.0, "core", 1.65),
        )):
            b_v = float(bands[(idx_o * 6) % nb]) if nb else 0.0
            a_rad = r * (1.04 + b_v * 0.14)
            b_rad = r * (0.38 + rms * 0.08)
            tilt = math.radians(tilt_deg) + self._phase_1 * 0.18
            ct, st = math.cos(tilt), math.sin(tilt)
            pts: list[float] = []
            for s in range(72):
                th = (s / 72.0) * math.tau
                ex, ey = math.cos(th) * a_rad, math.sin(th) * b_rad
                pts.extend([cx + ex * ct - ey * st, cy + ex * st + ey * ct])
            c.create_polygon(pts, fill="", outline=self._c(ck, eff_alpha * 0.72), width=2, smooth=True, tags=self.TAG)

            # Electrón en órbita
            e_th = now * (3.6 if is_thinking else 2.1) * speed_mul + idx_o * 2.1
            ex, ey = math.cos(e_th) * a_rad, math.sin(e_th) * b_rad
            px = cx + ex * ct - ey * st
            py = cy + ex * st + ey * ct
            for er, al in ((9.0 + b_v * 6.0, 0.25), (4.2, 0.96)):
                c.create_oval(px - er, py - er, px + er, py + er, fill=self._c("core", eff_alpha * al), outline="", tags=self.TAG)

        self._draw_glowing_core(cx, cy, r * 0.78, eff_alpha, rms, now)

    # ------------------------------------------------------------------
    # 17. Banda de Möbius 3D (Topología Infinita)
    # ------------------------------------------------------------------

    def _draw_mobius_ribbon(
        self,
        cx: float,
        cy: float,
        r: float,
        eff_alpha: float,
        rms: float,
        bands: np.ndarray,
        now: float,
    ) -> None:
        c = self.canvas
        nb = len(bands)
        n_u = 42
        pts_arr = np.zeros((n_u, 2, 3), dtype=np.float32)
        half_w = 0.36 + rms * 0.10

        for i in range(n_u):
            u = (i / float(n_u)) * math.tau
            b_v = float(bands[i % nb]) if nb else 0.0
            hw = half_w + b_v * 0.09
            for j, v in enumerate((-hw, hw)):
                x = (1.0 + v * math.cos(u * 0.5)) * math.cos(u)
                y = (1.0 + v * math.cos(u * 0.5)) * math.sin(u)
                z = v * math.sin(u * 0.5)
                pts_arr[i, j] = (x, y, z)

        flat = pts_arr.reshape(-1, 3)
        rot = self._rotate_3d(flat, self._phase_1 * 0.58, self._phase_2 * 0.72, self._phase_3 * 0.24).reshape(n_u, 2, 3)
        sc = r * 0.92
        px = cx + rot[:, :, 0] * sc
        py = cy + rot[:, :, 1] * sc
        pz = rot[:, :, 2]

        # Costillas transversales + dos bordes continuos (que forman un solo lazo topológico)
        for i in range(n_u):
            z_avg = float(0.5 * (pz[i, 0] + pz[i, 1]))
            ck = "primary" if z_avg > 0.0 else "deep"
            c.create_line(
                float(px[i, 0]), float(py[i, 0]), float(px[i, 1]), float(py[i, 1]),
                fill=self._c(ck, eff_alpha * (0.48 if z_avg > 0.0 else 0.26)), width=1, tags=self.TAG,
            )

        for side, ck in ((0, "core"), (1, "secondary")):
            coords: list[float] = []
            for i in range(n_u):
                coords.extend([float(px[i, side]), float(py[i, side])])
            # Al dar una vuelta completa en Möbius, el borde 0 conecta con el 1
            coords.extend([float(px[0, 1 - side]), float(py[0, 1 - side])])
            c.create_line(coords, fill=self._c(ck, eff_alpha * 0.88), width=2, smooth=True, tags=self.TAG)

        self._draw_glowing_core(cx, cy, r * 0.56, eff_alpha, rms, now)
