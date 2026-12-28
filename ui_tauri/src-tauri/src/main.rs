#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::Serialize;
use std::env;
use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Emitter, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder,
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

#[derive(Clone, Serialize)]
struct BackendConfig {
    url: String,
    token: String,
}

#[tauri::command]
fn get_backend_config() -> BackendConfig {
    let url = env::var("JARVIS_STUDIO_URL").unwrap_or_else(|_| "http://127.0.0.1:8765".to_string());
    let token = env::var("JARVIS_STUDIO_TOKEN").unwrap_or_default();
    BackendConfig { url, token }
}

#[tauri::command]
fn set_orb_visible(app: tauri::AppHandle, visible: bool) -> Result<(), String> {
    if visible {
        if let Some(win) = app.get_webview_window("orb") {
            let _ = win.show();
            let _ = win.set_always_on_top(true);
        } else if let Ok(win) = WebviewWindowBuilder::new(&app, "orb", WebviewUrl::App("orb.html".into()))
            .title("Orbe")
            .inner_size(64.0, 64.0)
            .decorations(false)
            .transparent(true)
            .always_on_top(true)
            .skip_taskbar(true)
            .resizable(false)
            .build()
        {
            let _ = win.show();
        }
    } else if let Some(win) = app.get_webview_window("orb") {
        let _ = win.hide();
    }
    Ok(())
}

#[tauri::command]
fn set_pilot_visible(app: tauri::AppHandle, visible: bool) -> Result<(), String> {
    if visible {
        if let Some(win) = app.get_webview_window("pilot") {
            let _ = win.set_ignore_cursor_events(true);
            let _ = win.show();
            let _ = win.set_always_on_top(true);
        } else if let Ok(win) = WebviewWindowBuilder::new(&app, "pilot", WebviewUrl::App("pilot.html".into()))
            .title("Piloto HUD")
            .inner_size(456.0, 48.0)
            .decorations(false)
            .transparent(true)
            .always_on_top(true)
            .skip_taskbar(true)
            .resizable(false)
            .build()
        {
            let _ = win.set_ignore_cursor_events(true);
            let _ = win.show();
        }
    } else if let Some(win) = app.get_webview_window("pilot") {
        let _ = win.hide();
    }
    Ok(())
}

#[tauri::command]
fn show_main_window(app: tauri::AppHandle) -> Result<(), String> {
    if let Some(win) = app.get_webview_window("main") {
        reveal_window(&win);
    }
    Ok(())
}

#[tauri::command]
fn update_global_hotkeys(
    app: tauri::AppHandle,
    invoke_hk: String,
    cancel_hk: String,
    pause_hk: String,
    panel_hk: String,
) -> Result<Vec<String>, String> {
    let gs = app.global_shortcut();
    let _ = gs.unregister_all();
    let mut warnings = Vec::new();

    let entries = [
        (invoke_hk, "hotkey_invoke"),
        (cancel_hk, "hotkey_cancel"),
        (pause_hk, "hotkey_pause"),
        (panel_hk, "hotkey_panel"),
    ];

    for (raw, evt_name) in entries {
        let hk = normalize_hotkey(&raw);
        if hk.is_empty() {
            continue;
        }
        let app_handle = app.clone();
        let event = evt_name.to_string();
        let res = gs.on_shortcut(hk.as_str(), move |_app, _sc, ev| {
            if ev.state == ShortcutState::Pressed {
                if event == "hotkey_panel" {
                    if let Some(win) = app_handle.get_webview_window("main") {
                        if win.is_visible().unwrap_or(false) && !win.is_minimized().unwrap_or(false) {
                            let _ = win.hide();
                        } else {
                            reveal_window(&win);
                        }
                    }
                } else {
                    let _ = app_handle.emit(&event, ());
                }
            }
        });
        if let Err(e) = res {
            warnings.push(format!("{} ({}): {}", evt_name, hk, e));
        }
    }
    Ok(warnings)
}

fn normalize_hotkey(s: &str) -> String {
    s.trim()
        .split('+')
        .map(|part| match part.trim().to_lowercase().as_str() {
            "ctrl" | "control" => "Ctrl".to_string(),
            "alt" => "Alt".to_string(),
            "shift" => "Shift".to_string(),
            "win" | "super" | "meta" => "Super".to_string(),
            "space" | "espacio" => "Space".to_string(),
            other => other.to_uppercase(),
        })
        .collect::<Vec<_>>()
        .join("+")
}

fn reveal_window(win: &WebviewWindow) {
    let _ = win.show();
    let _ = win.unminimize();
    let _ = win.set_focus();
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .invoke_handler(tauri::generate_handler![
            get_backend_config,
            set_orb_visible,
            set_pilot_visible,
            show_main_window,
            update_global_hotkeys
        ])
        .setup(|app| {
            // Tray nativo ligero en Rust (arranque instantáneo, 0 hilos Win32 extra en Python)
            let open_i = MenuItem::with_id(app, "open", "Abrir Panel Studio", true, None::<&str>)?;
            let speak_i = MenuItem::with_id(app, "invoke", "Hablar ahora", true, None::<&str>)?;
            let pause_i = MenuItem::with_id(app, "pause", "Pausar / Reanudar voz 24/7", true, None::<&str>)?;
            let cancel_i = MenuItem::with_id(app, "cancel", "Cancelar operación", true, None::<&str>)?;
            let orb_i = MenuItem::with_id(app, "orb", "Mostrar / Ocultar Orbe", true, None::<&str>)?;
            let sep = PredefinedMenuItem::separator(app)?;
            let quit_i = MenuItem::with_id(app, "quit", "Salir", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open_i, &speak_i, &pause_i, &cancel_i, &orb_i, &sep, &quit_i])?;

            if let Some(icon) = app.default_window_icon().cloned() {
                let _tray = TrayIconBuilder::new()
                    .icon(icon)
                    .tooltip("Asistente de IA Local")
                    .menu(&menu)
                    .show_menu_on_left_click(false)
                    .on_menu_event(|app, ev| match ev.id.as_ref() {
                        "open" => {
                            if let Some(win) = app.get_webview_window("main") {
                                reveal_window(&win);
                            }
                        }
                        "invoke" => {
                            let _ = app.emit("hotkey_invoke", ());
                        }
                        "pause" => {
                            let _ = app.emit("hotkey_pause", ());
                        }
                        "cancel" => {
                            let _ = app.emit("hotkey_cancel", ());
                        }
                        "orb" => {
                            if let Some(orb) = app.get_webview_window("orb") {
                                if orb.is_visible().unwrap_or(false) {
                                    let _ = orb.hide();
                                } else {
                                    let _ = orb.show();
                                    let _ = orb.set_always_on_top(true);
                                }
                            }
                        }
                        "quit" => {
                            app.exit(0);
                        }
                        _ => {}
                    })
                    .on_tray_icon_event(|tray, ev| {
                        if let TrayIconEvent::Click {
                            button: MouseButton::Left,
                            button_state: MouseButtonState::Up,
                            ..
                        } = ev
                        {
                            let app = tray.app_handle();
                            if let Some(win) = app.get_webview_window("main") {
                                reveal_window(&win);
                            }
                        }
                    })
                    .build(app)?;
            }

            // Interceptar cierre de ventana main -> minimizar a bandeja para voz 24/7 o cerrar limpio si no hay tray
            if let Some(win) = app.get_webview_window("main") {
                let win_c = win.clone();
                win.on_window_event(move |event| {
                    if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                        // Permitimos cierre real con "Salir" en tray; botón X oculta a tray solo si se desea
                        // Por seguridad de limpieza sin procesos huérfanos, cerramos limpio al cerrar ventana.
                        let _ = api;
                        let _ = win_c.close();
                    }
                });
            }

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error al iniciar Asistente de IA Local (Tauri v2)");
}
