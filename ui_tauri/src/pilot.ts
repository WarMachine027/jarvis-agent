/** Cápsula HUD flotante click-through para Modo Piloto (espejo 1:1 de `jarvis/ui/pilot_hud.py`). */

import { subscribeEvents } from "./api";

const canvas = document.getElementById("pilot-canvas") as HTMLCanvasElement;
const ctx = canvas.getContext("2d")!;

let statusText = "Listo";
let stepNum = 0;
let accent = "#f59e0b";
let stateKind: "busy" | "done" | "halt" = "busy";
let startTs = Date.now();
let tick = 0;

function draw() {
  const w = 456, h = 48;
  ctx.clearRect(0, 0, w, h);
  const acc = stateKind === "done" ? "#2ee59d" : stateKind === "halt" ? "#ffb02e" : accent;
  const grad = ctx.createLinearGradient(0, 3, 0, h - 3);
  grad.addColorStop(0, "rgba(22,26,34,0.95)");
  grad.addColorStop(1, "rgba(9,11,16,0.95)");

  ctx.beginPath();
  ctx.roundRect(3, 3, w - 6, h - 6, 21);
  ctx.fillStyle = grad;
  ctx.fill();
  ctx.strokeStyle = acc;
  ctx.lineWidth = 1.6;
  ctx.stroke();

  // Retícula giratoria izquierda
  const cx = 26, cy = h / 2, r = 10.5;
  const spin = stateKind === "busy" ? ((tick * 12) % 360) * Math.PI / 180 : 0;
  ctx.strokeStyle = acc;
  ctx.lineWidth = 1.8;
  for (let q = 0; q < 4; q++) {
    const a0 = spin + q * Math.PI / 2 + 0.26;
    ctx.beginPath();
    ctx.arc(cx, cy, r, a0, a0 + 1.05);
    ctx.stroke();
  }
  const core = r * (0.24 + 0.1 * Math.sin(tick * 0.6));
  ctx.beginPath();
  ctx.arc(cx, cy, core, 0, Math.PI * 2);
  ctx.fillStyle = acc;
  ctx.fill();

  ctx.font = "700 11px 'Segoe UI', sans-serif";
  ctx.fillStyle = "#f2f5fa";
  ctx.textBaseline = "middle";
  ctx.fillText("PILOTO", 46, cy);

  ctx.strokeStyle = "#303542";
  ctx.beginPath();
  ctx.moveTo(96, cy - 8);
  ctx.lineTo(96, cy + 8);
  ctx.stroke();

  let x = 106;
  if (stepNum > 0) {
    ctx.font = "700 11px 'Cascadia Mono', Consolas, monospace";
    ctx.fillStyle = acc;
    ctx.fillText(String(stepNum).padStart(2, "0"), x, cy);
    x += 24;
  }

  ctx.font = "500 11px 'Cascadia Mono', Consolas, monospace";
  ctx.fillStyle = "#d2d8e2";
  const maxChars = 32;
  const txt = statusText.length > maxChars ? statusText.slice(0, maxChars - 1) + "…" : statusText;
  ctx.fillText(txt, x, cy);

  // Badge ESC×2 + cronómetro
  const elapsed = ((Date.now() - startTs) / 1000).toFixed(1) + "s";
  ctx.textAlign = "right";
  ctx.fillStyle = "#919aaa";
  ctx.fillText(elapsed, w - 16, cy);
  if (stateKind === "busy") {
    ctx.strokeStyle = "#3c424e";
    ctx.beginPath();
    ctx.roundRect(w - 102, cy - 8, 42, 16, 4);
    ctx.stroke();
    ctx.font = "700 9px Consolas, monospace";
    ctx.fillStyle = "#828a98";
    ctx.fillText("ESC×2", w - 65, cy);
  }
  ctx.textAlign = "left";
}

subscribeEvents({
  state: (d) => {
    const st = (d?.state || "").toLowerCase();
    statusText = d?.detail || st || "Listo";
    if (st === "executing") {
      if (stateKind !== "busy") startTs = Date.now();
      stateKind = "busy";
      stepNum++;
    } else if (st === "listening") {
      stateKind = "done";
      stepNum = 0;
    }
  },
  config_updated: (d) => { accent = d?.config?.theme?.accent || accent; },
});

setInterval(() => { tick++; draw(); }, 80);
draw();
