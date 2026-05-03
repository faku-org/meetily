use serde::{Deserialize, Serialize};

pub const MEETING_STARTED: &str = "meeting:started";
pub const MEETING_ENDED: &str = "meeting:ended";
pub const DETECTOR_STATUS: &str = "meeting:detector_status";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MeetingStartedPayload {
    pub app_name: String,
    /// Unix timestamp in milliseconds.
    pub started_at: u64,
    pub process_name: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MeetingEndedPayload {
    pub app_name: String,
    pub duration_ms: u64,
    /// Unix timestamp in milliseconds.
    pub ended_at: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DetectorStatusPayload {
    pub running: bool,
    /// Unix timestamp in milliseconds of the last poll cycle.
    pub last_checked_at: u64,
    /// Which app is currently detected as active (with mic), if any.
    pub current_app: Option<String>,
}
