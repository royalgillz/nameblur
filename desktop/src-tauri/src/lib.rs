use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use tauri::{AppHandle, Emitter, Manager, RunEvent, State};

/// What the Python sidecar prints as its first stdout line.
#[derive(Clone, serde::Serialize, serde::Deserialize)]
struct SidecarInfo {
    port: u16,
    token: String,
}

#[derive(Default)]
struct SidecarState {
    info: Mutex<Option<SidecarInfo>>,
    child: Mutex<Option<Child>>,
}

/// Repository root in development (desktop/src-tauri -> repo). The packaged
/// app will ship a frozen sidecar instead; that path is wired up in the
/// packaging phase.
fn project_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .and_then(|p| p.parent())
        .expect("src-tauri sits two levels under the repo root")
        .to_path_buf()
}

fn sidecar_command() -> Command {
    let root = project_root();
    let parent_pid = std::process::id().to_string();

    if let Ok(custom) = std::env::var("NAMEBLUR_PYTHON") {
        let mut cmd = Command::new(custom);
        cmd.args(["-m", "nameblur.cli", "serve", "--parent-pid", &parent_pid]);
        cmd.current_dir(&root);
        return cmd;
    }

    let venv_python = if cfg!(windows) {
        root.join(".venv").join("Scripts").join("python.exe")
    } else {
        root.join(".venv").join("bin").join("python")
    };
    let mut cmd = if venv_python.exists() {
        let mut c = Command::new(venv_python);
        c.args(["-m", "nameblur.cli", "serve", "--parent-pid", &parent_pid]);
        c
    } else {
        // No venv yet: fall back to uv, which will create one.
        let mut c = Command::new("uv");
        c.args(["run", "nameblur", "serve", "--parent-pid", &parent_pid]);
        c
    };
    cmd.current_dir(&root);
    cmd
}

fn spawn_sidecar(app: AppHandle) -> Result<(), String> {
    let mut cmd = sidecar_command();
    cmd.stdout(Stdio::piped()).stderr(Stdio::inherit());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = cmd
        .spawn()
        .map_err(|e| format!("failed to start the processing engine: {e}"))?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "sidecar stdout not captured".to_string())?;

    {
        let state: State<SidecarState> = app.state();
        *state.child.lock().unwrap() = Some(child);
    }

    // The sidecar prints one JSON line ({"port": ..., "token": ...}) once its
    // socket is bound. Keep draining stdout for the life of the process:
    // dropping the pipe makes any later Python stdout write fail with
    // EINVAL on Windows, killing whatever job happened to flush a print.
    std::thread::spawn(move || {
        let reader = BufReader::new(stdout);
        let mut announced = false;
        for line in reader.lines().map_while(Result::ok) {
            if !announced {
                if let Ok(info) = serde_json::from_str::<SidecarInfo>(&line) {
                    let state: State<SidecarState> = app.state();
                    *state.info.lock().unwrap() = Some(info.clone());
                    let _ = app.emit("sidecar-ready", info);
                    announced = true;
                    continue;
                }
            }
            eprintln!("[sidecar] {line}");
        }
    });
    Ok(())
}

fn kill_sidecar(app: &AppHandle) {
    let state: State<SidecarState> = app.state();
    let child = state.child.lock().unwrap().take();
    if let Some(mut child) = child {
        let _ = child.kill();
        let _ = child.wait();
    }
}

/// Frontend polls this until the sidecar handshake has happened (it also
/// listens for the `sidecar-ready` event; whichever fires first wins).
#[tauri::command]
fn sidecar_info(state: State<SidecarState>) -> Option<SidecarInfo> {
    let info = state.info.lock().unwrap().clone();
    info
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(SidecarState::default())
        .invoke_handler(tauri::generate_handler![sidecar_info])
        .setup(|app| {
            spawn_sidecar(app.handle().clone())?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            kill_sidecar(app_handle);
        }
    });
}
