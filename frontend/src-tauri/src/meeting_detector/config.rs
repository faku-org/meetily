use serde::{Deserialize, Serialize};

pub struct KnownApp {
    pub name: &'static str,
    pub process_names: &'static [&'static str],
    /// If true, process presence alone is not enough — mic must be active too.
    pub check_audio: bool,
}

pub static KNOWN_APPS: &[KnownApp] = &[
    KnownApp {
        name: "Discord",
        process_names: &["Discord", "discord"],
        check_audio: true,
    },
    KnownApp {
        name: "WhatsApp",
        process_names: &["WhatsApp", "WhatsAppDesktop", "com.whatsapp.WhatsApp"],
        check_audio: true,
    },
    KnownApp {
        name: "Zoom",
        process_names: &["zoom", "Zoom", "ZoomPhone", "zoom.us"],
        check_audio: true,
    },
    KnownApp {
        name: "Microsoft Teams",
        process_names: &["Teams", "ms-teams", "MSTeams", "msteams"],
        check_audio: true,
    },
    KnownApp {
        name: "Slack",
        process_names: &["Slack", "slack"],
        check_audio: true,
    },
    KnownApp {
        name: "Skype",
        process_names: &["Skype", "skype", "SkypeApp"],
        check_audio: true,
    },
    // Browser-based apps (Meet, Teams web, etc.) — audio check is mandatory
    KnownApp {
        name: "Google Chrome",
        process_names: &["Google Chrome", "chrome", "chromium", "Chromium"],
        check_audio: true,
    },
    KnownApp {
        name: "Firefox",
        process_names: &["Firefox", "firefox", "firefox-esr"],
        check_audio: true,
    },
    KnownApp {
        name: "Microsoft Edge",
        process_names: &["msedge", "Microsoft Edge"],
        check_audio: true,
    },
];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CustomApp {
    pub name: String,
    pub process_names: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UserDetectorConfig {
    pub enabled: bool,
    /// How often to poll the process list and audio sessions (milliseconds).
    pub poll_interval_ms: u64,
    /// Minimum continuous signal duration before emitting meeting:started (milliseconds).
    pub debounce_ms: u64,
    pub custom_apps: Vec<CustomApp>,
    /// Process names (normalized, no .exe) that should never trigger detection.
    pub ignored_apps: Vec<String>,
}

impl Default for UserDetectorConfig {
    fn default() -> Self {
        Self {
            enabled: false,
            poll_interval_ms: 2000,
            debounce_ms: 3000,
            custom_apps: Vec::new(),
            ignored_apps: Vec::new(),
        }
    }
}

pub fn config_file_path() -> Option<std::path::PathBuf> {
    dirs::home_dir().map(|h| h.join(".meetily").join("detector_config.json"))
}

pub fn load_config() -> UserDetectorConfig {
    let Some(path) = config_file_path() else {
        return UserDetectorConfig::default();
    };
    std::fs::read_to_string(&path)
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

pub fn save_config(config: &UserDetectorConfig) -> Result<(), String> {
    let path = config_file_path()
        .ok_or_else(|| "Cannot determine home directory".to_string())?;
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|e| format!("Failed to create config dir: {e}"))?;
    }
    let json = serde_json::to_string_pretty(config)
        .map_err(|e| format!("Failed to serialize config: {e}"))?;
    std::fs::write(&path, json).map_err(|e| format!("Failed to write config: {e}"))
}
