//! Cliente HTTP + SSE ultraligero en hilos nativos (sin Tokio / async bloat) hacia `127.0.0.1`.

use serde_json::{json, Value};
use std::io::{BufRead, BufReader};
use std::sync::mpsc::Sender;
use std::thread;
use std::time::Duration;

#[derive(Clone)]
pub struct ApiClient {
    pub base_url: String,
    pub token: String,
    pub ctx: Option<egui::Context>,
}

pub enum BackendMsg {
    Bootstrap(Value),
    BootstrapErr(String),
    LogoBytes(Vec<u8>),
    Sse { event: String, data: Value },
    ActionResult { tag: String, data: Value },
    ConfigSaved(Value),
    Error(String),
}

impl ApiClient {
    pub fn from_env() -> Self {
        let url = std::env::var("JARVIS_STUDIO_URL")
            .unwrap_or_else(|_| "http://127.0.0.1:8765".to_string())
            .trim_end_matches('/')
            .to_string();
        let token = std::env::var("JARVIS_STUDIO_TOKEN").unwrap_or_default();
        Self { base_url: url, token, ctx: None }
    }

    pub fn with_ctx(mut self, ctx: egui::Context) -> Self {
        self.ctx = Some(ctx);
        self
    }

    fn wake(&self) {
        if let Some(ctx) = &self.ctx {
            ctx.request_repaint();
        }
    }

    fn auth_hdr(&self) -> String {
        format!("Bearer {}", self.token)
    }

    pub fn fetch_bootstrap(&self, tx: Sender<BackendMsg>) {
        let cli = self.clone();
        thread::spawn(move || {
            let url = format!("{}/api/studio/bootstrap", cli.base_url);
            let mut req = ureq::get(&url).timeout(Duration::from_secs(20));
            if !cli.token.is_empty() {
                req = req.set("Authorization", &cli.auth_hdr());
            }
            match req.call() {
                Ok(resp) => match resp.into_json::<Value>() {
                    Ok(v) => { let _ = tx.send(BackendMsg::Bootstrap(v)); cli.wake(); }
                    Err(e) => { let _ = tx.send(BackendMsg::BootstrapErr(e.to_string())); cli.wake(); }
                },
                Err(e) => { let _ = tx.send(BackendMsg::BootstrapErr(e.to_string())); cli.wake(); }
            }
        });
    }

    pub fn fetch_logo(&self, tx: Sender<BackendMsg>) {
        let cli = self.clone();
        thread::spawn(move || {
            let url = format!("{}/api/studio/logo.png", cli.base_url);
            let mut req = ureq::get(&url).timeout(Duration::from_secs(10));
            if !cli.token.is_empty() {
                req = req.set("Authorization", &cli.auth_hdr());
            }
            if let Ok(resp) = req.call() {
                let mut buf = Vec::new();
                if std::io::Read::read_to_end(&mut resp.into_reader(), &mut buf).is_ok() && !buf.is_empty() {
                    let _ = tx.send(BackendMsg::LogoBytes(buf));
                    cli.wake();
                }
            }
        });
    }

    pub fn start_sse(&self, tx: Sender<BackendMsg>) {
        let cli = self.clone();
        thread::spawn(move || {
            let url = format!("{}/api/studio/events", cli.base_url);
            loop {
                let mut req = ureq::get(&url);
                if !cli.token.is_empty() {
                    req = req.set("Authorization", &cli.auth_hdr());
                }
                if let Ok(resp) = req.call() {
                    let reader = BufReader::new(resp.into_reader());
                    let mut event = String::from("message");
                    let mut data = String::new();
                    for line in reader.lines() {
                        let Ok(line) = line else { break };
                        if line.is_empty() {
                            if !data.is_empty() {
                                if let Ok(v) = serde_json::from_str::<Value>(&data) {
                                    if tx.send(BackendMsg::Sse { event: event.clone(), data: v }).is_err() {
                                        return;
                                    }
                                    cli.wake();
                                }
                                data.clear();
                                event = "message".to_string();
                            }
                            continue;
                        }
                        if line.starts_with(':') { continue; }
                        if let Some(rest) = line.strip_prefix("event:") {
                            event = rest.trim().to_string();
                        } else if let Some(rest) = line.strip_prefix("data:") {
                            if !data.is_empty() { data.push('\n'); }
                            data.push_str(rest.trim());
                        }
                    }
                }
                thread::sleep(Duration::from_millis(1200));
            }
        });
    }

    pub fn post_json(&self, path: &str, body: Value, tag: &str, tx: Sender<BackendMsg>) {
        let cli = self.clone();
        let path = path.to_string();
        let tag = tag.to_string();
        thread::spawn(move || {
            let url = format!("{}{}", cli.base_url, path);
            let mut req = ureq::post(&url)
                .set("Content-Type", "application/json")
                .timeout(Duration::from_secs(30));
            if !cli.token.is_empty() {
                req = req.set("Authorization", &cli.auth_hdr());
            }
            match req.send_json(body) {
                Ok(resp) => {
                    if let Ok(v) = resp.into_json::<Value>() {
                        if path == "/api/studio/config" {
                            let _ = tx.send(BackendMsg::ConfigSaved(v));
                        } else {
                            let _ = tx.send(BackendMsg::ActionResult { tag, data: v });
                        }
                        cli.wake();
                    }
                }
                Err(e) => { let _ = tx.send(BackendMsg::Error(format!("{}: {}", path, e))); cli.wake(); }
            }
        });
    }

    pub fn action(&self, action: &str, params: Value, tag: &str, tx: Sender<BackendMsg>) {
        self.post_json("/api/studio/action", json!({ "action": action, "params": params }), tag, tx);
    }

    pub fn send_chat(&self, text: &str, attachments: Vec<String>, tx: Sender<BackendMsg>) {
        self.post_json("/api/studio/chat", json!({ "text": text, "attachments": attachments }), "chat", tx);
    }

    pub fn cancel(&self, tx: Sender<BackendMsg>) {
        self.post_json("/api/studio/cancel", json!({}), "cancel", tx);
    }

    pub fn save_config(&self, patch: Value, tx: Sender<BackendMsg>) {
        self.post_json("/api/studio/config", patch, "config", tx);
    }
}
