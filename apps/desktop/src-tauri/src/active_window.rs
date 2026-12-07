//! Opt-in foreground-window title sharing (for app-change triggers and `{{active_window}}`).
//!
//! Off by default. While off, the watcher thread only checks a flag once per second. While on,
//! it reads the foreground window title (never the companion's own windows), drops sensitive
//! titles to a placeholder, waits until a title has been stable for two polls (alt-tab flicker
//! is ignored) and emits `pet://active-window` to the pet window, which forwards it to the
//! sidecar. The sidecar filters again and enforces the setting and Blindfold itself.

use std::{
    sync::atomic::{AtomicBool, Ordering},
    time::Duration,
};
use tauri::{AppHandle, Emitter, Manager, WebviewWindow};

pub const PRIVATE_PLACEHOLDER: &str = "a private window";
const MAX_TITLE_CHARS: usize = 200;
const STABLE_POLLS: u32 = 2;

/// Same list as the sidecar's `privacy.py`; keywords must start a word.
const SENSITIVE_KEYWORDS: &[&str] = &[
    "password", "1password", "bitwarden", "keepass", "lastpass", "dashlane", "proton pass", "keychain",
    "credential", "incognito", "inprivate", "private browsing", "private window", "bank", "banking",
    "paypal", "wallet", "checkout", "payment", "sign in", "sign-in", "signin", "log in", "login",
    "two-factor", "2fa", "authenticator", "verification code", "one-time code", "otp", "recovery code",
    "secret",
];
const OWN_WINDOW_MARKERS: &[&str] = &["sillycompanion", "phoebe chubby", "phoebe studio"];

#[derive(Default)]
pub struct ActiveWindowState {
    sharing: AtomicBool,
}

#[tauri::command]
pub fn set_active_window_sharing(
    window: WebviewWindow,
    state: tauri::State<'_, ActiveWindowState>,
    enabled: bool,
) -> Result<(), String> {
    if window.label() != "pet" {
        return Err("Only the pet may change active-window sharing".into());
    }
    state.sharing.store(enabled, Ordering::Relaxed);
    Ok(())
}

fn starts_word(haystack: &str, at: usize) -> bool {
    at == 0 || !haystack[..at].chars().next_back().is_some_and(|c| c.is_ascii_alphanumeric())
}

pub fn is_sensitive(title: &str) -> bool {
    let low = title.to_lowercase();
    SENSITIVE_KEYWORDS.iter().any(|kw| low.match_indices(kw).any(|(at, _)| starts_word(&low, at)))
}

/// `None` = report nothing (empty / own window); otherwise the title or the placeholder.
pub fn filter_title(raw: &str) -> Option<String> {
    let cleaned: String = raw.chars().map(|c| if c.is_control() { ' ' } else { c }).collect();
    let collapsed = cleaned.split_whitespace().collect::<Vec<_>>().join(" ");
    let title: String = collapsed.chars().take(MAX_TITLE_CHARS).collect();
    if title.is_empty() {
        return None;
    }
    let low = title.to_lowercase();
    if OWN_WINDOW_MARKERS.iter().any(|m| low.contains(m)) {
        return None;
    }
    if is_sensitive(&title) {
        return Some(PRIVATE_PLACEHOLDER.to_string());
    }
    Some(title)
}

/// Debounces candidates: a title is reported once it was seen `STABLE_POLLS` times in a row.
#[derive(Default)]
pub struct Debouncer {
    candidate: Option<String>,
    seen: u32,
    reported: Option<String>,
}

impl Debouncer {
    pub fn push(&mut self, title: Option<String>) -> Option<String> {
        if title == self.candidate {
            self.seen = self.seen.saturating_add(1);
        } else {
            self.candidate = title;
            self.seen = 1;
        }
        if self.seen >= STABLE_POLLS && self.candidate.is_some() && self.candidate != self.reported {
            self.reported = self.candidate.clone();
            return self.reported.clone();
        }
        None
    }

    pub fn reset(&mut self) {
        *self = Self::default();
    }
}

pub fn start(app: AppHandle) {
    std::thread::spawn(move || {
        let own_pid = std::process::id();
        let mut debouncer = Debouncer::default();
        loop {
            std::thread::sleep(Duration::from_secs(1));
            let Some(pet) = app.get_webview_window("pet") else { break };
            if !app.state::<ActiveWindowState>().sharing.load(Ordering::Relaxed) {
                debouncer.reset();
                continue;
            }
            let title = foreground_window_title(own_pid).and_then(|t| filter_title(&t));
            if let Some(report) = debouncer.push(title) {
                let _ = pet.emit("pet://active-window", serde_json::json!({ "title": report }));
            }
        }
    });
}

#[cfg(windows)]
fn foreground_window_title(own_pid: u32) -> Option<String> {
    #[link(name = "user32")]
    extern "system" {
        fn GetForegroundWindow() -> isize;
        fn GetWindowThreadProcessId(hwnd: isize, lpdw_process_id: *mut u32) -> u32;
        fn GetWindowTextLengthW(hwnd: isize) -> i32;
        fn GetWindowTextW(hwnd: isize, buffer: *mut u16, max_count: i32) -> i32;
    }
    unsafe {
        let hwnd = GetForegroundWindow();
        if hwnd == 0 {
            return None;
        }
        let mut pid: u32 = 0;
        GetWindowThreadProcessId(hwnd, &mut pid);
        if pid == 0 || pid == own_pid {
            return None;
        }
        let len = GetWindowTextLengthW(hwnd);
        if len <= 0 {
            return None;
        }
        let mut buffer = vec![0u16; (len as usize).min(1024) + 1];
        let copied = GetWindowTextW(hwnd, buffer.as_mut_ptr(), buffer.len() as i32);
        if copied <= 0 {
            return None;
        }
        Some(String::from_utf16_lossy(&buffer[..copied as usize]))
    }
}

#[cfg(not(windows))]
fn foreground_window_title(_own_pid: u32) -> Option<String> {
    None // macOS/Linux adapters are future work; sharing simply reports nothing there
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn filters_sensitive_own_and_empty_titles() {
        assert_eq!(filter_title("Bitwarden — Vault"), Some(PRIVATE_PLACEHOLDER.into()));
        assert_eq!(filter_title("Sign in - Google Accounts"), Some(PRIVATE_PLACEHOLDER.into()));
        assert_eq!(filter_title("Online Banking | MyBank"), Some(PRIVATE_PLACEHOLDER.into()));
        assert_eq!(filter_title("SillyCompanion"), None);
        assert_eq!(filter_title("   "), None);
        assert_eq!(filter_title("Hotpot recipes - Chrome"), Some("Hotpot recipes - Chrome".into()));
        assert_eq!(filter_title("main.rs\t- VS  Code"), Some("main.rs - VS Code".into()));
        assert_eq!(filter_title(&"x".repeat(500)).map(|t| t.chars().count()), Some(MAX_TITLE_CHARS));
    }

    #[test]
    fn debouncer_ignores_flicker_and_repeats() {
        let mut d = Debouncer::default();
        assert_eq!(d.push(Some("Editor".into())), None);
        assert_eq!(d.push(Some("Editor".into())), Some("Editor".into()));
        assert_eq!(d.push(Some("Editor".into())), None); // no repeat
        assert_eq!(d.push(Some("Alt-tab".into())), None); // one-poll flicker
        assert_eq!(d.push(Some("Editor".into())), None); // back to the reported one
        assert_eq!(d.push(Some("Game".into())), None);
        assert_eq!(d.push(Some("Game".into())), Some("Game".into()));
        assert_eq!(d.push(None), None);
    }
}
