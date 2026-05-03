use sysinfo::{ProcessesToUpdate, System};

use super::config::{CustomApp, KnownApp};

pub struct DetectedApp {
    /// Human-readable name (e.g. "Discord").
    pub name: String,
    /// The actual running process name as reported by the OS.
    pub process_name: String,
    pub check_audio: bool,
}

/// Scans the current process list and returns the first running app that matches
/// a known or custom entry, skipping anything in `ignored`.
pub fn find_active_known_app(
    known: &'static [KnownApp],
    custom: &[CustomApp],
    ignored: &[String],
) -> Option<DetectedApp> {
    let mut sys = System::new();
    sys.refresh_processes(ProcessesToUpdate::All, false);

    let ignored_norm: Vec<String> = ignored.iter().map(|s| normalize(s)).collect();

    for process in sys.processes().values() {
        let raw = process.name().to_string_lossy().into_owned();
        let norm = normalize(&raw);

        if ignored_norm.iter().any(|i| i == &norm) {
            continue;
        }

        // Check built-in known apps first.
        for app in known {
            if app.process_names.iter().any(|p| normalize(p) == norm) {
                return Some(DetectedApp {
                    name: app.name.to_string(),
                    process_name: raw,
                    check_audio: app.check_audio,
                });
            }
        }

        // Check user-defined custom apps (always require audio check).
        for custom_app in custom {
            if custom_app.process_names.iter().any(|p| normalize(p) == norm) {
                return Some(DetectedApp {
                    name: custom_app.name.clone(),
                    process_name: raw,
                    check_audio: true,
                });
            }
        }
    }

    None
}

/// Strips `.exe` suffix and lowercases for cross-platform comparison.
fn normalize(name: &str) -> String {
    name.trim_end_matches(".exe").to_lowercase()
}
