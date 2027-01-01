//! Motor matemático audio-reactivo 1:1 en Rust puro (`egui::Painter` GPU/OpenGL).
//! Implementa los 18 `MANDALA_MODES` de `jarvis/ui/neural_mandala.py` con cero Chromium y ~1-3% CPU.

use egui::{Color32, Painter, Pos2, Stroke};
use std::f32::consts::{PI, TAU};

pub const MANDALA_MODES: &[(&str, &str)] = &[
    ("jarvis_ultron", "Matriz Neural Jarvis / Ultron (Avengers)"),
    ("classic_logo", "Mandala Estrella Clásico (12 Puntas)"),
    ("kaleidoscope", "Caleidoscopio Sagrado D10 (Espejos)"),
    ("neural_orb", "Núcleo de Partículas 3D (OpenUltron)"),
    ("arc_reactor", "Reactor Arc (Turbinas y Bobinas)"),
    ("hypercube_tesseract", "Hipercubo 4D (Teseracto Giratorio)"),
    ("lorenz_attractor", "Atractor Caótico de Lorenz 3D"),
    ("lissajous", "Armonógrafo Cuántico de Lissajous"),
    ("fourier_spirograph", "Epiciclos de Fourier y Espirógrafo"),
    ("clifford_torus", "Toroide Hiperbólico 4D (Clifford)"),
    ("fibonacci_spiral", "Espiral Áurea de Fibonacci (Phi)"),
    ("chladni_cymatics", "Cimática Resonante y Ondas de Chladni"),
    ("sacred_merkaba", "Merkaba 3D y Flor de la Vida"),
    ("sierpinski_fractal", "Fractal Triángulo de Sierpinski"),
    ("rose_maurer", "Rosa Polar de Maurer (Armónica)"),
    ("quantum_orbitals", "Orbitales Cuánticos (Modelo Atómico)"),
    ("mobius_ribbon", "Banda de Möbius 3D (Infinito)"),
    ("off", "Desactivado (Fondo limpio 0% CPU)"),
];

#[derive(Clone, Copy)]
pub struct HarmonicPalette {
    pub core: [u8; 3],
    pub primary: [u8; 3],
    pub secondary: [u8; 3],
    pub deep: [u8; 3],
}

pub fn hex_to_rgb(s: &str) -> [u8; 3] {
    let h = s.trim().trim_start_matches('#');
    if h.len() == 6 {
        if let (Ok(r), Ok(g), Ok(b)) = (
            u8::from_str_radix(&h[0..2], 16),
            u8::from_str_radix(&h[2..4], 16),
            u8::from_str_radix(&h[4..6], 16),
        ) {
            return [r, g, b];
        }
    }
    [245, 158, 11]
}

fn rgb_to_hsv([r0, g0, b0]: [u8; 3]) -> (f32, f32, f32) {
    let (r, g, b) = (r0 as f32 / 255.0, g0 as f32 / 255.0, b0 as f32 / 255.0);
    let max = r.max(g).max(b);
    let min = r.min(g).min(b);
    let d = max - min;
    let mut h = 0.0;
    if d > 0.0 {
        if (max - r).abs() < 1e-6 {
            h = ((g - b) / d + if g < b { 6.0 } else { 0.0 }) / 6.0;
        } else if (max - g).abs() < 1e-6 {
            h = ((b - r) / d + 2.0) / 6.0;
        } else {
            h = ((r - g) / d + 4.0) / 6.0;
        }
    }
    (h, if max == 0.0 { 0.0 } else { d / max }, max)
}

fn hsv_to_rgb(h: f32, s: f32, v: f32) -> [u8; 3] {
    let i = (h * 6.0).floor() as i32;
    let f = h * 6.0 - i as f32;
    let (p, q, t) = (v * (1.0 - s), v * (1.0 - f * s), v * (1.0 - (1.0 - f) * s));
    let (r, g, b) = match i.rem_euclid(6) {
        0 => (v, t, p),
        1 => (q, v, p),
        2 => (p, v, t),
        3 => (p, q, v),
        4 => (t, p, v),
        _ => (v, p, q),
    };
    [(r * 255.0).round() as u8, (g * 255.0).round() as u8, (b * 255.0).round() as u8]
}

pub fn derive_harmonic_palette(accent_hex: &str) -> HarmonicPalette {
    let pri = hex_to_rgb(accent_hex);
    let (h, s, v) = rgb_to_hsv(pri);
    let neutral = s < 0.08;
    HarmonicPalette {
        core: hsv_to_rgb(h, if neutral { 0.0 } else { (s * 0.42).max(0.15) }, (v * 1.15 + 0.22).min(1.0)),
        primary: pri,
        secondary: hsv_to_rgb(
            if neutral { h } else { (h + 0.085) % 1.0 },
            if neutral { 0.0 } else { (s * 0.92 + 0.08).min(1.0) },
            (v * 1.05 + 0.08).min(1.0),
        ),
        deep: hsv_to_rgb(
            if neutral { h } else { (h - 0.065 + 1.0) % 1.0 },
            if neutral { 0.0 } else { (s * 1.02).min(1.0) },
            (v * 0.78).max(0.35),
        ),
    }
}

#[inline]
fn rgba([r, g, b]: [u8; 3], alpha: f32) -> Color32 {
    let a = (alpha.clamp(0.0, 1.0) * 255.0).round() as u8;
    Color32::from_rgba_unmultiplied(r, g, b, a)
}

fn gcd(mut a: usize, mut b: usize) -> usize {
    while b != 0 {
        let t = b;
        b = a % b;
        a = t;
    }
    a.max(1)
}

fn rot3(pts: &[[f32; 3]], ax: f32, ay: f32, az: f32) -> Vec<[f32; 3]> {
    let (cx, sx) = (ax.cos(), ax.sin());
    let (cy, sy) = (ay.cos(), ay.sin());
    let (cz, sz) = (az.cos(), az.sin());
    pts.iter()
        .map(|&[x, y, z]| {
            let x1 = x * cy + z * sy;
            let z1 = -x * sy + z * cy;
            let y2 = y * cx - z1 * sx;
            let z2 = y * sx + z1 * cx;
            [x1 * cz - y2 * sz, x1 * sz + y2 * cz, z2]
        })
        .collect()
}

fn build_fib_sphere(n: usize) -> (Vec<[f32; 3]>, Vec<(usize, usize)>) {
    let golden = PI * (3.0 - 5.0_f32.sqrt());
    let mut pts = Vec::with_capacity(n);
    for i in 0..n {
        let y = 1.0 - (i as f32 / (n.max(2) - 1) as f32) * 2.0;
        let rad = (1.0 - y * y).max(0.0).sqrt();
        let th = golden * i as f32;
        pts.push([th.cos() * rad, y, th.sin() * rad]);
    }
    let mut edges = Vec::new();
    for i in 0..n {
        let mut dists: Vec<(usize, f32)> = (0..n)
            .filter(|&j| j != i)
            .map(|j| {
                let dx = pts[j][0] - pts[i][0];
                let dy = pts[j][1] - pts[i][1];
                let dz = pts[j][2] - pts[i][2];
                (j, dx * dx + dy * dy + dz * dz)
            })
            .collect();
        dists.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
        for &(j, _) in dists.iter().take(2) {
            let e = (i.min(j), i.max(j));
            if !edges.contains(&e) {
                edges.push(e);
            }
        }
    }
    (pts, edges)
}

fn build_lorenz(n_steps: usize) -> Vec<[f32; 3]> {
    let (sigma, rho, beta, dt) = (10.0_f32, 28.0_f32, 8.0_f32 / 3.0_f32, 0.011_f32);
    let (mut x, mut y, mut z) = (0.1_f32, 0.0_f32, 0.0_f32);
    let deriv = |px: f32, py: f32, pz: f32| (sigma * (py - px), px * (rho - pz) - py, px * py - beta * pz);
    for _ in 0..220 {
        let k = deriv(x, y, z);
        x += k.0 * dt; y += k.1 * dt; z += k.2 * dt;
    }
    let mut out = Vec::with_capacity(n_steps);
    let (mut mx, mut my, mut mz) = (0.0, 0.0, 0.0);
    for _ in 0..n_steps {
        let k1 = deriv(x, y, z);
        let k2 = deriv(x + 0.5 * dt * k1.0, y + 0.5 * dt * k1.1, z + 0.5 * dt * k1.2);
        let k3 = deriv(x + 0.5 * dt * k2.0, y + 0.5 * dt * k2.1, z + 0.5 * dt * k2.2);
        let k4 = deriv(x + dt * k3.0, y + dt * k3.1, z + dt * k3.2);
        x += (dt / 6.0) * (k1.0 + 2.0 * k2.0 + 2.0 * k3.0 + k4.0);
        y += (dt / 6.0) * (k1.1 + 2.0 * k2.1 + 2.0 * k3.1 + k4.1);
        z += (dt / 6.0) * (k1.2 + 2.0 * k2.2 + 2.0 * k3.2 + k4.2);
        out.push([x, y, z]);
        mx += x; my += y; mz += z;
    }
    let nf = n_steps as f32;
    mx /= nf; my /= nf; mz /= nf;
    let mut max_n = 1.0_f32;
    for p in &mut out {
        p[0] -= mx; p[1] -= my; p[2] -= mz;
        max_n = max_n.max((p[0] * p[0] + p[1] * p[1] + p[2] * p[2]).sqrt());
    }
    for p in &mut out {
        p[0] = (p[0] / max_n) * 1.15;
        p[1] = (p[1] / max_n) * 1.15;
        p[2] = (p[2] / max_n) * 1.15;
    }
    out
}

pub struct MandalaEngine {
    pub mode: String,
    pub intensity: f32,
    pub smooth: bool,
    pub palette: HarmonicPalette,
    pub agent_state: String,
    pub showcase_target: f32,
    showcase_boost: f32,
    pub rms: f32,
    pub bands: [f32; 24],
    pub audio_source: String,
    p1: f32, p2: f32, p3: f32,
    cur_scale: f32, cur_spin: f32, cur_fold: f32,
    sphere_pts: Vec<[f32; 3]>,
    sphere_edges: Vec<(usize, usize)>,
    orb_pts: Vec<[f32; 3]>,
    lorenz: Vec<[f32; 3]>,
    sparkles: Vec<(f32, f32, f32, u8)>,
}

impl MandalaEngine {
    pub fn new(mode: &str, accent_hex: &str, intensity: f32) -> Self {
        let (sphere_pts, sphere_edges) = build_fib_sphere(38);
        let (orb_pts, _) = build_fib_sphere(78);
        let golden = 2.3999632_f32;
        let sparkles = (0..84)
            .map(|i| (i as f32 * golden, 0.28 + 0.72 * ((i as f32 + 0.5) / 84.0).sqrt(), 1.4 + (i % 4) as f32 * 0.65, (i % 4) as u8))
            .collect();
        Self {
            mode: mode.to_string(),
            intensity: intensity.clamp(0.12, 1.0),
            smooth: true,
            palette: derive_harmonic_palette(accent_hex),
            agent_state: "listening".to_string(),
            showcase_target: 0.0,
            showcase_boost: 0.0,
            rms: 0.0,
            bands: [0.0; 24],
            audio_source: "idle".to_string(),
            p1: 0.0, p2: 0.0, p3: 0.0,
            cur_scale: 1.0, cur_spin: 1.0, cur_fold: 0.0,
            sphere_pts, sphere_edges, orb_pts,
            lorenz: build_lorenz(340),
            sparkles,
        }
    }

    pub fn set_accent(&mut self, hex: &str) { self.palette = derive_harmonic_palette(hex); }

    fn mean_band(&self, s: usize, e: usize) -> f32 {
        let end = e.min(24);
        if end <= s { return 0.0; }
        self.bands[s..end].iter().sum::<f32>() / (end - s) as f32
    }

    fn key_col(&self, k: u8, alpha: f32) -> Color32 {
        let rgb = match k {
            0 => self.palette.core,
            1 => self.palette.primary,
            2 => self.palette.secondary,
            _ => self.palette.deep,
        };
        rgba(rgb, alpha)
    }

    fn arc_poly(painter: &Painter, c: Pos2, r: f32, a0: f32, a1: f32, steps: usize, stroke: Stroke) {
        let pts: Vec<Pos2> = (0..=steps)
            .map(|i| {
                let a = a0 + (a1 - a0) * (i as f32 / steps as f32);
                Pos2::new(c.x + a.cos() * r, c.y + a.sin() * r)
            })
            .collect();
        painter.add(egui::Shape::line(pts, stroke));
    }

    fn glow_core(&self, painter: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        let p = 1.0 + self.rms * 0.45 + 0.12 * (now * 4.5).sin();
        for (k, ck, al) in [(0.28 * p, 3u8, 0.15), (0.18 * p, 1, 0.28), (0.095 * p, 2, 0.52), (0.042 * p, 0, 0.92)] {
            painter.circle_filled(c, r * k, self.key_col(ck, a * al));
        }
    }

    fn eq_ring(&self, painter: &Painter, c: Pos2, ring_r: f32, a: f32, phase: f32) {
        let n = 48;
        for i in 0..n {
            let amp = self.bands[if i < 24 { i } else { (n - 1 - i) % 24 }];
            let ang = (i as f32 / n as f32) * TAU + phase * 0.25;
            let (ca, sa) = (ang.cos(), ang.sin());
            let r0 = ring_r * 1.03;
            let r1 = r0 + ring_r * (0.045 + amp * 0.34);
            let col = self.key_col(if amp > 0.38 { 0 } else { 1 }, a * if amp > 0.38 { 0.92 } else { 0.72 });
            painter.line_segment([Pos2::new(c.x + ca * r0, c.y + sa * r0), Pos2::new(c.x + ca * r1, c.y + sa * r1)], Stroke::new(2.0_f32, col));
        }
    }

    pub fn paint(&mut self, painter: &Painter, rect: egui::Rect, dt: f32, now: f32) {
        if self.mode == "off" || rect.width() < 80.0 || rect.height() < 80.0 {
            return;
        }
        let dt = dt.clamp(0.005, 0.1);
        self.showcase_boost += (self.showcase_target - self.showcase_boost) * (dt * 8.5).min(1.0);
        let st = self.agent_state.to_lowercase();
        let is_thinking = st.contains("think") || self.audio_source == "heartbeat";
        let is_speaking = st.contains("speak") || self.audio_source == "tts";
        let is_recording = st.contains("record") || self.audio_source == "mic";
        let is_exec = st.contains("exec");

        let breath = (now * if is_thinking { 3.1 } else if is_exec { 2.2 } else { 1.25 }).sin()
            * if is_thinking { 0.085 } else { 0.042 };
        let base_sc = if is_thinking { 1.22 } else if is_exec { 1.12 } else if is_speaking || is_recording { 1.08 } else { 1.0 };
        self.cur_scale += (base_sc + breath + self.rms * 0.28 + self.showcase_boost * 0.16 - self.cur_scale) * (dt * 9.0).min(1.0);
        let t_spin = if is_thinking { 2.35 } else if is_exec { 1.95 } else if is_speaking || is_recording { 1.45 + self.rms * 1.8 } else { 0.75 };
        self.cur_spin += (t_spin - self.cur_spin) * (dt * 6.0).min(1.0);
        let t_fold = if is_thinking { 0.30 } else if is_exec { 0.15 } else { 0.0 };
        self.cur_fold += (t_fold - self.cur_fold) * (dt * 5.0).min(1.0);

        self.p1 = (self.p1 + dt * 0.52 * self.cur_spin) % (TAU * 20.0);
        self.p2 = (self.p2 - dt * 0.37 * self.cur_spin) % (TAU * 20.0);
        self.p3 = (self.p3 + dt * 0.81 * self.cur_spin) % (TAU * 20.0);

        let a = (self.intensity * (0.48 + 0.52 * self.showcase_boost) + self.rms * 0.25 + if is_thinking { 0.12 } else { 0.0 }).min(1.0);
        let c = rect.center();
        let r = rect.width().min(rect.height()) * 0.33 * self.cur_scale;

        match self.mode.as_str() {
            "classic_logo" => self.draw_classic_logo(painter, c, r, a, is_thinking, now),
            "kaleidoscope" => self.draw_kaleidoscope(painter, c, r, a, now),
            "neural_orb" => self.draw_neural_orb(painter, c, r, a, is_exec, now),
            "lorenz_attractor" => self.draw_lorenz(painter, c, r, a, is_thinking, now),
            "lissajous" => self.draw_lissajous(painter, c, r, a, now),
            "fourier_spirograph" => self.draw_fourier(painter, c, r, a, now),
            "clifford_torus" => self.draw_clifford(painter, c, r, a, now),
            "fibonacci_spiral" => self.draw_fibonacci(painter, c, r, a, is_thinking, now),
            "chladni_cymatics" => self.draw_chladni(painter, c, r, a, now),
            "sacred_merkaba" => self.draw_merkaba(painter, c, r, a, is_thinking, now),
            "arc_reactor" => self.draw_arc_reactor(painter, c, r, a, is_thinking, now),
            "hypercube_tesseract" => self.draw_tesseract(painter, c, r, a, is_thinking, now),
            "sierpinski_fractal" => self.draw_sierpinski(painter, c, r, a, now),
            "rose_maurer" => self.draw_rose_maurer(painter, c, r, a, now),
            "quantum_orbitals" => self.draw_quantum(painter, c, r, a, is_thinking, now),
            "mobius_ribbon" => self.draw_mobius(painter, c, r, a, now),
            _ => self.draw_jarvis_ultron(painter, c, r, a, is_thinking, now),
        }

        // Decaimiento independiente de FPS (equivalente a 0.92 / 0.90 a 60 FPS)
        let rms_decay = 0.0067_f32.powf(dt);
        let band_decay = 0.0018_f32.powf(dt);
        self.rms *= rms_decay;
        for b in &mut self.bands { *b *= band_decay; }
    }

    fn draw_jarvis_ultron(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_thinking: bool, now: f32) {
        p.circle_stroke(c, r * 1.25, Stroke::new(1.0_f32, self.key_col(3, a * 0.22)));
        p.circle_stroke(c, r * 0.98, Stroke::new(1.0_f32, self.key_col(1, a * 0.34)));
        for q in 0..4 {
            let qa = q as f32 * PI * 0.5;
            Self::arc_poly(p, c, r * 1.01, self.p1 + qa, self.p1 + qa + 0.77, 14, Stroke::new(2.0_f32, self.key_col(1, a * 0.65)));
            Self::arc_poly(p, c, r * 0.80, self.p2 * 1.4 + qa + 0.38, self.p2 * 1.4 + qa + 1.29, 14, Stroke::new(2.0_f32, self.key_col(2, a * 0.58)));
        }
        self.eq_ring(p, c, r, a, self.p1);
        let b_boost = self.mean_band(0, 8) * 0.18;
        for (ks, rm, ph, ck, al) in [(12.0, 0.88, self.p1, 2u8, 0.48), (8.0, 0.66, self.p2, 1, 0.62), (6.0, 0.44, self.p3, 0, 0.72)] {
            let pts: Vec<Pos2> = (0..=72).map(|s| {
                let th = (s as f32 / 72.0) * TAU;
                let md = 0.76 + 0.16 * (ks * th + ph * 2.0).cos() + 0.08 * (2.0 * ks * th - ph * 1.5).sin() + b_boost * (ks * th).cos();
                let rr = r * rm * md;
                Pos2::new(c.x + (th + ph * 0.4).cos() * rr, c.y + (th + ph * 0.4).sin() * rr)
            }).collect();
            p.add(egui::Shape::line(pts, Stroke::new(1.0_f32, self.key_col(ck, a * al))));
        }
        let fold = 1.0 - self.cur_fold * 0.45;
        let scaled: Vec<[f32; 3]> = self.sphere_pts.iter().map(|v| [v[0] * fold, v[1] * fold, v[2] * fold]).collect();
        let rot = rot3(&scaled, self.p1 * 0.7, self.p2 * 0.9, self.p3 * 0.35);
        let nr = r * (0.74 + self.rms * 0.14);
        let pidx = (now * if is_thinking { 8.0 } else { 3.5 }) as usize % self.sphere_edges.len().max(1);
        for (ei, &(i, j)) in self.sphere_edges.iter().enumerate() {
            let za = 0.5 * (rot[i][2] + rot[j][2]);
            let firing = ei == pidx || (is_thinking && ei % 7 == pidx % 7);
            let col = if firing { self.key_col(0, a * 0.95) } else if za > 0.12 { self.key_col(1, a * (0.62 + self.rms * 0.3)) } else { self.key_col(3, a * 0.30) };
            p.line_segment([Pos2::new(c.x + rot[i][0] * nr, c.y + rot[i][1] * nr), Pos2::new(c.x + rot[j][0] * nr, c.y + rot[j][1] * nr)], Stroke::new(if firing { 2.0_f32 } else { 1.0_f32 }, col));
        }
        for v in &rot {
            let rad = if v[2] > 0.25 { 2.6 } else { 1.5 };
            p.circle_filled(Pos2::new(c.x + v[0] * nr, c.y + v[1] * nr), rad, self.key_col(if v[2] > 0.15 { 0 } else { 2 }, a * if v[2] > 0.15 { 0.92 } else { 0.40 }));
        }
        self.glow_core(p, c, r, a, now);
    }

    fn draw_classic_logo(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_thinking: bool, now: f32) {
        for (rm, ns, ph, ck, al) in [(1.16, 12usize, self.p1 * 0.5, 3u8, 0.58), (1.04, 9, -self.p2 * 0.65, 1, 0.66), (0.84, 12, self.p1 * 0.8, 2, 0.52)] {
            let span = (TAU / ns as f32) * 0.54;
            let lw = if rm > 1.0 { 2.0_f32 } else { 1.0_f32 };
            for s in 0..ns {
                let rd = r * rm * (1.0 + self.bands[(s * 2) % 24] * 0.06);
                let a0 = ph + s as f32 * (TAU / ns as f32);
                Self::arc_poly(p, c, rd, a0, a0 + span, 8, Stroke::new(lw, self.key_col(ck, a * al)));
            }
        }
        let star = |np: usize, k: usize, rad: f32, rot: f32, ck: u8, al: f32| {
            let g = gcd(np, k);
            let per = np / g;
            for comp in 0..g {
                let pts: Vec<Pos2> = (0..=per).map(|m| {
                    let ang = (((comp + m * k) % np) as f32 / np as f32) * TAU + rot;
                    Pos2::new(c.x + ang.cos() * rad, c.y + ang.sin() * rad)
                }).collect();
                p.add(egui::Shape::line(pts, Stroke::new(1.0_f32, self.key_col(ck, a * al))));
            }
        };
        let (bass, mid, treb) = (self.mean_band(0, 6), self.mean_band(6, 15), self.mean_band(15, 24));
        star(12, 5, r * (1.05 + bass * 0.14), self.p1 * 0.35, 3, 0.72);
        star(12, 5, r * (0.96 + mid * 0.12), -self.p2 * 0.35 + 0.13, 1, 0.85);
        star(12, 4, r * (0.78 + mid * 0.10), self.p1 * 0.55, 2, 0.78);
        star(12, 3, r * (0.56 + treb * 0.10), -self.p3 * 0.35, 0, 0.82);
        let lotus: Vec<Pos2> = (0..=24).map(|i| {
            let ang = (i as f32 / 24.0) * TAU + self.p1 * 0.45;
            let rr = if i % 2 == 0 { r * (0.36 + self.rms * 0.10) } else { r * 0.19 };
            Pos2::new(c.x + ang.cos() * rr, c.y + ang.sin() * rr)
        }).collect();
        p.add(egui::Shape::closed_line(lotus, Stroke::new(1.2_f32, self.key_col(0, a * 0.92))));
        for (i, &(a0, rad0, sz, ck)) in self.sparkles.iter().enumerate() {
            let b = self.bands[i % 24];
            let ang = a0 + self.p1 * 0.30 * if i % 2 == 0 { 1.0 } else { -0.7 };
            let rr = r * rad0 * (0.96 + b * 0.16);
            let tw = 0.55 + 0.45 * (now * if is_thinking { 3.5 } else { 2.0 } + i as f32).sin();
            p.circle_filled(Pos2::new(c.x + ang.cos() * rr, c.y + ang.sin() * rr), sz * (0.85 + b * 0.65), self.key_col(ck, a * (0.45 + 0.50 * tw)));
        }
        self.glow_core(p, c, r * 1.15, a, now);
    }

    fn draw_kaleidoscope(&self, p: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        self.eq_ring(p, c, r * 0.96, a, self.p1);
        let n_sym = 10;
        for (idx, (mul, ck, ph)) in [(0.92, 3u8, self.p1), (0.72, 1, self.p2), (0.50, 2, self.p3), (0.30, 0, -self.p1 * 1.4)].iter().enumerate() {
            let bv = self.bands[(idx * 5) % 24];
            let r_in = r * mul * (0.28 + 0.12 * (now * 2.0 + idx as f32).sin());
            let r_out = r * mul * (0.95 + bv * 0.35 + self.rms * 0.18);
            let sp = (TAU / n_sym as f32) * (0.36 + 0.12 * (now * 1.7 + idx as f32).cos());
            let r_mid = 0.52 * (r_in + r_out);
            for s in 0..n_sym {
                let am = (s as f32 / n_sym as f32) * TAU + ph;
                let pts = vec![
                    Pos2::new(c.x + am.cos() * r_in, c.y + am.sin() * r_in),
                    Pos2::new(c.x + (am - sp).cos() * r_mid, c.y + (am - sp).sin() * r_mid),
                    Pos2::new(c.x + am.cos() * r_out, c.y + am.sin() * r_out),
                    Pos2::new(c.x + (am + sp).cos() * r_mid, c.y + (am + sp).sin() * r_mid),
                ];
                p.add(egui::Shape::convex_polygon(pts, self.key_col(*ck, a * 0.08), Stroke::new(1.0_f32, self.key_col(*ck, a * (0.55 + idx as f32 * 0.10)))));
            }
        }
        let star: Vec<Pos2> = (0..n_sym * 2).map(|i| {
            let ang = (i as f32 / (n_sym * 2) as f32) * TAU - self.p2;
            let rad = if i % 2 == 0 { r * (0.26 + self.rms * 0.15) } else { r * 0.12 };
            Pos2::new(c.x + ang.cos() * rad, c.y + ang.sin() * rad)
        }).collect();
        p.add(egui::Shape::closed_line(star, Stroke::new(1.2_f32, self.key_col(0, a * 0.85))));
    }

    fn draw_neural_orb(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_exec: bool, now: f32) {
        let fold = 1.0 - self.cur_fold * 0.55;
        let scaled: Vec<[f32; 3]> = self.orb_pts.iter().map(|v| [v[0] * fold, v[1] * fold, v[2] * fold]).collect();
        let rot = rot3(&scaled, self.p1 * 0.9, self.p2 * 1.1, self.p3 * 0.5);
        let ra = a * if is_exec { 0.78 } else { 0.36 };
        for (tilt, ph, ck) in [(0.42_f32, self.p1 * 2.0, 1u8), (-0.48, self.p2 * 2.2, 2)] {
            let pts: Vec<Pos2> = (0..=44).map(|s| {
                let th = (s as f32 / 44.0) * TAU + ph;
                let rx = th.cos() * r * 1.12;
                let ry = th.sin() * r * 1.12 * tilt.sin();
                Pos2::new(c.x + rx * (tilt * 0.7).cos() - ry * (tilt * 0.7).sin(), c.y + rx * (tilt * 0.7).sin() + ry * (tilt * 0.7).cos())
            }).collect();
            p.add(egui::Shape::line(pts, Stroke::new(1.0_f32, self.key_col(ck, ra))));
        }
        let mut ord: Vec<(usize, [f32; 3])> = rot.into_iter().enumerate().collect();
        ord.sort_by(|x, y| x.1[2].partial_cmp(&y.1[2]).unwrap_or(std::cmp::Ordering::Equal));
        for (i, v) in ord {
            let b = self.bands[i % 24];
            let rd = r * (0.86 + b * 0.28 + self.rms * 0.14);
            let dt = (v[2] + 1.0) * 0.5;
            let ck = if dt > 0.72 { 0 } else if dt > 0.38 { 1 } else { 3 };
            p.circle_filled(Pos2::new(c.x + v[0] * rd, c.y + v[1] * rd), 1.4 + dt * 2.6 + b * 1.5, self.key_col(ck, a * (0.28 + dt * 0.68)));
        }
        self.glow_core(p, c, r * 0.85, a, now);
    }

    fn draw_lorenz(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_thinking: bool, now: f32) {
        self.eq_ring(p, c, r * 1.05, a * 0.82, -self.p2);
        let sc = r * (1.02 + self.rms * 0.22);
        let rot = rot3(&self.lorenz, self.p1 * 0.65, self.p2 * 0.85, self.p3 * 0.30);
        let n = rot.len();
        let chunk = 14usize;
        let head = (now * if is_thinking { 110.0 } else { 55.0 }) as usize % n;
        for st in (0..n - 1).step_by(chunk) {
            let end = (n - 1).min(st + chunk);
            let b = self.bands[(st / chunk) % 24];
            let mut zm = 0.0;
            let pts: Vec<Pos2> = (st..=end).map(|k| {
                let wob = 1.0 + b * 0.08 * (k as f32 * 0.3 + now * 4.0).sin();
                zm += rot[k][2];
                Pos2::new(c.x + rot[k][0] * sc * wob, c.y + rot[k][1] * sc * wob)
            }).collect();
            zm /= (end - st + 1) as f32;
            let dh = (st as isize - head as isize).unsigned_abs().min(n - (st as isize - head as isize).unsigned_abs());
            let pulse = dh < chunk * 2;
            let ck = if pulse { 0 } else if zm > 0.0 { 1 } else { 2 };
            p.add(egui::Shape::line(pts, Stroke::new(if pulse { 2.0_f32 } else { 1.0_f32 }, self.key_col(ck, a * if pulse { 0.96 } else if zm > 0.0 { 0.72 } else { 0.38 }))));
        }
        for (off, ck) in [(0usize, 0u8), (n / 2, 2)] {
            let v = rot[(head + off) % n];
            let hp = Pos2::new(c.x + v[0] * sc, c.y + v[1] * sc);
            p.circle_filled(hp, 7.0 + self.rms * 5.0, self.key_col(ck, a * 0.28));
            p.circle_filled(hp, 3.5, self.key_col(ck, a * 0.95));
        }
    }

    fn draw_lissajous(&self, p: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        let (bass, mid, treb) = (self.mean_band(0, 6), self.mean_band(6, 15), self.mean_band(15, 24));
        p.circle_stroke(c, r * 1.08, Stroke::new(1.0_f32, self.key_col(3, a * 0.32)));
        for i in 0..24 {
            let ang = (i as f32 / 24.0) * TAU + self.p1 * 0.15;
            let r0 = r * 1.08;
            let r1 = r * (1.13 + self.bands[i] * 0.20);
            p.line_segment([Pos2::new(c.x + ang.cos() * r0, c.y + ang.sin() * r0), Pos2::new(c.x + ang.cos() * r1, c.y + ang.sin() * r1)], Stroke::new(2.0_f32, self.key_col(1, a * 0.65)));
        }
        let (cg, sg) = ((self.p1 * 0.22).cos(), (self.p1 * 0.22).sin());
        for (fa, fb, del, am, ck, al, lw, ns) in [
            (3.0, 2.0, self.p1 * 1.3, 0.96 + bass * 0.14, 3u8, 0.55, 1.0_f32, 140usize),
            (5.0, 4.0, -self.p2 * 1.5, 0.84 + mid * 0.16, 1, 0.78, 2.0, 180),
            (7.0, 6.0, self.p3 * 1.1, 0.66 + treb * 0.18, 0, 0.88, 1.0, 200),
        ] {
            let pts: Vec<Pos2> = (0..=ns).map(|s| {
                let t = (s as f32 / ns as f32) * TAU;
                let lx = (fa * t + del).sin() * r * am;
                let ly = (fb * t).sin() * r * am * (0.86 + 0.14 * (now * 1.4).cos());
                Pos2::new(c.x + lx * cg - ly * sg, c.y + lx * sg + ly * cg)
            }).collect();
            p.add(egui::Shape::line(pts, Stroke::new(lw, self.key_col(ck, a * al))));
        }
        self.glow_core(p, c, r * 0.75, a, now);
    }

    fn draw_fourier(&self, p: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        self.eq_ring(p, c, r * 1.04, a * 0.75, self.p1);
        let (bass, treb) = (self.mean_band(0, 8), self.mean_band(14, 24));
        for (rb, rs, da, rp, ck, al) in [(1.0_f32, 3.0 / 11.0, 0.36 + bass * 0.16, self.p1 * 0.4, 1u8, 0.78), (0.76, 2.0 / 9.0, 0.30 + treb * 0.18, -self.p2 * 0.5, 2, 0.68)] {
            let ratio = (rb - rs) / rs;
            let norm = rb - rs + da;
            let (ca, sa) = (rp.cos(), rp.sin());
            let pts: Vec<Pos2> = (0..=220).map(|s| {
                let t = (s as f32 / 220.0) * TAU * 3.0;
                let x = ((rb - rs) * t.cos() + da * (ratio * t).cos()) / norm;
                let y = ((rb - rs) * t.sin() - da * (ratio * t).sin()) / norm;
                Pos2::new(c.x + (x * ca - y * sa) * r * 0.94, c.y + (x * sa + y * ca) * r * 0.94)
            }).collect();
            p.add(egui::Shape::line(pts, Stroke::new(1.0_f32, self.key_col(ck, a * al))));
        }
        let (mut ex, mut ey) = (c.x, c.y);
        for (rf, f, ph0, ck) in [(0.42, 1.0, self.p1 * 1.6, 2u8), (0.24 + bass * 0.1, -3.0, self.p2 * 2.0, 1), (0.14 + treb * 0.08, 5.0, self.p3 * 1.8, 0), (0.07 + self.rms * 0.06, -7.0, self.p1 * 3.0, 0)] {
            let er = r * rf;
            let ang = f * now * 0.9 + ph0;
            let (nx, ny) = (ex + ang.cos() * er, ey + ang.sin() * er);
            p.circle_stroke(Pos2::new(ex, ey), er, Stroke::new(1.0_f32, self.key_col(ck, a * 0.42)));
            p.line_segment([Pos2::new(ex, ey), Pos2::new(nx, ny)], Stroke::new(2.0_f32, self.key_col(ck, a * 0.85)));
            p.circle_filled(Pos2::new(nx, ny), 2.5, self.key_col(0, a * 0.95));
            ex = nx; ey = ny;
        }
        p.circle_filled(Pos2::new(ex, ey), 6.0, self.key_col(0, a * 0.35));
        self.glow_core(p, c, r * 0.65, a, now);
    }

    fn draw_clifford(&self, p: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        let (nu, nv) = (12usize, 18usize);
        let (cxw, sxw) = ((self.p1 * 0.65).cos(), (self.p1 * 0.65).sin());
        let (cyz, syz) = ((self.p2 * 0.55).cos(), (self.p2 * 0.55).sin());
        let (cxy, sxy) = ((self.p3 * 0.25).cos(), (self.p3 * 0.25).sin());
        let inv_s2 = 1.0 / 2.0_f32.sqrt();
        let mut g = vec![vec![(Pos2::ZERO, 0.0_f32); nv]; nu];
        for iu in 0..nu {
            let u = (iu as f32 / nu as f32) * TAU;
            let ru = inv_s2 * (1.0 + self.bands[(iu * 2) % 24] * 0.14);
            let (x0, y0) = (u.cos() * ru, u.sin() * ru);
            for iv in 0..nv {
                let v = (iv as f32 / nv as f32) * TAU;
                let rv = inv_s2 * (1.0 + self.rms * 0.1 * (3.0 * v + now * 4.0).sin());
                let (z0, w0) = (v.cos() * rv, v.sin() * rv);
                let (x1, w1) = (x0 * cxw - w0 * sxw, x0 * sxw + w0 * cxw);
                let (y1, z1) = (y0 * cyz - z0 * syz, y0 * syz + z0 * cyz);
                let (x2, y2) = (x1 * cxy - y1 * sxy, x1 * sxy + y1 * cxy);
                let sc = (r * 1.18) / (2.05 - w1).max(0.75);
                g[iu][iv] = (Pos2::new(c.x + x2 * sc, c.y + y2 * sc), z1 + w1);
            }
        }
        for iu in 0..nu {
            let wa: f32 = g[iu].iter().map(|x| x.1).sum::<f32>() / nv as f32;
            let ck = if wa > 0.35 { 0 } else if wa > -0.1 { 1 } else { 3 };
            let pts: Vec<Pos2> = (0..=nv).map(|iv| g[iu][iv % nv].0).collect();
            p.add(egui::Shape::line(pts, Stroke::new(1.0_f32, self.key_col(ck, a * 0.56))));
        }
        for iv in (0..nv).step_by(2) {
            let pts: Vec<Pos2> = (0..=nu).map(|iu| g[iu % nu][iv].0).collect();
            p.add(egui::Shape::line(pts, Stroke::new(1.0_f32, self.key_col(2, a * 0.44))));
        }
        self.glow_core(p, c, r * 0.72, a, now);
    }

    fn draw_fibonacci(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_thinking: bool, now: f32) {
        let n = 132usize;
        let ga = PI * (3.0 - 5.0_f32.sqrt());
        let ws = if is_thinking { 6.5 } else { 3.2 };
        let mut pts = Vec::with_capacity(n);
        let mut amps = Vec::with_capacity(n);
        for i in 1..=n {
            let f = (i as f32 / n as f32).sqrt();
            let b = self.bands[((f * 23.0) as usize).min(23)];
            let rad = r * 1.08 * f * (1.0 + 0.08 * (f * 12.0 - now * ws).sin() + b * 0.18);
            let th = i as f32 * ga + self.p1 * 0.45;
            pts.push(Pos2::new(c.x + th.cos() * rad, c.y + th.sin() * rad));
            amps.push(b);
        }
        for (step, ck, al) in [(13usize, 1u8, 0.48), (21, 2, 0.36)] {
            for s in 0..step {
                let line: Vec<Pos2> = (s..n).step_by(step).map(|k| pts[k]).collect();
                if line.len() >= 2 { p.add(egui::Shape::line(line, Stroke::new(1.0_f32, self.key_col(ck, a * al)))); }
            }
        }
        for i in 0..n {
            let f = (i + 1) as f32 / n as f32;
            let ck = if amps[i] > 0.35 || i < 18 { 0 } else if i % 2 == 0 { 1 } else { 2 };
            p.circle_filled(pts[i], 1.4 + f * 2.4 + amps[i] * 2.2, self.key_col(ck, a * (0.5 + 0.45 * (1.0 - f * 0.4))));
        }
        self.glow_core(p, c, r * 0.70, a, now);
    }

    fn draw_chladni(&self, p: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        let (bass, mid, treb) = (self.mean_band(0, 6), self.mean_band(6, 15), self.mean_band(15, 24));
        for (rk, n1, n2, amp, ck, al, lw) in [
            (1.08_f32, 6.0_f32, 12.0_f32, bass, 3u8, 0.48, 1.0_f32),
            (0.92, 8.0, 16.0, mid, 1, 0.72, 2.0),
            (0.75, 5.0, 10.0, bass * 0.7 + mid * 0.5, 2, 0.68, 1.0),
            (0.58, 10.0, 20.0, treb, 1, 0.78, 1.0),
            (0.40, 4.0, 8.0, self.rms, 0, 0.88, 2.0),
            (0.24, 6.0, 12.0, treb, 0, 0.92, 1.0),
        ] {
            let a1 = (0.055 + amp * 0.16) * (now * 3.4 + rk * 4.0).cos();
            let a2 = (0.035 + amp * 0.11) * (now * 2.6 - rk * 3.0).sin();
            let rot = self.p1 * if (n1 as i32) % 2 == 0 { 0.25 } else { -0.25 };
            let pts: Vec<Pos2> = (0..=96).map(|s| {
                let th = (s as f32 / 96.0) * TAU;
                let rr = r * rk * (1.0 + a1 * (n1 * th).cos() + a2 * (n2 * th).cos());
                Pos2::new(c.x + (th + rot).cos() * rr, c.y + (th + rot).sin() * rr)
            }).collect();
            p.add(egui::Shape::line(pts, Stroke::new(lw, self.key_col(ck, a * al))));
        }
        for k in 0..12 {
            let ang = (k as f32 / 12.0) * TAU + self.p2 * 0.15;
            let rr = r * (1.05 + self.bands[(k * 2) % 24] * 0.18);
            p.line_segment([Pos2::new(c.x + ang.cos() * r * 0.18, c.y + ang.sin() * r * 0.18), Pos2::new(c.x + ang.cos() * rr, c.y + ang.sin() * rr)], Stroke::new(1.0_f32, self.key_col(3, a * 0.26)));
        }
        self.glow_core(p, c, r * 0.75, a, now);
    }

    fn draw_merkaba(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_thinking: bool, now: f32) {
        self.eq_ring(p, c, r * 1.02, a * 0.78, self.p1);
        let rs = r * 0.48;
        p.circle_stroke(c, rs, Stroke::new(1.0_f32, self.key_col(3, a * 0.40)));
        for k in 0..6 {
            let ang = (k as f32 / 6.0) * TAU + self.p2 * 0.22;
            p.circle_stroke(Pos2::new(c.x + ang.cos() * rs, c.y + ang.sin() * rs), rs, Stroke::new(1.0_f32, self.key_col(3, a * 0.40)));
        }
        p.circle_stroke(c, rs * 2.0, Stroke::new(1.0_f32, self.key_col(1, a * 0.36)));
        let s3 = 1.0 / 3.0_f32.sqrt();
        let tet_a = [[s3, s3, s3], [s3, -s3, -s3], [-s3, s3, -s3], [-s3, -s3, s3]];
        let tet_b: Vec<[f32; 3]> = tet_a.iter().map(|v| [-v[0], -v[1], -v[2]]).collect();
        let edges = [(0usize, 1usize), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)];
        let sc = r * (0.86 + self.rms * 0.18 + if is_thinking { 0.06 } else { 0.0 });
        let ra = rot3(&tet_a, self.p1 * 0.85, self.p2 * 1.1, self.p3 * 0.4);
        let rb = rot3(&tet_b, -self.p1 * 0.85, -self.p2 * 1.05, self.p3 * 0.5);
        for (pts, ck, al) in [(ra, 1u8, 0.90), (rb, 2, 0.86)] {
            for &(i, j) in &edges {
                p.line_segment([Pos2::new(c.x + pts[i][0] * sc, c.y + pts[i][1] * sc), Pos2::new(c.x + pts[j][0] * sc, c.y + pts[j][1] * sc)], Stroke::new(2.0_f32, self.key_col(ck, a * al)));
            }
            for v in &pts { p.circle_filled(Pos2::new(c.x + v[0] * sc, c.y + v[1] * sc), 3.2 + self.rms * 2.0, self.key_col(0, a * 0.96)); }
        }
        self.glow_core(p, c, r * 0.80, a, now);
    }

    fn draw_arc_reactor(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_thinking: bool, now: f32) {
        p.circle_stroke(c, r * 1.15, Stroke::new(2.0_f32, self.key_col(3, a * 0.55)));
        p.circle_stroke(c, r * 1.02, Stroke::new(2.0_f32, self.key_col(1, a * 0.72)));
        p.circle_stroke(c, r * 0.68, Stroke::new(2.0_f32, self.key_col(2, a * 0.68)));
        for i in 0..10 {
            let ang = (i as f32 / 10.0) * TAU + self.p1 * 0.25;
            let b = self.bands[(i * 2) % 24];
            let (ri, ro, al, ar) = (r * 0.70, r * (0.98 + b * 0.16), ang - 0.14, ang + 0.14);
            let pts = vec![
                Pos2::new(c.x + al.cos() * ri, c.y + al.sin() * ri),
                Pos2::new(c.x + al.cos() * ro, c.y + al.sin() * ro),
                Pos2::new(c.x + ar.cos() * ro, c.y + ar.sin() * ro),
                Pos2::new(c.x + ar.cos() * ri, c.y + ar.sin() * ri),
            ];
            let ck = if b > 0.35 || is_thinking { 0 } else { 1 };
            p.add(egui::Shape::convex_polygon(pts, self.key_col(1, a * (0.14 + b * 0.25)), Stroke::new(1.0_f32, self.key_col(ck, a * (0.58 + b * 0.38)))));
        }
        for (m, ph, ck, lw) in [(0.62 + self.rms * 0.08, -self.p2 * 0.45, 0u8, 2.0_f32), (0.46 + self.rms * 0.05, self.p1 * 0.6, 2, 1.0)] {
            let tri: Vec<Pos2> = (0..3).map(|k| {
                let ang = (k as f32 / 3.0) * TAU + PI * 0.5 + ph;
                Pos2::new(c.x + ang.cos() * r * m, c.y + ang.sin() * r * m)
            }).collect();
            p.add(egui::Shape::convex_polygon(tri, self.key_col(ck, a * 0.08), Stroke::new(lw, self.key_col(ck, a * 0.90))));
        }
        self.glow_core(p, c, r * 0.95, a, now);
    }

    fn draw_tesseract(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_thinking: bool, now: f32) {
        self.eq_ring(p, c, r * 1.05, a * 0.62, -self.p2);
        let mut verts = Vec::with_capacity(16);
        for &x in &[-1.0_f32, 1.0] { for &y in &[-1.0_f32, 1.0] { for &z in &[-1.0_f32, 1.0] { for &w in &[-1.0_f32, 1.0] { verts.push([x, y, z, w]); } } } }
        let (cxw, sxw) = ((self.p1 * 0.72).cos(), (self.p1 * 0.72).sin());
        let (cyz, syz) = ((self.p2 * 0.58).cos(), (self.p2 * 0.58).sin());
        let (cxz, sxz) = ((self.p3 * 0.30).cos(), (self.p3 * 0.30).sin());
        let sc = r * (0.98 + self.rms * 0.18 + if is_thinking { 0.06 } else { 0.0 });
        let proj: Vec<(Pos2, f32)> = verts.iter().map(|&[x, y, z, w]| {
            let (x1, w1) = (x * cxw - w * sxw, x * sxw + w * cxw);
            let (y1, z1) = (y * cyz - z * syz, y * syz + z * cyz);
            let (x2, z2) = (x1 * cxz - z1 * sxz, x1 * sxz + z1 * cxz);
            let dw = (3.0 - w1).max(1.2);
            let dz = (3.6 - z2 * (1.8 / dw)).max(1.2);
            let f = (2.1 / dw) * (2.6 / dz);
            (Pos2::new(c.x + x2 * f * sc * 0.72, c.y + y1 * f * sc * 0.72), w1)
        }).collect();
        for i in 0..16 {
            for j in (i + 1)..16 {
                let diff = (0..4).filter(|&k| (verts[i][k] - verts[j][k]).abs() > 0.1).count();
                if diff != 1 { continue; }
                let wa = 0.5 * (proj[i].1 + proj[j].1);
                let ck = if wa > 0.55 { 0 } else if wa > 0.25 { 1 } else { 2 };
                p.line_segment([proj[i].0, proj[j].0], Stroke::new(if wa > 0.25 { 2.0_f32 } else { 1.0_f32 }, self.key_col(ck, a * if wa > 0.55 { 0.92 } else if wa > 0.25 { 0.72 } else { 0.42 })));
            }
        }
        for &(pt, w) in &proj {
            p.circle_filled(pt, if w > 0.2 { 3.0 } else { 2.0 }, self.key_col(if w > 0.25 { 0 } else { 1 }, a * 0.94));
        }
        self.glow_core(p, c, r * 0.55, a, now);
    }

    fn draw_sierpinski(&self, p: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        let rot = self.p1 * 0.35;
        let rad = r * (1.06 + self.rms * 0.14);
        let p1 = Pos2::new(c.x + (rot - PI * 0.5).cos() * rad, c.y + (rot - PI * 0.5).sin() * rad);
        let p2 = Pos2::new(c.x + (rot - PI * 0.5 + TAU / 3.0).cos() * rad, c.y + (rot - PI * 0.5 + TAU / 3.0).sin() * rad);
        let p3 = Pos2::new(c.x + (rot - PI * 0.5 + 2.0 * TAU / 3.0).cos() * rad, c.y + (rot - PI * 0.5 + 2.0 * TAU / 3.0).sin() * rad);
        p.circle_stroke(c, rad, Stroke::new(1.0_f32, self.key_col(3, a * 0.42)));
        fn sub(me: &MandalaEngine, p: &Painter, x: Pos2, y: Pos2, z: Pos2, d: u8, seed: usize, a: f32) {
            if d == 0 {
                let b = me.bands[seed % 24];
                let ck = if b > 0.42 { 0 } else if seed % 2 == 0 { 1 } else { 2 };
                p.add(egui::Shape::convex_polygon(vec![x, y, z], me.key_col(ck, a * (0.08 + b * 0.22)), Stroke::new(1.0_f32, me.key_col(ck, a * (0.58 + b * 0.35)))));
                return;
            }
            let ab = Pos2::new((x.x + y.x) * 0.5, (x.y + y.y) * 0.5);
            let bc = Pos2::new((y.x + z.x) * 0.5, (y.y + z.y) * 0.5);
            let ca = Pos2::new((z.x + x.x) * 0.5, (z.y + x.y) * 0.5);
            sub(me, p, x, ab, ca, d - 1, seed * 3 + 1, a);
            sub(me, p, ab, y, bc, d - 1, seed * 3 + 2, a);
            sub(me, p, ca, bc, z, d - 1, seed * 3 + 3, a);
        }
        sub(self, p, p1, p2, p3, 3, 1, a);
        self.glow_core(p, c, r * 0.58, a, now);
    }

    fn draw_rose_maurer(&self, p: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        let bass = self.mean_band(0, 6);
        let d_deg = 71.0 + (self.p1 * 0.25).sin() * 4.0 + bass * 8.0;
        let rad = r * (1.02 + self.rms * 0.14);
        let rot = self.p1 * 0.22;
        let web: Vec<Pos2> = (0..=120).map(|k| {
            let ang = (k as f32 * d_deg).to_radians();
            let rr = rad * (6.0 * ang).sin();
            Pos2::new(c.x + (ang + rot).cos() * rr, c.y + (ang + rot).sin() * rr)
        }).collect();
        p.add(egui::Shape::line(web, Stroke::new(1.0_f32, self.key_col(2, a * 0.52))));
        let rose: Vec<Pos2> = (0..=180).map(|s| {
            let ang = (s as f32 / 180.0) * TAU;
            let rr = rad * (6.0 * ang).sin();
            Pos2::new(c.x + (ang + rot).cos() * rr, c.y + (ang + rot).sin() * rr)
        }).collect();
        p.add(egui::Shape::line(rose, Stroke::new(2.0_f32, self.key_col(0, a * 0.88))));
        self.glow_core(p, c, r * 0.60, a, now);
    }

    fn draw_quantum(&self, p: &Painter, c: Pos2, r: f32, a: f32, is_thinking: bool, now: f32) {
        p.circle_stroke(c, r * 1.12, Stroke::new(1.0_f32, self.key_col(3, a * 0.30)));
        for (i, &(td, ck, sm)) in [(0.0_f32, 1u8, 1.0_f32), (60.0, 2, -1.35), (120.0, 0, 1.65)].iter().enumerate() {
            let bv = self.bands[(i * 6) % 24];
            let ar = r * (1.04 + bv * 0.14);
            let br = r * (0.38 + self.rms * 0.08);
            let tilt = td.to_radians() + self.p1 * 0.18;
            let (ct, st) = (tilt.cos(), tilt.sin());
            let pts: Vec<Pos2> = (0..=72).map(|s| {
                let th = (s as f32 / 72.0) * TAU;
                let (ex, ey) = (th.cos() * ar, th.sin() * br);
                Pos2::new(c.x + ex * ct - ey * st, c.y + ex * st + ey * ct)
            }).collect();
            p.add(egui::Shape::line(pts, Stroke::new(2.0_f32, self.key_col(ck, a * 0.72))));
            let eth = now * if is_thinking { 3.6 } else { 2.1 } * sm + i as f32 * 2.1;
            let (ex, ey) = (eth.cos() * ar, eth.sin() * br);
            let ep = Pos2::new(c.x + ex * ct - ey * st, c.y + ex * st + ey * ct);
            p.circle_filled(ep, 9.0 + bv * 6.0, self.key_col(0, a * 0.25));
            p.circle_filled(ep, 4.2, self.key_col(0, a * 0.96));
        }
        self.glow_core(p, c, r * 0.78, a, now);
    }

    fn draw_mobius(&self, p: &Painter, c: Pos2, r: f32, a: f32, now: f32) {
        let nu = 42usize;
        let hw0 = 0.36 + self.rms * 0.10;
        let mut raw = Vec::with_capacity(nu * 2);
        for i in 0..nu {
            let u = (i as f32 / nu as f32) * TAU;
            let hw = hw0 + self.bands[i % 24] * 0.09;
            for v in [-hw, hw] {
                raw.push([(1.0 + v * (u * 0.5).cos()) * u.cos(), (1.0 + v * (u * 0.5).cos()) * u.sin(), v * (u * 0.5).sin()]);
            }
        }
        let rot = rot3(&raw, self.p1 * 0.58, self.p2 * 0.72, self.p3 * 0.24);
        let sc = r * 0.92;
        for i in 0..nu {
            let (p0, p1) = (rot[i * 2], rot[i * 2 + 1]);
            let za = 0.5 * (p0[2] + p1[2]);
            p.line_segment([Pos2::new(c.x + p0[0] * sc, c.y + p0[1] * sc), Pos2::new(c.x + p1[0] * sc, c.y + p1[1] * sc)], Stroke::new(1.0_f32, self.key_col(if za > 0.0 { 1 } else { 3 }, a * if za > 0.0 { 0.48 } else { 0.26 })));
        }
        for (side, ck) in [(0usize, 0u8), (1, 2)] {
            let mut pts: Vec<Pos2> = (0..nu).map(|i| { let v = rot[i * 2 + side]; Pos2::new(c.x + v[0] * sc, c.y + v[1] * sc) }).collect();
            let v_end = rot[1 - side];
            pts.push(Pos2::new(c.x + v_end[0] * sc, c.y + v_end[1] * sc));
            p.add(egui::Shape::line(pts, Stroke::new(2.0_f32, self.key_col(ck, a * 0.88))));
        }
        self.glow_core(p, c, r * 0.56, a, now);
    }

    pub fn draw_orb(&self, p: &Painter, rect: egui::Rect, now: f32, state_col: Color32) {
        let c = rect.center();
        let s = rect.width().min(rect.height());
        let active = self.agent_state.contains("think") || self.agent_state.contains("exec") || self.agent_state.contains("record") || self.agent_state.contains("speak");
        let extra = if active { (now * 4.5).sin() * 1.8 } else { 0.0 };
        let ro = s * 0.44 + extra * 0.4;
        p.circle_filled(c, ro, Color32::from_rgb(9, 11, 16));
        p.circle_stroke(c, ro, Stroke::new(3.0_f32, state_col));
        p.circle_filled(c, s * 0.31, Color32::from_rgb(13, 19, 31));
        p.circle_stroke(c, s * 0.31, Stroke::new(2.0_f32, self.key_col(1, 0.9)));
        p.circle_filled(c, 7.0, state_col);
    }

    pub fn draw_pilot_pill(&self, p: &Painter, rect: egui::Rect, status: &str, now: f32) {
        let acc = self.key_col(1, 1.0);
        p.rect_filled(rect, 21.0, Color32::from_rgba_unmultiplied(12, 15, 22, 240));
        p.rect_stroke(rect, 21.0, Stroke::new(1.5_f32, acc), egui::StrokeKind::Inside);
        let rc = Pos2::new(rect.left() + 24.0, rect.center().y);
        let spin = now * 3.0;
        for q in 0..4 {
            let a0 = spin + q as f32 * PI * 0.5 + 0.25;
            Self::arc_poly(p, rc, 10.0, a0, a0 + 1.05, 8, Stroke::new(1.8_f32, acc));
        }
        p.circle_filled(rc, 2.8, acc);
        p.text(Pos2::new(rect.left() + 44.0, rect.center().y), egui::Align2::LEFT_CENTER, "PILOTO", egui::FontId::proportional(11.5), Color32::WHITE);
        p.text(Pos2::new(rect.left() + 98.0, rect.center().y), egui::Align2::LEFT_CENTER, status, egui::FontId::monospace(11.0), Color32::from_rgb(210, 216, 226));
        p.text(Pos2::new(rect.right() - 16.0, rect.center().y), egui::Align2::RIGHT_CENTER, "ESC×2", egui::FontId::monospace(9.5), Color32::from_rgb(130, 138, 152));
    }
}
