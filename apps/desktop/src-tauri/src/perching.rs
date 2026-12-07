//! Native window-geometry adapter for titlebar perching.
//! Reads only anonymous window bounding boxes (no window titles or screen pixels).

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SurfaceRect {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct WorkArea {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PerchTarget {
    pub x: i32,
    pub y: i32,
    pub surface: &'static str,
}

/// Compute a safe perch position sitting on top of ``surface`` inside ``work_area``.
/// Returns ``None`` when the target window is too small or lacks headroom (e.g. maximized).
pub fn compute_perch_target(
    surface: SurfaceRect,
    pet_width: i32,
    pet_height: i32,
    feet_inset: i32,
    work_area: WorkArea,
) -> Option<PerchTarget> {
    let win_w = surface.right - surface.left;
    let win_h = surface.bottom - surface.top;
    if win_w < 180 || win_h < 80 || pet_width <= 0 || pet_height <= 0 {
        return None;
    }
    if surface.right <= work_area.left || surface.left >= work_area.right {
        return None;
    }
    if surface.top < work_area.top || surface.top > work_area.bottom - 48 {
        return None;
    }

    let y = surface.top - pet_height + feet_inset;
    // Require headroom above the window's top edge so maximized windows don't clip the pet.
    if y < work_area.top - 12 {
        return None;
    }

    let min_x = surface.left.max(work_area.left);
    let max_x = (surface.right - pet_width).min(work_area.right - pet_width);
    let x = if max_x >= min_x {
        (surface.right - pet_width - 28).clamp(min_x, max_x)
    } else {
        let wa_max = (work_area.right - pet_width).max(work_area.left);
        surface.left.clamp(work_area.left, wa_max)
    };

    Some(PerchTarget { x, y, surface: "titlebar" })
}

#[cfg(windows)]
pub fn foreground_window_rect(own_pid: u32) -> Option<SurfaceRect> {
    #[repr(C)]
    struct Rect {
        left: i32,
        top: i32,
        right: i32,
        bottom: i32,
    }

    #[link(name = "user32")]
    extern "system" {
        fn GetForegroundWindow() -> isize;
        fn IsWindowVisible(hwnd: isize) -> i32;
        fn IsIconic(hwnd: isize) -> i32;
        fn GetWindowThreadProcessId(hwnd: isize, lpdw_process_id: *mut u32) -> u32;
        fn GetWindowRect(hwnd: isize, lp_rect: *mut Rect) -> i32;
    }

    unsafe {
        let hwnd = GetForegroundWindow();
        if hwnd == 0 || IsWindowVisible(hwnd) == 0 || IsIconic(hwnd) != 0 {
            return None;
        }
        let mut pid: u32 = 0;
        GetWindowThreadProcessId(hwnd, &mut pid);
        if pid == 0 || pid == own_pid {
            return None;
        }
        let mut r = Rect { left: 0, top: 0, right: 0, bottom: 0 };
        if GetWindowRect(hwnd, &mut r) == 0 {
            return None;
        }
        if r.right <= r.left || r.bottom <= r.top {
            return None;
        }
        Some(SurfaceRect { left: r.left, top: r.top, right: r.right, bottom: r.bottom })
    }
}

#[cfg(not(windows))]
pub fn foreground_window_rect(_own_pid: u32) -> Option<SurfaceRect> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn perches_on_valid_titlebar_and_clamps_within_work_area() {
        let work = WorkArea { left: 0, top: 0, right: 1920, bottom: 1040 };
        let win = SurfaceRect { left: 200, top: 520, right: 1200, bottom: 980 };
        let target = compute_perch_target(win, 360, 480, 44, work).expect("should perch");
        assert_eq!(target.surface, "titlebar");
        assert_eq!(target.y, 520 - 480 + 44);
        assert!(target.x >= win.left && target.x <= win.right - 360);
    }

    #[test]
    fn supports_negative_and_secondary_monitor_coordinates() {
        let work = WorkArea { left: -1920, top: 0, right: 0, bottom: 1040 };
        let win = SurfaceRect { left: -1600, top: 550, right: -400, bottom: 980 };
        let target = compute_perch_target(win, 360, 480, 44, work).expect("secondary monitor perch");
        assert!(target.x >= -1600 && target.x <= -400 - 360);
    }

    #[test]
    fn rejects_maximized_window_without_headroom_and_tiny_windows() {
        let work = WorkArea { left: 0, top: 0, right: 1920, bottom: 1040 };
        let maximized = SurfaceRect { left: 0, top: 0, right: 1920, bottom: 1040 };
        assert_eq!(compute_perch_target(maximized, 360, 480, 44, work), None);

        let tiny = SurfaceRect { left: 300, top: 520, right: 420, bottom: 650 };
        assert_eq!(compute_perch_target(tiny, 360, 480, 44, work), None);
    }
}
