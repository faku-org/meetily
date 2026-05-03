pub mod audio;
pub mod config;
pub mod detector;
pub mod events;
pub mod process;

pub use config::UserDetectorConfig;
pub use detector::DetectorHandle;
pub use events::DetectorStatusPayload;

use config::save_config;
use serde::Serialize;
use tauri::{AppHandle, State};

// ─────────────────────────────────────────────────────────────
// Auxiliary type returned by run_detector_check
// ─────────────────────────────────────────────────────────────

#[derive(Debug, Serialize)]
pub struct CheckResult {
    pub app_name: String,
    pub audio_active: bool,
}

// ─────────────────────────────────────────────────────────────
// Tauri commands
// ─────────────────────────────────────────────────────────────

#[tauri::command]
pub async fn start_detector(
    state: State<'_, DetectorHandle>,
    app: AppHandle,
) -> Result<(), String> {
    state.start(app).await
}

#[tauri::command]
pub async fn stop_detector(state: State<'_, DetectorHandle>) -> Result<(), String> {
    state.stop().await
}

#[tauri::command]
pub async fn get_detector_config(
    state: State<'_, DetectorHandle>,
) -> Result<UserDetectorConfig, String> {
    Ok(state.config.read().await.clone())
}

#[tauri::command]
pub async fn update_detector_config(
    config: UserDetectorConfig,
    state: State<'_, DetectorHandle>,
) -> Result<(), String> {
    save_config(&config)?;
    *state.config.write().await = config;
    Ok(())
}

#[tauri::command]
pub async fn get_detector_status(
    state: State<'_, DetectorHandle>,
) -> Result<DetectorStatusPayload, String> {
    Ok(state.get_status().await)
}

/// Executes one poll cycle synchronously and returns what was detected.
/// Intended for the "Test detection" button in settings — does not affect the
/// running loop state.
#[tauri::command]
pub async fn run_detector_check(
    state: State<'_, DetectorHandle>,
) -> Result<Option<CheckResult>, String> {
    Ok(state.run_single_check().await.map(|(name, audio)| CheckResult {
        app_name: name,
        audio_active: audio,
    }))
}
