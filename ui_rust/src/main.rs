#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod api;
mod mandala;

use api::{ApiClient, BackendMsg};
use egui::{
    Color32, CornerRadius, Frame, Margin, RichText, ScrollArea, Stroke, TextureHandle,
    Vec2, ViewportBuilder, ViewportCommand, ViewportId,
};
use global_hotkey::{hotkey::HotKey, GlobalHotKeyEvent, GlobalHotKeyManager, HotKeyState};
use mandala::{hex_to_rgb, MandalaEngine, MANDALA_MODES};
use serde_json::{json, Value};
use std::str::FromStr;
use std::sync::mpsc::{channel, Receiver, Sender};
use std::time::{Duration, Instant};
use tray_icon::{menu::MenuEvent, TrayIcon};

const ICON_PNG: &[u8] = include_bytes!("../icons/icon.png");

#[derive(PartialEq, Clone, Copy)]
enum Tab {
    Model,
    Voice,
    Skills,
    Theme,
    System,
}

#[derive(PartialEq, Clone)]
enum ModalKind {
    None,
    ModelManager,
    VoiceManager,
    HelpQA,
    Updater,
    Doctor,
    PhoneLink,
    SkillsGuide,
    SimpleList { title: String, content: String },
}

#[derive(Clone)]
struct ChatBubble {
    id: String,
    role: String,
    text: String,
    ts: String,
    attachments: Vec<String>,
}

#[derive(Clone)]
struct LogLine {
    level: String,
    text: String,
}

struct StudioApp {
    client: ApiClient,
    tx: Sender<BackendMsg>,
    rx: Receiver<BackendMsg>,
    boot: Value,
    cfg: Value,
    ready: bool,
    logo_tex: Option<TextureHandle>,
    mandala: MandalaEngine,
    last_frame: Instant,
    start_ts: Instant,

    // UI state
    active_tab: Tab,
    modal: ModalKind,
    show_panel: bool,
    show_console: bool,
    bubbles_visible: bool,
    chat_zoom: f32,
    chat: Vec<ChatBubble>,
    streaming_id: String,
    last_assistant_text: String,
    composer: String,
    attachments: Vec<String>,
    logs: Vec<LogLine>,
    agent_state: String,
    agent_detail: String,
    vram_label: String,
    selected_skill_idx: Option<usize>,
    skill_search: String,
    mm_search: String,
    mm_vram: f32,
    mm_tools: bool,
    mm_vision: bool,
    mm_custom_tag: String,
    vm_search: String,
    vm_status: String,
    hq_search: String,
    updater_text: String,
    doctor_text: String,
    phone_text: String,

    // Editable fields synced from config
    f_model: String,
    f_temp: f32,
    f_ctx: String,
    f_pred: String,
    f_steps: String,
    f_ka: String,
    f_url: String,
    f_think: bool,
    f_warm: bool,
    f_eng_mode: String,
    f_oai_url: String,
    f_oai_mod: String,
    f_oai_key: String,
    f_oai_fb: bool,
    f_sr: bool,
    f_fast: String,
    f_heavy: String,
    f_vis: String,
    f_name: String,
    f_wake: String,
    f_char_key: String,
    f_char_sync: bool,
    f_tts_eng: String,
    f_tts_key: String,
    f_tts_spd: f32,
    f_tts_vol: f32,
    f_char_fx: bool,
    f_cont_follow: bool,
    f_sp_en: bool,
    f_sp_thr: f32,
    f_mandala_mode: String,
    f_mandala_int: f32,
    f_smooth: bool,
    f_keep_hidden: bool,
    f_layout: String,
    f_preset: String,
    f_speak_replies: bool,
    f_show_think: bool,
    f_silent: bool,
    f_auto: bool,
    f_show_orb: bool,
    f_show_pilot: bool,
    f_adhd: bool,
    f_hk_inv: String,
    f_hk_can: String,
    f_hk_pau: String,
    f_hk_pan: String,
    f_api_port: String,

    // Native OS integrations (zero extra processes!)
    _tray: Option<TrayIcon>,
    hk_mgr: Option<GlobalHotKeyManager>,
    hk_objs: Vec<HotKey>,
    hk_ids: Vec<(u32, String)>,
    pilot_status: String,
    last_boot_retry: Instant,
}

fn c32(hex: &str, fallback: Color32) -> Color32 {
    let h = hex.trim().trim_start_matches('#');
    if h.len() == 6 {
        let [r, g, b] = hex_to_rgb(h);
        return Color32::from_rgb(r, g, b);
    }
    fallback
}

fn s_get(v: &Value, path: &[&str], def: &str) -> String {
    let mut cur = v;
    for k in path {
        cur = &cur[*k];
    }
    cur.as_str().map(|s| s.to_string()).unwrap_or_else(|| {
        if cur.is_number() { cur.to_string() } else { def.to_string() }
    })
}

fn b_get(v: &Value, path: &[&str], def: bool) -> bool {
    let mut cur = v;
    for k in path {
        cur = &cur[*k];
    }
    cur.as_bool().unwrap_or(def)
}

fn f_get(v: &Value, path: &[&str], def: f32) -> f32 {
    let mut cur = v;
    for k in path {
        cur = &cur[*k];
    }
    cur.as_f64().map(|x| x as f32).unwrap_or(def)
}

fn info_badge(ui: &mut egui::Ui, tip: &str) {
    let resp = ui.label(RichText::new(" [i]").size(10.5).color(Color32::from_rgb(120, 138, 165)));
    resp.on_hover_text(tip);
}

fn load_window_icon() -> Option<egui::IconData> {
    let img = image::load_from_memory(ICON_PNG).ok()?.to_rgba8();
    let (w, h) = img.dimensions();
    Some(egui::IconData { rgba: img.into_raw(), width: w, height: h })
}

// Tray 24/7 lo gestiona exclusivamente Python (`jarvis/ui/tray.py`) con aro de color por estado y las 15 opciones completas.

impl StudioApp {
    fn new(cc: &eframe::CreationContext<'_>) -> Self {
        let client = ApiClient::from_env().with_ctx(cc.egui_ctx.clone());
        let (tx, rx) = channel();
        client.fetch_bootstrap(tx.clone());
        client.fetch_logo(tx.clone());
        client.start_sse(tx.clone());

        // No crear un segundo TrayIcon reducido: el daemon 24/7 en Python (`jarvis/ui/tray.py`)
        // ya muestra el ícono mandala con aro de color por estado y las 15 opciones completas.
        let tray: Option<TrayIcon> = None;
        let hk_mgr = GlobalHotKeyManager::new().ok();

        let mut visuals = egui::Visuals::dark();
        visuals.panel_fill = Color32::from_rgb(9, 11, 16);
        visuals.window_fill = Color32::from_rgb(14, 17, 24);
        visuals.widgets.noninteractive.bg_fill = Color32::from_rgb(20, 24, 34);
        visuals.widgets.inactive.bg_fill = Color32::from_rgb(26, 31, 44);
        visuals.widgets.hovered.bg_fill = Color32::from_rgb(35, 42, 59);
        visuals.widgets.active.bg_fill = Color32::from_rgb(245, 158, 11);
        visuals.selection.bg_fill = Color32::from_rgb(39, 27, 9);
        visuals.selection.stroke = Stroke::new(1.0_f32, Color32::from_rgb(245, 158, 11));
        cc.egui_ctx.set_visuals(visuals);

        Self {
            client, tx, rx,
            boot: Value::Null, cfg: Value::Null, ready: false, logo_tex: None,
            mandala: MandalaEngine::new("jarvis_ultron", "#f59e0b", 0.60),
            last_frame: Instant::now(), start_ts: Instant::now(),
            active_tab: Tab::Model, modal: ModalKind::None,
            show_panel: true, show_console: true, bubbles_visible: true, chat_zoom: 13.5,
            chat: Vec::new(), streaming_id: String::new(), last_assistant_text: String::new(),
            composer: String::new(), attachments: Vec::new(), logs: Vec::new(),
            agent_state: "listening".to_string(), agent_detail: "Listo".to_string(),
            vram_label: "VRAM: …".to_string(), selected_skill_idx: None,
            skill_search: String::new(), mm_search: String::new(),
            mm_vram: 12.0, mm_tools: false, mm_vision: false, mm_custom_tag: String::new(),
            vm_search: String::new(), vm_status: "Listo.".to_string(),
            hq_search: String::new(),
            updater_text: "Consultando GitHub...".to_string(), doctor_text: "Cargando...".to_string(),
            phone_text: "Cargando...".to_string(),
            f_model: String::new(), f_temp: 0.15, f_ctx: "12288".into(), f_pred: "1024".into(),
            f_steps: "10".into(), f_ka: "90s".into(), f_url: "http://127.0.0.1:11434".into(),
            f_think: true, f_warm: false, f_eng_mode: "local".into(), f_oai_url: String::new(),
            f_oai_mod: String::new(), f_oai_key: String::new(), f_oai_fb: true, f_sr: false,
            f_fast: String::new(), f_heavy: String::new(), f_vis: String::new(),
            f_name: "Jarvis".into(), f_wake: "jarvis".into(), f_char_key: "char_jarvis".into(),
            f_char_sync: true, f_tts_eng: "rvc".into(), f_tts_key: "char_jarvis".into(),
            f_tts_spd: 1.03, f_tts_vol: 1.0, f_char_fx: true, f_cont_follow: true,
            f_sp_en: false, f_sp_thr: 0.78, f_mandala_mode: "jarvis_ultron".into(),
            f_mandala_int: 0.60, f_smooth: true, f_keep_hidden: true,
            f_layout: "stacked".into(), f_preset: "Ámbar Mandala".into(),
            f_speak_replies: false, f_show_think: false, f_silent: false, f_auto: false,
            f_show_orb: false, f_show_pilot: false, f_adhd: false,
            f_hk_inv: "ctrl+space".into(), f_hk_can: "ctrl+alt+c".into(),
            f_hk_pau: "ctrl+alt+p".into(), f_hk_pan: "ctrl+alt+j".into(), f_api_port: "8765".into(),
            _tray: tray, hk_mgr, hk_objs: Vec::new(), hk_ids: Vec::new(), pilot_status: "Listo".into(),
            last_boot_retry: Instant::now(),
        }
    }

    fn sync_fields_from_cfg(&mut self) {
        let c = &self.cfg;
        self.f_model = s_get(c, &["llm", "model"], "gemma4:e4b");
        self.f_temp = f_get(c, &["llm", "temperature"], 0.15);
        self.f_ctx = s_get(c, &["llm", "num_ctx"], "12288");
        self.f_pred = s_get(c, &["llm", "num_predict"], "1024");
        self.f_steps = s_get(c, &["llm", "max_agent_steps"], "10");
        self.f_ka = s_get(c, &["llm", "keep_alive"], "90s");
        self.f_url = s_get(c, &["llm", "base_url"], "http://127.0.0.1:11434");
        self.f_think = b_get(c, &["llm", "think"], true);
        self.f_warm = b_get(c, &["llm", "warmup_on_start"], false);
        self.f_eng_mode = s_get(c, &["engine", "mode"], "local");
        self.f_oai_url = s_get(c, &["engine", "openai_base_url"], "");
        self.f_oai_mod = s_get(c, &["engine", "openai_model"], "");
        self.f_oai_key = s_get(c, &["engine", "openai_api_key_env"], "JARVIS_OPENAI_API_KEY");
        self.f_oai_fb = b_get(c, &["engine", "fallback_to_local"], true);
        self.f_sr = b_get(c, &["engine", "smart_routing"], false);
        self.f_fast = s_get(c, &["engine", "fast_model"], "");
        self.f_heavy = s_get(c, &["engine", "heavy_model"], "");
        self.f_vis = s_get(c, &["engine", "vision_model"], "");
        self.f_name = s_get(c, &["identity", "name"], "Jarvis");
        if let Some(arr) = c["voice"]["wake_word"]["keywords"].as_array() {
            self.f_wake = arr.iter().filter_map(|x| x.as_str()).collect::<Vec<_>>().join(", ");
        }
        self.f_tts_eng = s_get(c, &["voice", "tts", "engine"], "rvc");
        self.f_char_key = s_get(c, &["voice", "tts", "rvc_voice"], "char_jarvis");
        self.f_tts_key = match self.f_tts_eng.as_str() {
            "rvc" => s_get(c, &["voice", "tts", "rvc_voice"], "char_jarvis"),
            "piper" => s_get(c, &["voice", "tts", "voice_model"], ""),
            "edge" => s_get(c, &["voice", "tts", "edge_voice"], "es-MX-JorgeNeural"),
            "sapi" => s_get(c, &["voice", "tts", "sapi_voice"], ""),
            _ => s_get(c, &["voice", "tts", "kokoro_voice"], "char_jarvis"),
        };
        self.f_tts_spd = f_get(c, &["voice", "tts", "kokoro_speed"], 1.03);
        self.f_tts_vol = f_get(c, &["voice", "tts", "volume"], 1.0);
        self.f_char_fx = b_get(c, &["voice", "tts", "character_fx"], true);
        self.f_cont_follow = b_get(c, &["voice", "wake_word", "continuous_followup"], true);
        self.f_sp_en = b_get(c, &["voice", "speaker_id", "enabled"], false);
        self.f_sp_thr = f_get(c, &["voice", "speaker_id", "threshold"], 0.78);
        self.f_mandala_mode = s_get(c, &["ui", "mandala_mode"], "jarvis_ultron");
        self.f_mandala_int = f_get(c, &["ui", "mandala_intensity"], 0.60);
        self.f_smooth = b_get(c, &["ui", "smooth_animations"], true);
        self.f_keep_hidden = b_get(c, &["ui", "keep_chat_hidden_on_send"], true);
        self.f_layout = s_get(c, &["ui", "chat_layout"], "stacked");
        self.f_preset = s_get(c, &["theme", "preset"], "Ámbar Mandala");
        self.f_speak_replies = b_get(c, &["ui", "chat_speak_replies"], false);
        self.f_show_think = b_get(c, &["ui", "chat_show_thinking"], false);
        self.f_silent = b_get(c, &["ui", "silent_mode"], false);
        self.f_show_orb = b_get(c, &["ui", "show_orb"], false);
        self.f_adhd = b_get(c, &["ui", "adhd_focus_mode"], false);
        self.f_hk_inv = s_get(c, &["ui", "hotkey_invoke"], "ctrl+space");
        self.f_hk_can = s_get(c, &["ui", "hotkey_cancel"], "ctrl+alt+c");
        self.f_hk_pau = s_get(c, &["ui", "hotkey_pause"], "ctrl+alt+p");
        self.f_hk_pan = s_get(c, &["ui", "hotkey_panel"], "ctrl+alt+j");
        self.f_api_port = s_get(c, &["api_server", "port"], "8765");
        self.f_auto = b_get(&self.boot, &["autostart"], false);
        self.bubbles_visible = b_get(c, &["ui", "chat_bubbles_visible"], true);

        self.mandala.mode = self.f_mandala_mode.clone();
        self.mandala.intensity = self.f_mandala_int;
        self.mandala.smooth = self.f_smooth;
        self.mandala.set_accent(&s_get(c, &["theme", "accent"], "#f59e0b"));
        self.mandala.showcase_target = if self.bubbles_visible { 0.0 } else { 1.0 };
    }

    fn register_hotkeys(&mut self) {
        let Some(mgr) = self.hk_mgr.as_ref() else { return };
        for old_hk in self.hk_objs.drain(..) {
            let _ = mgr.unregister(old_hk);
        }
        self.hk_ids.clear();
        for (raw, name) in [
            (&self.f_hk_inv, "invoke"),
            (&self.f_hk_can, "cancel"),
            (&self.f_hk_pau, "pause"),
            (&self.f_hk_pan, "panel"),
        ] {
            let norm = raw.replace("ctrl+", "Control+").replace("space", "Space");
            if let Ok(hk) = HotKey::from_str(&norm) {
                let id = hk.id();
                if mgr.register(hk).is_ok() {
                    self.hk_objs.push(hk);
                    self.hk_ids.push((id, name.to_string()));
                }
            }
        }
    }

    fn push_log(&mut self, level: &str, text: String) {
        self.logs.push(LogLine { level: level.to_string(), text });
        if self.logs.len() > 400 { self.logs.remove(0); }
    }

    fn accent(&self) -> Color32 { c32(&s_get(&self.cfg, &["theme", "accent"], "#f59e0b"), Color32::from_rgb(245, 158, 11)) }
    fn bg_main(&self) -> Color32 { c32(&s_get(&self.cfg, &["theme", "bg_main"], "#090b10"), Color32::from_rgb(9, 11, 16)) }
    fn bg_surf(&self) -> Color32 { c32(&s_get(&self.cfg, &["theme", "bg_surface"], "#0e1118"), Color32::from_rgb(14, 17, 24)) }
    fn bg_card(&self) -> Color32 { c32(&s_get(&self.cfg, &["theme", "bg_card"], "#141822"), Color32::from_rgb(20, 24, 34)) }
    fn border(&self) -> Color32 { Color32::from_rgb(35, 41, 56) }

    fn state_color(&self) -> Color32 {
        let key = match self.agent_state.as_str() {
            "recording" => "state_recording",
            "thinking" => "state_thinking",
            "executing" => "state_executing",
            "speaking" => "state_speaking",
            "confirming" => "state_confirming",
            "paused" => "state_paused",
            "error" => "state_error",
            _ => "state_listening",
        };
        c32(&s_get(&self.cfg, &["theme", key], "#22c55e"), Color32::from_rgb(34, 197, 94))
    }

    fn pump_events(&mut self, ctx: &egui::Context) {
        // Tray events
        while let Ok(ev) = MenuEvent::receiver().try_recv() {
            match ev.id.0.as_str() {
                "open" => { ctx.send_viewport_cmd(ViewportCommand::Visible(true)); ctx.send_viewport_cmd(ViewportCommand::Focus); }
                "invoke" => self.client.action("dictate", json!({}), "dictate", self.tx.clone()),
                "cancel" => self.client.cancel(self.tx.clone()),
                "orb" => self.f_show_orb = !self.f_show_orb,
                "quit" => ctx.send_viewport_cmd(ViewportCommand::Close),
                _ => {}
            }
        }
        // Global hotkey events
        while let Ok(ev) = GlobalHotKeyEvent::receiver().try_recv() {
            if ev.state == HotKeyState::Pressed {
                if let Some((_, name)) = self.hk_ids.iter().find(|(id, _)| *id == ev.id) {
                    match name.as_str() {
                        "invoke" => self.client.action("dictate", json!({}), "dictate", self.tx.clone()),
                        "cancel" => self.client.cancel(self.tx.clone()),
                        "panel" => { ctx.send_viewport_cmd(ViewportCommand::Visible(true)); ctx.send_viewport_cmd(ViewportCommand::Focus); }
                        "pause" => {
                            self.client.action("pause_toggle", json!({}), "pause_toggle", self.tx.clone());
                            self.push_log("info", "Pausa / reanudación solicitada (atajo global).".into());
                        }
                        _ => {}
                    }
                }
            }
        }
        // Backend messages
        while let Ok(msg) = self.rx.try_recv() {
            match msg {
                BackendMsg::Bootstrap(v) => {
                    self.cfg = v["config"].clone();
                    self.boot = v;
                    self.ready = true;
                    self.sync_fields_from_cfg();
                    if self.hk_ids.is_empty() { self.register_hotkeys(); }
                    if self.chat.is_empty() {
                        self.chat.push(ChatBubble {
                            id: "sys-0".into(),
                            role: "system".into(),
                            text: format!("Asistente de IA Local ({}) · Rust 100% nativo (cero Chromium / cero WebView2).", self.f_name),
                            ts: String::new(),
                            attachments: Vec::new(),
                        });
                    }
                }
                BackendMsg::BootstrapErr(e) => {
                    self.push_log("err", format!("Esperando backend Python: {}", e));
                }
                BackendMsg::LogoBytes(bytes) => {
                    if let Ok(img) = image::load_from_memory(&bytes) {
                        let rgba = img.to_rgba8();
                        let sz = [rgba.width() as usize, rgba.height() as usize];
                        let ci = egui::ColorImage::from_rgba_unmultiplied(sz, rgba.as_raw());
                        self.logo_tex = Some(ctx.load_texture("logo", ci, egui::TextureOptions::LINEAR));
                    }
                }
                BackendMsg::ConfigSaved(v) => {
                    if !v["config"].is_null() { self.cfg = v["config"].clone(); }
                    if !v["capabilities"].is_null() { self.boot["capabilities"] = v["capabilities"].clone(); }
                    self.sync_fields_from_cfg();
                    self.push_log("ok", "Configuración guardada en config.yaml.".into());
                }
                BackendMsg::ActionResult { tag, data } => match tag.as_str() {
                    "check_updates" => {
                        let info = &data["info"];
                        self.updater_text = if info["has_update"].as_bool() == Some(true) {
                            format!("¡Actualización disponible!\nLocal: {}\nRemoto: {} — {}\n\nAl actualizar se limpian voces/archivos obsoletos y se conserva config.yaml, data/ y models/.",
                                info["local_sha"].as_str().unwrap_or("?"),
                                info["remote_sha"].as_str().unwrap_or("?"),
                                info["remote_summary"].as_str().unwrap_or(""))
                        } else {
                            format!("Ya estás en la última versión ({}).", info["local_sha"].as_str().unwrap_or("?"))
                        };
                    }
                    "doctor" => self.doctor_text = data["report"].as_str().unwrap_or("Sin reporte").to_string(),
                    "phone" => {
                        let ips = data["ips"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).map(|ip| format!("http://{}:{}/hud?key={}", ip, data["port"], data["key"].as_str().unwrap_or(""))).collect::<Vec<_>>().join("\n")).unwrap_or_default();
                        self.phone_text = format!("Puerto: {}\nClave: {}\n\nURLs locales:\n{}", data["port"], data["key"].as_str().unwrap_or(""), ips);
                    }
                    "skills_toggle" => if !data["skills"].is_null() {
                        self.boot["skills"] = data["skills"].clone();
                        self.push_log("ok", "Estado de Skill actualizado.".into());
                    },
                    "act_char" => {
                        if data["ok"].as_bool() == Some(true) {
                            if !data["config"].is_null() {
                                self.cfg = data["config"].clone();
                                self.sync_fields_from_cfg();
                            }
                            self.push_log("ok", format!("Personaje activado: {} (motor={}, vel={:.2}).", self.f_name, self.f_tts_eng, self.f_tts_spd));
                        } else {
                            self.push_log("err", format!("Error activando personaje: {}", data["error"].as_str().unwrap_or("desconocido")));
                        }
                    }
                    "test_voice" => {
                        if data["ok"].as_bool() == Some(true) {
                            self.push_log("ok", "Reproduciendo prueba de voz…".into());
                        } else {
                            self.push_log("err", format!("Error probando voz: {}", data["error"].as_str().unwrap_or("desconocido")));
                        }
                    }
                    "refresh_models" => {
                        if !data["models"].is_null() { self.boot["installed_models"] = data["models"].clone(); }
                        if !data["capabilities"].is_null() { self.boot["capabilities"] = data["capabilities"].clone(); }
                    }
                    "uninstall_voice" => {
                        if !data["voice_catalog"].is_null() { self.boot["voice_catalog"] = data["voice_catalog"].clone(); }
                        self.vm_status = format!("Liberados {} MB.", data["freed_mb"]);
                    }
                    "prune_models" => {
                        self.vm_status = format!("Limpieza completa: {:?}", data["removed"]);
                    }
                    "view_skill" => {
                        self.modal = ModalKind::SimpleList {
                            title: "SKILL.md".into(),
                            content: data["content"].as_str().unwrap_or("Vacío").to_string(),
                        };
                    }
                    "list_modal" => {
                        self.modal = ModalKind::SimpleList {
                            title: "Listado".into(),
                            content: serde_json::to_string_pretty(&data["items"]).unwrap_or_default(),
                        };
                    }
                    "clear_traces" => if !data["telemetry"].is_null() { self.boot["telemetry"] = data["telemetry"].clone(); },
                    "test_ollama" => self.push_log(if data["ok"].as_bool() == Some(true) { "ok" } else { "err" }, format!("Ollama: {:?}", data["ok"])),
                    "switch_tk" => {
                        if data["ok"].as_bool() == Some(true) {
                            ctx.send_viewport_cmd(ViewportCommand::Close);
                        } else {
                            self.push_log("err", format!("No se pudo cambiar a Tkinter: {}", data["error"].as_str().unwrap_or("desconocido")));
                        }
                    }
                    _ => {}
                },
                BackendMsg::Sse { event, data } => match event.as_str() {
                    "state" => {
                        self.agent_state = data["state"].as_str().unwrap_or("listening").to_string();
                        self.agent_detail = data["detail"].as_str().unwrap_or("Listo").to_string();
                        self.mandala.agent_state = self.agent_state.clone();
                        self.pilot_status = self.agent_detail.clone();
                    }
                    "console" => self.push_log(data["level"].as_str().unwrap_or("info"), data["text"].as_str().unwrap_or("").to_string()),
                    "audio" => {
                        self.mandala.rms = data["rms"].as_f64().unwrap_or(0.0) as f32;
                        self.mandala.audio_source = data["source"].as_str().unwrap_or("idle").to_string();
                        if let Some(arr) = data["bands"].as_array() {
                            for (i, x) in arr.iter().take(24).enumerate() {
                                self.mandala.bands[i] = x.as_f64().unwrap_or(0.0) as f32;
                            }
                        }
                    }
                    "vram" => {
                        if let (Some(u), Some(t)) = (data["vram_mb"]["used_mb"].as_f64(), data["vram_mb"]["total_mb"].as_f64()) {
                            self.vram_label = format!("VRAM: {:.1}/{:.0} GB", u / 1024.0, t / 1024.0);
                        } else {
                            let n = data["running"].as_array().map(|a| a.len()).unwrap_or(0);
                            self.vram_label = if n > 0 { "VRAM: activa".into() } else { "VRAM: 0 MB".into() };
                        }
                    }
                    "chat" => match data["type"].as_str().unwrap_or("") {
                        "user" => {
                            let m = &data["message"];
                            self.chat.push(ChatBubble {
                                id: m["id"].as_str().unwrap_or("").into(),
                                role: "user".into(),
                                text: m["text"].as_str().unwrap_or("").into(),
                                ts: m["ts"].as_str().unwrap_or("").into(),
                                attachments: m["attachments"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default(),
                            });
                        }
                        "assistant_start" => {
                            self.streaming_id = data["id"].as_str().unwrap_or("").into();
                            self.chat.push(ChatBubble { id: self.streaming_id.clone(), role: "assistant".into(), text: String::new(), ts: data["ts"].as_str().unwrap_or("").into(), attachments: Vec::new() });
                        }
                        "token" => {
                            if let Some(b) = self.chat.iter_mut().rev().find(|b| b.id == self.streaming_id) {
                                b.text.push_str(data["text"].as_str().unwrap_or(""));
                            }
                        }
                        "assistant_end" => {
                            let m = &data["message"];
                            let txt = m["text"].as_str().unwrap_or("").to_string();
                            if let Some(b) = self.chat.iter_mut().rev().find(|b| b.id == self.streaming_id) {
                                b.text = txt.clone();
                            }
                            self.last_assistant_text = txt;
                            self.streaming_id.clear();
                        }
                        _ => {}
                    },
                    "dictation" => if let Some(t) = data["text"].as_str() {
                        if !t.is_empty() {
                            if !self.composer.is_empty() { self.composer.push(' '); }
                            self.composer.push_str(t);
                        }
                    },
                    "voice_progress" => {
                        self.vm_status = format!("[{}%] {}", data["pct"].as_i64().unwrap_or(0), data["msg"].as_str().unwrap_or(""));
                    }
                    "update_progress" => {
                        self.updater_text = format!("[{}%] {}", data["pct"].as_i64().unwrap_or(0), data["msg"].as_str().unwrap_or(""));
                    }
                    "voices_changed" => if !data["voice_catalog"].is_null() { self.boot["voice_catalog"] = data["voice_catalog"].clone(); },
                    "models_changed" => if !data["models"].is_null() { self.boot["installed_models"] = data["models"].clone(); },
                    _ => {}
                },
                BackendMsg::Error(e) => self.push_log("err", e),
            }
        }
    }

    fn send_current_message(&mut self) {
        let txt = self.composer.trim().to_string();
        if txt.is_empty() && self.attachments.is_empty() { return; }
        let atts = std::mem::take(&mut self.attachments);
        self.composer.clear();
        if self.f_keep_hidden && self.bubbles_visible {
            self.bubbles_visible = false;
            self.mandala.showcase_target = 1.0;
        }
        self.client.send_chat(&txt, atts, self.tx.clone());
    }

    fn draw_header(&mut self, ctx: &egui::Context) {
        let bg_s = self.bg_surf();
        let bdr = self.border();
        let acc = self.accent();
        egui::TopBottomPanel::top("header")
            .frame(Frame::new().fill(bg_s).inner_margin(Margin::symmetric(12, 6)).stroke(Stroke::new(1.0_f32, bdr)))
            .show(ctx, |ui| {
                let drag_resp = ui.interact(ui.max_rect(), egui::Id::new("hdr_drag"), egui::Sense::click_and_drag());
                if drag_resp.drag_started_by(egui::PointerButton::Primary) {
                    ctx.send_viewport_cmd(ViewportCommand::StartDrag);
                }
                if drag_resp.double_clicked() {
                    let max = ui.input(|i| i.viewport().maximized.unwrap_or(false));
                    ctx.send_viewport_cmd(ViewportCommand::Maximized(!max));
                }
                ui.horizontal(|ui| {
                    // Drag region
                    if let Some(tex) = &self.logo_tex {
                        ui.add(egui::Image::new(tex).fit_to_exact_size(Vec2::splat(32.0)).corner_radius(16.0));
                    }
                    ui.vertical(|ui| {
                        ui.label(RichText::new(format!("Asistente de IA Local · {}", self.f_name)).strong().size(13.5).color(Color32::WHITE));
                        ui.horizontal(|ui| {
                            let sc = self.state_color();
                            let (rect, _) = ui.allocate_exact_size(Vec2::splat(8.0), egui::Sense::hover());
                            ui.painter().circle_filled(rect.center(), 4.0, sc);
                            ui.label(RichText::new(&self.agent_detail).size(11.0).color(Color32::from_rgb(130, 142, 162)));
                        });
                    });

                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        if ui.small_button("X").clicked() { ctx.send_viewport_cmd(ViewportCommand::Close); }
                        if ui.small_button("[ ]").clicked() {
                            let max = ui.input(|i| i.viewport().maximized.unwrap_or(false));
                            ctx.send_viewport_cmd(ViewportCommand::Maximized(!max));
                        }
                        if ui.small_button("_").clicked() { ctx.send_viewport_cmd(ViewportCommand::Minimized(true)); }
                        ui.separator();
                        if ui.button("Panel").clicked() { self.show_panel = !self.show_panel; }
                        if ui.button(RichText::new("Reiniciar").color(Color32::from_rgb(253, 164, 175))).clicked() {
                            self.client.action("restart_app", json!({}), "restart", self.tx.clone());
                        }
                        if ui.button(if self.show_console { "v Consola" } else { "> Consola" }).clicked() { self.show_console = !self.show_console; }
                        if ui.button("+ Nuevo").clicked() {
                            self.chat.clear();
                            self.client.action("clear_chat", json!({}), "clear_chat", self.tx.clone());
                        }
                        if ui.button("↻").clicked() { self.client.fetch_bootstrap(self.tx.clone()); }
                        if ui.button("VRAM").clicked() { self.client.action("release_vram", json!({}), "vram", self.tx.clone()); }
                        if ui.button("? Ayuda").clicked() { self.modal = ModalKind::HelpQA; }
                        if ui.button("Recetas").clicked() { self.client.action("recipes_list", json!({}), "list_modal", self.tx.clone()); }
                        let s_lbl = if self.f_silent { "Silencio" } else { "Audio" };
                        if ui.button(s_lbl).clicked() {
                            self.f_silent = !self.f_silent;
                            self.client.save_config(json!({ "ui": { "silent_mode": self.f_silent } }), self.tx.clone());
                        }
                        if ui.button("↻ Actualizar").clicked() {
                            self.modal = ModalKind::Updater;
                            self.client.action("check_updates", json!({}), "check_updates", self.tx.clone());
                        }
                    });
                });

                ui.add_space(3.0);
                ui.horizontal(|ui| {
                    let caps = &self.boot["capabilities"];
                    let tools_ok = caps["tools"].as_bool().unwrap_or(true);
                    let vis_ok = caps["vision"].as_bool().unwrap_or(true);
                    if ui.button(RichText::new(&self.f_model).color(acc).size(11.0)).clicked() {
                        self.modal = ModalKind::ModelManager;
                    }
                    ui.label(RichText::new(format!("{} · {}", if tools_ok { "Tools: OK" } else { "Sin Tools" }, if vis_ok { "Visión: OK" } else { "Sin Visión" })).color(Color32::from_rgb(96, 165, 250)).size(11.0));
                    ui.label(RichText::new(&self.vram_label).color(Color32::from_rgb(154, 166, 186)).size(11.0));
                    if ui.small_button(RichText::new("UI: Rust -> Tkinter").color(Color32::from_rgb(16, 185, 129)).size(11.0)).on_hover_text("Cambiar a Tkinter estable (100% paridad) y reiniciar.").clicked() {
                        self.client.action("switch_to_tkinter", json!({}), "switch_tk", self.tx.clone());
                    }
                });
            });
    }

    fn draw_side_panel(&mut self, ctx: &egui::Context) {
        if !self.show_panel { return; }
        let bg_s = self.bg_surf();
        let bg_c = self.bg_card();
        let bdr = self.border();
        let acc = self.accent();
        egui::SidePanel::right("side_panel")
            .resizable(true)
            .default_width(396.0)
            .width_range(330.0..=580.0)
            .frame(Frame::new().fill(bg_s).inner_margin(Margin::same(8)).stroke(Stroke::new(1.0_f32, bdr)))
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    for (t, lbl) in [(Tab::Model, "Modelo"), (Tab::Voice, "Voz"), (Tab::Skills, "Skills"), (Tab::Theme, "Tema"), (Tab::System, "Sistema")] {
                        let sel = self.active_tab == t;
                        if ui.selectable_label(sel, RichText::new(lbl).strong().color(if sel { acc } else { Color32::from_rgb(154, 166, 186) })).clicked() {
                            self.active_tab = t;
                        }
                    }
                });
                ui.separator();
                ScrollArea::vertical().id_salt("tab_scroll").auto_shrink([false, false]).show(ui, |ui| {
                    ui.set_min_width(ui.available_width());
                    match self.active_tab {
                        Tab::Model => self.ui_tab_model(ui, bg_c, bdr, acc),
                        Tab::Voice => self.ui_tab_voice(ui, bg_c, bdr, acc),
                        Tab::Skills => self.ui_tab_skills(ui, bg_c, bdr, acc),
                        Tab::Theme => self.ui_tab_theme(ui, bg_c, bdr, acc),
                        Tab::System => self.ui_tab_system(ui, bg_c, bdr, acc),
                    }
                    ui.add_space(16.0);
                });
            });
    }

    fn card<F: FnOnce(&mut egui::Ui)>(ui: &mut egui::Ui, bg: Color32, bdr: Color32, title: &str, tip: &str, f: F) {
        let card_w = (ui.available_width() - 6.0).max(200.0);
        Frame::new().fill(bg).corner_radius(CornerRadius::same(11)).stroke(Stroke::new(1.0_f32, bdr)).inner_margin(Margin::same(10)).show(ui, |ui| {
            ui.set_width((card_w - 20.0).max(160.0));
            ui.horizontal(|ui| {
                ui.label(RichText::new(title).strong().size(11.0).color(Color32::from_rgb(180, 192, 210)));
                if !tip.is_empty() { info_badge(ui, tip); }
            });
            ui.add_space(4.0);
            f(ui);
        });
        ui.add_space(7.0);
    }

    fn ui_tab_model(&mut self, ui: &mut egui::Ui, bg: Color32, bdr: Color32, acc: Color32) {
        let caps = &self.boot["capabilities"];
        let tools_ok = caps["tools"].as_bool().unwrap_or(true);
        let think_ok = caps["thinking"].as_bool().unwrap_or(true);
        let models: Vec<String> = self.boot["installed_models"].as_array().map(|a| a.iter().filter_map(|m| m["name"].as_str().map(String::from)).collect()).unwrap_or_default();

        Self::card(ui, bg, bdr, "MODELO ACTIVO (OLLAMA)", "Modelo local 100% offline.", |ui| {
            let w = ui.available_width();
            ui.horizontal(|ui| {
                egui::ComboBox::from_id_salt("m_sel").selected_text(&self.f_model).width((w - 36.0).max(160.0)).show_ui(ui, |ui| {
                    for m in &models { ui.selectable_value(&mut self.f_model, m.clone(), m); }
                });
                if ui.button("↻").clicked() { self.client.action("refresh_models", json!({}), "refresh_models", self.tx.clone()); }
            });
            ui.horizontal(|ui| {
                if ui.button("+ Añadir / Cambiar modelo…").clicked() { self.modal = ModalKind::ModelManager; }
                if ui.button("VRAM").clicked() { self.client.action("release_vram", json!({}), "vram", self.tx.clone()); }
            });
        });

        Self::card(ui, bg, bdr, "MOTOR DE INFERENCIA (MULTI-BACKEND)", "local = Ollama. hybrid = OpenAI-compatible + fallback.", |ui| {
            egui::Grid::new("eng_grid").num_columns(2).spacing([8.0, 4.0]).show(ui, |ui| {
                ui.label("Modo:");
                egui::ComboBox::from_id_salt("e_mode").selected_text(&self.f_eng_mode).show_ui(ui, |ui| {
                    for m in ["local", "hybrid", "openai_compat"] { ui.selectable_value(&mut self.f_eng_mode, m.into(), m); }
                });
                ui.end_row();
                ui.label("URL OAI:"); ui.text_edit_singleline(&mut self.f_oai_url); ui.end_row();
                ui.label("Modelo:"); ui.text_edit_singleline(&mut self.f_oai_mod); ui.end_row();
                ui.label("Var. clave:"); ui.text_edit_singleline(&mut self.f_oai_key); ui.end_row();
            });
            ui.checkbox(&mut self.f_oai_fb, "Fallback automático a Ollama local");
            ui.checkbox(&mut self.f_sr, "Smart Router local (rápido/pesado/visión)");
        });

        Self::card(ui, bg, bdr, "PARÁMETROS DE INFERENCIA", "Creatividad, contexto y VRAM.", |ui| {
            ui.horizontal(|ui| {
                ui.label("Temperatura:");
                ui.add(egui::Slider::new(&mut self.f_temp, 0.0..=1.5).step_by(0.05).text(""));
            });
            egui::Grid::new("p_grid").num_columns(2).spacing([8.0, 4.0]).show(ui, |ui| {
                ui.label("Contexto (num_ctx):"); ui.text_edit_singleline(&mut self.f_ctx); ui.end_row();
                ui.label("Máx. tokens:"); ui.text_edit_singleline(&mut self.f_pred); ui.end_row();
                ui.label("Máx. pasos agente:"); ui.add_enabled(tools_ok, egui::TextEdit::singleline(&mut self.f_steps)); ui.end_row();
                ui.label("Keep alive:"); ui.text_edit_singleline(&mut self.f_ka); ui.end_row();
                ui.label("URL Ollama:"); ui.text_edit_singleline(&mut self.f_url); ui.end_row();
            });
            ui.add_enabled(think_ok, egui::Checkbox::new(&mut self.f_think, "Razonamiento breve (think)"));
            ui.checkbox(&mut self.f_warm, "Precalentar al iniciar Windows");
        });

        if ui.add_sized([ui.available_width(), 30.0], egui::Button::new(RichText::new("Aplicar y guardar config.yaml").strong().color(Color32::BLACK)).fill(acc)).clicked() {
            self.client.save_config(json!({
                "llm": {
                    "model": self.f_model, "temperature": self.f_temp,
                    "num_ctx": self.f_ctx.parse::<i64>().unwrap_or(12288),
                    "num_predict": self.f_pred.parse::<i64>().unwrap_or(1024),
                    "max_agent_steps": self.f_steps.parse::<i64>().unwrap_or(10),
                    "keep_alive": self.f_ka, "base_url": self.f_url,
                    "think": self.f_think, "warmup_on_start": self.f_warm
                },
                "engine": {
                    "mode": self.f_eng_mode, "openai_base_url": self.f_oai_url,
                    "openai_model": self.f_oai_mod, "openai_api_key_env": self.f_oai_key,
                    "fallback_to_local": self.f_oai_fb, "smart_routing": self.f_sr,
                    "fast_model": self.f_fast, "heavy_model": self.f_heavy, "vision_model": self.f_vis
                }
            }), self.tx.clone());
        }
        ui.horizontal(|ui| {
            if ui.button("Precalentar VRAM").clicked() { self.client.action("warmup_vram", json!({}), "warm", self.tx.clone()); }
            if ui.button("Cerrar VRAM").clicked() { self.client.action("release_vram", json!({}), "vram", self.tx.clone()); }
            if ui.button("Probar Ollama").clicked() { self.client.action("test_ollama", json!({}), "test_ollama", self.tx.clone()); }
        });
    }

    fn ui_tab_voice(&mut self, ui: &mut egui::Ui, bg: Color32, bdr: Color32, acc: Color32) {
        Self::card(ui, bg, bdr, "IDENTIDAD Y WAKE WORDS", "Cambia Jarvis por Ultron, Cortana, Viernes, etc.", |ui| {
            let w = ui.available_width();
            ui.label("Nombre del asistente:");
            ui.add_sized([w, 22.0], egui::TextEdit::singleline(&mut self.f_name));
            ui.label("Wake words (separadas por coma):");
            ui.add_sized([w, 22.0], egui::TextEdit::singleline(&mut self.f_wake));
            if ui.add_sized([w, 24.0], egui::Button::new("Aplicar nombre y wake words")).clicked() {
                let kws: Vec<String> = self.f_wake.split(',').map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).collect();
                self.client.save_config(json!({ "identity": { "name": self.f_name }, "voice": { "wake_word": { "keywords": kws } } }), self.tx.clone());
            }
        });

        let chars = self.boot["characters"].as_array().cloned().unwrap_or_default();
        Self::card(ui, bg, bdr, "PERSONAJES ICÓNICOS · ESPAÑOL LATINO (RVC v2)", "Actores reales en 40 kHz GAN 100% local.", |ui| {
            let w = ui.available_width();
            let cur_lbl = chars.iter().find(|x| x["key"].as_str() == Some(&self.f_char_key)).and_then(|x| x["display_name"].as_str()).unwrap_or(&self.f_char_key).to_string();
            egui::ComboBox::from_id_salt("ch_sel").selected_text(cur_lbl).width(w).show_ui(ui, |ui| {
                for ch in &chars {
                    let k = ch["key"].as_str().unwrap_or("").to_string();
                    let l = ch["display_name"].as_str().unwrap_or(&k).to_string();
                    ui.selectable_value(&mut self.f_char_key, k, l);
                }
            });
            ui.checkbox(&mut self.f_char_sync, "Cambiar también nombre y wake words");
            ui.horizontal(|ui| {
                if ui.button("Activar personaje").clicked() {
                    self.client.action("activate_character", json!({ "key": self.f_char_key, "sync_id": self.f_char_sync }), "act_char", self.tx.clone());
                }
                if ui.button("▶ Probar").clicked() {
                    let quote = chars.iter().find(|x| x["key"].as_str() == Some(&self.f_char_key)).and_then(|x| x["sample_quote"].as_str()).unwrap_or("");
                    self.client.action("test_voice", json!({ "text": quote, "character_key": self.f_char_key }), "test_voice", self.tx.clone());
                }
            });
        });

        Self::card(ui, bg, bdr, "MOTOR DE VOZ (TTS — 8 MOTORES)", "rvc / kokoro / piper / edge / sapi / elevenlabs / openai_tts / clone.", |ui| {
            let w = ui.available_width();
            egui::ComboBox::from_id_salt("tts_eng").selected_text(&self.f_tts_eng).width(w).show_ui(ui, |ui| {
                for e in ["rvc", "kokoro", "piper", "edge", "sapi", "elevenlabs", "openai_tts", "clone"] {
                    ui.selectable_value(&mut self.f_tts_eng, e.into(), e);
                }
            });
            ui.add_sized([w, 22.0], egui::TextEdit::singleline(&mut self.f_tts_key));
            ui.add(egui::Slider::new(&mut self.f_tts_spd, 0.7..=1.5).step_by(0.02).text("Velocidad"));
            ui.add(egui::Slider::new(&mut self.f_tts_vol, 0.1..=1.5).step_by(0.05).text("Volumen"));
            ui.checkbox(&mut self.f_char_fx, "Masterización sci-fi sutil del personaje");
            ui.checkbox(&mut self.f_cont_follow, "Conversación continua en repreguntas");
            if ui.add_sized([w, 24.0], egui::Button::new("+ Instalar / Actualizar voces en 1 clic…")).clicked() { self.modal = ModalKind::VoiceManager; }
        });

        Self::card(ui, bg, bdr, "VOICE ID (OPCIONAL)", "Huella vocal local 0 MB extra.", |ui| {
            ui.checkbox(&mut self.f_sp_en, "Responder solo a mi voz registrada");
            ui.add(egui::Slider::new(&mut self.f_sp_thr, 0.55..=0.95).step_by(0.02).text("Umbral"));
            if ui.button("Borrar huella").clicked() { self.client.action("clear_voice_id", json!({}), "clr_vid", self.tx.clone()); }
        });

        let bw = (ui.available_width() - 6.0).max(200.0);
        ui.horizontal(|ui| {
            if ui.add_sized([(bw - 98.0).max(120.0), 30.0], egui::Button::new(RichText::new("Aplicar y guardar voz").strong().color(Color32::BLACK)).fill(acc)).clicked() {
                let mut tts = self.cfg["voice"]["tts"].clone();
                tts["engine"] = json!(self.f_tts_eng);
                tts["kokoro_speed"] = json!(self.f_tts_spd);
                tts["volume"] = json!(self.f_tts_vol);
                tts["character_fx"] = json!(self.f_char_fx);
                match self.f_tts_eng.as_str() {
                    "rvc" => tts["rvc_voice"] = json!(self.f_tts_key),
                    "piper" => tts["voice_model"] = json!(self.f_tts_key),
                    "edge" => tts["edge_voice"] = json!(self.f_tts_key),
                    "sapi" => tts["sapi_voice"] = json!(self.f_tts_key),
                    _ => tts["kokoro_voice"] = json!(self.f_tts_key),
                }
                self.client.save_config(json!({ "voice": { "tts": tts, "wake_word": { "continuous_followup": self.f_cont_follow }, "speaker_id": { "enabled": self.f_sp_en, "threshold": self.f_sp_thr } } }), self.tx.clone());
            }
            if ui.add_sized([92.0, 30.0], egui::Button::new("▶ Probar voz")).clicked() { self.client.action("test_voice", json!({}), "test_voice", self.tx.clone()); }
        });
    }

    fn ui_tab_skills(&mut self, ui: &mut egui::Ui, bg: Color32, bdr: Color32, _acc: Color32) {
        let skills = self.boot["skills"].as_array().cloned().unwrap_or_default();
        Self::card(ui, bg, bdr, "EXTENSIONES: SKILLS & MCP", "Guías SKILL.md y servidores MCP.", |ui| {
            let mcp_n = self.boot["mcp_servers"].as_array().map(|a| a.len()).unwrap_or(0);
            ui.label(format!("{} servidor(es) MCP • {} skills", mcp_n, skills.len()));
            if ui.button("? Cómo añadir Skills y MCP…").clicked() { self.modal = ModalKind::SkillsGuide; }
            if ui.button("Recetas y Agentes Locales…").clicked() { self.client.action("recipes_list", json!({}), "list_modal", self.tx.clone()); }
            if ui.button("Gestionar Rutinas por Voz…").clicked() { self.client.action("routines_list", json!({}), "list_modal", self.tx.clone()); }
        });
        Self::card(ui, bg, bdr, "LISTADO DE SKILLS", "Doble clic para ver SKILL.md. Pasa el mouse para ver descripción.", |ui| {
            let w = ui.available_width();
            ui.add_sized([w, 22.0], egui::TextEdit::singleline(&mut self.skill_search).hint_text("Filtrar skills…"));
            let q = self.skill_search.to_lowercase();
            let active_n = skills.iter().filter(|s| s["active"].as_bool().unwrap_or(false)).count();
            ui.label(RichText::new(format!("{} skills totales • {} activas", skills.len(), active_n)).size(10.5).color(Color32::from_rgb(148, 163, 184)));
            ScrollArea::vertical().max_height(290.0).id_salt("sk_scroll").show(ui, |ui| {
                for (i, s) in skills.iter().enumerate() {
                    let name = s["name"].as_str().unwrap_or("");
                    let src = s["source"].as_str().unwrap_or("");
                    let desc = s["description"].as_str().unwrap_or("");
                    if !q.is_empty() && !name.to_lowercase().contains(&q) && !desc.to_lowercase().contains(&q) { continue; }
                    let on = s["active"].as_bool().unwrap_or(false);
                    let sel = self.selected_skill_idx == Some(i);
                    let lbl = if src.is_empty() {
                        format!("{} {}", if on { "●" } else { "○" }, name)
                    } else {
                        format!("{} {}  ({})", if on { "●" } else { "○" }, name, src)
                    };
                    let mut r = ui.selectable_label(sel, lbl);
                    if !desc.is_empty() { r = r.on_hover_text(desc); }
                    if r.clicked() { self.selected_skill_idx = Some(i); }
                    if r.double_clicked() {
                        self.client.action("view_skill", json!({ "path": s["path"] }), "view_skill", self.tx.clone());
                    }
                }
            });
            ui.horizontal(|ui| {
                if ui.button("Activar / Desactivar").clicked() {
                    if let Some(i) = self.selected_skill_idx {
                        if let Some(s) = skills.get(i) {
                            self.client.action("toggle_skill", json!({ "name": s["name"] }), "skills_toggle", self.tx.clone());
                        }
                    }
                }
                if ui.button("Ver SKILL.md").clicked() {
                    if let Some(i) = self.selected_skill_idx {
                        if let Some(s) = skills.get(i) {
                            self.client.action("view_skill", json!({ "path": s["path"] }), "view_skill", self.tx.clone());
                        }
                    }
                }
            });
        });
    }

    fn ui_tab_theme(&mut self, ui: &mut egui::Ui, bg: Color32, bdr: Color32, acc: Color32) {
        Self::card(ui, bg, bdr, "FONDO NEURAL Y LOGO DINÁMICO (18 MODOS)", "Renderizado GPU nativo (cero Chromium).", |ui| {
            let cur_lbl = MANDALA_MODES.iter().find(|(k, _)| *k == self.f_mandala_mode).map(|(_, l)| *l).unwrap_or("Matriz Neural Jarvis / Ultron");
            egui::ComboBox::from_id_salt("md_sel").selected_text(cur_lbl).width(320.0).show_ui(ui, |ui| {
                for &(k, l) in MANDALA_MODES {
                    if ui.selectable_value(&mut self.f_mandala_mode, k.to_string(), l).changed() {
                        self.mandala.mode = self.f_mandala_mode.clone();
                    }
                }
            });
            if ui.add(egui::Slider::new(&mut self.f_mandala_int, 0.15..=1.0).step_by(0.05).text("Intensidad")).changed() {
                self.mandala.intensity = self.f_mandala_int;
            }
            if ui.checkbox(&mut self.f_smooth, "Animaciones fluidas (30/60 FPS)").changed() {
                self.mandala.smooth = self.f_smooth;
            }
            ui.checkbox(&mut self.f_keep_hidden, "Mantener solo el fondo al escribir o hablar");
        });

        Self::card(ui, bg, bdr, "ESTILO DE CONVERSACIÓN", "Alineación de burbujas.", |ui| {
            egui::ComboBox::from_id_salt("ly_sel").selected_text(&self.f_layout).show_ui(ui, |ui| {
                for (k, l) in [("stacked", "Uno debajo de otro"), ("user_right", "Tú derecha · IA izquierda"), ("ai_right", "IA derecha · Tú izquierda")] {
                    ui.selectable_value(&mut self.f_layout, k.into(), l);
                }
            });
        });

        let presets = self.boot["theme_presets"].as_object().cloned().unwrap_or_default();
        Self::card(ui, bg, bdr, "PALETA RÁPIDA (PRESETS)", "Aplica colores a la ventana y estados.", |ui| {
            egui::ComboBox::from_id_salt("pr_sel").selected_text(&self.f_preset).width(240.0).show_ui(ui, |ui| {
                for k in presets.keys() {
                    if ui.selectable_value(&mut self.f_preset, k.clone(), k).changed() {
                        if let Some(p) = presets.get(k) {
                            if let Some(obj) = p.as_object() {
                                for (ck, cv) in obj { self.cfg["theme"][ck] = cv.clone(); }
                                self.mandala.set_accent(&s_get(&self.cfg, &["theme", "accent"], "#f59e0b"));
                            }
                        }
                    }
                }
            });
        });

        if ui.add_sized([ui.available_width(), 30.0], egui::Button::new(RichText::new("Aplicar y guardar tema").strong().color(Color32::BLACK)).fill(acc)).clicked() {
            let mut th = self.cfg["theme"].clone();
            th["preset"] = json!(self.f_preset);
            self.client.save_config(json!({
                "theme": th,
                "ui": {
                    "mandala_mode": self.f_mandala_mode,
                    "mandala_intensity": self.f_mandala_int,
                    "smooth_animations": self.f_smooth,
                    "keep_chat_hidden_on_send": self.f_keep_hidden,
                    "chat_layout": self.f_layout
                }
            }), self.tx.clone());
        }
    }

    fn ui_tab_system(&mut self, ui: &mut egui::Ui, bg: Color32, bdr: Color32, _acc: Color32) {
        Self::card(ui, bg, bdr, "INTERFAZ GRÁFICA (MOTOR UI)", "Cambia entre Tkinter estable (100% paridad) y Rust nativo (GPU 60 fps).", |ui| {
            ui.label(RichText::new("Activo ahora: Rust nativo (GPU 60 fps · 0 Chromium)").size(11.0).color(Color32::from_rgb(16, 185, 129)));
            if ui.add_sized([ui.available_width(), 28.0], egui::Button::new("Cambiar a Tkinter estable y reiniciar")).clicked() {
                self.client.action("switch_to_tkinter", json!({}), "switch_tk", self.tx.clone());
            }
        });

        Self::card(ui, bg, bdr, "TELEMETRÍA LOCAL (0% EXTERNA)", "Estado del sistema y ventanas nativas.", |ui| {
            ui.label(RichText::new(format!("Versión: {} | Modelo: {} | Skills: {} | Tools: {}",
                self.boot["version"].as_str().unwrap_or("?"), self.f_model,
                self.boot["skills_count"].as_i64().unwrap_or(0),
                self.boot["tools"].as_array().map(|a| a.len()).unwrap_or(0))).monospace().size(11.0));
            if ui.checkbox(&mut self.f_auto, "Iniciar automáticamente con Windows").changed() {
                self.client.action("toggle_autostart", json!({ "enabled": self.f_auto }), "auto", self.tx.clone());
            }
            if ui.checkbox(&mut self.f_show_orb, "Mostrar Orbe flotante (viewport nativo)").changed() {
                self.client.save_config(json!({ "ui": { "show_orb": self.f_show_orb } }), self.tx.clone());
            }
            ui.checkbox(&mut self.f_show_pilot, "Mostrar cápsula HUD Piloto");
            if ui.checkbox(&mut self.f_adhd, "Modo Enfoque / TDAH (un paso a la vez)").changed() {
                self.client.save_config(json!({ "ui": { "adhd_focus_mode": self.f_adhd } }), self.tx.clone());
            }
        });

        Self::card(ui, bg, bdr, "ATAJOS GLOBALES (NATIVOS RUST)", "Funcionan desde cualquier juego o app.", |ui| {
            egui::Grid::new("hk_g").num_columns(2).spacing([8.0, 4.0]).show(ui, |ui| {
                ui.label("Invocar:"); ui.text_edit_singleline(&mut self.f_hk_inv); ui.end_row();
                ui.label("Cancelar:"); ui.text_edit_singleline(&mut self.f_hk_can); ui.end_row();
                ui.label("Pausar:"); ui.text_edit_singleline(&mut self.f_hk_pau); ui.end_row();
                ui.label("Panel:"); ui.text_edit_singleline(&mut self.f_hk_pan); ui.end_row();
            });
            if ui.button("Guardar y registrar atajos").clicked() {
                self.client.save_config(json!({ "ui": {
                    "hotkey_invoke": self.f_hk_inv, "hotkey_cancel": self.f_hk_can,
                    "hotkey_pause": self.f_hk_pau, "hotkey_panel": self.f_hk_pan
                }}), self.tx.clone());
                self.register_hotkeys();
                self.push_log("ok", "4 atajos globales registrados en Rust ✓".into());
            }
        });

        Self::card(ui, bg, bdr, "ACCIONES RÁPIDAS", "Diagnóstico, móvil y actualizaciones.", |ui| {
            if ui.button("Vincular mi teléfono (/hud)…").clicked() {
                self.modal = ModalKind::PhoneLink;
                self.client.action("phone_link_info", json!({}), "phone", self.tx.clone());
            }
            if ui.button("Diagnóstico del sistema (Doctor)…").clicked() {
                self.modal = ModalKind::Doctor;
                self.client.action("run_doctor", json!({}), "doctor", self.tx.clone());
            }
            if ui.button("Programador de tareas (Cron)…").clicked() {
                self.client.action("schedules_list", json!({}), "list_modal", self.tx.clone());
            }
            if ui.button("⟳ Buscar e instalar actualizaciones (GitHub)").clicked() {
                self.modal = ModalKind::Updater;
                self.client.action("check_updates", json!({}), "check_updates", self.tx.clone());
            }
            if ui.button("Historial de comandos…").clicked() {
                self.client.action("command_history", json!({}), "list_modal", self.tx.clone());
            }
            if ui.button("Abrir carpeta del proyecto").clicked() { self.client.action("open_folder", json!({ "rel": "" }), "dir", self.tx.clone()); }
            if ui.button("Abrir archivo de logs").clicked() { self.client.action("open_logs", json!({}), "log", self.tx.clone()); }
        });
    }

    fn draw_modals(&mut self, ctx: &egui::Context) {
        if self.modal == ModalKind::None { return; }
        let mut open = true;
        let title = match &self.modal {
            ModalKind::ModelManager => "Añadir / Cambiar modelo IA local (Ollama)".to_string(),
            ModalKind::VoiceManager => "Gestor de Voces en 1 clic (sincronización incremental)".to_string(),
            ModalKind::HelpQA => "Centro de Ayuda y Preguntas Frecuentes (Q&A)".to_string(),
            ModalKind::Updater => "Actualizaciones de GitHub".to_string(),
            ModalKind::Doctor => "Diagnóstico del sistema (Doctor)".to_string(),
            ModalKind::PhoneLink => "Vincular mi teléfono (/hud)".to_string(),
            ModalKind::SkillsGuide => "Cómo añadir Skills y servidores MCP".to_string(),
            ModalKind::SimpleList { title, .. } => title.clone(),
            ModalKind::None => return,
        };
        let modal_clone = self.modal.clone();
        egui::Window::new(title).open(&mut open).collapsible(false).default_size([720.0, 480.0]).anchor(egui::Align2::CENTER_CENTER, [0.0, 0.0]).show(ctx, |ui| {
            ScrollArea::vertical().id_salt("modal_sc").show(ui, |ui| {
                match modal_clone {
                    ModalKind::ModelManager => {
                        ui.horizontal(|ui| {
                            ui.text_edit_singleline(&mut self.mm_search);
                            ui.checkbox(&mut self.mm_tools, "Tools");
                            ui.checkbox(&mut self.mm_vision, "Visión");
                        });
                        ui.add(egui::Slider::new(&mut self.mm_vram, 0.0..=24.0).step_by(1.0).text("VRAM máx (GB)"));
                        ui.horizontal(|ui| {
                            ui.text_edit_singleline(&mut self.mm_custom_tag);
                            if ui.button("Descargar tag").clicked() && !self.mm_custom_tag.trim().is_empty() {
                                self.client.action("pull_model", json!({ "tag": self.mm_custom_tag.trim() }), "pull", self.tx.clone());
                            }
                        });
                        ui.separator();
                        let q = self.mm_search.to_lowercase();
                        for m in self.boot["model_catalog"].as_array().cloned().unwrap_or_default() {
                            if self.mm_vram > 0.0 && m["vram_min_gb"].as_f64().unwrap_or(0.0) as f32 > self.mm_vram { continue; }
                            if self.mm_tools && m["tools"].as_bool() != Some(true) { continue; }
                            if self.mm_vision && m["vision"].as_bool() != Some(true) { continue; }
                            let tag = m["tag"].as_str().unwrap_or("");
                            if !q.is_empty() && !tag.to_lowercase().contains(&q) { continue; }
                            ui.horizontal(|ui| {
                                ui.label(RichText::new(format!("{} ({} GB)", tag, m["size_gb"])).strong());
                                if ui.button("Usar").clicked() { self.client.save_config(json!({ "llm": { "model": tag } }), self.tx.clone()); }
                                if ui.button("Instalar").clicked() { self.client.action("pull_model", json!({ "tag": tag }), "pull", self.tx.clone()); }
                            });
                            ui.label(RichText::new(m["description"].as_str().unwrap_or("")).size(11.0).color(Color32::from_rgb(154, 166, 186)));
                            ui.separator();
                        }
                    }
                    ModalKind::VoiceManager => {
                        ui.horizontal(|ui| {
                            ui.text_edit_singleline(&mut self.vm_search);
                            if ui.button("Limpiar obsoletos").clicked() { self.client.action("prune_models", json!({}), "prune_models", self.tx.clone()); }
                        });
                        ui.label(RichText::new(&self.vm_status).monospace().size(11.0));
                        ui.separator();
                        let q = self.vm_search.to_lowercase();
                        for it in self.boot["voice_catalog"].as_array().cloned().unwrap_or_default() {
                            let lbl = it["label"].as_str().unwrap_or("");
                            if !q.is_empty() && !lbl.to_lowercase().contains(&q) { continue; }
                            let id = it["id"].as_str().unwrap_or("");
                            let inst = it["installed"].as_bool().unwrap_or(false);
                            let upd = it["up_to_date"].as_bool().unwrap_or(false);
                            ui.horizontal(|ui| {
                                ui.label(RichText::new(lbl).strong().size(11.5));
                                if !inst || !upd {
                                    if ui.button(if inst { "↻ Actualizar" } else { "Instalar" }).clicked() {
                                        self.client.action("install_voice", json!({ "id": id }), "inst_v", self.tx.clone());
                                    }
                                }
                                if inst && ui.button("Desinstalar").clicked() {
                                    self.client.action("uninstall_voice", json!({ "id": id }), "uninstall_voice", self.tx.clone());
                                }
                            });
                            ui.separator();
                        }
                    }
                    ModalKind::HelpQA => {
                        ui.text_edit_singleline(&mut self.hq_search);
                        let q = self.hq_search.to_lowercase();
                        for item in self.boot["help_qa"].as_array().cloned().unwrap_or_default() {
                            let qs = item["question"].as_str().unwrap_or("");
                            let an = item["answer"].as_str().unwrap_or("");
                            if !q.is_empty() && !format!("{} {}", qs, an).to_lowercase().contains(&q) { continue; }
                            ui.label(RichText::new(qs).strong());
                            ui.label(RichText::new(an).size(11.5).color(Color32::from_rgb(180, 192, 210)));
                            ui.separator();
                        }
                    }
                    ModalKind::Updater => {
                        ui.label(RichText::new(&self.updater_text).monospace());
                        ui.horizontal(|ui| {
                            if ui.button("↻ Comprobar").clicked() { self.client.action("check_updates", json!({}), "check_updates", self.tx.clone()); }
                            if ui.button("Actualizar, limpiar y reiniciar").clicked() { self.client.action("apply_update", json!({}), "apply_update", self.tx.clone()); }
                        });
                    }
                    ModalKind::Doctor => { ui.label(RichText::new(&self.doctor_text).monospace().size(11.0)); }
                    ModalKind::PhoneLink => {
                        ui.label(RichText::new(&self.phone_text).monospace());
                        ui.horizontal(|ui| {
                            if ui.button("Rotar clave").clicked() { self.client.action("phone_pair_rotate", json!({}), "phone", self.tx.clone()); }
                            if ui.button("Desvincular todos").clicked() { self.client.action("phone_unpair_all", json!({}), "phone", self.tx.clone()); }
                        });
                    }
                    ModalKind::SkillsGuide => {
                        ui.label(RichText::new("SKILLS: crea data/skills/<nombre>/SKILL.md con frontmatter YAML (name, description).\nMCP: edita mcp_config.json y añade mcpServers.\n100% local, 0% telemetría.").monospace());
                    }
                    ModalKind::SimpleList { content, .. } => {
                        ui.label(RichText::new(content).monospace().size(11.0));
                    }
                    ModalKind::None => {}
                }
            });
        });
        if !open { self.modal = ModalKind::None; }
    }

    fn draw_aux_viewports(&mut self, ctx: &egui::Context, now: f32) {
        if self.f_show_orb {
            let sc = self.state_color();
            let vp = ViewportBuilder::default()
                .with_title("Orbe")
                .with_inner_size([64.0, 64.0])
                .with_decorations(false)
                .with_transparent(true)
                .with_always_on_top()
                .with_taskbar(false);
            ctx.show_viewport_immediate(ViewportId::from_hash_of("orb_vp"), vp, |ctx, _class| {
                egui::CentralPanel::default().frame(Frame::NONE).show(ctx, |ui| {
                    let rect = ui.max_rect();
                    self.mandala.draw_orb(ui.painter(), rect, now, sc);
                    let resp = ui.interact(rect, egui::Id::new("orb_click"), egui::Sense::click_and_drag());
                    if resp.drag_started_by(egui::PointerButton::Primary) {
                        ctx.send_viewport_cmd(ViewportCommand::StartDrag);
                    } else if resp.clicked() {
                        self.client.action("dictate", json!({}), "dictate", self.tx.clone());
                    }
                });
            });
        }
        if self.f_show_pilot {
            let vp = ViewportBuilder::default()
                .with_title("Piloto HUD")
                .with_inner_size([456.0, 48.0])
                .with_decorations(false)
                .with_transparent(true)
                .with_always_on_top()
                .with_mouse_passthrough(true)
                .with_taskbar(false);
            ctx.show_viewport_immediate(ViewportId::from_hash_of("pilot_vp"), vp, |ctx, _class| {
                egui::CentralPanel::default().frame(Frame::NONE).show(ctx, |ui| {
                    self.mandala.draw_pilot_pill(ui.painter(), ui.max_rect().shrink(3.0), &self.pilot_status, now);
                });
            });
        }
    }
}

impl eframe::App for StudioApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.pump_events(ctx);

        // Auto-retry bootstrap si el backend Python todavía estaba arrancando
        if !self.ready && self.last_boot_retry.elapsed() > Duration::from_secs(2) {
            self.last_boot_retry = Instant::now();
            self.client.fetch_bootstrap(self.tx.clone());
            self.client.fetch_logo(self.tx.clone());
        }

        // Drag & drop nativo de archivos + Ctrl+V inteligente (solo intercepta si el portapapeles contiene una imagen)
        let ctrl_v = ctx.input(|i| i.modifiers.ctrl && i.key_pressed(egui::Key::V));
        ctx.input(|i| {
            for f in &i.raw.dropped_files {
                if let Some(p) = &f.path {
                    self.attachments.push(p.to_string_lossy().to_string());
                }
            }
        });
        if ctrl_v {
            if let Ok(mut cb) = arboard::Clipboard::new() {
                if let Ok(img) = cb.get_image() {
                    ctx.input_mut(|i| {
                        i.consume_shortcut(&egui::KeyboardShortcut::new(egui::Modifiers::CTRL, egui::Key::V));
                    });
                    if let Some(rgba) = image::RgbaImage::from_raw(img.width as u32, img.height as u32, img.bytes.into_owned()) {
                        let dir = std::env::temp_dir().join("jarvis_studio_uploads");
                        let _ = std::fs::create_dir_all(&dir);
                        let ts = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis()).unwrap_or(0);
                        let out = dir.join(format!("clip_{ts}.png"));
                        if rgba.save(&out).is_ok() {
                            self.attachments.push(out.to_string_lossy().to_string());
                        }
                    }
                }
            }
        }

        let now_inst = Instant::now();
        let dt = (now_inst - self.last_frame).as_secs_f32().clamp(0.005, 0.1);
        self.last_frame = now_inst;
        let now_s = (now_inst - self.start_ts).as_secs_f32();

        // Adaptive low-CPU repaint (0% cuando minimizado, ~30 FPS reposo, ~60 FPS activo)
        let minimized = ctx.input(|i| i.viewport().minimized.unwrap_or(false));
        if !minimized && self.mandala.mode != "off" {
            let active = self.mandala.rms > 0.02 || self.agent_state == "thinking" || self.agent_state == "executing" || self.agent_state == "speaking";
            let delay_ms = if !self.mandala.smooth { 100 } else if active { 16 } else { 33 };
            ctx.request_repaint_after(std::time::Duration::from_millis(delay_ms));
        }

        // Statusbar inferior
        egui::TopBottomPanel::bottom("footer")
            .exact_height(24.0)
            .frame(Frame::new().fill(self.bg_surf()).inner_margin(Margin::symmetric(12, 3)).stroke(Stroke::new(1.0_f32, self.border())))
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    ui.label(RichText::new("100% Local • Ctrl+V pega fotos • Arrastrar y soltar activo • Enter envía • Rust Nativo").size(10.5).color(Color32::from_rgb(100, 114, 138)));
                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        ui.label(RichText::new(format!("Skills: {} • Herramientas: {}",
                            self.boot["skills_count"].as_i64().unwrap_or(0),
                            self.boot["tools"].as_array().map(|a| a.len()).unwrap_or(0))).size(10.5).color(Color32::from_rgb(100, 114, 138)));
                    });
                });
            });

        self.draw_header(ctx);
        self.draw_side_panel(ctx);

        // Panel inferior: Consola colapsable/redimensionable
        if self.show_console {
            egui::TopBottomPanel::bottom("console_panel")
                .resizable(true)
                .default_height(136.0)
                .height_range(80.0..=360.0)
                .frame(Frame::new().fill(self.bg_surf()).inner_margin(Margin::same(6)).stroke(Stroke::new(1.0_f32, self.border())))
                .show(ctx, |ui| {
                    ui.horizontal(|ui| {
                        ui.label(RichText::new("CONSOLA · HERRAMIENTAS, PENSAMIENTO Y EVENTOS").strong().size(10.0).color(Color32::from_rgb(120, 132, 152)));
                        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                            if ui.small_button("Limpiar").clicked() { self.logs.clear(); }
                        });
                    });
                    ScrollArea::vertical().stick_to_bottom(true).id_salt("con_sc").show(ui, |ui| {
                        for l in &self.logs {
                            let col = match l.level.as_str() {
                                "ok" => Color32::from_rgb(16, 185, 129),
                                "tool" => Color32::from_rgb(251, 191, 36),
                                "warn" => Color32::from_rgb(245, 158, 11),
                                "err" => Color32::from_rgb(244, 63, 94),
                                "think" => Color32::from_rgb(167, 139, 250),
                                _ => Color32::from_rgb(140, 152, 172),
                            };
                            ui.label(RichText::new(&l.text).monospace().size(11.0).color(col));
                        }
                    });
                });
        }

        // Centro: Chat + Mandala GPU de fondo + Compositor
        let bg_m = self.bg_main();
        let bg_c = self.bg_card();
        let bdr = self.border();
        let acc = self.accent();
        egui::CentralPanel::default().frame(Frame::new().fill(bg_m).inner_margin(Margin::same(8))).show(ctx, |ui| {
            let total_h = ui.available_height();
            let comp_h = 104.0;
            let chat_h = (total_h - comp_h).max(160.0);

            // Área de chat + Mandala GPU
            let (chat_rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), chat_h), egui::Sense::hover());
            ui.painter().rect_filled(chat_rect, 12.0, self.bg_surf());
            ui.painter().rect_stroke(chat_rect, 12.0, Stroke::new(1.0_f32, bdr), egui::StrokeKind::Inside);
            if !minimized {
                self.mandala.paint(&ui.painter_at(chat_rect), chat_rect, dt, now_s);
            }
            if self.bubbles_visible {
                let mut child = ui.new_child(egui::UiBuilder::new().max_rect(chat_rect.shrink(10.0)));
                ScrollArea::vertical().stick_to_bottom(true).id_salt("chat_sc").show(&mut child, |ui| {
                    for b in &self.chat {
                        let (fill, align) = match b.role.as_str() {
                            "user" => (Color32::from_rgba_unmultiplied(39, 27, 9, 225), if self.f_layout == "user_right" { egui::Align::RIGHT } else { egui::Align::LEFT }),
                            "system" => (Color32::from_rgba_unmultiplied(26, 31, 44, 190), egui::Align::Center),
                            _ => (Color32::from_rgba_unmultiplied(20, 24, 34, 220), if self.f_layout == "ai_right" { egui::Align::RIGHT } else { egui::Align::LEFT }),
                        };
                        ui.with_layout(egui::Layout::top_down(align), |ui| {
                            Frame::new().fill(fill).corner_radius(CornerRadius::same(10)).stroke(Stroke::new(1.0_f32, bdr)).inner_margin(Margin::symmetric(11, 8)).show(ui, |ui| {
                                if b.role != "system" {
                                    let who = if b.role == "user" { "Tú" } else { &self.f_name };
                                    ui.label(RichText::new(format!("{} {}", who, b.ts)).size(10.5).color(Color32::from_rgb(130, 142, 162)));
                                }
                                ui.label(RichText::new(&b.text).size(self.chat_zoom).color(Color32::from_rgb(241, 244, 249)));
                                if !b.attachments.is_empty() {
                                    ui.label(RichText::new(format!("Adjunto: {}", b.attachments.join(", "))).size(10.5).color(acc));
                                }
                            });
                        });
                        ui.add_space(6.0);
                    }
                });
            }

            ui.add_space(5.0);
            // Barra de utilidades del chat
            ui.horizontal(|ui| {
                if ui.checkbox(&mut self.f_speak_replies, "Leer en voz alta").changed() {
                    self.client.save_config(json!({ "ui": { "chat_speak_replies": self.f_speak_replies } }), self.tx.clone());
                }
                if ui.checkbox(&mut self.f_show_think, "Pensamiento").changed() {
                    self.client.save_config(json!({ "ui": { "chat_show_thinking": self.f_show_think } }), self.tx.clone());
                }
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    if ui.small_button("Copiar").clicked() && !self.last_assistant_text.is_empty() {
                        ui.ctx().copy_text(self.last_assistant_text.clone());
                    }
                    if ui.small_button("Detener voz").clicked() { self.client.action("stop_tts", json!({}), "stop_tts", self.tx.clone()); }
                    if ui.small_button("A+").clicked() { self.chat_zoom = (self.chat_zoom + 1.0).min(20.0); }
                    if ui.small_button("A-").clicked() { self.chat_zoom = (self.chat_zoom - 1.0).max(10.0); }
                    let vl = if self.bubbles_visible { "Ocultar chat" } else { "Mostrar chat" };
                    if ui.small_button(vl).clicked() {
                        self.bubbles_visible = !self.bubbles_visible;
                        self.mandala.showcase_target = if self.bubbles_visible { 0.0 } else { 1.0 };
                        self.client.save_config(json!({ "ui": { "chat_bubbles_visible": self.bubbles_visible } }), self.tx.clone());
                    }
                });
            });

            if !self.attachments.is_empty() {
                ui.horizontal_wrapped(|ui| {
                    let mut remove_i = None;
                    for (i, p) in self.attachments.iter().enumerate() {
                        let name = std::path::Path::new(p).file_name().and_then(|s| s.to_str()).unwrap_or(p);
                        if ui.small_button(format!("{} ×", name)).clicked() { remove_i = Some(i); }
                    }
                    if let Some(i) = remove_i { self.attachments.remove(i); }
                });
            }

            // Compositor
            Frame::new().fill(bg_c).corner_radius(CornerRadius::same(11)).stroke(Stroke::new(1.0_f32, bdr)).inner_margin(Margin::same(6)).show(ui, |ui| {
                ui.horizontal(|ui| {
                    let te = ui.add_sized([ui.available_width() - 220.0, 50.0], egui::TextEdit::multiline(&mut self.composer).hint_text("Escribe un mensaje… (Enter envía, Ctrl+V pega fotos)"));
                    if te.has_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter) && !i.modifiers.shift) {
                        if !self.composer.trim().is_empty() || !self.attachments.is_empty() {
                            self.send_current_message();
                        } else {
                            self.composer.clear();
                        }
                    }
                    ui.vertical(|ui| {
                        ui.horizontal(|ui| {
                            if ui.add_sized([102.0, 24.0], egui::Button::new(RichText::new("Enviar").strong().color(Color32::BLACK)).fill(acc)).clicked() {
                                self.send_current_message();
                            }
                            if ui.button("Cancelar").clicked() { self.client.cancel(self.tx.clone()); }
                        });
                        ui.horizontal(|ui| {
                            if ui.button("Foto").clicked() {
                                if let Some(files) = rfd::FileDialog::new().add_filter("Media", &["png", "jpg", "jpeg", "webp", "mp4"]).pick_files() {
                                    for f in files { self.attachments.push(f.to_string_lossy().to_string()); }
                                }
                            }
                            if ui.button("Archivo").clicked() {
                                if let Some(files) = rfd::FileDialog::new().pick_files() {
                                    for f in files { self.attachments.push(f.to_string_lossy().to_string()); }
                                }
                            }
                            if ui.button("Dictar").clicked() { self.client.action("dictate", json!({}), "dictate", self.tx.clone()); }
                        });
                    });
                });
            });
        });

        self.draw_modals(ctx);
        self.draw_aux_viewports(ctx, now_s);
    }
}

fn main() -> eframe::Result<()> {
    let mut vp = ViewportBuilder::default()
        .with_title("Asistente de IA Local · Studio")
        .with_inner_size([1280.0, 800.0])
        .with_min_inner_size([900.0, 600.0])
        .with_decorations(false);
    if let Some(icon) = load_window_icon() {
        vp = vp.with_icon(icon);
    }
    let opts = eframe::NativeOptions { viewport: vp, ..Default::default() };
    eframe::run_native(
        "Asistente de IA Local",
        opts,
        Box::new(|cc| Ok(Box::new(StudioApp::new(cc)))),
    )
}
