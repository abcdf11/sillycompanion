use serde::Deserialize;
use std::{sync::{atomic::{AtomicBool, Ordering}, Mutex}, time::Duration};
use tauri::{AppHandle, Manager, WebviewWindow};

#[derive(Clone, Deserialize)]
pub struct AlphaMask { cols: usize, rows: usize, data: Vec<u8> }

#[derive(Clone, Deserialize)]
pub struct HitRegion { x: f64, y: f64, width: f64, height: f64, mask: Option<AlphaMask> }

impl HitRegion {
    fn contains(&self, x: f64, y: f64) -> bool {
        if x < self.x || y < self.y || x >= self.x + self.width || y >= self.y + self.height { return false; }
        match &self.mask {
            None => true,
            Some(mask) => {
                let col = ((x - self.x) / self.width * mask.cols as f64) as usize;
                let row = ((y - self.y) / self.height * mask.rows as f64) as usize;
                mask.data.get(row * mask.cols + col).is_some_and(|alpha| *alpha > 16)
            }
        }
    }
}

pub struct HitTestState {
    rects: Mutex<Vec<HitRegion>>,
    enabled: AtomicBool,
    roam: AtomicBool,
    perch: AtomicBool,
    reduced_motion: AtomicBool,
}
impl Default for HitTestState {
    fn default() -> Self {
        Self {
            rects: Mutex::new(Vec::new()),
            enabled: AtomicBool::new(true),
            roam: AtomicBool::new(false),
            perch: AtomicBool::new(false),
            reduced_motion: AtomicBool::new(false),
        }
    }
}

#[tauri::command]
pub fn configure_pet(
    window: WebviewWindow,
    state: tauri::State<'_, HitTestState>,
    roam: bool,
    always_on_top: bool,
    perch: Option<bool>,
    reduced_motion: Option<bool>,
) -> Result<(), String> {
    if window.label() != "pet" { return Err("Only the pet may configure its window".into()); }
    state.roam.store(roam, Ordering::Relaxed);
    if let Some(p) = perch { state.perch.store(p, Ordering::Relaxed); }
    if let Some(rm) = reduced_motion { state.reduced_motion.store(rm, Ordering::Relaxed); }
    window.set_always_on_top(always_on_top).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn reset_pet(app: AppHandle) -> Result<(), String> {
    let window = app.get_webview_window("pet").ok_or("Pet unavailable")?;
    let monitor = window.primary_monitor().map_err(|e| e.to_string())?.ok_or("Monitor unavailable")?;
    let area = monitor.work_area();
    let size = window.outer_size().map_err(|e| e.to_string())?;
    window.set_position(tauri::PhysicalPosition::new(area.position.x + area.size.width.saturating_sub(size.width) as i32 - 16, area.position.y + area.size.height.saturating_sub(size.height) as i32 - 12)).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn set_hit_regions(window: WebviewWindow, state: tauri::State<'_, HitTestState>, rects: Vec<HitRegion>) -> Result<(), String> {
    if window.label() != "pet" { return Err("Only the pet may publish hit regions".into()); }
    if rects.len() > 32 || rects.iter().any(|r| {
        ![r.x, r.y, r.width, r.height].iter().all(|v| v.is_finite()) || r.width <= 0.0 || r.height <= 0.0 ||
        r.mask.as_ref().is_some_and(|m| m.cols == 0 || m.rows == 0 || m.cols > 128 || m.rows > 128 || m.data.len() != m.cols * m.rows)
    }) { return Err("Invalid hit regions".into()); }
    *state.rects.lock().map_err(|e| e.to_string())? = rects;
    Ok(())
}

#[tauri::command]
pub fn set_clickthrough_enabled(window: WebviewWindow, state: tauri::State<'_, HitTestState>, enabled: bool) -> Result<(), String> {
    if window.label() != "pet" { return Err("Only the pet may change hit testing".into()); }
    state.enabled.store(enabled, Ordering::Relaxed);
    if !enabled { window.set_ignore_cursor_events(false).map_err(|e| e.to_string())?; }
    Ok(())
}

pub fn start(app: AppHandle) {
    std::thread::spawn(move || {
        use tauri::Emitter;
        let origin_time = std::time::Instant::now();
        let mut last = None;
        let mut next_hop = 8.0;
        let mut motion: Option<(f64, f64, f64, f64, f64)> = None;
        let mut last_look = (99.0_f64, 99.0_f64, false, false);
        let mut perched_now = false;
        let mut last_perch_check = -10.0_f64;
        let own_pid = std::process::id();
        loop {
            std::thread::sleep(Duration::from_millis(50));
            let Some(window) = app.get_webview_window("pet") else { break; };
            if !window.is_visible().unwrap_or(false) { continue; }
            let state = app.state::<HitTestState>();
            let now = origin_time.elapsed().as_secs_f64();
            if let (Ok(cursor), Ok(position), Ok(size), Ok(scale)) = (window.cursor_position(), window.inner_position(), window.inner_size(), window.scale_factor()) {
                let inside = cursor.x >= position.x as f64 && cursor.y >= position.y as f64 && cursor.x < (position.x as f64 + size.width as f64) && cursor.y < (position.y as f64 + size.height as f64);
                let reduced = state.reduced_motion.load(Ordering::Relaxed);
                let want_perch = state.perch.load(Ordering::Relaxed) && state.enabled.load(Ordering::Relaxed) && !inside && !reduced;
                let can_roam = state.roam.load(Ordering::Relaxed) && state.enabled.load(Ordering::Relaxed) && !inside && !reduced && !want_perch;

                if want_perch && motion.is_none() && (now - last_perch_check) >= 0.45 {
                    last_perch_check = now;
                    let mut found_target = None;
                    if let Some(surface) = crate::perching::foreground_window_rect(own_pid) {
                        if let Ok(monitors) = window.available_monitors() {
                            let feet_inset = (24.0 * scale) as i32;
                            for m in monitors {
                                let area = m.work_area();
                                let wa = crate::perching::WorkArea {
                                    left: area.position.x,
                                    top: area.position.y,
                                    right: area.position.x + area.size.width as i32,
                                    bottom: area.position.y + area.size.height as i32,
                                };
                                if let Some(target) = crate::perching::compute_perch_target(surface, size.width as i32, size.height as i32, feet_inset, wa) {
                                    found_target = Some(target);
                                    break;
                                }
                            }
                        }
                    }
                    if let Some(target) = found_target {
                        perched_now = true;
                        if (position.x - target.x).abs() > 14 || (position.y - target.y).abs() > 14 {
                            motion = Some((position.x as f64, position.y as f64, target.x as f64, target.y as f64, now));
                        }
                    } else if perched_now {
                        perched_now = false;
                        if let Ok(Some(monitor)) = window.current_monitor() {
                            let area = monitor.work_area();
                            let floor_y = (area.position.y + area.size.height as i32 - size.height as i32 - (10.0 * scale) as i32) as f64;
                            let floor_x = (position.x as f64).clamp(area.position.x as f64 + 12.0 * scale, (area.position.x + area.size.width as i32 - size.width as i32) as f64 - 12.0 * scale);
                            motion = Some((position.x as f64, position.y as f64, floor_x, floor_y, now));
                        }
                    }
                } else if !want_perch {
                    perched_now = false;
                }

                if !can_roam && !want_perch { motion = None; next_hop = now + 8.0; }
                if can_roam && motion.is_none() && now >= next_hop {
                    if let Ok(Some(monitor)) = window.current_monitor() {
                        let area = monitor.work_area();
                        let random = (uuid::Uuid::new_v4().as_u128() % 1000) as f64 / 1000.0;
                        let min_x = area.position.x as f64 + 12.0 * scale;
                        let max_x = (area.position.x as f64 + area.size.width as f64 - size.width as f64 - 12.0 * scale).max(min_x);
                        let target_x = (position.x as f64 + (random - 0.5) * 420.0 * scale).clamp(min_x, max_x);
                        let target_y = area.position.y as f64 + area.size.height as f64 - size.height as f64 - 10.0 * scale;
                        motion = Some((position.x as f64, position.y as f64, target_x, target_y, now));
                    }
                }
                if let Some((x, y, tx, ty, started)) = motion {
                    let progress = ((now - started) / 0.8).clamp(0.0, 1.0);
                    let ease = progress * progress * (3.0 - 2.0 * progress);
                    let _ = window.set_position(tauri::PhysicalPosition::new((x + (tx - x) * ease) as i32, (y + (ty - y) * ease - (progress * std::f64::consts::PI).sin() * 25.0 * scale) as i32));
                    if progress >= 1.0 { motion = None; next_hop = now + 8.0 + (uuid::Uuid::new_v4().as_u128() % 600) as f64 / 100.0; }
                }
                let look_x = ((cursor.x - position.x as f64 - size.width as f64 / 2.0) / (520.0 * scale)).clamp(-1.0, 1.0);
                let look_y = ((cursor.y - position.y as f64 - size.height as f64 * 0.65) / (420.0 * scale)).clamp(-1.0, 1.0);
                let walking = motion.is_some();
                if (look_x - last_look.0).abs() > 0.025 || (look_y - last_look.1).abs() > 0.025 || walking != last_look.2 || perched_now != last_look.3 {
                    let surface_name = if perched_now { "titlebar" } else { "floor" };
                    let _ = window.emit("pet://motion", serde_json::json!({"x": look_x, "y": look_y, "walking": walking, "perched": perched_now, "surface": surface_name}));
                    last_look = (look_x, look_y, walking, perched_now);
                }
            }
            let ignore = if !state.enabled.load(Ordering::Relaxed) { false } else {
                match (window.cursor_position(), window.inner_position(), window.scale_factor(), state.rects.lock()) {
                    (Ok(cursor), Ok(origin), Ok(scale), Ok(rects)) => {
                        let x = (cursor.x - origin.x as f64) / scale;
                        let y = (cursor.y - origin.y as f64) / scale;
                        !rects.iter().any(|r| r.contains(x, y))
                    }
                    _ => false, // recover interaction on a native query failure
                }
            };
            if last != Some(ignore) && window.set_ignore_cursor_events(ignore).is_ok() { last = Some(ignore); }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn alpha_hit_testing_passes_through_transparent_pixels() {
        let region = HitRegion { x: 10.0, y: 20.0, width: 100.0, height: 100.0,
            mask: Some(AlphaMask { cols: 2, rows: 2, data: vec![0, 255, 255, 0] }) };
        assert!(!region.contains(20.0, 30.0));
        assert!(region.contains(70.0, 30.0));
        assert!(!region.contains(110.0, 30.0));
    }
}
