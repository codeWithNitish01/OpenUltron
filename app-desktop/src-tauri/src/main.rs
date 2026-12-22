#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use tauri::{Manager, WebviewWindow};

fn focus_main(app: &tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

/// No Linux (webkit2gtk), libera microfone/câmera pro painel local:
/// sem isso o getUserMedia do HUD é negado em silêncio.
#[cfg(target_os = "linux")]
fn allow_media(win: &WebviewWindow) {
    use webkit2gtk::glib::ObjectExt;
    use webkit2gtk::{PermissionRequestExt, SettingsExt, UserMediaPermissionRequest, WebViewExt};
    let _ = win.with_webview(|webview| {
        let wv = webview.inner();
        if let Some(settings) = wv.settings() {
            settings.set_enable_media_stream(true);
            settings.set_enable_webrtc(true);
        }
        wv.connect_permission_request(|_wv, req| {
            if req.is::<UserMediaPermissionRequest>() {
                req.allow();
                true
            } else {
                false
            }
        });
    });
}

#[cfg(not(target_os = "linux"))]
fn allow_media(_win: &WebviewWindow) {}

/// O HUD detecta o Tauri (window.__TAURI_INTERNALS__) e só sai da tela
/// "Setting up your local AI..." quando get_setup_status responde
/// phase="ready". Nosso app é só uma janela pro painel local: quem cuida
/// de inferência/servidor são os serviços systemd (ultron-server/hud),
/// então o "setup" aqui é só conferir se a API local responde.
#[tauri::command(async)]
fn get_setup_status() -> serde_json::Value {
    use std::io::{Read, Write};
    let ready = (|| -> bool {
        let addr: std::net::SocketAddr = "127.0.0.1:8000".parse().unwrap();
        let mut stream = match std::net::TcpStream::connect_timeout(
            &addr,
            std::time::Duration::from_millis(800),
        ) {
            Ok(s) => s,
            Err(_) => return false,
        };
        let _ = stream.set_read_timeout(Some(std::time::Duration::from_millis(800)));
        if stream
            .write_all(b"GET /health HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
            .is_err()
        {
            return false;
        }
        let mut buf = [0u8; 64];
        match stream.read(&mut buf) {
            Ok(n) => {
                let head = String::from_utf8_lossy(&buf[..n]);
                head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
            }
            Err(_) => false,
        }
    })();
    serde_json::json!({
        "phase": if ready { "ready" } else { "starting" },
        "detail": if ready { "Servidor local pronto" } else { "Aguardando o ultron-server" },
        "ollama_ready": ready,
        "model_ready": ready,
        "server_ready": ready,
        "error": null,
        "source": "custom",
        "requires_source": false,
    })
}

#[tauri::command]
fn get_api_base() -> String {
    std::env::var("ULTRON_API_BASE").unwrap_or_else(|_| "http://127.0.0.1:8000".into())
}

/// Sem overlay neste app: devolve vazio pro HUD não importar nada.
#[tauri::command]
fn get_overlay_conversation() -> String {
    String::new()
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            get_setup_status,
            get_api_base,
            get_overlay_conversation
        ])
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            // Clicar de novo no menu/orb só traz a janela existente pra frente.
            focus_main(app);
        }))
        .plugin(tauri_plugin_window_state::Builder::default().build())
        .setup(|app| {
            if let Some(win) = app.get_webview_window("main") {
                allow_media(&win);
                if let Ok(url) = std::env::var("ULTRON_APP_URL") {
                    if let Ok(u) = url.parse() {
                        let _ = win.navigate(u);
                    }
                }
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("erro ao abrir o aplicativo do Ultron");
}
