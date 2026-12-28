/** Modales oscuros 1:1 para Studio Tauri v2 (Modelos, Voces, Ayuda Q&A, Actualizador, Doctor, Phone Link, Skills/MCP, etc.). */

import { apiPost } from "./api";

export function esc(s: string): string {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function openModal(title: string, renderBody: (container: HTMLElement, close: () => void) => void): () => void {
  const backdrop = document.createElement("div");
  backdrop.className = "modal-backdrop";
  const box = document.createElement("div");
  box.className = "modal-box";
  const hdr = document.createElement("div");
  hdr.className = "modal-hdr";
  hdr.innerHTML = `<span>${esc(title)}</span>`;
  const closeBtn = document.createElement("button");
  closeBtn.className = "btn sm";
  closeBtn.textContent = "✕";
  hdr.appendChild(closeBtn);
  const body = document.createElement("div");
  body.className = "modal-body";
  box.append(hdr, body);
  backdrop.appendChild(box);
  document.body.appendChild(backdrop);

  const close = () => backdrop.remove();
  closeBtn.onclick = close;
  backdrop.addEventListener("click", (e) => { if (e.target === backdrop) close(); });
  renderBody(body, close);
  return close;
}

export function openModelManagerModal(boot: any, onSelect: (tag: string) => void) {
  openModal("Añadir / Cambiar modelo IA local (Ollama)", (body) => {
    const installed = new Set<string>((boot.installed_models || []).map((m: any) => String(m.name || "")));
    let provider = "Todos";
    let maxVram = 12;
    let reqTools = false;
    let reqVision = false;
    let search = "";

    const controls = document.createElement("div");
    controls.className = "card";
    controls.innerHTML = `
      <div class="row">
        <input class="input grow" id="mm-search" placeholder="Buscar modelo (gemma4, qwen3, llama, mistral...)" />
        <select class="select" id="mm-prov" style="width:160px">
          <option value="Todos">Todos los creadores</option>
          ${(boot.providers || []).map((p: string) => `<option value="${esc(p)}">${esc(p)}</option>`).join("")}
        </select>
      </div>
      <div class="slider-wrap">
        <span class="field-label">VRAM / RAM disponible:</span>
        <input type="range" id="mm-vram" min="0" max="24" step="1" value="${maxVram}" />
        <span class="slider-val" id="mm-vram-val">${maxVram} GB</span>
      </div>
      <div class="row">
        <label class="toggle-row"><input type="checkbox" id="mm-tools" /><span class="toggle-switch"></span>Solo con Tools</label>
        <label class="toggle-row"><input type="checkbox" id="mm-vision" /><span class="toggle-switch"></span>Solo con Visión</label>
        <input class="input mono grow" id="mm-custom" placeholder="O escribe un tag Ollama (ej. gemma4:e4b)" />
        <button class="btn btn-primary sm" id="mm-pull-custom">⬇ Descargar</button>
      </div>
    `;
    const list = document.createElement("div");
    list.className = "modal-table";
    body.append(controls, list);

    const renderList = () => {
      const items = (boot.model_catalog || []).filter((m: any) => {
        if (provider !== "Todos" && m.provider !== provider) return false;
        if (maxVram > 0 && Number(m.vram_min_gb || 0) > maxVram) return false;
        if (reqTools && !m.tools) return false;
        if (reqVision && !m.vision) return false;
        if (search && !`${m.tag} ${m.name} ${m.description}`.toLowerCase().includes(search)) return false;
        return true;
      });
      list.innerHTML = items.length ? "" : `<div class="mono-box">Ningún modelo coincide con esos filtros.</div>`;
      for (const m of items) {
        const isInst = installed.has(m.tag) || [...installed].some(t => t.startsWith(m.tag.split(":")[0] + ":"));
        const row = document.createElement("div");
        row.className = "modal-item";
        row.innerHTML = `
          <div class="modal-item-main">
            <div class="modal-item-title">${esc(m.tag)} <span class="badge">${esc(m.provider)}</span>
              <span class="badge info">${esc(String(m.size_gb))} GB</span>
              ${m.tools ? `<span class="badge ok">Tools</span>` : ""}
              ${m.vision ? `<span class="badge ok">Visión</span>` : ""}
              ${m.thinking ? `<span class="badge warn">Think</span>` : ""}
            </div>
            <div class="modal-item-sub">${esc(m.description)} · Rec: ${esc(m.recommended_for)}</div>
          </div>
          <div class="row">
            ${isInst ? `<button class="btn btn-primary sm" data-use="${esc(m.tag)}">Usar</button><button class="btn btn-danger sm" data-rm="${esc(m.tag)}">Borrar</button>`
                     : `<button class="btn btn-soft sm" data-pull="${esc(m.tag)}">⬇ Descargar</button>`}
          </div>
        `;
        row.querySelector("[data-use]")?.addEventListener("click", () => onSelect(m.tag));
        row.querySelector("[data-pull]")?.addEventListener("click", (e) => {
          (e.currentTarget as HTMLButtonElement).disabled = true;
          (e.currentTarget as HTMLButtonElement).textContent = "Descargando…";
          apiPost("/api/studio/action", { action: "pull_model", params: { tag: m.tag } });
        });
        row.querySelector("[data-rm]")?.addEventListener("click", async () => {
          await apiPost("/api/studio/action", { action: "delete_model", params: { tag: m.tag } });
          installed.delete(m.tag); renderList();
        });
        list.appendChild(row);
      }
    };

    controls.querySelector("#mm-search")?.addEventListener("input", (e) => { search = (e.target as HTMLInputElement).value.toLowerCase(); renderList(); });
    controls.querySelector("#mm-prov")?.addEventListener("change", (e) => { provider = (e.target as HTMLSelectElement).value; renderList(); });
    controls.querySelector("#mm-vram")?.addEventListener("input", (e) => {
      maxVram = Number((e.target as HTMLInputElement).value);
      (controls.querySelector("#mm-vram-val") as HTMLElement).textContent = maxVram === 0 ? "CPU" : `${maxVram} GB`;
      renderList();
    });
    controls.querySelector("#mm-tools")?.addEventListener("change", (e) => { reqTools = (e.target as HTMLInputElement).checked; renderList(); });
    controls.querySelector("#mm-vision")?.addEventListener("change", (e) => { reqVision = (e.target as HTMLInputElement).checked; renderList(); });
    controls.querySelector("#mm-pull-custom")?.addEventListener("click", () => {
      const tag = (controls.querySelector("#mm-custom") as HTMLInputElement).value.trim();
      if (tag) apiPost("/api/studio/action", { action: "pull_model", params: { tag } });
    });
    renderList();
  });
}

export function openVoiceManagerModal(boot: any, onChanged: (catalog: any[]) => void) {
  openModal("Gestor de Voces en 1 clic (Instalación y sincronización incremental)", (body) => {
    const bar = document.createElement("div");
    bar.className = "card";
    bar.innerHTML = `<div class="row"><input class="input grow" id="vm-search" placeholder="Filtrar voz, idioma o motor..." /><button class="btn btn-soft sm" id="vm-prune">🧹 Limpiar obsoletos</button></div><div class="mono-box" id="vm-status" style="max-height:54px">Listo. Las voces RVC v2 se sincronizan de forma incremental usando el manifiesto oficial.</div>`;
    const list = document.createElement("div");
    list.className = "modal-table";
    body.append(bar, list);
    let search = "";

    const statusEl = bar.querySelector("#vm-status") as HTMLElement;
    bar.querySelector("#vm-prune")?.addEventListener("click", async () => {
      const r = await apiPost("/api/studio/action", { action: "prune_models" });
      statusEl.textContent = r.removed?.length ? `Eliminados: ${r.removed.join(", ")}` : "Todo limpio, sin archivos obsoletos.";
    });

    const renderList = () => {
      list.innerHTML = "";
      for (const it of (boot.voice_catalog || [])) {
        if (search && !`${it.label} ${it.engine} ${it.region} ${it.lang}`.toLowerCase().includes(search)) continue;
        const row = document.createElement("div");
        row.className = "modal-item";
        const stateBadge = it.installed
          ? (it.up_to_date ? `<span class="badge ok">Actualizada</span>` : `<span class="badge warn">Actualización</span>`)
          : `<span class="badge">${esc(it.size_mb)}</span>`;
        row.innerHTML = `
          <div class="modal-item-main">
            <div class="modal-item-title">${esc(it.label)}</div>
            <div class="modal-item-sub">${esc(it.engine.toUpperCase())} · ${esc(it.lang)} · ${esc(it.quality)} ${stateBadge}</div>
          </div>
          <div class="row">
            ${(!it.installed || !it.up_to_date)
              ? `<button class="btn btn-primary sm" data-inst="${esc(it.id)}">${it.installed ? "↻ Actualizar" : "⬇ Instalar"}</button>`
              : ""}
            ${it.installed ? `<button class="btn btn-danger sm" data-del="${esc(it.id)}">Desinstalar</button>` : ""}
          </div>
        `;
        row.querySelector("[data-inst]")?.addEventListener("click", async (e) => {
          (e.currentTarget as HTMLButtonElement).disabled = true;
          statusEl.textContent = `Descargando ${it.label}...`;
          await apiPost("/api/studio/action", { action: "install_voice", params: { id: it.id } });
        });
        row.querySelector("[data-del]")?.addEventListener("click", async () => {
          const r = await apiPost("/api/studio/action", { action: "uninstall_voice", params: { id: it.id } });
          if (r.voice_catalog) { boot.voice_catalog = r.voice_catalog; onChanged(r.voice_catalog); renderList(); }
          statusEl.textContent = `Liberados ${r.freed_mb ?? 0} MB.`;
        });
        list.appendChild(row);
      }
    };
    bar.querySelector("#vm-search")?.addEventListener("input", (e) => { search = (e.target as HTMLInputElement).value.toLowerCase(); renderList(); });
    renderList();
  });
}

export function openHelpModal(boot: any, onJump: (actionKey: string) => void) {
  openModal("Centro de Ayuda y Preguntas Frecuentes (Q&A)", (body) => {
    const bar = document.createElement("div");
    bar.className = "row";
    bar.innerHTML = `<input class="input grow" id="hq-search" placeholder="Buscar duda (atajos, VRAM, voces, RVC, MCP, piloto...)" />
      <select class="select" id="hq-cat" style="width:180px">
        <option value="Todas">Todas las categorías</option>
        ${(boot.help_categories || []).map((c: string) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}
      </select>`;
    const list = document.createElement("div");
    list.className = "modal-table";
    body.append(bar, list);
    let q = "", cat = "Todas";
    const render = () => {
      list.innerHTML = "";
      for (const item of (boot.help_qa || [])) {
        if (cat !== "Todas" && item.category !== cat) continue;
        if (q && !`${item.question} ${item.answer}`.toLowerCase().includes(q)) continue;
        const card = document.createElement("div");
        card.className = "card";
        card.innerHTML = `
          <div class="modal-item-title">${esc(item.question)} <span class="badge">${esc(item.category)}</span></div>
          <div class="modal-item-sub" style="white-space:pre-wrap;line-height:1.45">${esc(item.answer)}</div>
          ${item.action_key ? `<button class="btn btn-soft sm" style="align-self:flex-start">${esc(item.action_label || "Ir →")}</button>` : ""}
        `;
        card.querySelector("button")?.addEventListener("click", () => onJump(item.action_key));
        list.appendChild(card);
      }
    };
    bar.querySelector("#hq-search")?.addEventListener("input", (e) => { q = (e.target as HTMLInputElement).value.toLowerCase(); render(); });
    bar.querySelector("#hq-cat")?.addEventListener("change", (e) => { cat = (e.target as HTMLSelectElement).value; render(); });
    render();
  });
}

export function openUpdaterModal(versionLabel: string) {
  openModal(`Actualizaciones de GitHub (versión local: ${versionLabel})`, (body) => {
    const status = document.createElement("div");
    status.className = "mono-box";
    status.textContent = "Consultando GitHub (WarMachine027/jarvis-agent)...";
    const actions = document.createElement("div");
    actions.className = "row";
    const btnCheck = document.createElement("button");
    btnCheck.className = "btn";
    btnCheck.textContent = "↻ Comprobar ahora";
    const btnInstall = document.createElement("button");
    btnInstall.className = "btn btn-primary";
    btnInstall.textContent = "⬇ Actualizar, limpiar y reiniciar";
    btnInstall.disabled = true;
    actions.append(btnCheck, btnInstall);
    body.append(status, actions);

    const check = async () => {
      status.textContent = "Comprobando...";
      const r = await apiPost("/api/studio/action", { action: "check_updates" });
      const info = r.info || {};
      if (!info.ok) { status.textContent = `Error: ${info.error || "sin conexión"}`; return; }
      btnInstall.disabled = false;
      status.textContent = info.has_update
        ? `¡Nueva actualización disponible!\nLocal: ${info.local_sha}\nRemoto: ${info.remote_sha} — ${info.remote_summary}\nCambios:\n${(info.commits || []).join("\n")}\n\nAl actualizar se borran archivos/voces obsoletos y se conserva config.yaml, data/ y models/.`
        : `Ya estás en la última versión (${info.local_sha}). Puedes re-sincronizar y limpiar archivos obsoletos si deseas.`;
    };
    btnCheck.onclick = check;
    btnInstall.onclick = async () => {
      btnInstall.disabled = true;
      status.textContent = "Descargando, limpiando archivos obsoletos y sincronizando voces...";
      await apiPost("/api/studio/action", { action: "apply_update" });
    };
    check();
  });
}

export function openDoctorModal() {
  openModal("Diagnóstico del sistema (Doctor)", async (body) => {
    const out = document.createElement("div");
    out.className = "mono-box";
    out.style.maxHeight = "440px";
    out.textContent = "Ejecutando diagnóstico local...";
    body.appendChild(out);
    const r = await apiPost("/api/studio/action", { action: "run_doctor" });
    out.textContent = r.report || JSON.stringify(r, null, 2);
  });
}

export function openPhoneLinkModal() {
  openModal("Vincular mi teléfono (HUD Móvil con clave de 256 bits)", async (body) => {
    const box = document.createElement("div");
    box.className = "mono-box";
    const row = document.createElement("div");
    row.className = "row";
    const btnRot = document.createElement("button"); btnRot.className = "btn btn-primary sm"; btnRot.textContent = "🔑 Generar / Rotar clave";
    const btnUnp = document.createElement("button"); btnUnp.className = "btn btn-danger sm"; btnUnp.textContent = "Desvincular todos";
    row.append(btnRot, btnUnp);
    body.append(box, row);

    const render = (r: any) => {
      const urls = (r.ips || []).map((ip: string) => `http://${ip}:${r.port}/hud?key=${r.key || "<sin-clave>"}`).join("\n");
      box.textContent = `Puerto: ${r.port}\nClave actual: ${r.key || "(ninguna)"}\n\nURLs locales (mismo Wi-Fi / Tailscale):\n${urls || "(sin IPs LAN detectadas)"}`;
    };
    render(await apiPost("/api/studio/action", { action: "phone_link_info" }));
    btnRot.onclick = async () => render(await apiPost("/api/studio/action", { action: "phone_pair_rotate" }));
    btnUnp.onclick = async () => { await apiPost("/api/studio/action", { action: "phone_unpair_all" }); box.textContent = "Todos los dispositivos desvinculados."; };
  });
}

export function openSkillsGuideModal() {
  openModal("Cómo añadir Skills y servidores MCP", (body) => {
    const box = document.createElement("div");
    box.className = "mono-box";
    box.style.maxHeight = "420px";
    box.textContent =
`SKILLS (Guías SKILL.md):
1. Crea una carpeta dentro de data/skills/<nombre_skill>/
2. Añade un archivo SKILL.md con frontmatter YAML (name, description) e instrucciones claras.
3. Pulsa "↻ Refrescar" en la pestaña Skills y actívala.

SERVIDORES MCP (Model Context Protocol):
1. Abre mcp_config.json en la raíz del proyecto.
2. Agrega el bloque "mcpServers": { "mi_servidor": { "command": "npx", "args": [...] } }.
3. Reinicia el asistente para cargar sus herramientas automáticamente (100% local, 0% telemetría).`;
    body.appendChild(box);
  });
}

export function openSimpleListModal(title: string, actionName: string) {
  openModal(title, async (body) => {
    const box = document.createElement("div");
    box.className = "mono-box";
    box.style.maxHeight = "420px";
    box.textContent = "Cargando...";
    body.appendChild(box);
    const r = await apiPost("/api/studio/action", { action: actionName });
    box.textContent = r.items?.length ? JSON.stringify(r.items, null, 2) : "Sin elementos guardados todavía.";
  });
}

export function openSkillViewerModal(name: string, path: string) {
  openModal(`SKILL.md · ${name}`, async (body) => {
    const box = document.createElement("div");
    box.className = "mono-box";
    box.style.maxHeight = "460px";
    box.textContent = "Cargando...";
    body.appendChild(box);
    const r = await apiPost("/api/studio/action", { action: "view_skill", params: { path } });
    box.textContent = r.content || r.error || "Vacío";
  });
}
