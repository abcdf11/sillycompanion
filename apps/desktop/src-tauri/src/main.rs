#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod active_window;
mod clickthrough;
mod perching;
mod sidecar;

use tauri::{menu::{Menu, MenuItem}, tray::TrayIconBuilder, Manager};

#[tauri::command]
fn toggle_studio(app: tauri::AppHandle) -> Result<(), String> {
    let window = app.get_webview_window("studio").ok_or("Studio window unavailable")?;
    if window.is_visible().map_err(|e| e.to_string())? {
        window.hide().map_err(|e| e.to_string())
    } else {
        window.show().map_err(|e| e.to_string())?;
        window.unminimize().map_err(|e| e.to_string())?;
        window.set_focus().map_err(|e| e.to_string())
    }
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("studio") { let _ = window.show(); let _ = window.set_focus(); }
        }))
        .manage(sidecar::SidecarState::default())
        .manage(clickthrough::HitTestState::default())
        .manage(active_window::ActiveWindowState::default())
        .invoke_handler(tauri::generate_handler![sidecar::sidecar_info, clickthrough::set_hit_regions, clickthrough::set_clickthrough_enabled, clickthrough::configure_pet, clickthrough::reset_pet, active_window::set_active_window_sharing, toggle_studio])
        .setup(|app| {
            let studio = MenuItem::with_id(app, "studio", "Open / hide SillyCompanion", true, None::<&str>)?;
            let pet = MenuItem::with_id(app, "pet", "Show / hide Companion Pet", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit SillyCompanion", true, None::<&str>)?;
            let reset = MenuItem::with_id(app, "reset", "Bring Companion home", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&studio, &pet, &reset, &quit])?;
            let mut tray = TrayIconBuilder::new().tooltip("SillyCompanion").menu(&menu);
            if let Some(icon) = app.default_window_icon() { tray = tray.icon(icon.clone()); }
            tray.on_menu_event(|app, event| match event.id.as_ref() {
                "studio" => { let _ = toggle_studio(app.clone()); }
                "pet" => if let Some(window) = app.get_webview_window("pet") {
                    let _ = if window.is_visible().unwrap_or(false) { window.hide() } else { window.show() };
                },
                "quit" => {
                    sidecar::stop(app);
                    app.exit(0);
                }
                "reset" => { let _ = clickthrough::reset_pet(app.clone()); }
                _ => (),
            }).build(app)?;
            if let Some(pet) = app.get_webview_window("pet") {
                if let Some(monitor) = pet.primary_monitor()? {
                    let scale = monitor.scale_factor();
                    let p = monitor.position();
                    let size = monitor.size();
                    pet.set_position(tauri::PhysicalPosition::new(p.x + size.width as i32 - (420.0 * scale) as i32, p.y + size.height as i32 - (680.0 * scale) as i32))?;
                }
                pet.set_ignore_cursor_events(true)?;
                pet.show()?;
            }
            clickthrough::start(app.handle().clone());
            active_window::start(app.handle().clone());
            if let Err(error) = sidecar::start(app.handle()) { sidecar::fail(app.handle(), format!("Cannot start AI sidecar: {error}")); }
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "studio" {
                if let tauri::WindowEvent::CloseRequested { api, .. } = event { api.prevent_close(); let _ = window.hide(); }
            }
        })
        .build(tauri::generate_context!())
        .expect("Could not initialize SillyCompanion");
    app.run(|app, event| if let tauri::RunEvent::Exit = event { sidecar::stop(app); });
}
