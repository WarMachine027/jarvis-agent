/** Orbe flotante translúcido siempre encima (espejo 1:1 de `jarvis/ui/orb.py`). */

import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { apiPost, subscribeEvents } from "./api";

const canvas = document.getElementById("orb-canvas") as HTMLCanvasElement;
const ctx = canvas.getContext("2d")!;
const win = getCurrentWindow();

let state = "listening";
let accent = "#f59e0b";
let phase = 0;

const STATE_COLORS: Record<string, string> = {
  listening: "#22c55e",
  recording: "#0ea5e9",
  thinking: "#a855f7",
  executing: "#f59e0b",
  speaking: "#14b8a6",
  confirming: "#eab308",
  paused: "#71717a",
  error: "#ef4444",
};

function draw() {
  const s = 64, cx = 32, cy = 32;
  ctx.clearRect(0, 0, s, s);
  const ring = STATE_COLORS[state] || accent;
  const active = ["thinking", "executing", "recording", "speaking"].includes(state);
  const extra = active ? Math.sin(phase * 0.25) * 1.8 : 0;
  const ro = 26 + extra;

  ctx.beginPath();
  ctx.arc(cx, cy, ro, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(9,11,16,0.92)";
  ctx.fill();
  ctx.strokeStyle = ring;
  ctx.lineWidth = 3;
  ctx.stroke();

  ctx.beginPath();
  ctx.arc(cx, cy, 18, 0, Math.PI * 2);
  ctx.fillStyle = "#0d131f";
  ctx.fill();
  ctx.strokeStyle = accent;
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.beginPath();
  ctx.arc(cx, cy, 7, 0, Math.PI * 2);
  ctx.fillStyle = ring;
  ctx.fill();
}

let dragMoved = false;
canvas.addEventListener("pointerdown", () => { dragMoved = false; });
canvas.addEventListener("pointermove", (e) => {
  if (e.buttons === 1) { dragMoved = true; win.startDragging().catch(() => {}); }
});
canvas.addEventListener("click", () => {
  if (!dragMoved) apiPost("/api/studio/action", { action: "dictate" }).catch(() => {});
});
canvas.addEventListener("dblclick", () => {
  invoke("show_main_window").catch(() => {});
});

subscribeEvents({
  state: (d) => { state = (d?.state || "listening").toLowerCase(); },
  config_updated: (d) => { accent = d?.config?.theme?.accent || accent; },
});

setInterval(() => { phase++; draw(); }, 100);
draw();
