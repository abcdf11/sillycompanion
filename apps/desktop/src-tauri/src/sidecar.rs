use serde::Serialize;
use std::{io::{BufRead, BufReader}, path::PathBuf, process::{Child, Command, Stdio}, sync::Mutex, time::Duration};
use tauri::{AppHandle, Emitter, Manager};

#[derive(Clone, Serialize)]
pub struct SidecarInfo {
    pub port: u16,
    pub token: String,
    pub ready: bool,
    pub state: String,
    pub error: Option<String>,
}

pub struct SidecarState {
    pub info: Mutex<SidecarInfo>,
    child: Mutex<Option<Child>>,
}

impl Default for SidecarState {
    fn default() -> Self {
        Self {
            info: Mutex::new(SidecarInfo { port: 0, token: format!("{}{}", uuid::Uuid::new_v4().simple(), uuid::Uuid::new_v4().simple()), ready: false, state: "starting".into(), error: None }),
            child: Mutex::new(None),
        }
    }
}

#[tauri::command]
pub fn sidecar_info(state: tauri::State<'_, SidecarState>) -> Result<SidecarInfo, String> {
    state.info.lock().map(|info| info.clone()).map_err(|e| e.to_string())
}

fn status(app: &AppHandle, state: &str, error: Option<String>) {
    let shared = app.state::<SidecarState>();
    if let Ok(mut info) = shared.info.lock() {
        info.state = state.into();
        info.ready = state == "ready";
        info.error = error;
        // The authentication token is available only through the command, never an event.
        let _ = app.emit("sidecar://status", serde_json::json!({"state": info.state, "port": info.port, "error": info.error}));
    };
}

pub fn start(app: &AppHandle) -> Result<(), Box<dyn std::error::Error>> {
    let data_dir = app.path().app_data_dir()?;
    std::fs::create_dir_all(&data_dir)?;
    let log_path = data_dir.join("sidecar.log");
    if std::fs::metadata(&log_path).map(|metadata| metadata.len() > 5 * 1024 * 1024).unwrap_or(false) {
        let previous = data_dir.join("sidecar.previous.log");
        if previous.exists() { std::fs::remove_file(&previous)?; }
        std::fs::rename(&log_path, previous)?;
    }
    let log = std::fs::OpenOptions::new().create(true).append(true).open(log_path)?;
    let shared = app.state::<SidecarState>();
    let token = shared.info.lock().map_err(|e| e.to_string())?.token.clone();
    let mut command;
    if cfg!(debug_assertions) {
        let source = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../sidecar").canonicalize()?;
        let python = std::env::var_os("PHOEBE_PYTHON").map(PathBuf::from).unwrap_or_else(|| source.join(if cfg!(windows) { ".venv/Scripts/python.exe" } else { ".venv/bin/python" }));
        command = Command::new(python);
        command.current_dir(source).args(["-m", "phoebe_sidecar"]);
        command.env("PHOEBE_LEGACY_ROOT", PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../.."));
    } else {
        let binary = app.path().resource_dir()?.join("sidecar").join(if cfg!(windows) { "phoebe-sidecar.exe" } else { "phoebe-sidecar" });
        command = Command::new(binary);
    }
    command.args(["--host", "127.0.0.1", "--port", "0", "--data-dir"]).arg(data_dir)
        .env("PHOEBE_SIDECAR_TOKEN", token).env("PYTHONUNBUFFERED", "1")
        .env("PHOEBE_IMPORT_LEGACY", "1")
        .env("PYTHONIOENCODING", "utf-8").env("LITELLM_LOCAL_MODEL_COST_MAP", "True")
        .env("PHOEBE_SUPERVISED", "1")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::from(log));
    #[cfg(windows)] {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    let mut child = command.spawn()?;
    let stdout = child.stdout.take().ok_or("Sidecar stdout unavailable")?;
    *shared.child.lock().map_err(|e| e.to_string())? = Some(child);
    let handle = app.clone();
    std::thread::spawn(move || {
        for line in BufReader::new(stdout).lines() {
            match line {
                Ok(line) => {
                    if let Some(raw) = line.strip_prefix("PHOEBE_SIDECAR_READY ") {
                        if let Ok(value) = serde_json::from_str::<serde_json::Value>(raw) {
                            if let Some(port) = value["port"].as_u64().filter(|p| *p > 0 && *p <= 65535) {
                                if let Ok(mut info) = handle.state::<SidecarState>().info.lock() { info.port = port as u16; }
                                status(&handle, "ready", None);
                            }
                        }
                    }
                }
                Err(_) => break,
            }
        }
        status(&handle, "crashed", Some("The AI sidecar exited. Restart SillyCompanion; check the sidecar environment if this repeats.".into()));
    });
    let handle = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(30));
        let starting = handle.state::<SidecarState>().info.lock().map(|i| i.state == "starting").unwrap_or(false);
        if starting {
            status(&handle, "crashed", Some("Sidecar startup timed out after 30 seconds.".into()));
            stop(&handle);
        }
    });
    Ok(())
}

pub fn fail(app: &AppHandle, error: String) { status(app, "crashed", Some(error)); }

pub fn stop(app: &AppHandle) {
    if let Ok(mut slot) = app.state::<SidecarState>().child.lock() {
        if let Some(mut child) = slot.take() {
            drop(child.stdin.take());
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                let pid = child.id().to_string();
                let _ = Command::new("taskkill")
                    .args(["/F", "/T", "/PID", &pid])
                    .creation_flags(0x08000000)
                    .status();
            }
            let _ = child.kill();
            let _ = child.wait();
        }
    };
}
