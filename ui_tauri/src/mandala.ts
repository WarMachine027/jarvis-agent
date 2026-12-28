/**
 * Motor Matemático Audio-Reactivo 1:1 en HTML5 Canvas 2D (60 FPS nativo, auto-pausa al minimizar).
 * Portado exactamente desde `jarvis/ui/neural_mandala.py` con los 18 MANDALA_MODES y deriveHarmonicPalette().
 */

export const MANDALA_MODES: Record<string, string> = {
  jarvis_ultron: "Matriz Neural Jarvis / Ultron (Avengers)",
  classic_logo: "Mandala Estrella Clásico (12 Puntas)",
  kaleidoscope: "Caleidoscopio Sagrado D10 (Espejos)",
  neural_orb: "Núcleo de Partículas 3D (OpenUltron)",
  arc_reactor: "Reactor Arc (Turbinas y Bobinas)",
  hypercube_tesseract: "Hipercubo 4D (Teseracto Giratorio)",
  lorenz_attractor: "Atractor Caótico de Lorenz 3D",
  lissajous: "Armonógrafo Cuántico de Lissajous",
  fourier_spirograph: "Epiciclos de Fourier y Espirógrafo",
  clifford_torus: "Toroide Hiperbólico 4D (Clifford)",
  fibonacci_spiral: "Espiral Áurea de Fibonacci (Phi)",
  chladni_cymatics: "Cimática Resonante y Ondas de Chladni",
  sacred_merkaba: "Merkaba 3D y Flor de la Vida",
  sierpinski_fractal: "Fractal Triángulo de Sierpinski",
  rose_maurer: "Rosa Polar de Maurer (Armónica)",
  quantum_orbitals: "Orbitales Cuánticos (Modelo Atómico)",
  mobius_ribbon: "Banda de Möbius 3D (Infinito)",
  off: "Desactivado (Fondo limpio 0% CPU)",
};

type RGB = [number, number, number];
type Vec3 = [number, number, number];
type HarmonicPalette = { core: RGB; primary: RGB; secondary: RGB; deep: RGB };

function hexToRgb(h: string, fallback: RGB = [245, 158, 11]): RGB {
  const s = (h || "").trim().replace(/^#/, "");
  if (s.length === 6) {
    const r = parseInt(s.slice(0, 2), 16);
    const g = parseInt(s.slice(2, 4), 16);
    const b = parseInt(s.slice(4, 6), 16);
    if (!Number.isNaN(r) && !Number.isNaN(g) && !Number.isNaN(b)) return [r, g, b];
  }
  return fallback;
}

function rgbToHsv([r0, g0, b0]: RGB): [number, number, number] {
  const r = r0 / 255, g = g0 / 255, b = b0 / 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let h = 0;
  if (d > 0) {
    if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
    else if (max === g) h = ((b - r) / d + 2) / 6;
    else h = ((r - g) / d + 4) / 6;
  }
  return [h, max === 0 ? 0 : d / max, max];
}

function hsvToRgb(h: number, s: number, v: number): RGB {
  const i = Math.floor(h * 6);
  const f = h * 6 - i;
  const p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
  let r = 0, g = 0, b = 0;
  switch (i % 6) {
    case 0: r = v; g = t; b = p; break;
    case 1: r = q; g = v; b = p; break;
    case 2: r = p; g = v; b = t; break;
    case 3: r = p; g = q; b = v; break;
    case 4: r = t; g = p; b = v; break;
    case 5: r = v; g = p; b = q; break;
  }
  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
}

export function deriveHarmonicPalette(accentHex: string): HarmonicPalette {
  const pri = hexToRgb(accentHex);
  const [h, s, v] = rgbToHsv(pri);
  const neutral = s < 0.08;
  return {
    core: hsvToRgb(h, neutral ? 0 : Math.max(0.15, s * 0.42), Math.min(1, v * 1.15 + 0.22)),
    primary: pri,
    secondary: hsvToRgb(neutral ? h : (h + 0.085) % 1, neutral ? 0 : Math.min(1, s * 0.92 + 0.08), Math.min(1, v * 1.05 + 0.08)),
    deep: hsvToRgb(neutral ? h : (h - 0.065 + 1) % 1, neutral ? 0 : Math.min(1, s * 1.02), Math.max(0.35, v * 0.78)),
  };
}

function rgba(rgb: RGB, alpha: number): string {
  const a = Math.max(0, Math.min(1, alpha));
  return `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a.toFixed(3)})`;
}

function gcd(a: number, b: number): number {
  let x = Math.abs(a), y = Math.abs(b);
  while (y) { const t = y; y = x % y; x = t; }
  return x || 1;
}

function rot3(pts: Vec3[], ax: number, ay: number, az: number): Vec3[] {
  const cx = Math.cos(ax), sx = Math.sin(ax);
  const cy = Math.cos(ay), sy = Math.sin(ay);
  const cz = Math.cos(az), sz = Math.sin(az);
  return pts.map(([x, y, z]) => {
    const x1 = x * cy + z * sy, z1 = -x * sy + z * cy;
    const y2 = y * cx - z1 * sx, z2 = y * sx + z1 * cx;
    return [x1 * cz - y2 * sz, x1 * sz + y2 * cz, z2];
  });
}

function buildFibSphere(n: number): { pts: Vec3[]; edges: [number, number][] } {
  const pts: Vec3[] = [];
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (i / Math.max(1, n - 1)) * 2;
    const rad = Math.sqrt(Math.max(0, 1 - y * y));
    const th = golden * i;
    pts.push([Math.cos(th) * rad, y, Math.sin(th) * rad]);
  }
  const seen = new Set<string>();
  const edges: [number, number][] = [];
  for (let i = 0; i < n; i++) {
    const dists = pts.map((p, j) => {
      if (i === j) return { j, d: 999 };
      const dx = p[0] - pts[i][0], dy = p[1] - pts[i][1], dz = p[2] - pts[i][2];
      return { j, d: dx * dx + dy * dy + dz * dz };
    }).sort((a, b) => a.d - b.d).slice(0, 2);
    for (const { j } of dists) {
      const a = Math.min(i, j), b = Math.max(i, j);
      const k = `${a}-${b}`;
      if (!seen.has(k)) { seen.add(k); edges.push([a, b]); }
    }
  }
  return { pts, edges };
}

function buildLorenz(nSteps = 340): Vec3[] {
  const sigma = 10, rho = 28, beta = 8 / 3, dt = 0.011;
  let x = 0.1, y = 0, z = 0;
  const deriv = (px: number, py: number, pz: number): Vec3 => [sigma * (py - px), px * (rho - pz) - py, px * py - beta * pz];
  for (let i = 0; i < 220; i++) { const k = deriv(x, y, z); x += k[0] * dt; y += k[1] * dt; z += k[2] * dt; }
  const out: Vec3[] = [];
  let mx = 0, my = 0, mz = 0;
  for (let i = 0; i < nSteps; i++) {
    const k1 = deriv(x, y, z);
    const k2 = deriv(x + 0.5 * dt * k1[0], y + 0.5 * dt * k1[1], z + 0.5 * dt * k1[2]);
    const k3 = deriv(x + 0.5 * dt * k2[0], y + 0.5 * dt * k2[1], z + 0.5 * dt * k2[2]);
    const k4 = deriv(x + dt * k3[0], y + dt * k3[1], z + dt * k3[2]);
    x += (dt / 6) * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0]);
    y += (dt / 6) * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1]);
    z += (dt / 6) * (k1[2] + 2 * k2[2] + 2 * k3[2] + k4[2]);
    out.push([x, y, z]); mx += x; my += y; mz += z;
  }
  mx /= nSteps; my /= nSteps; mz /= nSteps;
  let maxN = 1;
  const centered = out.map(([px, py, pz]) => {
    const v: Vec3 = [px - mx, py - my, pz - mz];
    maxN = Math.max(maxN, Math.hypot(v[0], v[1], v[2]));
    return v;
  });
  return centered.map(([px, py, pz]) => [(px / maxN) * 1.15, (py / maxN) * 1.15, (pz / maxN) * 1.15]);
}

const TAU = Math.PI * 2;
const SPARKLES: Array<[number, number, number, keyof HarmonicPalette]> = (() => {
  const keys: (keyof HarmonicPalette)[] = ["core", "primary", "secondary", "core"];
  const golden = 2.399963229728653;
  return Array.from({ length: 84 }, (_, i) => [
    i * golden, 0.28 + 0.72 * Math.sqrt((i + 0.5) / 84), 1.4 + (i % 4) * 0.65, keys[i % 4],
  ]);
})();

export class NeuralMandalaEngine {
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private palette: HarmonicPalette;
  private mode: string;
  private intensity: number;
  private smooth = true;
  private agentState = "listening";
  private showcaseTarget = 0;
  private showcaseBoost = 0;
  private rms = 0;
  private bands: number[] = new Array(24).fill(0);
  private audioSource = "idle";
  private p1 = 0; private p2 = 0; private p3 = 0;
  private curScale = 1; private curSpin = 1; private curFold = 0;
  private lastTs = performance.now();
  private rafId = 0;
  private sphere = buildFibSphere(38);
  private orb = buildFibSphere(78);
  private lorenz = buildLorenz(340);

  constructor(canvas: HTMLCanvasElement, mode = "jarvis_ultron", accent = "#f59e0b", intensity = 0.6) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d")!;
    this.mode = mode in MANDALA_MODES ? mode : "jarvis_ultron";
    this.palette = deriveHarmonicPalette(accent);
    this.intensity = Math.max(0.12, Math.min(1, intensity));
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && !this.rafId) this.start();
    });
  }

  setMode(mode: string) { this.mode = mode in MANDALA_MODES ? mode : "jarvis_ultron"; if (this.mode === "off") this.clear(); }
  setAccent(hex: string) { this.palette = deriveHarmonicPalette(hex); }
  setIntensity(v: number) { this.intensity = Math.max(0.12, Math.min(1, v)); }
  setSmooth(v: boolean) { this.smooth = v; }
  setShowcase(v: boolean) { this.showcaseTarget = v ? 1 : 0; }
  setAgentState(s: string) { this.agentState = s || "listening"; }
  setAudio(rms: number, bands: number[], source: string) {
    this.rms = rms;
    this.bands = bands && bands.length ? bands : this.bands;
    this.audioSource = source || "idle";
  }

  clear() {
    this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  start() {
    if (this.rafId) return;
    this.lastTs = performance.now();
    const tick = (now: number) => {
      if (document.hidden) { this.rafId = 0; return; }
      this.rafId = requestAnimationFrame(tick);
      if (this.mode === "off") { this.clear(); return; }
      const st = this.agentState.toLowerCase();
      const active = this.rms > 0.02 || st.includes("think") || st.includes("exec") || st.includes("speak") || st.includes("record");
      const minInterval = !this.smooth ? 95 : active ? 16 : 33; // 60 fps activo, 30 fps reposo (bajo CPU en portátiles)
      if (now - this.lastTs < minInterval) return;
      this.renderFrame(now);
    };
    this.rafId = requestAnimationFrame(tick);
  }

  stop() {
    if (this.rafId) { cancelAnimationFrame(this.rafId); this.rafId = 0; }
  }

  private resizeIfNeeded() {
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    const w = Math.max(1, Math.round(this.canvas.clientWidth * dpr));
    const h = Math.max(1, Math.round(this.canvas.clientHeight * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w; this.canvas.height = h;
    }
    return { w: this.canvas.clientWidth, h: this.canvas.clientHeight, dpr };
  }

  private col(k: keyof HarmonicPalette, alpha: number) { return rgba(this.palette[k], alpha); }

  private renderFrame(nowMs: number) {
    const { w, h, dpr } = this.resizeIfNeeded();
    const ctx = this.ctx;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (w < 80 || h < 80) return;

    const now = nowMs / 1000;
    const dt = Math.min(0.1, Math.max(0.005, (nowMs - this.lastTs) / 1000));
    this.lastTs = nowMs;

    this.showcaseBoost += (this.showcaseTarget - this.showcaseBoost) * Math.min(1, dt * 8.5);
    const st = this.agentState.toLowerCase();
    const isThinking = st.includes("think") || st.includes("pens") || this.audioSource === "heartbeat";
    const isSpeaking = st.includes("speak") || st.includes("habl") || this.audioSource === "tts";
    const isRecording = st.includes("record") || st.includes("grab") || this.audioSource === "mic";
    const isExec = st.includes("exec") || st.includes("ejec");

    const breath = Math.sin(now * (isThinking ? 3.1 : isExec ? 2.2 : 1.25)) * (isThinking ? 0.085 : 0.042);
    const baseScale = isThinking ? 1.22 : isExec ? 1.12 : (isSpeaking || isRecording) ? 1.08 : 1.0;
    this.curScale += (baseScale + breath + this.rms * 0.28 + this.showcaseBoost * 0.16 - this.curScale) * Math.min(1, dt * 9);
    const targetSpeed = isThinking ? 2.35 : isExec ? 1.95 : (isSpeaking || isRecording) ? 1.45 + this.rms * 1.8 : 0.75;
    this.curSpin += (targetSpeed - this.curSpin) * Math.min(1, dt * 6);
    this.curFold += ((isThinking ? 0.3 : isExec ? 0.15 : 0) - this.curFold) * Math.min(1, dt * 5);

    this.p1 = (this.p1 + dt * 0.52 * this.curSpin) % (TAU * 20);
    this.p2 = (this.p2 - dt * 0.37 * this.curSpin) % (TAU * 20);
    this.p3 = (this.p3 + dt * 0.81 * this.curSpin) % (TAU * 20);

    const a = Math.min(1, this.intensity * (0.48 + 0.52 * this.showcaseBoost) + this.rms * 0.25 + (isThinking ? 0.12 : 0));
    const cx = w * 0.5, cy = h * 0.5;
    const r = Math.min(w, h) * 0.33 * this.curScale;

    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    switch (this.mode) {
      case "classic_logo": this.drawClassicLogo(cx, cy, r, a, isThinking, now); break;
      case "kaleidoscope": this.drawKaleidoscope(cx, cy, r, a, now); break;
      case "neural_orb": this.drawNeuralOrb(cx, cy, r, a, isExec, now); break;
      case "lorenz_attractor": this.drawLorenz(cx, cy, r, a, isThinking, now); break;
      case "lissajous": this.drawLissajous(cx, cy, r, a, now); break;
      case "fourier_spirograph": this.drawFourier(cx, cy, r, a, now); break;
      case "clifford_torus": this.drawClifford(cx, cy, r, a, now); break;
      case "fibonacci_spiral": this.drawFibonacci(cx, cy, r, a, isThinking, now); break;
      case "chladni_cymatics": this.drawChladni(cx, cy, r, a, now); break;
      case "sacred_merkaba": this.drawMerkaba(cx, cy, r, a, isThinking, now); break;
      case "arc_reactor": this.drawArcReactor(cx, cy, r, a, isThinking, now); break;
      case "hypercube_tesseract": this.drawTesseract(cx, cy, r, a, isThinking, now); break;
      case "sierpinski_fractal": this.drawSierpinski(cx, cy, r, a, now); break;
      case "rose_maurer": this.drawRoseMaurer(cx, cy, r, a, now); break;
      case "quantum_orbitals": this.drawQuantum(cx, cy, r, a, isThinking, now); break;
      case "mobius_ribbon": this.drawMobius(cx, cy, r, a, now); break;
      default: this.drawJarvisUltron(cx, cy, r, a, isThinking, now); break;
    }

    // Decay suave si no entran nuevos frames de audio
    this.rms *= 0.92;
    for (let i = 0; i < this.bands.length; i++) this.bands[i] *= 0.9;
  }

  private meanBand(s: number, e: number): number {
    const end = Math.min(this.bands.length, e);
    if (end <= s) return 0;
    let sum = 0; for (let i = s; i < end; i++) sum += this.bands[i];
    return sum / (end - s);
  }

  private glowCore(cx: number, cy: number, r: number, a: number, now: number) {
    const p = 1 + this.rms * 0.45 + 0.12 * Math.sin(now * 4.5);
    const layers: [number, keyof HarmonicPalette, number][] = [
      [0.28 * p, "deep", 0.15], [0.18 * p, "primary", 0.28], [0.095 * p, "secondary", 0.52], [0.042 * p, "core", 0.92],
    ];
    for (const [k, ck, al] of layers) {
      this.ctx.beginPath();
      this.ctx.arc(cx, cy, r * k, 0, TAU);
      this.ctx.fillStyle = this.col(ck, a * al);
      this.ctx.fill();
    }
  }

  private eqRing(cx: number, cy: number, ringR: number, a: number, phase: number) {
    const n = 48, nb = this.bands.length;
    for (let i = 0; i < n; i++) {
      const amp = this.bands[i < nb ? i : (n - 1 - i) % nb] || 0;
      const ang = (i / n) * TAU + phase * 0.25;
      const ca = Math.cos(ang), sa = Math.sin(ang);
      const r0 = ringR * 1.03, r1 = r0 + ringR * (0.045 + amp * 0.34);
      this.ctx.beginPath();
      this.ctx.moveTo(cx + ca * r0, cy + sa * r0);
      this.ctx.lineTo(cx + ca * r1, cy + sa * r1);
      this.ctx.strokeStyle = this.col(amp > 0.38 ? "core" : "primary", a * (amp > 0.38 ? 0.92 : 0.72));
      this.ctx.lineWidth = 2;
      this.ctx.stroke();
    }
  }

  private drawJarvisUltron(cx: number, cy: number, r: number, a: number, isThinking: boolean, now: number) {
    const ctx = this.ctx;
    ctx.beginPath(); ctx.arc(cx, cy, r * 1.25, 0, TAU); ctx.strokeStyle = this.col("deep", a * 0.22); ctx.lineWidth = 1; ctx.stroke();
    ctx.beginPath(); ctx.arc(cx, cy, r * 0.98, 0, TAU); ctx.strokeStyle = this.col("primary", a * 0.34); ctx.stroke();
    for (let q = 0; q < 4; q++) {
      ctx.beginPath(); ctx.arc(cx, cy, r * 1.01, this.p1 + q * Math.PI / 2, this.p1 + q * Math.PI / 2 + 0.77);
      ctx.strokeStyle = this.col("primary", a * 0.65); ctx.lineWidth = 2; ctx.stroke();
      ctx.beginPath(); ctx.arc(cx, cy, r * 0.80, this.p2 * 1.4 + q * Math.PI / 2 + 0.38, this.p2 * 1.4 + q * Math.PI / 2 + 1.29);
      ctx.strokeStyle = this.col("secondary", a * 0.58); ctx.stroke();
    }
    this.eqRing(cx, cy, r, a, this.p1);
    const bBoost = this.meanBand(0, 8) * 0.18;
    const waves: [number, number, number, keyof HarmonicPalette, number][] = [
      [12, 0.88, this.p1, "secondary", 0.48], [8, 0.66, this.p2, "primary", 0.62], [6, 0.44, this.p3, "core", 0.72],
    ];
    for (const [ks, rm, ph, ck, al] of waves) {
      ctx.beginPath();
      for (let s = 0; s <= 72; s++) {
        const th = (s / 72) * TAU;
        const mod = 0.76 + 0.16 * Math.cos(ks * th + ph * 2) + 0.08 * Math.sin(2 * ks * th - ph * 1.5) + bBoost * Math.cos(ks * th);
        const rr = r * rm * mod;
        const x = cx + Math.cos(th + ph * 0.4) * rr, y = cy + Math.sin(th + ph * 0.4) * rr;
        if (s === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.closePath(); ctx.strokeStyle = this.col(ck, a * al); ctx.lineWidth = 1; ctx.stroke();
    }
    const fold = 1 - this.curFold * 0.45;
    const rot = rot3(this.sphere.pts.map(p => [p[0] * fold, p[1] * fold, p[2] * fold]), this.p1 * 0.7, this.p2 * 0.9, this.p3 * 0.35);
    const netR = r * (0.74 + this.rms * 0.14);
    const pIdx = Math.floor(now * (isThinking ? 8 : 3.5)) % Math.max(1, this.sphere.edges.length);
    this.sphere.edges.forEach(([i, j], ei) => {
      const zAvg = 0.5 * (rot[i][2] + rot[j][2]);
      const firing = ei === pIdx || (isThinking && ei % 7 === pIdx % 7);
      ctx.beginPath();
      ctx.moveTo(cx + rot[i][0] * netR, cy + rot[i][1] * netR);
      ctx.lineTo(cx + rot[j][0] * netR, cy + rot[j][1] * netR);
      ctx.strokeStyle = this.col(firing ? "core" : zAvg > 0.12 ? "primary" : "deep", a * (firing ? 0.95 : zAvg > 0.12 ? 0.62 + this.rms * 0.3 : 0.3));
      ctx.lineWidth = firing ? 2 : 1; ctx.stroke();
    });
    for (const p of rot) {
      const nr = p[2] > 0.25 ? 2.6 : 1.5;
      ctx.beginPath(); ctx.arc(cx + p[0] * netR, cy + p[1] * netR, nr, 0, TAU);
      ctx.fillStyle = this.col(p[2] > 0.15 ? "core" : "secondary", a * (p[2] > 0.15 ? 0.92 : 0.4)); ctx.fill();
    }
    this.glowCore(cx, cy, r, a, now);
  }

  private drawClassicLogo(cx: number, cy: number, r: number, a: number, isThinking: boolean, now: number) {
    const ctx = this.ctx, nb = this.bands.length;
    for (const [rm, ns, ph, ck, al] of [[1.16, 12, this.p1 * 0.5, "deep", 0.58], [1.04, 9, -this.p2 * 0.65, "primary", 0.66], [0.84, 12, this.p1 * 0.8, "secondary", 0.52]] as [number, number, number, keyof HarmonicPalette, number][]) {
      const span = (TAU / ns) * 0.54;
      ctx.strokeStyle = this.col(ck, a * al); ctx.lineWidth = rm > 1 ? 2 : 1;
      for (let s = 0; s < ns; s++) {
        const rd = r * rm * (1 + (this.bands[(s * 2) % nb] || 0) * 0.06);
        const a0 = ph + s * (TAU / ns);
        ctx.beginPath(); ctx.arc(cx, cy, rd, a0, a0 + span); ctx.stroke();
      }
    }
    const star = (np: number, k: number, rad: number, rot: number, ck: keyof HarmonicPalette, al: number) => {
      const g = gcd(np, k), per = np / g;
      ctx.strokeStyle = this.col(ck, a * al); ctx.lineWidth = 1;
      for (let c = 0; c < g; c++) {
        ctx.beginPath();
        for (let m = 0; m <= per; m++) {
          const ang = (((c + m * k) % np) / np) * TAU + rot;
          const x = cx + Math.cos(ang) * rad, y = cy + Math.sin(ang) * rad;
          if (m === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.stroke();
      }
    };
    const bass = this.meanBand(0, 6), mid = this.meanBand(6, 15), treb = this.meanBand(15, 24);
    star(12, 5, r * (1.05 + bass * 0.14), this.p1 * 0.35, "deep", 0.72);
    star(12, 5, r * (0.96 + mid * 0.12), -this.p2 * 0.35 + 0.13, "primary", 0.85);
    star(12, 4, r * (0.78 + mid * 0.1), this.p1 * 0.55, "secondary", 0.78);
    star(12, 3, r * (0.56 + treb * 0.1), -this.p3 * 0.35, "core", 0.82);
    ctx.beginPath();
    for (let i = 0; i < 24; i++) {
      const ang = (i / 24) * TAU + this.p1 * 0.45;
      const rr = i % 2 === 0 ? r * (0.36 + this.rms * 0.1) : r * 0.19;
      if (i === 0) ctx.moveTo(cx + Math.cos(ang) * rr, cy + Math.sin(ang) * rr); else ctx.lineTo(cx + Math.cos(ang) * rr, cy + Math.sin(ang) * rr);
    }
    ctx.closePath(); ctx.fillStyle = this.col("primary", a * 0.1); ctx.fill(); ctx.strokeStyle = this.col("core", a * 0.92); ctx.stroke();
    SPARKLES.forEach(([a0, rad0, sz, ck], i) => {
      const bAmp = this.bands[i % nb] || 0;
      const ang = a0 + this.p1 * 0.3 * (i % 2 === 0 ? 1 : -0.7);
      const rr = r * rad0 * (0.96 + bAmp * 0.16);
      const tw = 0.55 + 0.45 * Math.sin(now * (isThinking ? 3.5 : 2) + i);
      ctx.beginPath(); ctx.arc(cx + Math.cos(ang) * rr, cy + Math.sin(ang) * rr, sz * (0.85 + bAmp * 0.65), 0, TAU);
      ctx.fillStyle = this.col(ck, a * (0.45 + 0.5 * tw)); ctx.fill();
    });
    this.glowCore(cx, cy, r * 1.15, a, now);
  }

  private drawKaleidoscope(cx: number, cy: number, r: number, a: number, now: number) {
    const ctx = this.ctx, nSym = 10, nb = this.bands.length;
    this.eqRing(cx, cy, r * 0.96, a, this.p1);
    const layers: [number, keyof HarmonicPalette, number][] = [[0.92, "deep", this.p1], [0.72, "primary", this.p2], [0.5, "secondary", this.p3], [0.3, "core", -this.p1 * 1.4]];
    layers.forEach(([mul, ck, ph], idx) => {
      const bv = this.bands[(idx * 5) % nb] || 0;
      const rIn = r * mul * (0.28 + 0.12 * Math.sin(now * 2 + idx));
      const rOut = r * mul * (0.95 + bv * 0.35 + this.rms * 0.18);
      const sp = (TAU / nSym) * (0.36 + 0.12 * Math.cos(now * 1.7 + idx));
      const rMid = 0.52 * (rIn + rOut);
      ctx.strokeStyle = this.col(ck, a * (0.55 + idx * 0.1)); ctx.fillStyle = this.col(ck, a * 0.08); ctx.lineWidth = 1;
      for (let s = 0; s < nSym; s++) {
        const am = (s / nSym) * TAU + ph;
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(am) * rIn, cy + Math.sin(am) * rIn);
        ctx.lineTo(cx + Math.cos(am - sp) * rMid, cy + Math.sin(am - sp) * rMid);
        ctx.lineTo(cx + Math.cos(am) * rOut, cy + Math.sin(am) * rOut);
        ctx.lineTo(cx + Math.cos(am + sp) * rMid, cy + Math.sin(am + sp) * rMid);
        ctx.closePath(); ctx.fill(); ctx.stroke();
      }
    });
    ctx.beginPath();
    for (let i = 0; i < nSym * 2; i++) {
      const ang = (i / (nSym * 2)) * TAU - this.p2;
      const rad = i % 2 === 0 ? r * (0.26 + this.rms * 0.15) : r * 0.12;
      if (i === 0) ctx.moveTo(cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad); else ctx.lineTo(cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad);
    }
    ctx.closePath(); ctx.fillStyle = this.col("primary", a * 0.16); ctx.fill(); ctx.strokeStyle = this.col("core", a * 0.85); ctx.stroke();
  }

  private drawNeuralOrb(cx: number, cy: number, r: number, a: number, isExec: boolean, now: number) {
    const ctx = this.ctx, nb = this.bands.length, fold = 1 - this.curFold * 0.55;
    const rot = rot3(this.orb.pts.map(p => [p[0] * fold, p[1] * fold, p[2] * fold]), this.p1 * 0.9, this.p2 * 1.1, this.p3 * 0.5);
    const ringA = a * (isExec ? 0.78 : 0.36);
    for (const [tilt, ph, ck] of [[0.42, this.p1 * 2, "primary"], [-0.48, this.p2 * 2.2, "secondary"]] as [number, number, keyof HarmonicPalette][]) {
      ctx.beginPath();
      for (let s = 0; s <= 44; s++) {
        const th = (s / 44) * TAU + ph;
        const rx = Math.cos(th) * r * 1.12, ry = Math.sin(th) * r * 1.12 * Math.sin(tilt);
        const x = cx + rx * Math.cos(tilt * 0.7) - ry * Math.sin(tilt * 0.7);
        const y = cy + rx * Math.sin(tilt * 0.7) + ry * Math.cos(tilt * 0.7);
        if (s === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = this.col(ck, ringA); ctx.lineWidth = 1; ctx.stroke();
    }
    rot.map((p, i) => ({ p, i })).sort((u, v) => u.p[2] - v.p[2]).forEach(({ p, i }) => {
      const bAmp = this.bands[i % nb] || 0;
      const rd = r * (0.86 + bAmp * 0.28 + this.rms * 0.14);
      const dt = (p[2] + 1) * 0.5;
      ctx.beginPath(); ctx.arc(cx + p[0] * rd, cy + p[1] * rd, 1.4 + dt * 2.6 + bAmp * 1.5, 0, TAU);
      ctx.fillStyle = this.col(dt > 0.72 ? "core" : dt > 0.38 ? "primary" : "deep", a * (0.28 + dt * 0.68)); ctx.fill();
    });
    this.glowCore(cx, cy, r * 0.85, a, now);
  }

  private drawLorenz(cx: number, cy: number, r: number, a: number, isThinking: boolean, now: number) {
    const ctx = this.ctx, nb = this.bands.length;
    this.eqRing(cx, cy, r * 1.05, a * 0.82, -this.p2);
    const sc = r * (1.02 + this.rms * 0.22);
    const rot = rot3(this.lorenz, this.p1 * 0.65, this.p2 * 0.85, this.p3 * 0.3);
    const n = rot.length, chunk = 14, head = Math.floor(now * (isThinking ? 110 : 55)) % n;
    for (let st = 0; st < n - 1; st += chunk) {
      const end = Math.min(n - 1, st + chunk);
      const bAmp = this.bands[Math.floor(st / chunk) % nb] || 0;
      ctx.beginPath();
      let zm = 0;
      for (let k = st; k <= end; k++) {
        const wob = 1 + bAmp * 0.08 * Math.sin(k * 0.3 + now * 4);
        const x = cx + rot[k][0] * sc * wob, y = cy + rot[k][1] * sc * wob;
        zm += rot[k][2];
        if (k === st) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      zm /= (end - st + 1);
      const dh = Math.min(Math.abs(st - head), n - Math.abs(st - head));
      const pulse = dh < chunk * 2;
      ctx.strokeStyle = this.col(pulse ? "core" : zm > 0 ? "primary" : "secondary", a * (pulse ? 0.96 : zm > 0 ? 0.72 : 0.38));
      ctx.lineWidth = pulse ? 2 : 1; ctx.stroke();
    }
    for (const [off, ck] of [[0, "core"], [Math.floor(n / 2), "secondary"]] as [number, keyof HarmonicPalette][]) {
      const p = rot[(head + off) % n];
      const hx = cx + p[0] * sc, hy = cy + p[1] * sc;
      ctx.beginPath(); ctx.arc(hx, hy, 7 + this.rms * 5, 0, TAU); ctx.fillStyle = this.col(ck, a * 0.28); ctx.fill();
      ctx.beginPath(); ctx.arc(hx, hy, 3.5, 0, TAU); ctx.fillStyle = this.col(ck, a * 0.95); ctx.fill();
    }
  }

  private drawLissajous(cx: number, cy: number, r: number, a: number, now: number) {
    const ctx = this.ctx, nb = this.bands.length;
    const bass = this.meanBand(0, 6), mid = this.meanBand(6, 15), treb = this.meanBand(15, 24);
    ctx.beginPath(); ctx.arc(cx, cy, r * 1.08, 0, TAU); ctx.strokeStyle = this.col("deep", a * 0.32); ctx.lineWidth = 1; ctx.stroke();
    for (let i = 0; i < 24; i++) {
      const ang = (i / 24) * TAU + this.p1 * 0.15;
      const r0 = r * 1.08, r1 = r * (1.13 + (this.bands[i % nb] || 0) * 0.2);
      ctx.beginPath(); ctx.moveTo(cx + Math.cos(ang) * r0, cy + Math.sin(ang) * r0); ctx.lineTo(cx + Math.cos(ang) * r1, cy + Math.sin(ang) * r1);
      ctx.strokeStyle = this.col("primary", a * 0.65); ctx.lineWidth = 2; ctx.stroke();
    }
    const rg = this.p1 * 0.22, cg = Math.cos(rg), sg = Math.sin(rg);
    const curves: [number, number, number, number, keyof HarmonicPalette, number, number, number][] = [
      [3, 2, this.p1 * 1.3, 0.96 + bass * 0.14, "deep", 0.55, 1, 140],
      [5, 4, -this.p2 * 1.5, 0.84 + mid * 0.16, "primary", 0.78, 2, 180],
      [7, 6, this.p3 * 1.1, 0.66 + treb * 0.18, "core", 0.88, 1, 200],
    ];
    for (const [fa, fb, del, am, ck, al, lw, ns] of curves) {
      ctx.beginPath();
      for (let s = 0; s <= ns; s++) {
        const t = (s / ns) * TAU;
        const lx = Math.sin(fa * t + del) * r * am, ly = Math.sin(fb * t) * r * am * (0.86 + 0.14 * Math.cos(now * 1.4));
        const x = cx + lx * cg - ly * sg, y = cy + lx * sg + ly * cg;
        if (s === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = this.col(ck, a * al); ctx.lineWidth = lw; ctx.stroke();
    }
    this.glowCore(cx, cy, r * 0.75, a, now);
  }

  private drawFourier(cx: number, cy: number, r: number, a: number, now: number) {
    const ctx = this.ctx;
    this.eqRing(cx, cy, r * 1.04, a * 0.75, this.p1);
    const bass = this.meanBand(0, 8), treb = this.meanBand(14, 24);
    const specs: [number, number, number, number, keyof HarmonicPalette, number][] = [
      [1, 3 / 11, 0.36 + bass * 0.16, this.p1 * 0.4, "primary", 0.78],
      [0.76, 2 / 9, 0.30 + treb * 0.18, -this.p2 * 0.5, "secondary", 0.68],
    ];
    for (const [Rb, rs, da, rp, ck, al] of specs) {
      const ratio = (Rb - rs) / rs, norm = Rb - rs + da, ca = Math.cos(rp), sa = Math.sin(rp);
      ctx.beginPath();
      for (let s = 0; s <= 220; s++) {
        const t = (s / 220) * TAU * 3;
        const x = ((Rb - rs) * Math.cos(t) + da * Math.cos(ratio * t)) / norm;
        const y = ((Rb - rs) * Math.sin(t) - da * Math.sin(ratio * t)) / norm;
        const px = cx + (x * ca - y * sa) * r * 0.94, py = cy + (x * sa + y * ca) * r * 0.94;
        if (s === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.strokeStyle = this.col(ck, a * al); ctx.lineWidth = 1; ctx.stroke();
    }
    let ex = cx, ey = cy;
    const epis: [number, number, number, keyof HarmonicPalette][] = [
      [0.42, 1, this.p1 * 1.6, "secondary"], [0.24 + bass * 0.1, -3, this.p2 * 2, "primary"],
      [0.14 + treb * 0.08, 5, this.p3 * 1.8, "core"], [0.07 + this.rms * 0.06, -7, this.p1 * 3, "core"],
    ];
    for (const [rf, f, ph0, ck] of epis) {
      const er = r * rf, ang = f * now * 0.9 + ph0;
      const nx = ex + Math.cos(ang) * er, ny = ey + Math.sin(ang) * er;
      ctx.beginPath(); ctx.arc(ex, ey, er, 0, TAU); ctx.strokeStyle = this.col(ck, a * 0.42); ctx.lineWidth = 1; ctx.stroke();
      ctx.beginPath(); ctx.moveTo(ex, ey); ctx.lineTo(nx, ny); ctx.strokeStyle = this.col(ck, a * 0.85); ctx.lineWidth = 2; ctx.stroke();
      ctx.beginPath(); ctx.arc(nx, ny, 2.5, 0, TAU); ctx.fillStyle = this.col("core", a * 0.95); ctx.fill();
      ex = nx; ey = ny;
    }
    ctx.beginPath(); ctx.arc(ex, ey, 6, 0, TAU); ctx.fillStyle = this.col("core", a * 0.35); ctx.fill();
    this.glowCore(cx, cy, r * 0.65, a, now);
  }

  private drawClifford(cx: number, cy: number, r: number, a: number, now: number) {
    const ctx = this.ctx, nu = 12, nv = 18, nb = this.bands.length;
    const cxw = Math.cos(this.p1 * 0.65), sxw = Math.sin(this.p1 * 0.65);
    const cyz = Math.cos(this.p2 * 0.55), syz = Math.sin(this.p2 * 0.55);
    const cxy = Math.cos(this.p3 * 0.25), sxy = Math.sin(this.p3 * 0.25);
    const invS2 = 1 / Math.sqrt(2);
    const gx: number[][] = [], gy: number[][] = [], gw: number[][] = [];
    for (let iu = 0; iu < nu; iu++) {
      gx.push([]); gy.push([]); gw.push([]);
      const u = (iu / nu) * TAU, ru = invS2 * (1 + (this.bands[(iu * 2) % nb] || 0) * 0.14);
      const x0 = Math.cos(u) * ru, y0 = Math.sin(u) * ru;
      for (let iv = 0; iv < nv; iv++) {
        const v = (iv / nv) * TAU, rv = invS2 * (1 + this.rms * 0.1 * Math.sin(3 * v + now * 4));
        const z0 = Math.cos(v) * rv, w0 = Math.sin(v) * rv;
        const x1 = x0 * cxw - w0 * sxw, w1 = x0 * sxw + w0 * cxw;
        const y1 = y0 * cyz - z0 * syz, z1 = y0 * syz + z0 * cyz;
        const x2 = x1 * cxy - y1 * sxy, y2 = x1 * sxy + y1 * cxy;
        const sc = (r * 1.18) / Math.max(0.75, 2.05 - w1);
        gx[iu].push(cx + x2 * sc); gy[iu].push(cy + y2 * sc); gw[iu].push(z1 + w1);
      }
    }
    ctx.lineWidth = 1;
    for (let iu = 0; iu < nu; iu++) {
      let wa = 0; ctx.beginPath();
      for (let iv = 0; iv <= nv; iv++) {
        const k = iv % nv; wa += gw[iu][k];
        if (iv === 0) ctx.moveTo(gx[iu][k], gy[iu][k]); else ctx.lineTo(gx[iu][k], gy[iu][k]);
      }
      wa /= nv;
      ctx.strokeStyle = this.col(wa > 0.35 ? "core" : wa > -0.1 ? "primary" : "deep", a * 0.56); ctx.stroke();
    }
    ctx.strokeStyle = this.col("secondary", a * 0.44);
    for (let iv = 0; iv < nv; iv += 2) {
      ctx.beginPath();
      for (let iu = 0; iu <= nu; iu++) {
        const k = iu % nu;
        if (iu === 0) ctx.moveTo(gx[k][iv], gy[k][iv]); else ctx.lineTo(gx[k][iv], gy[k][iv]);
      }
      ctx.stroke();
    }
    this.glowCore(cx, cy, r * 0.72, a, now);
  }

  private drawFibonacci(cx: number, cy: number, r: number, a: number, isThinking: boolean, now: number) {
    const ctx = this.ctx, n = 132, ga = Math.PI * (3 - Math.sqrt(5)), nb = this.bands.length;
    const xs: number[] = [], ys: number[] = [], amps: number[] = [];
    const rot = this.p1 * 0.45, ws = isThinking ? 6.5 : 3.2;
    for (let i = 1; i <= n; i++) {
      const f = Math.sqrt(i / n), bv = this.bands[Math.floor(f * (nb - 1))] || 0;
      const rad = r * 1.08 * f * (1 + 0.08 * Math.sin(f * 12 - now * ws) + bv * 0.18);
      const th = i * ga + rot;
      xs.push(cx + Math.cos(th) * rad); ys.push(cy + Math.sin(th) * rad); amps.push(bv);
    }
    for (const [step, ck, al] of [[13, "primary", 0.48], [21, "secondary", 0.36]] as [number, keyof HarmonicPalette, number][]) {
      ctx.strokeStyle = this.col(ck, a * al); ctx.lineWidth = 1;
      for (let s = 0; s < step; s++) {
        ctx.beginPath();
        for (let k = s; k < n; k += step) {
          if (k === s) ctx.moveTo(xs[k], ys[k]); else ctx.lineTo(xs[k], ys[k]);
        }
        ctx.stroke();
      }
    }
    for (let i = 0; i < n; i++) {
      const f = (i + 1) / n;
      ctx.beginPath(); ctx.arc(xs[i], ys[i], 1.4 + f * 2.4 + amps[i] * 2.2, 0, TAU);
      ctx.fillStyle = this.col(amps[i] > 0.35 || i < 18 ? "core" : i % 2 === 0 ? "primary" : "secondary", a * (0.5 + 0.45 * (1 - f * 0.4)));
      ctx.fill();
    }
    this.glowCore(cx, cy, r * 0.7, a, now);
  }

  private drawChladni(cx: number, cy: number, r: number, a: number, now: number) {
    const ctx = this.ctx, nb = this.bands.length;
    const bass = this.meanBand(0, 6), mid = this.meanBand(6, 15), treb = this.meanBand(15, 24);
    const modes: [number, number, number, number, keyof HarmonicPalette, number, number][] = [
      [1.08, 6, 12, bass, "deep", 0.48, 1], [0.92, 8, 16, mid, "primary", 0.72, 2],
      [0.75, 5, 10, bass * 0.7 + mid * 0.5, "secondary", 0.68, 1], [0.58, 10, 20, treb, "primary", 0.78, 1],
      [0.40, 4, 8, this.rms, "core", 0.88, 2], [0.24, 6, 12, treb, "core", 0.92, 1],
    ];
    for (const [rk, n1, n2, amp, ck, al, lw] of modes) {
      const a1 = (0.055 + amp * 0.16) * Math.cos(now * 3.4 + rk * 4);
      const a2 = (0.035 + amp * 0.11) * Math.sin(now * 2.6 - rk * 3);
      const rot = this.p1 * (n1 % 2 === 0 ? 0.25 : -0.25);
      ctx.beginPath();
      for (let s = 0; s <= 96; s++) {
        const th = (s / 96) * TAU;
        const rr = r * rk * (1 + a1 * Math.cos(n1 * th) + a2 * Math.cos(n2 * th));
        const x = cx + Math.cos(th + rot) * rr, y = cy + Math.sin(th + rot) * rr;
        if (s === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.closePath(); ctx.strokeStyle = this.col(ck, a * al); ctx.lineWidth = lw; ctx.stroke();
    }
    ctx.strokeStyle = this.col("deep", a * 0.26); ctx.lineWidth = 1;
    for (let k = 0; k < 12; k++) {
      const ang = (k / 12) * TAU + this.p2 * 0.15;
      const rr = r * (1.05 + (this.bands[(k * 2) % nb] || 0) * 0.18);
      ctx.beginPath(); ctx.moveTo(cx + Math.cos(ang) * r * 0.18, cy + Math.sin(ang) * r * 0.18);
      ctx.lineTo(cx + Math.cos(ang) * rr, cy + Math.sin(ang) * rr); ctx.stroke();
    }
    this.glowCore(cx, cy, r * 0.75, a, now);
  }

  private drawMerkaba(cx: number, cy: number, r: number, a: number, isThinking: boolean, now: number) {
    const ctx = this.ctx;
    this.eqRing(cx, cy, r * 1.02, a * 0.78, this.p1);
    const rs = r * 0.48;
    ctx.strokeStyle = this.col("deep", a * 0.4); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(cx, cy, rs, 0, TAU); ctx.stroke();
    for (let k = 0; k < 6; k++) {
      const ang = (k / 6) * TAU + this.p2 * 0.22;
      ctx.beginPath(); ctx.arc(cx + Math.cos(ang) * rs, cy + Math.sin(ang) * rs, rs, 0, TAU); ctx.stroke();
    }
    ctx.beginPath(); ctx.arc(cx, cy, rs * 2, 0, TAU); ctx.strokeStyle = this.col("primary", a * 0.36); ctx.stroke();
    const s3 = 1 / Math.sqrt(3);
    const tetA: Vec3[] = [[s3, s3, s3], [s3, -s3, -s3], [-s3, s3, -s3], [-s3, -s3, s3]];
    const tetB: Vec3[] = tetA.map(v => [-v[0], -v[1], -v[2]]);
    const edges: [number, number][] = [[0, 1], [0, 2], [0, 3], [1, 2], [1, 3], [2, 3]];
    const sc = r * (0.86 + this.rms * 0.18 + (isThinking ? 0.06 : 0));
    const ra = rot3(tetA, this.p1 * 0.85, this.p2 * 1.1, this.p3 * 0.4);
    const rb = rot3(tetB, -this.p1 * 0.85, -this.p2 * 1.05, this.p3 * 0.5);
    for (const [pts, ck, al] of [[ra, "primary", 0.9], [rb, "secondary", 0.86]] as [Vec3[], keyof HarmonicPalette, number][]) {
      ctx.strokeStyle = this.col(ck, a * al); ctx.lineWidth = 2;
      for (const [i, j] of edges) {
        ctx.beginPath(); ctx.moveTo(cx + pts[i][0] * sc, cy + pts[i][1] * sc); ctx.lineTo(cx + pts[j][0] * sc, cy + pts[j][1] * sc); ctx.stroke();
      }
      ctx.fillStyle = this.col("core", a * 0.96);
      for (const p of pts) { ctx.beginPath(); ctx.arc(cx + p[0] * sc, cy + p[1] * sc, 3.2 + this.rms * 2, 0, TAU); ctx.fill(); }
    }
    this.glowCore(cx, cy, r * 0.8, a, now);
  }

  private drawArcReactor(cx: number, cy: number, r: number, a: number, isThinking: boolean, now: number) {
    const ctx = this.ctx, nb = this.bands.length;
    ctx.beginPath(); ctx.arc(cx, cy, r * 1.15, 0, TAU); ctx.strokeStyle = this.col("deep", a * 0.55); ctx.lineWidth = 2; ctx.stroke();
    ctx.beginPath(); ctx.arc(cx, cy, r * 1.02, 0, TAU); ctx.strokeStyle = this.col("primary", a * 0.72); ctx.stroke();
    ctx.beginPath(); ctx.arc(cx, cy, r * 0.68, 0, TAU); ctx.strokeStyle = this.col("secondary", a * 0.68); ctx.stroke();
    for (let i = 0; i < 10; i++) {
      const ang = (i / 10) * TAU + this.p1 * 0.25, bv = this.bands[(i * 2) % nb] || 0;
      const ri = r * 0.7, ro = r * (0.98 + bv * 0.16), al = ang - 0.14, ar = ang + 0.14;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(al) * ri, cy + Math.sin(al) * ri);
      ctx.lineTo(cx + Math.cos(al) * ro, cy + Math.sin(al) * ro);
      ctx.lineTo(cx + Math.cos(ar) * ro, cy + Math.sin(ar) * ro);
      ctx.lineTo(cx + Math.cos(ar) * ri, cy + Math.sin(ar) * ri);
      ctx.closePath();
      ctx.fillStyle = this.col("primary", a * (0.14 + bv * 0.25)); ctx.fill();
      ctx.strokeStyle = this.col(bv > 0.35 || isThinking ? "core" : "primary", a * (0.58 + bv * 0.38)); ctx.lineWidth = 1; ctx.stroke();
    }
    for (const [m, ph, ck, lw] of [[0.62 + this.rms * 0.08, -this.p2 * 0.45, "core", 2], [0.46 + this.rms * 0.05, this.p1 * 0.6, "secondary", 1]] as [number, number, keyof HarmonicPalette, number][]) {
      ctx.beginPath();
      for (let k = 0; k < 3; k++) {
        const ang = (k / 3) * TAU + Math.PI / 2 + ph;
        if (k === 0) ctx.moveTo(cx + Math.cos(ang) * r * m, cy + Math.sin(ang) * r * m); else ctx.lineTo(cx + Math.cos(ang) * r * m, cy + Math.sin(ang) * r * m);
      }
      ctx.closePath(); ctx.fillStyle = this.col(ck, a * 0.08); ctx.fill(); ctx.strokeStyle = this.col(ck, a * 0.9); ctx.lineWidth = lw; ctx.stroke();
    }
    this.glowCore(cx, cy, r * 0.95, a, now);
  }

  private drawTesseract(cx: number, cy: number, r: number, a: number, isThinking: boolean, now: number) {
    const ctx = this.ctx;
    this.eqRing(cx, cy, r * 1.05, a * 0.62, -this.p2);
    const verts: number[][] = [];
    for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) for (const w of [-1, 1]) verts.push([x, y, z, w]);
    const cxw = Math.cos(this.p1 * 0.72), sxw = Math.sin(this.p1 * 0.72);
    const cyz = Math.cos(this.p2 * 0.58), syz = Math.sin(this.p2 * 0.58);
    const cxz = Math.cos(this.p3 * 0.3), sxz = Math.sin(this.p3 * 0.3);
    const sc = r * (0.98 + this.rms * 0.18 + (isThinking ? 0.06 : 0));
    const px: number[] = [], py: number[] = [], pw: number[] = [];
    for (const [x, y, z, w] of verts) {
      const x1 = x * cxw - w * sxw, w1 = x * sxw + w * cxw;
      const y1 = y * cyz - z * syz, z1 = y * syz + z * cyz;
      const x2 = x1 * cxz - z1 * sxz, z2 = x1 * sxz + z1 * cxz;
      const dw = Math.max(1.2, 3 - w1), dz = Math.max(1.2, 3.6 - z2 * (1.8 / dw));
      const f = (2.1 / dw) * (2.6 / dz);
      px.push(cx + x2 * f * sc * 0.72); py.push(cy + y1 * f * sc * 0.72); pw.push(w1);
    }
    for (let i = 0; i < 16; i++) for (let j = i + 1; j < 16; j++) {
      let diff = 0; for (let k = 0; k < 4; k++) if (Math.abs(verts[i][k] - verts[j][k]) > 0.1) diff++;
      if (diff !== 1) continue;
      const wa = 0.5 * (pw[i] + pw[j]);
      ctx.beginPath(); ctx.moveTo(px[i], py[i]); ctx.lineTo(px[j], py[j]);
      ctx.strokeStyle = this.col(wa > 0.55 ? "core" : wa > 0.25 ? "primary" : "secondary", a * (wa > 0.55 ? 0.92 : wa > 0.25 ? 0.72 : 0.42));
      ctx.lineWidth = wa > 0.25 ? 2 : 1; ctx.stroke();
    }
    for (let i = 0; i < 16; i++) {
      ctx.beginPath(); ctx.arc(px[i], py[i], pw[i] > 0.2 ? 3 : 2, 0, TAU);
      ctx.fillStyle = this.col(pw[i] > 0.25 ? "core" : "primary", a * 0.94); ctx.fill();
    }
    this.glowCore(cx, cy, r * 0.55, a, now);
  }

  private drawSierpinski(cx: number, cy: number, r: number, a: number, now: number) {
    const ctx = this.ctx, nb = this.bands.length, rot = this.p1 * 0.35, rad = r * (1.06 + this.rms * 0.14);
    const p1: [number, number] = [cx + Math.cos(rot - Math.PI / 2) * rad, cy + Math.sin(rot - Math.PI / 2) * rad];
    const p2: [number, number] = [cx + Math.cos(rot - Math.PI / 2 + TAU / 3) * rad, cy + Math.sin(rot - Math.PI / 2 + TAU / 3) * rad];
    const p3: [number, number] = [cx + Math.cos(rot - Math.PI / 2 + (2 * TAU) / 3) * rad, cy + Math.sin(rot - Math.PI / 2 + (2 * TAU) / 3) * rad];
    ctx.beginPath(); ctx.arc(cx, cy, rad, 0, TAU); ctx.strokeStyle = this.col("deep", a * 0.42); ctx.lineWidth = 1; ctx.stroke();
    const sub = (x: [number, number], y: [number, number], z: [number, number], d: number, seed: number) => {
      if (d === 0) {
        const bv = this.bands[seed % nb] || 0;
        const ck: keyof HarmonicPalette = bv > 0.42 ? "core" : seed % 2 === 0 ? "primary" : "secondary";
        ctx.beginPath(); ctx.moveTo(x[0], x[1]); ctx.lineTo(y[0], y[1]); ctx.lineTo(z[0], z[1]); ctx.closePath();
        ctx.fillStyle = this.col(ck, a * (0.08 + bv * 0.22)); ctx.fill();
        ctx.strokeStyle = this.col(ck, a * (0.58 + bv * 0.35)); ctx.stroke();
        return;
      }
      const ab: [number, number] = [(x[0] + y[0]) * 0.5, (x[1] + y[1]) * 0.5];
      const bc: [number, number] = [(y[0] + z[0]) * 0.5, (y[1] + z[1]) * 0.5];
      const ca: [number, number] = [(z[0] + x[0]) * 0.5, (z[1] + x[1]) * 0.5];
      sub(x, ab, ca, d - 1, seed * 3 + 1);
      sub(ab, y, bc, d - 1, seed * 3 + 2);
      sub(ca, bc, z, d - 1, seed * 3 + 3);
    };
    sub(p1, p2, p3, 3, 1);
    this.glowCore(cx, cy, r * 0.58, a, now);
  }

  private drawRoseMaurer(cx: number, cy: number, r: number, a: number, now: number) {
    const ctx = this.ctx, bass = this.meanBand(0, 6), n = 6;
    const dDeg = 71 + Math.sin(this.p1 * 0.25) * 4 + bass * 8;
    const rad = r * (1.02 + this.rms * 0.14), rot = this.p1 * 0.22;
    ctx.beginPath();
    for (let k = 0; k <= 120; k++) {
      const ang = (k * dDeg * Math.PI) / 180, rr = rad * Math.sin(n * ang);
      const x = cx + Math.cos(ang + rot) * rr, y = cy + Math.sin(ang + rot) * rr;
      if (k === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = this.col("secondary", a * 0.52); ctx.lineWidth = 1; ctx.stroke();
    ctx.beginPath();
    for (let s = 0; s <= 180; s++) {
      const ang = (s / 180) * TAU, rr = rad * Math.sin(n * ang);
      const x = cx + Math.cos(ang + rot) * rr, y = cy + Math.sin(ang + rot) * rr;
      if (s === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = this.col("core", a * 0.88); ctx.lineWidth = 2; ctx.stroke();
    this.glowCore(cx, cy, r * 0.6, a, now);
  }

  private drawQuantum(cx: number, cy: number, r: number, a: number, isThinking: boolean, now: number) {
    const ctx = this.ctx, nb = this.bands.length;
    ctx.beginPath(); ctx.arc(cx, cy, r * 1.12, 0, TAU); ctx.strokeStyle = this.col("deep", a * 0.3); ctx.lineWidth = 1; ctx.stroke();
    const orbits: [number, keyof HarmonicPalette, number][] = [[0, "primary", 1], [60, "secondary", -1.35], [120, "core", 1.65]];
    orbits.forEach(([td, ck, sm], i) => {
      const bv = this.bands[(i * 6) % nb] || 0;
      const ar = r * (1.04 + bv * 0.14), br = r * (0.38 + this.rms * 0.08);
      const tilt = (td * Math.PI) / 180 + this.p1 * 0.18, ct = Math.cos(tilt), st = Math.sin(tilt);
      ctx.beginPath();
      for (let s = 0; s <= 72; s++) {
        const th = (s / 72) * TAU, ex = Math.cos(th) * ar, ey = Math.sin(th) * br;
        const x = cx + ex * ct - ey * st, y = cy + ex * st + ey * ct;
        if (s === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = this.col(ck, a * 0.72); ctx.lineWidth = 2; ctx.stroke();
      const eth = now * (isThinking ? 3.6 : 2.1) * sm + i * 2.1;
      const ex = Math.cos(eth) * ar, ey = Math.sin(eth) * br;
      const px = cx + ex * ct - ey * st, py = cy + ex * st + ey * ct;
      ctx.beginPath(); ctx.arc(px, py, 9 + bv * 6, 0, TAU); ctx.fillStyle = this.col("core", a * 0.25); ctx.fill();
      ctx.beginPath(); ctx.arc(px, py, 4.2, 0, TAU); ctx.fillStyle = this.col("core", a * 0.96); ctx.fill();
    });
    this.glowCore(cx, cy, r * 0.78, a, now);
  }

  private drawMobius(cx: number, cy: number, r: number, a: number, now: number) {
    const ctx = this.ctx, nu = 42, nb = this.bands.length, hw0 = 0.36 + this.rms * 0.1;
    const raw: Vec3[] = [];
    for (let i = 0; i < nu; i++) {
      const u = (i / nu) * TAU, hw = hw0 + (this.bands[i % nb] || 0) * 0.09;
      for (const v of [-hw, hw]) {
        raw.push([(1 + v * Math.cos(u * 0.5)) * Math.cos(u), (1 + v * Math.cos(u * 0.5)) * Math.sin(u), v * Math.sin(u * 0.5)]);
      }
    }
    const rot = rot3(raw, this.p1 * 0.58, this.p2 * 0.72, this.p3 * 0.24);
    const sc = r * 0.92;
    ctx.lineWidth = 1;
    for (let i = 0; i < nu; i++) {
      const p0 = rot[i * 2], p1 = rot[i * 2 + 1], za = 0.5 * (p0[2] + p1[2]);
      ctx.beginPath(); ctx.moveTo(cx + p0[0] * sc, cy + p0[1] * sc); ctx.lineTo(cx + p1[0] * sc, cy + p1[1] * sc);
      ctx.strokeStyle = this.col(za > 0 ? "primary" : "deep", a * (za > 0 ? 0.48 : 0.26)); ctx.stroke();
    }
    for (const [side, ck] of [[0, "core"], [1, "secondary"]] as [number, keyof HarmonicPalette][]) {
      ctx.beginPath();
      for (let i = 0; i < nu; i++) {
        const p = rot[i * 2 + side];
        if (i === 0) ctx.moveTo(cx + p[0] * sc, cy + p[1] * sc); else ctx.lineTo(cx + p[0] * sc, cy + p[1] * sc);
      }
      const pEnd = rot[1 - side];
      ctx.lineTo(cx + pEnd[0] * sc, cy + pEnd[1] * sc);
      ctx.strokeStyle = this.col(ck, a * 0.88); ctx.lineWidth = 2; ctx.stroke();
    }
    this.glowCore(cx, cy, r * 0.56, a, now);
  }
}
