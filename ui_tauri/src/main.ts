/**
 * Asistente de IA Local · Studio (Tauri v2 + TypeScript + Canvas 2D)
 * Copia visual y funcional 1:1 de `jarvis/ui/chat_window.py`.
 */

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { apiGet, apiPost, logoUrl, subscribeEvents } from "./api";
import { MANDALA_MODES, NeuralMandalaEngine } from "./mandala";
import {
  esc,
  openDoctorModal,
  openHelpModal,
  openModelManagerModal,
  openPhoneLinkModal,
  openSimpleListModal,
  openSkillsGuideModal,
  openSkillViewerModal,
  openUpdaterModal,
  openVoiceManagerModal,
} from "./modals";

const appWin = getCurrentWindow();
const root = document.getElementById("app")!;

let BOOT: any = null;
let CFG: any = null;
let mandala: NeuralMandalaEngine | null = null;
let activeTab = "model";
let chatZoom = 13.5;
let bubblesVisible = true;
let attachments: string[] = [];
let streamingEl: HTMLElement | null = null;
let streamingId = "";
let selectedSkill: any = null;
let consoleLogs: Array<{ ts: string; text: string; level: string }> = [];
let lastAssistantText = "";

function infoTip(text: string): string {
  return `<span class="info-badge" data-tip="${esc(text)}">i</span>`;
}

function applyThemeVars(theme: any) {
  if (!theme) return;
  const s = document.documentElement.style;
  const map: Record<string, string> = {
    accent: "--accent",
    bg_main: "--bg-main",
    bg_surface: "--bg-surface",
    bg_card: "--bg-card",
    state_listening: "--state-listening",
    state_recording: "--state-recording",
    state_thinking: "--state-thinking",
    state_executing: "--state-executing",
    state_speaking: "--state-speaking",
    state_confirming: "--state-confirming",
    state_paused: "--state-paused",
    state_error: "--state-error",
  };
  for (const [k, cssVar] of Object.entries(map)) {
    if (theme[k]) s.setProperty(cssVar, theme[k]);
  }
  mandala?.setAccent(theme.accent || "#f59e0b");
}

function stateColor(st: string): string {
  const th = CFG?.theme || {};
  const m: Record<string, string> = {
    listening: th.state_listening || "#22c55e",
    recording: th.state_recording || "#0ea5e9",
    thinking: th.state_thinking || "#a855f7",
    executing: th.state_executing || "#f59e0b",
    speaking: th.state_speaking || "#14b8a6",
    confirming: th.state_confirming || "#eab308",
    paused: th.state_paused || "#71717a",
    error: th.state_error || "#ef4444",
  };
  return m[st] || th.accent || "#22c55e";
}

function setAgentStatus(st: string, detail = "") {
  const dot = document.getElementById("hdr-state-dot");
  const lbl = document.getElementById("hdr-state-label");
  const col = stateColor(st.toLowerCase());
  if (dot) { dot.style.background = col; dot.style.boxShadow = `0 0 8px ${col}`; }
  if (lbl) lbl.textContent = detail || st;
  mandala?.setAgentState(st);
  const cancelBtn = document.getElementById("btn-cancel") as HTMLButtonElement | null;
  if (cancelBtn) cancelBtn.disabled = !["thinking", "executing", "speaking", "recording"].includes(st.toLowerCase());
}

function pushConsole(text: string, level = "info", ts = new Date().toTimeString().slice(0, 8)) {
  consoleLogs.push({ ts, text, level });
  if (consoleLogs.length > 500) consoleLogs.shift();
  const body = document.getElementById("console-body");
  if (!body) return;
  const line = document.createElement("div");
  line.className = `log-line log-${level}`;
  line.textContent = `[${ts}] ${text}`;
  body.appendChild(line);
  body.scrollTop = body.scrollHeight;
}

function appendBubble(role: "user" | "assistant" | "system", text: string, ts = "", atts: string[] = [], id = ""): HTMLElement {
  const scroll = document.getElementById("chat-scroll")!;
  const div = document.createElement("div");
  div.className = `bubble ${role}`;
  if (id) div.dataset.id = id;
  if (role !== "system") {
    const meta = document.createElement("div");
    meta.className = "bubble-meta";
    const who = role === "user" ? "Tú" : (CFG?.identity?.name || "Jarvis");
    meta.textContent = ts ? `${who} · ${ts}` : who;
    div.appendChild(meta);
  }
  const content = document.createElement("div");
  content.className = "bubble-text";
  content.textContent = text;
  div.appendChild(content);
  if (atts.length) {
    const sub = document.createElement("div");
    sub.className = "bubble-meta";
    sub.style.marginTop = "5px";
    sub.textContent = `📎 ${atts.join(", ")}`;
    div.appendChild(sub);
  }
  scroll.appendChild(div);
  scroll.scrollTop = scroll.scrollHeight;
  if (role === "assistant" && text) lastAssistantText = text;
  return div;
}

function renderAttachments() {
  const bar = document.getElementById("att-bar");
  if (!bar) return;
  bar.innerHTML = "";
  attachments.forEach((p, idx) => {
    const name = p.split(/[\\/]/).pop() || p;
    const chip = document.createElement("span");
    chip.className = "att-chip";
    chip.innerHTML = `📎 ${esc(name)} <button title="Quitar">✕</button>`;
    chip.querySelector("button")!.onclick = () => { attachments.splice(idx, 1); renderAttachments(); };
    bar.appendChild(chip);
  });
}

function updateCapsUI(caps: any) {
  const pill = document.getElementById("caps-pill");
  if (pill && caps) {
    const parts = [
      caps.tools ? "🛠 Tools" : "✕ Sin Tools",
      caps.vision ? "👁 Visión" : "✕ Sin Visión",
      ...(caps.thinking ? ["💭 Think"] : []),
    ];
    pill.textContent = parts.join(" · ");
  }
  const photoBtn = document.getElementById("btn-photo") as HTMLButtonElement | null;
  if (photoBtn && caps) {
    photoBtn.disabled = !caps.vision;
    photoBtn.title = caps.vision ? "Adjuntar imagen/video" : "El modelo actual no soporta visión";
  }
}

function renderShell() {
  const name = CFG?.identity?.name || "Jarvis";
  const isSilent = !!CFG?.ui?.silent_mode;
  const layout = CFG?.ui?.chat_layout || "stacked";
  root.innerHTML = `
    <header class="studio-header">
      <div class="hdr-row-top">
        <div class="hdr-left">
          <img id="hdr-logo" class="hdr-logo" src="/src/logo.png" alt="Logo" />
          <div>
            <div class="hdr-title" id="hdr-title">Asistente de IA Local · ${esc(name)}</div>
            <div class="hdr-state-row">
              <span class="state-dot" id="hdr-state-dot"></span>
              <span id="hdr-state-label">Listo</span>
            </div>
          </div>
        </div>
        <div class="hdr-right">
          <button class="btn sm" id="btn-update">⟳ Actualizar</button>
          <button class="btn sm ${isSilent ? "btn-soft" : ""}" id="btn-silent">${isSilent ? "🔇 Silencio" : "🔔 Audio"}</button>
          <button class="btn sm" id="btn-recipes">📋 Recetas</button>
          <button class="btn sm btn-soft" id="btn-help">❓ Ayuda</button>
          <button class="btn sm btn-soft" id="btn-vram-top">⏻ VRAM</button>
          <button class="btn sm" id="btn-refresh" title="Refrescar todo">↻</button>
          <button class="btn sm" id="btn-new">＋ Nuevo</button>
          <button class="btn sm" id="btn-console-tog">▸ Consola</button>
          <button class="btn sm btn-danger" id="btn-restart">Reiniciar</button>
          <button class="btn sm" id="btn-panel-tog">◧ Panel</button>
          <div class="win-controls">
            <button class="win-btn" id="win-min" title="Minimizar">—</button>
            <button class="win-btn" id="win-max" title="Maximizar">□</button>
            <button class="win-btn close" id="win-close" title="Cerrar">✕</button>
          </div>
        </div>
      </div>
      <div class="hdr-row-pills">
        <span class="pill accent" id="model-pill">⬡ ${esc(CFG?.llm?.model || "")}</span>
        <span class="pill info" id="caps-pill">🛠 Tools · 👁 Visión</span>
        <span class="pill" id="vram-pill">VRAM: …</span>
        <span class="pill ok" id="ollama-pill">● Ollama</span>
      </div>
    </header>

    <div class="studio-body">
      <div class="left-pane" id="left-pane">
        <div class="chat-area-wrap">
          <canvas id="mandala-canvas"></canvas>
          <div class="chat-scroll layout-${esc(layout)}" id="chat-scroll"></div>
        </div>
        <div class="chat-tools">
          <div class="chat-tools-left">
            <label class="toggle-row">
              <input type="checkbox" id="chk-speak" ${CFG?.ui?.chat_speak_replies ? "checked" : ""} />
              <span class="toggle-switch"></span>Leer respuestas en voz alta
            </label>
            <label class="toggle-row">
              <input type="checkbox" id="chk-show-think" ${CFG?.ui?.chat_show_thinking ? "checked" : ""} />
              <span class="toggle-switch"></span>Mostrar pensamiento
            </label>
          </div>
          <div class="chat-tools-right">
            <button class="btn sm btn-soft" id="btn-vis-chat">${bubblesVisible ? "👁 Ocultar chat" : "✦ Mostrar chat"}</button>
            <button class="btn sm" id="btn-zoom-out">A-</button>
            <button class="btn sm" id="btn-zoom-in">A+</button>
            <button class="btn sm" id="btn-scroll-bot">▼</button>
            <button class="btn sm" id="btn-stop-tts">Detener voz</button>
            <button class="btn sm" id="btn-copy-last">Copiar último</button>
          </div>
        </div>
        <div class="attachments-bar" id="att-bar"></div>
        <div class="composer-card">
          <textarea class="composer-input" id="composer-input" placeholder="Escribe un mensaje… (Enter envía, Shift+Enter nueva línea, Ctrl+V pega fotos)"></textarea>
          <div class="composer-actions">
            <div class="composer-row">
              <button class="btn btn-primary" id="btn-send">Enviar ↵</button>
              <button class="btn btn-danger" id="btn-cancel" disabled>■ Cancelar</button>
            </div>
            <div class="composer-row">
              <button class="btn sm" id="btn-photo">🖼 Foto</button>
              <button class="btn sm" id="btn-attach">📎 Archivo</button>
              <button class="btn sm" id="btn-mic">🎤 Dictar</button>
            </div>
          </div>
        </div>
        <div class="v-splitter" id="v-splitter"></div>
        <div class="console-card" id="console-card">
          <div class="console-hdr">
            <span>CONSOLA · HERRAMIENTAS, PENSAMIENTO Y EVENTOS</span>
            <button class="btn sm" id="btn-clear-con">Limpiar</button>
          </div>
          <div class="console-body" id="console-body"></div>
        </div>
      </div>

      <div class="h-splitter" id="h-splitter"></div>

      <aside class="side-panel" id="side-panel">
        <nav class="tabs-bar">
          <button class="tab-btn" data-tab="model">Modelo</button>
          <button class="tab-btn" data-tab="voice">Voz</button>
          <button class="tab-btn" data-tab="skills">Skills</button>
          <button class="tab-btn" data-tab="theme">Tema</button>
          <button class="tab-btn" data-tab="sys">Sistema</button>
        </nav>
        <div class="tab-content" id="tab-content"></div>
      </aside>
    </div>

    <footer class="studio-footer">
      <span>100% Local • Ctrl+V pega fotos/archivos • Arrastrar y soltar activo • Táctil activo • Enter envía</span>
      <span id="footer-right">Skills: ${BOOT?.skills_count ?? 0} • Herramientas: ${(BOOT?.tools || []).length}</span>
    </footer>
    <div class="drop-overlay" id="drop-overlay">Soltar archivo(s) para adjuntar</div>
  `;

  // Initialize Mandala Engine
  const mc = document.getElementById("mandala-canvas") as HTMLCanvasElement;
  mandala = new NeuralMandalaEngine(
    mc,
    CFG?.ui?.mandala_mode || "jarvis_ultron",
    CFG?.theme?.accent || "#f59e0b",
    Number(CFG?.ui?.mandala_intensity ?? 0.6)
  );
  mandala.setSmooth(CFG?.ui?.smooth_animations !== false);
  mandala.setShowcase(!bubblesVisible);
  mandala.start();

  // Dynamic logo from backend
  logoUrl(String(Date.now())).then((u) => {
    const img = document.getElementById("hdr-logo") as HTMLImageElement | null;
    if (img) img.src = u;
  }).catch(() => {});

  // Replay chat history
  for (const m of (BOOT?.chat_history || [])) {
    appendBubble(m.role, m.text, m.ts || "", m.attachments || [], m.id || "");
  }
  if (!(BOOT?.chat_history || []).length) {
    appendBubble("system", `Asistente de IA Local (${name}) listo · Interfaz nativa Tauri v2 (100% local, 0% telemetría).`);
  }

  // Wire window controls
  document.getElementById("win-min")!.onclick = () => appWin.minimize();
  document.getElementById("win-max")!.onclick = () => appWin.toggleMaximize();
  document.getElementById("win-close")!.onclick = () => appWin.close();

  // Wire header buttons
  document.getElementById("btn-update")!.onclick = () => openUpdaterModal(BOOT?.version || "?");
  document.getElementById("btn-silent")!.onclick = async () => {
    const next = !CFG.ui.silent_mode;
    const r = await apiPost("/api/studio/config", { ui: { silent_mode: next } });
    CFG = r.config;
    const b = document.getElementById("btn-silent")!;
    b.textContent = next ? "🔇 Silencio" : "🔔 Audio";
    b.classList.toggle("btn-soft", next);
  };
  document.getElementById("btn-recipes")!.onclick = () => openSimpleListModal("Recetas Locales", "recipes_list");
  document.getElementById("btn-help")!.onclick = () => openHelpModal(BOOT, (k) => {
    if (k.startsWith("tab_")) switchTab(k.slice(4));
    else if (k === "open_updater") openUpdaterModal(BOOT?.version || "?");
  });
  document.getElementById("btn-vram-top")!.onclick = () => apiPost("/api/studio/action", { action: "release_vram" });
  document.getElementById("btn-refresh")!.onclick = () => refreshAll();
  document.getElementById("btn-new")!.onclick = async () => {
    await apiPost("/api/studio/action", { action: "clear_chat" });
    document.getElementById("chat-scroll")!.innerHTML = "";
    appendBubble("system", "Conversación reiniciada.");
  };
  document.getElementById("btn-console-tog")!.onclick = () => {
    document.getElementById("console-card")!.classList.toggle("collapsed");
  };
  document.getElementById("btn-restart")!.onclick = () => apiPost("/api/studio/action", { action: "restart_app" });
  document.getElementById("btn-panel-tog")!.onclick = () => {
    document.getElementById("side-panel")!.classList.toggle("collapsed");
    document.getElementById("h-splitter")!.style.display =
      document.getElementById("side-panel")!.classList.contains("collapsed") ? "none" : "";
  };

  // Wire chat tools
  document.getElementById("chk-speak")!.addEventListener("change", (e) => {
    apiPost("/api/studio/config", { ui: { chat_speak_replies: (e.target as HTMLInputElement).checked } });
  });
  document.getElementById("chk-show-think")!.addEventListener("change", (e) => {
    apiPost("/api/studio/config", { ui: { chat_show_thinking: (e.target as HTMLInputElement).checked } });
  });
  document.getElementById("btn-vis-chat")!.onclick = () => {
    bubblesVisible = !bubblesVisible;
    document.getElementById("chat-scroll")!.classList.toggle("hidden-showcase", !bubblesVisible);
    mandala?.setShowcase(!bubblesVisible);
    document.getElementById("btn-vis-chat")!.textContent = bubblesVisible ? "👁 Ocultar chat" : "✦ Mostrar chat";
  };
  document.getElementById("btn-zoom-in")!.onclick = () => {
    chatZoom = Math.min(20, chatZoom + 1);
    document.documentElement.style.setProperty("--chat-font-size", `${chatZoom}px`);
  };
  document.getElementById("btn-zoom-out")!.onclick = () => {
    chatZoom = Math.max(10, chatZoom - 1);
    document.documentElement.style.setProperty("--chat-font-size", `${chatZoom}px`);
  };
  document.getElementById("btn-scroll-bot")!.onclick = () => {
    const s = document.getElementById("chat-scroll")!;
    s.scrollTop = s.scrollHeight;
  };
  document.getElementById("btn-stop-tts")!.onclick = () => apiPost("/api/studio/action", { action: "stop_tts" });
  document.getElementById("btn-copy-last")!.onclick = () => {
    if (lastAssistantText) navigator.clipboard?.writeText(lastAssistantText);
    pushConsole("Última respuesta copiada al portapapeles.", "ok");
  };
  document.getElementById("btn-clear-con")!.onclick = () => {
    consoleLogs = [];
    document.getElementById("console-body")!.innerHTML = "";
  };

  // Wire composer
  const inp = document.getElementById("composer-input") as HTMLTextAreaElement;
  const doSend = async () => {
    const txt = inp.value.trim();
    if (!txt && !attachments.length) return;
    inp.value = "";
    const sendAtts = [...attachments];
    attachments = [];
    renderAttachments();
    const r = await apiPost("/api/studio/chat", { text: txt, attachments: sendAtts });
    if (!r.ok && r.error) pushConsole(r.error, "warn");
  };
  document.getElementById("btn-send")!.onclick = doSend;
  document.getElementById("btn-cancel")!.onclick = () => apiPost("/api/studio/cancel");
  document.getElementById("btn-mic")!.onclick = () => apiPost("/api/studio/action", { action: "dictate" });
  document.getElementById("btn-photo")!.onclick = async () => {
    const sel = await openDialog({ multiple: true, filters: [{ name: "Imágenes/Videos", extensions: ["png", "jpg", "jpeg", "webp", "bmp", "mp4", "webm"] }] });
    if (sel) { attachments.push(...(Array.isArray(sel) ? sel : [sel])); renderAttachments(); }
  };
  document.getElementById("btn-attach")!.onclick = async () => {
    const sel = await openDialog({ multiple: true });
    if (sel) { attachments.push(...(Array.isArray(sel) ? sel : [sel])); renderAttachments(); }
  };
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); doSend(); }
  });
  // Ctrl+V clipboard image paste
  inp.addEventListener("paste", async (e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (const it of items) {
      if (it.type.startsWith("image/")) {
        e.preventDefault();
        const file = it.getAsFile();
        if (!file) continue;
        const reader = new FileReader();
        reader.onload = async () => {
          const r = await apiPost("/api/studio/upload_attachment", { data_url: String(reader.result), filename: file.name || "clipboard.png" });
          if (r.ok && r.path) { attachments.push(r.path); renderAttachments(); pushConsole("Imagen pegada desde el portapapeles ✓", "ok"); }
        };
        reader.readAsDataURL(file);
      }
    }
  });

  // Drag & Drop overlay
  const ov = document.getElementById("drop-overlay")!;
  document.addEventListener("dragover", (e) => { e.preventDefault(); ov.classList.add("active"); });
  document.addEventListener("dragleave", (e) => { if (e.target === ov) ov.classList.remove("active"); });
  document.addEventListener("drop", async (e) => {
    e.preventDefault(); ov.classList.remove("active");
    const files = Array.from(e.dataTransfer?.files || []);
    for (const f of files) {
      const anyPath = (f as any).path;
      if (anyPath) { attachments.push(anyPath); continue; }
      const reader = new FileReader();
      reader.onload = async () => {
        const r = await apiPost("/api/studio/upload_attachment", { data_url: String(reader.result), filename: f.name });
        if (r.ok && r.path) { attachments.push(r.path); renderAttachments(); }
      };
      reader.readAsDataURL(f);
    }
    renderAttachments();
  });

  // Splitters (horizontal panel & vertical console)
  setupSplitters();

  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab((btn as HTMLElement).dataset.tab || "model"));
  });
  switchTab(activeTab);
  updateCapsUI(BOOT?.capabilities);
}

function setupSplitters() {
  const hs = document.getElementById("h-splitter")!;
  const panel = document.getElementById("side-panel")!;
  hs.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    const startX = e.clientX, startW = panel.getBoundingClientRect().width;
    const onMove = (ev: PointerEvent) => {
      const nw = Math.max(320, Math.min(620, startW + (startX - ev.clientX)));
      panel.style.width = `${nw}px`;
    };
    const onUp = () => { window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp); };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });

  const vs = document.getElementById("v-splitter")!;
  const con = document.getElementById("console-card")!;
  vs.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    const startY = e.clientY, startH = con.getBoundingClientRect().height;
    const onMove = (ev: PointerEvent) => {
      const nh = Math.max(82, Math.min(400, startH + (startY - ev.clientY)));
      con.style.height = `${nh}px`;
    };
    const onUp = () => { window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp); };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });
}

function switchTab(tab: string) {
  activeTab = tab;
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", (b as HTMLElement).dataset.tab === tab));
  const c = document.getElementById("tab-content")!;
  if (tab === "model") renderModelTab(c);
  else if (tab === "voice") renderVoiceTab(c);
  else if (tab === "skills") renderSkillsTab(c);
  else if (tab === "theme") renderThemeTab(c);
  else if (tab === "sys") renderSystemTab(c);
}

function bindSlider(el: HTMLElement, id: string, fmt: (v: number) => string) {
  const inp = el.querySelector(`#${id}`) as HTMLInputElement;
  const val = el.querySelector(`#${id}-val`) as HTMLElement;
  if (!inp || !val) return;
  const sync = () => { val.textContent = fmt(Number(inp.value)); };
  inp.addEventListener("input", sync);
  sync();
}

function renderModelTab(c: HTMLElement) {
  const llm = CFG.llm, eng = CFG.engine, caps = BOOT.capabilities || {};
  const models = (BOOT.installed_models || []).map((m: any) => m.name);
  if (!models.includes(llm.model)) models.unshift(llm.model);
  c.innerHTML = `
    <div class="card">
      <div class="card-title">Modelo activo (Ollama) ${infoTip("Modelo local 100% offline que ejecuta razonamiento, visión y herramientas.")}</div>
      <div class="row">
        <select class="select grow" id="m-sel">${models.map((m: string) => `<option value="${esc(m)}" ${m === llm.model ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>
        <button class="btn sm" id="m-ref">↻</button>
      </div>
      <div style="font-size:11px;color:var(--blue-info);font-weight:700">Capacidades: ${caps.tools ? "✓ Tools" : "✕ Tools"} · ${caps.vision ? "✓ Visión" : "✕ Visión"} · ${caps.thinking ? "✓ Think" : "✕ Think"}</div>
      <div class="row">
        <button class="btn btn-soft grow" id="m-mgr">＋ Añadir / Cambiar modelo…</button>
        <button class="btn" id="m-vram-btn">VRAM</button>
      </div>
    </div>

    <div class="card">
      <div class="card-title">Motor de inferencia (Multi-Backend) ${infoTip("local = Ollama. hybrid = OpenAI-compatible con fallback local.")}</div>
      <div class="grid-2">
        <span class="field-label">Modo:</span>
        <select class="select" id="e-mode">
          ${["local", "hybrid", "openai_compat"].map(v => `<option value="${v}" ${eng.mode === v ? "selected" : ""}>${v}</option>`).join("")}
        </select>
        <span class="field-label">URL OAI:</span><input class="input mono" id="e-url" value="${esc(eng.openai_base_url || "")}" />
        <span class="field-label">Modelo:</span><input class="input mono" id="e-mod" value="${esc(eng.openai_model || "")}" />
        <span class="field-label">Var. clave:</span><input class="input mono" id="e-key" value="${esc(eng.openai_api_key_env || "")}" />
      </div>
      <label class="toggle-row"><input type="checkbox" id="e-fb" ${eng.fallback_to_local ? "checked" : ""} /><span class="toggle-switch"></span>Fallback automático a Ollama local</label>
      <label class="toggle-row"><input type="checkbox" id="e-sr" ${eng.smart_routing ? "checked" : ""} /><span class="toggle-switch"></span>Smart Router local (rápido / pesado / visión)</label>
      <div class="grid-2">
        <span class="field-label">Rápido:</span><input class="input mono" id="e-fast" value="${esc(eng.fast_model || "")}" />
        <span class="field-label">Pesado:</span><input class="input mono" id="e-heavy" value="${esc(eng.heavy_model || "")}" />
        <span class="field-label">Visión:</span><input class="input mono" id="e-vis" value="${esc(eng.vision_model || "")}" />
      </div>
    </div>

    <div class="card">
      <div class="card-title">Parámetros de inferencia ${infoTip("Controlan creatividad, contexto, pasos máximos y gestión de VRAM.")}</div>
      <div class="field-label">Temperatura ${infoTip("0.0–0.2 preciso para herramientas. 0.7+ creativo.")}</div>
      <div class="slider-wrap">
        <input type="range" id="m-temp" min="0" max="1.5" step="0.05" value="${llm.temperature}" />
        <span class="slider-val" id="m-temp-val">${Number(llm.temperature).toFixed(2)}</span>
      </div>
      <div class="grid-2">
        <span class="field-label">Contexto (num_ctx):</span><input class="input mono" id="m-ctx" value="${llm.num_ctx}" />
        <span class="field-label">Máx. tokens (predict):</span><input class="input mono" id="m-pred" value="${llm.num_predict}" />
        <span class="field-label">Máx. pasos agente:</span><input class="input mono" id="m-steps" value="${llm.max_agent_steps}" ${caps.tools ? "" : "disabled"} />
        <span class="field-label">Keep alive:</span><input class="input mono" id="m-ka" value="${esc(String(llm.keep_alive))}" />
        <span class="field-label">URL Ollama:</span><input class="input mono" id="m-url" value="${esc(llm.base_url)}" />
      </div>
      <label class="toggle-row ${caps.thinking ? "" : "disabled"}"><input type="checkbox" id="m-think" ${llm.think ? "checked" : ""} ${caps.thinking ? "" : "disabled"} /><span class="toggle-switch"></span>Razonamiento breve (think)</label>
      <label class="toggle-row"><input type="checkbox" id="m-warm" ${llm.warmup_on_start ? "checked" : ""} /><span class="toggle-switch"></span>Precalentar al iniciar Windows</label>
    </div>

    <button class="btn btn-primary full" id="m-save">Aplicar y guardar config.yaml</button>
    <div class="row">
      <button class="btn grow" id="m-do-warm">Precalentar VRAM</button>
      <button class="btn btn-soft grow" id="m-do-rel">⏻ Cerrar VRAM</button>
    </div>
    <button class="btn full" id="m-test">Probar conexión con Ollama</button>
  `;
  bindSlider(c, "m-temp", (v) => v.toFixed(2));
  c.querySelector("#m-ref")!.addEventListener("click", async () => {
    const r = await apiPost("/api/studio/action", { action: "refresh_models" });
    BOOT.installed_models = r.models || []; BOOT.capabilities = r.capabilities; updateCapsUI(r.capabilities); renderModelTab(c);
  });
  c.querySelector("#m-mgr")!.addEventListener("click", () => openModelManagerModal(BOOT, async (tag) => {
    const r = await apiPost("/api/studio/config", { llm: { model: tag } });
    CFG = r.config; BOOT.capabilities = r.capabilities; updateCapsUI(r.capabilities);
    document.getElementById("model-pill")!.textContent = `⬡ ${tag}`;
    renderModelTab(c);
  }));
  c.querySelector("#m-vram-btn")!.addEventListener("click", () => apiPost("/api/studio/action", { action: "release_vram" }));
  c.querySelector("#m-do-warm")!.addEventListener("click", () => apiPost("/api/studio/action", { action: "warmup_vram" }));
  c.querySelector("#m-do-rel")!.addEventListener("click", () => apiPost("/api/studio/action", { action: "release_vram" }));
  c.querySelector("#m-test")!.addEventListener("click", async () => {
    const r = await apiPost("/api/studio/action", { action: "test_ollama" });
    pushConsole(r.ok ? `Ollama conectado ✓ (${(r.models || []).length} modelos)` : `Ollama error: ${r.error}`, r.ok ? "ok" : "err");
  });
  c.querySelector("#m-save")!.addEventListener("click", async () => {
    const val = (id: string) => (c.querySelector(`#${id}`) as HTMLInputElement).value.trim();
    const chk = (id: string) => (c.querySelector(`#${id}`) as HTMLInputElement).checked;
    const r = await apiPost("/api/studio/config", {
      llm: {
        model: val("m-sel"), temperature: Number(val("m-temp")), num_ctx: Number(val("m-ctx")),
        num_predict: Number(val("m-pred")), max_agent_steps: Number(val("m-steps")),
        keep_alive: val("m-ka"), base_url: val("m-url"), think: chk("m-think"), warmup_on_start: chk("m-warm"),
      },
      engine: {
        mode: val("e-mode"), openai_base_url: val("e-url"), openai_model: val("e-mod"),
        openai_api_key_env: val("e-key"), fallback_to_local: chk("e-fb"), smart_routing: chk("e-sr"),
        fast_model: val("e-fast"), heavy_model: val("e-heavy"), vision_model: val("e-vis"),
      },
    });
    CFG = r.config; BOOT.capabilities = r.capabilities; updateCapsUI(r.capabilities);
    document.getElementById("model-pill")!.textContent = `⬡ ${CFG.llm.model}`;
  });
}

function renderVoiceTab(c: HTMLElement) {
  const tts = CFG.voice.tts, ww = CFG.voice.wake_word, sp = CFG.voice.speaker_id;
  const eng = tts.engine || "rvc";
  const voiceOpts: string[] = (BOOT.voices?.[eng] || BOOT.voices?.kokoro || []);
  const curVoice = eng === "rvc" ? tts.rvc_voice : eng === "piper" ? tts.voice_model : eng === "edge" ? tts.edge_voice : eng === "sapi" ? tts.sapi_voice : tts.kokoro_voice;
  c.innerHTML = `
    <div class="card">
      <div class="card-title">Identidad y palabra de activación ${infoTip("Personaliza el nombre del asistente y las wake words 24/7.")}</div>
      <span class="field-label">Nombre del asistente:</span>
      <input class="input" id="v-name" value="${esc(CFG.identity.name || "Jarvis")}" />
      <span class="field-label">Wake words (separadas por coma):</span>
      <input class="input mono" id="v-ww" value="${esc((ww.keywords || []).join(", "))}" />
      <button class="btn btn-soft full" id="v-id-save">Aplicar nombre y wake words</button>
    </div>

    <div class="card">
      <div class="card-title">Personajes icónicos · Español Latino (RVC v2 · 1 clic)</div>
      <select class="select" id="v-char">
        ${(BOOT.characters || []).map((p: any) => `<option value="${esc(p.key)}" ${p.key === tts.rvc_voice ? "selected" : ""}>${esc(p.display_name)}</option>`).join("")}
      </select>
      <label class="toggle-row"><input type="checkbox" id="v-char-sync" checked /><span class="toggle-switch"></span>Cambiar también nombre y wake words</label>
      <div class="row">
        <button class="btn btn-primary grow" id="v-char-act">⚡ Activar personaje</button>
        <button class="btn btn-soft" id="v-char-test">▶ Probar</button>
      </div>
    </div>

    <div class="card">
      <div class="card-title">Motor de voz (TTS — 8 motores)</div>
      <select class="select" id="v-eng">
        ${["rvc", "kokoro", "piper", "edge", "sapi", "elevenlabs", "openai_tts", "clone"].map(e => `<option value="${e}" ${eng === e ? "selected" : ""}>${e}</option>`).join("")}
      </select>
      <span class="field-label">Voz seleccionada:</span>
      <select class="select" id="v-key">
        ${(voiceOpts.length ? voiceOpts : [curVoice]).map((v: string) => `<option value="${esc(v)}" ${v === curVoice ? "selected" : ""}>${esc(v)}</option>`).join("")}
      </select>
      <span class="field-label">Velocidad:</span>
      <div class="slider-wrap">
        <input type="range" id="v-spd" min="0.7" max="1.5" step="0.02" value="${tts.kokoro_speed}" />
        <span class="slider-val" id="v-spd-val">${Number(tts.kokoro_speed).toFixed(2)}x</span>
      </div>
      <span class="field-label">Volumen:</span>
      <div class="slider-wrap">
        <input type="range" id="v-vol" min="0.1" max="1.5" step="0.05" value="${tts.volume}" />
        <span class="slider-val" id="v-vol-val">${Number(tts.volume).toFixed(2)}</span>
      </div>
      <label class="toggle-row"><input type="checkbox" id="v-fx" ${tts.character_fx ? "checked" : ""} /><span class="toggle-switch"></span>Masterización sci-fi sutil del personaje</label>
      <label class="toggle-row"><input type="checkbox" id="v-follow" ${ww.continuous_followup ? "checked" : ""} /><span class="toggle-switch"></span>Conversación continua en repreguntas</label>
      <button class="btn btn-soft full" id="v-mgr">＋ Instalar / Actualizar voces en 1 clic…</button>
    </div>

    <div class="card">
      <div class="card-title">Verificación de voz (Voice ID · opcional)</div>
      <label class="toggle-row"><input type="checkbox" id="v-sp-en" ${sp.enabled ? "checked" : ""} /><span class="toggle-switch"></span>Responder solo a mi voz registrada</label>
      <div class="slider-wrap">
        <input type="range" id="v-sp-thr" min="0.55" max="0.95" step="0.02" value="${sp.threshold}" />
        <span class="slider-val" id="v-sp-thr-val">${Number(sp.threshold).toFixed(2)}</span>
      </div>
      <div style="font-size:11px;color:${BOOT.voiceprint_ready ? "var(--green)" : "var(--fg-muted)"}">Huella vocal: ${BOOT.voiceprint_ready ? "registrada ✓" : "sin registrar"}</div>
      <button class="btn sm" id="v-sp-clr">Borrar huella</button>
    </div>

    <div class="row">
      <button class="btn btn-primary grow" id="v-save">Aplicar y guardar voz</button>
      <button class="btn btn-soft" id="v-test">▶ Probar voz</button>
    </div>
  `;
  bindSlider(c, "v-spd", (v) => `${v.toFixed(2)}x`);
  bindSlider(c, "v-vol", (v) => v.toFixed(2));
  bindSlider(c, "v-sp-thr", (v) => v.toFixed(2));

  c.querySelector("#v-id-save")!.addEventListener("click", async () => {
    const name = (c.querySelector("#v-name") as HTMLInputElement).value.trim() || "Jarvis";
    const kws = (c.querySelector("#v-ww") as HTMLInputElement).value.split(",").map(s => s.trim()).filter(Boolean);
    const r = await apiPost("/api/studio/config", { identity: { name }, voice: { wake_word: { ...ww, keywords: kws } } });
    CFG = r.config;
    document.getElementById("hdr-title")!.textContent = `Asistente de IA Local · ${name}`;
  });
  c.querySelector("#v-char-act")!.addEventListener("click", async () => {
    const key = (c.querySelector("#v-char") as HTMLSelectElement).value;
    const sync_id = (c.querySelector("#v-char-sync") as HTMLInputElement).checked;
    const r = await apiPost("/api/studio/action", { action: "activate_character", params: { key, sync_id } });
    if (r.ok) { CFG = r.config; document.getElementById("hdr-title")!.textContent = `Asistente de IA Local · ${CFG.identity.name}`; renderVoiceTab(c); }
  });
  c.querySelector("#v-char-test")!.addEventListener("click", () => {
    const key = (c.querySelector("#v-char") as HTMLSelectElement).value;
    const p = (BOOT.characters || []).find((x: any) => x.key === key);
    apiPost("/api/studio/action", { action: "test_voice", params: { text: p?.sample_quote || "" } });
  });
  c.querySelector("#v-mgr")!.addEventListener("click", () => openVoiceManagerModal(BOOT, (cat) => { BOOT.voice_catalog = cat; }));
  c.querySelector("#v-sp-clr")!.addEventListener("click", async () => {
    await apiPost("/api/studio/action", { action: "clear_voice_id" });
    BOOT.voiceprint_ready = false; renderVoiceTab(c);
  });
  c.querySelector("#v-test")!.addEventListener("click", () => apiPost("/api/studio/action", { action: "test_voice" }));
  c.querySelector("#v-save")!.addEventListener("click", async () => {
    const e = (c.querySelector("#v-eng") as HTMLSelectElement).value;
    const k = (c.querySelector("#v-key") as HTMLSelectElement).value;
    const nextTts: any = {
      ...tts,
      engine: e,
      kokoro_speed: Number((c.querySelector("#v-spd") as HTMLInputElement).value),
      volume: Number((c.querySelector("#v-vol") as HTMLInputElement).value),
      character_fx: (c.querySelector("#v-fx") as HTMLInputElement).checked,
    };
    if (e === "rvc") nextTts.rvc_voice = k;
    else if (e === "piper") nextTts.voice_model = k;
    else if (e === "edge") nextTts.edge_voice = k;
    else if (e === "sapi") nextTts.sapi_voice = k;
    else nextTts.kokoro_voice = k;
    const r = await apiPost("/api/studio/config", {
      voice: {
        tts: nextTts,
        wake_word: { ...ww, continuous_followup: (c.querySelector("#v-follow") as HTMLInputElement).checked },
        speaker_id: {
          enabled: (c.querySelector("#v-sp-en") as HTMLInputElement).checked,
          threshold: Number((c.querySelector("#v-sp-thr") as HTMLInputElement).value),
        },
      },
    });
    CFG = r.config;
  });
}

function renderSkillsTab(c: HTMLElement) {
  const skills = BOOT.skills || [];
  const gems = BOOT.gems || [];
  c.innerHTML = `
    <div class="card">
      <div class="card-title">Gem activo</div>
      <select class="select" id="sk-gem">
        <option value="">(Ninguno — General)</option>
        ${gems.map((g: any) => `<option value="${esc(g.name)}">${esc(g.name)}</option>`).join("")}
      </select>
    </div>
    <div class="card">
      <div class="card-title">Extensiones: Skills & MCP</div>
      <div style="font-size:11.5px;color:var(--fg-secondary)">${(BOOT.mcp_servers || []).length} servidor(es) MCP • ${skills.length} skills</div>
      <button class="btn btn-soft full" id="sk-guide">? Cómo añadir Skills y MCP…</button>
      <button class="btn full" id="sk-recipes">📋 Recetas y Agentes Locales…</button>
      <button class="btn btn-primary full" id="sk-routines">⚡ Gestionar Rutinas por Voz…</button>
    </div>
    <div class="card">
      <div class="card-title">Skills (${skills.length})</div>
      <input class="input" id="sk-search" placeholder="Filtrar skill…" />
      <div class="skills-list" id="sk-list"></div>
      <div class="row">
        <button class="btn btn-primary grow" id="sk-tog">Activar / Desactivar</button>
        <button class="btn" id="sk-view">Ver SKILL.md</button>
      </div>
    </div>
  `;
  const listEl = c.querySelector("#sk-list")!;
  const drawSkills = (q = "") => {
    listEl.innerHTML = "";
    for (const s of skills) {
      if (q && !`${s.name} ${s.description}`.toLowerCase().includes(q)) continue;
      const d = document.createElement("div");
      d.className = `skill-item ${selectedSkill?.name === s.name ? "selected" : ""}`;
      d.innerHTML = `<span>${s.active ? "●" : "○"} ${esc(s.name)}</span><span class="badge ${s.active ? "ok" : ""}">${s.active ? "ON" : "OFF"}</span>`;
      d.onclick = () => { selectedSkill = s; drawSkills(q); };
      d.ondblclick = () => openSkillViewerModal(s.name, s.path);
      listEl.appendChild(d);
    }
  };
  drawSkills();
  c.querySelector("#sk-search")!.addEventListener("input", (e) => drawSkills((e.target as HTMLInputElement).value.toLowerCase()));
  c.querySelector("#sk-guide")!.addEventListener("click", () => openSkillsGuideModal());
  c.querySelector("#sk-recipes")!.addEventListener("click", () => openSimpleListModal("Recetas Locales", "recipes_list"));
  c.querySelector("#sk-routines")!.addEventListener("click", () => openSimpleListModal("Rutinas por Voz", "routines_list"));
  c.querySelector("#sk-view")!.addEventListener("click", () => { if (selectedSkill) openSkillViewerModal(selectedSkill.name, selectedSkill.path); });
  c.querySelector("#sk-tog")!.addEventListener("click", async () => {
    if (!selectedSkill) return;
    const r = await apiPost("/api/studio/action", { action: "toggle_skill", params: { name: selectedSkill.name } });
    if (r.skills) { BOOT.skills = r.skills; renderSkillsTab(c); }
  });
}

function renderThemeTab(c: HTMLElement) {
  const th = CFG.theme, ui = CFG.ui;
  const presets = BOOT.theme_presets || {};
  const colorFields: Array<[string, string]> = [
    ["accent", "Acento principal"], ["bg_main", "Fondo principal"], ["bg_surface", "Paneles / Chat"], ["bg_card", "Tarjetas / Cabecera"],
  ];
  const stateFields: Array<[string, string]> = [
    ["state_listening", "Escuchando / Listo"], ["state_recording", "Grabando voz"], ["state_thinking", "Pensando"],
    ["state_executing", "Ejecutando"], ["state_speaking", "Hablando (TTS)"], ["state_confirming", "Confirmación"],
    ["state_paused", "Pausado"], ["state_error", "Error"],
  ];
  const colorGrid = (items: Array<[string, string]>) => items.map(([k, l]) => `
    <span class="field-label">${esc(l)}</span>
    <div class="color-row">
      <input type="color" class="color-swatch" data-ck="${k}" value="${esc(th[k] || "#f59e0b")}" />
      <input class="input mono" data-ct="${k}" value="${esc(th[k] || "#f59e0b")}" style="width:92px" />
    </div>`).join("");

  c.innerHTML = `
    <div class="card">
      <div class="card-title">Fondo Neural y Logo Dinámico (18 Modelos)</div>
      <select class="select" id="th-mandala">
        ${Object.entries(MANDALA_MODES).map(([k, l]) => `<option value="${k}" ${ui.mandala_mode === k ? "selected" : ""}>${esc(l)}</option>`).join("")}
      </select>
      <span class="field-label">Intensidad / Brillo del Fondo:</span>
      <div class="slider-wrap">
        <input type="range" id="th-int" min="0.15" max="1" step="0.05" value="${ui.mandala_intensity ?? 0.6}" />
        <span class="slider-val" id="th-int-val">${Math.round((ui.mandala_intensity ?? 0.6) * 100)}%</span>
      </div>
      <label class="toggle-row"><input type="checkbox" id="th-smooth" ${ui.smooth_animations !== false ? "checked" : ""} /><span class="toggle-switch"></span>Animaciones fluidas (60 FPS)</label>
      <label class="toggle-row"><input type="checkbox" id="th-keep-hid" ${ui.keep_chat_hidden_on_send ? "checked" : ""} /><span class="toggle-switch"></span>Mantener solo el fondo al escribir o hablar</label>
    </div>
    <div class="card">
      <div class="card-title">Estilo de conversación</div>
      <select class="select" id="th-layout">
        <option value="stacked" ${ui.chat_layout === "stacked" ? "selected" : ""}>Uno debajo de otro (clásico)</option>
        <option value="user_right" ${ui.chat_layout === "user_right" ? "selected" : ""}>Conversación (Tú derecha · IA izquierda)</option>
        <option value="ai_right" ${ui.chat_layout === "ai_right" ? "selected" : ""}>Invertida (IA derecha · Tú izquierda)</option>
      </select>
    </div>
    <div class="card">
      <div class="card-title">Paleta rápida (presets)</div>
      <select class="select" id="th-preset">
        ${Object.keys(presets).map(p => `<option value="${esc(p)}" ${th.preset === p ? "selected" : ""}>${esc(p)}</option>`).join("")}
        <option value="Personalizado" ${!(th.preset in presets) ? "selected" : ""}>Personalizado</option>
      </select>
    </div>
    <div class="card"><div class="card-title">Colores de la ventana</div><div class="grid-2">${colorGrid(colorFields)}</div></div>
    <div class="card"><div class="card-title">Colores de íconos y estados</div><div class="grid-2">${colorGrid(stateFields)}</div></div>
    <button class="btn btn-primary full" id="th-save">Aplicar y guardar tema</button>
    <button class="btn full" id="th-reset">Restablecer Ámbar Mandala</button>
  `;
  bindSlider(c, "th-int", (v) => `${Math.round(v * 100)}%`);
  c.querySelector("#th-mandala")!.addEventListener("change", (e) => { mandala?.setMode((e.target as HTMLSelectElement).value); });
  c.querySelector("#th-int")!.addEventListener("input", (e) => { mandala?.setIntensity(Number((e.target as HTMLInputElement).value)); });
  c.querySelector("#th-smooth")!.addEventListener("change", (e) => { mandala?.setSmooth((e.target as HTMLInputElement).checked); });
  c.querySelector("#th-layout")!.addEventListener("change", (e) => {
    const val = (e.target as HTMLSelectElement).value;
    document.getElementById("chat-scroll")!.className = `chat-scroll layout-${val}${bubblesVisible ? "" : " hidden-showcase"}`;
  });
  c.querySelectorAll<HTMLInputElement>("[data-ck]").forEach((sw) => {
    const k = sw.dataset.ck!;
    const tx = c.querySelector(`[data-ct="${k}"]`) as HTMLInputElement;
    sw.addEventListener("input", () => { tx.value = sw.value; applyThemeVars({ ...th, [k]: sw.value }); });
    tx.addEventListener("input", () => { if (/^#[0-9a-f]{6}$/i.test(tx.value)) { sw.value = tx.value; applyThemeVars({ ...th, [k]: tx.value }); } });
  });
  c.querySelector("#th-preset")!.addEventListener("change", (e) => {
    const p = presets[(e.target as HTMLSelectElement).value];
    if (!p) return;
    CFG.theme = { ...CFG.theme, ...p, preset: (e.target as HTMLSelectElement).value };
    applyThemeVars(CFG.theme);
    renderThemeTab(c);
  });
  const saveTheme = async () => {
    const nextTheme: any = { ...CFG.theme, preset: (c.querySelector("#th-preset") as HTMLSelectElement).value };
    c.querySelectorAll<HTMLInputElement>("[data-ct]").forEach((el) => { nextTheme[el.dataset.ct!] = el.value.trim(); });
    const nextUi = {
      ...CFG.ui,
      mandala_mode: (c.querySelector("#th-mandala") as HTMLSelectElement).value,
      mandala_intensity: Number((c.querySelector("#th-int") as HTMLInputElement).value),
      smooth_animations: (c.querySelector("#th-smooth") as HTMLInputElement).checked,
      keep_chat_hidden_on_send: (c.querySelector("#th-keep-hid") as HTMLInputElement).checked,
      chat_layout: (c.querySelector("#th-layout") as HTMLSelectElement).value,
    };
    const r = await apiPost("/api/studio/config", { theme: nextTheme, ui: nextUi });
    CFG = r.config;
    applyThemeVars(CFG.theme);
    logoUrl(String(Date.now())).then((u) => { const img = document.getElementById("hdr-logo") as HTMLImageElement | null; if (img) img.src = u; });
  };
  c.querySelector("#th-save")!.addEventListener("click", saveTheme);
  c.querySelector("#th-reset")!.addEventListener("click", () => {
    CFG.theme = { ...CFG.theme, ...presets["Ámbar Mandala"], preset: "Ámbar Mandala" };
    applyThemeVars(CFG.theme); renderThemeTab(c);
  });
}

function renderSystemTab(c: HTMLElement) {
  const ui = CFG.ui, tel = BOOT.telemetry || {}, api = CFG.api_server;
  c.innerHTML = `
    <div class="card">
      <div class="card-title">Telemetría local (0% telemetría externa)</div>
      <div class="mono-box" id="sys-stat-box">Versión: ${esc(BOOT.version || "?")}
Modelo: ${esc(CFG.llm.model)}
Hardware: ${esc(JSON.stringify(BOOT.hardware || {}))}
Skills: ${BOOT.skills_count ?? 0} | Herramientas: ${(BOOT.tools || []).length}</div>
      <label class="toggle-row"><input type="checkbox" id="sy-auto" ${BOOT.autostart ? "checked" : ""} /><span class="toggle-switch"></span>Iniciar automáticamente con Windows</label>
      <label class="toggle-row"><input type="checkbox" id="sy-orb" ${ui.show_orb ? "checked" : ""} /><span class="toggle-switch"></span>Mostrar orbe flotante siempre encima</label>
      <label class="toggle-row"><input type="checkbox" id="sy-pilot" ${ui.pilot_hud_enabled !== false ? "checked" : ""} /><span class="toggle-switch"></span>Mostrar cápsula HUD Piloto</label>
      <label class="toggle-row"><input type="checkbox" id="sy-adhd" ${ui.adhd_focus_mode ? "checked" : ""} /><span class="toggle-switch"></span>Modo Enfoque / TDAH (un paso a la vez)</label>
    </div>

    <div class="card">
      <div class="card-title">Atajos globales de teclado (nativos Rust)</div>
      <div class="grid-2">
        <span class="field-label">Invocar:</span><input class="input mono" id="hk-inv" value="${esc(ui.hotkey_invoke || "ctrl+space")}" />
        <span class="field-label">Cancelar:</span><input class="input mono" id="hk-can" value="${esc(ui.hotkey_cancel || "ctrl+alt+c")}" />
        <span class="field-label">Pausar/Reanudar:</span><input class="input mono" id="hk-pau" value="${esc(ui.hotkey_pause || "ctrl+alt+p")}" />
        <span class="field-label">Panel de control:</span><input class="input mono" id="hk-pan" value="${esc(ui.hotkey_panel || "ctrl+alt+j")}" />
      </div>
      <button class="btn btn-soft full" id="hk-save">Guardar atajos globales</button>
    </div>

    <div class="card">
      <div class="card-title">Ahorro y rendimiento (data/traces.jsonl)</div>
      <div class="mono-box">${esc(JSON.stringify(tel, null, 2))}</div>
      <button class="btn sm" id="tel-clr">Reiniciar contador</button>
    </div>

    <div class="card">
      <div class="card-title">Servidor API local / Vinculación móvil</div>
      <div class="row">
        <span class="field-label">Puerto:</span>
        <input class="input mono" id="api-port" value="${api.port || 8765}" style="width:90px" />
        <span class="badge ${BOOT.api_server_running ? "ok" : ""}">${BOOT.api_server_running ? "Activo" : "Local Studio"}</span>
      </div>
      <button class="btn btn-soft full" id="btn-phone">📱 Vincular mi teléfono (/hud con clave)…</button>
    </div>

    <div class="card">
      <div class="card-title">Acciones rápidas</div>
      <button class="btn btn-soft full" id="sy-doc">🩺 Diagnóstico del sistema (Doctor)…</button>
      <button class="btn btn-soft full" id="sy-sch">⏰ Programador de tareas (Cron)…</button>
      <button class="btn btn-soft full" id="sy-upd">⟳ Buscar e instalar actualizaciones (GitHub)</button>
      <button class="btn full" id="sy-hist">📜 Historial de comandos…</button>
      <button class="btn full" id="sy-dir">Abrir carpeta del proyecto</button>
      <button class="btn full" id="sy-logs">Abrir archivo de logs</button>
      <button class="btn btn-danger full" id="sy-rest">Reiniciar Asistente de IA Local</button>
    </div>
  `;
  c.querySelector("#sy-auto")!.addEventListener("change", (e) => apiPost("/api/studio/action", { action: "toggle_autostart", params: { enabled: (e.target as HTMLInputElement).checked } }));
  c.querySelector("#sy-orb")!.addEventListener("change", (e) => {
    const v = (e.target as HTMLInputElement).checked;
    invoke("set_orb_visible", { visible: v }).catch(() => {});
    apiPost("/api/studio/config", { ui: { show_orb: v } });
  });
  c.querySelector("#sy-pilot")!.addEventListener("change", (e) => {
    const v = (e.target as HTMLInputElement).checked;
    invoke("set_pilot_visible", { visible: v }).catch(() => {});
    apiPost("/api/studio/config", { ui: { pilot_hud_enabled: v } });
  });
  c.querySelector("#sy-adhd")!.addEventListener("change", (e) => apiPost("/api/studio/config", { ui: { adhd_focus_mode: (e.target as HTMLInputElement).checked } }));
  c.querySelector("#hk-save")!.addEventListener("click", async () => {
    const inv = (c.querySelector("#hk-inv") as HTMLInputElement).value.trim();
    const can = (c.querySelector("#hk-can") as HTMLInputElement).value.trim();
    const pau = (c.querySelector("#hk-pau") as HTMLInputElement).value.trim();
    const pan = (c.querySelector("#hk-pan") as HTMLInputElement).value.trim();
    const r = await apiPost("/api/studio/config", { ui: { hotkey_invoke: inv, hotkey_cancel: can, hotkey_pause: pau, hotkey_panel: pan } });
    CFG = r.config;
    const warns = await invoke<string[]>("update_global_hotkeys", { invokeHk: inv, cancelHk: can, pauseHk: pau, panelHk: pan }).catch(() => []);
    pushConsole(warns?.length ? `Atajos guardados (avisos: ${warns.join("; ")})` : "4 atajos globales registrados en Rust ✓", warns?.length ? "warn" : "ok");
  });
  c.querySelector("#tel-clr")!.addEventListener("click", async () => { const r = await apiPost("/api/studio/action", { action: "clear_traces" }); BOOT.telemetry = r.telemetry; renderSystemTab(c); });
  c.querySelector("#btn-phone")!.addEventListener("click", () => openPhoneLinkModal());
  c.querySelector("#sy-doc")!.addEventListener("click", () => openDoctorModal());
  c.querySelector("#sy-sch")!.addEventListener("click", () => openSimpleListModal("Programador de tareas (Cron)", "schedules_list"));
  c.querySelector("#sy-upd")!.addEventListener("click", () => openUpdaterModal(BOOT.version || "?"));
  c.querySelector("#sy-hist")!.addEventListener("click", () => openSimpleListModal("Historial de comandos", "command_history"));
  c.querySelector("#sy-dir")!.addEventListener("click", () => apiPost("/api/studio/action", { action: "open_folder", params: { rel: "" } }));
  c.querySelector("#sy-logs")!.addEventListener("click", () => apiPost("/api/studio/action", { action: "open_logs" }));
  c.querySelector("#sy-rest")!.addEventListener("click", () => apiPost("/api/studio/action", { action: "restart_app" }));
}

async function refreshAll() {
  try {
    BOOT = await apiGet("/api/studio/bootstrap");
    CFG = BOOT.config;
    applyThemeVars(CFG.theme);
    updateCapsUI(BOOT.capabilities);
    const pill = document.getElementById("model-pill");
    if (pill) pill.textContent = `⬡ ${CFG.llm.model}`;
    const f = document.getElementById("footer-right");
    if (f) f.textContent = `Skills: ${BOOT.skills_count ?? 0} • Herramientas: ${(BOOT.tools || []).length}`;
    switchTab(activeTab);
    pushConsole("Estado refrescado.", "info");
  } catch (e: any) {
    pushConsole(`Error conectando al backend Python: ${e.message}`, "err");
  }
}

async function init() {
  try {
    BOOT = await apiGet("/api/studio/bootstrap");
    CFG = BOOT.config;
  } catch (e: any) {
    root.innerHTML = `<div style="padding:30px;font-family:Segoe UI;color:#f1f4f9"><h2>Asistente de IA Local</h2><p>Esperando servidor local Python (<code>127.0.0.1</code>)…</p><pre>${esc(e.message)}</pre></div>`;
    setTimeout(init, 1200);
    return;
  }

  bubblesVisible = CFG?.ui?.chat_bubbles_visible !== false;
  applyThemeVars(CFG.theme);
  renderShell();
  setAgentStatus(BOOT?.state?.state || "listening", BOOT?.state?.detail || "Listo");

  // Registrar los 4 atajos globales en Rust al arrancar
  invoke("update_global_hotkeys", {
    invokeHk: CFG.ui.hotkey_invoke || "ctrl+space",
    cancelHk: CFG.ui.hotkey_cancel || "ctrl+alt+c",
    pauseHk: CFG.ui.hotkey_pause || "ctrl+alt+p",
    panelHk: CFG.ui.hotkey_panel || "ctrl+alt+j",
  }).catch(() => {});
  if (CFG.ui.show_orb) invoke("set_orb_visible", { visible: true }).catch(() => {});

  // Eventos nativos desde Rust (tray + hotkeys)
  listen("hotkey_invoke", () => apiPost("/api/studio/action", { action: "dictate" })).catch(() => {});
  listen("hotkey_cancel", () => apiPost("/api/studio/cancel")).catch(() => {});
  listen("hotkey_pause", () => pushConsole("Pausa / Reanudación solicitada desde atajo global.", "info")).catch(() => {});

  // SSE en tiempo real desde backend Python
  subscribeEvents({
    state: (d) => setAgentStatus(d.state || "listening", d.detail || ""),
    console: (d) => pushConsole(d.text || "", d.level || "info", d.ts),
    audio: (d) => mandala?.setAudio(Number(d.rms || 0), d.bands || [], d.source || "idle"),
    vram: (d) => {
      const vp = document.getElementById("vram-pill");
      if (vp && d.vram_mb) vp.textContent = `VRAM: ${(d.vram_mb.used_mb / 1024).toFixed(1)}/${(d.vram_mb.total_mb / 1024).toFixed(0)} GB`;
      else if (vp) vp.textContent = `VRAM: ${(d.running || []).length ? "activa" : "0 MB"}`;
    },
    chat: (d) => {
      if (d.type === "user") appendBubble("user", d.message.text, d.message.ts, d.message.attachments || [], d.message.id);
      else if (d.type === "assistant_start") {
        streamingId = d.id;
        streamingEl = appendBubble("assistant", "", d.ts, [], d.id);
      } else if (d.type === "token" && streamingEl && d.id === streamingId) {
        const tx = streamingEl.querySelector(".bubble-text")!;
        tx.textContent = (tx.textContent || "") + (d.text || "");
        const sc = document.getElementById("chat-scroll")!;
        sc.scrollTop = sc.scrollHeight;
      } else if (d.type === "assistant_end") {
        if (streamingEl && d.message?.id === streamingId) {
          streamingEl.querySelector(".bubble-text")!.textContent = d.message.text || "";
        } else {
          appendBubble("assistant", d.message?.text || "", d.message?.ts || "", [], d.message?.id || "");
        }
        lastAssistantText = d.message?.text || lastAssistantText;
        streamingEl = null; streamingId = "";
      }
    },
    dictation: (d) => {
      if (d.text) {
        const inp = document.getElementById("composer-input") as HTMLTextAreaElement | null;
        if (inp) { inp.value = (inp.value ? inp.value + " " : "") + d.text; inp.focus(); }
      }
    },
    update_progress: (d) => pushConsole(`[Updater ${d.pct ?? 0}%] ${d.msg}`, d.done ? (d.ok ? "ok" : "err") : "info"),
    voice_progress: (d) => pushConsole(`[Voz ${d.pct ?? 0}%] ${d.msg}`, d.done ? (d.ok ? "ok" : "err") : "info"),
    voices_changed: (d) => { if (d.voice_catalog) BOOT.voice_catalog = d.voice_catalog; },
    models_changed: (d) => { if (d.models) BOOT.installed_models = d.models; },
  });
}

init();
