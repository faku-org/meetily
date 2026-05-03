use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use tauri::{AppHandle, Emitter};
use tokio::sync::{oneshot, Mutex, RwLock};
use tracing::{debug, info, warn};

use super::audio::is_process_using_microphone;
use super::config::{load_config, UserDetectorConfig, KNOWN_APPS};
use super::events::{
    DetectorStatusPayload, MeetingEndedPayload, MeetingStartedPayload, DETECTOR_STATUS,
    MEETING_ENDED, MEETING_STARTED,
};
use super::process::find_active_known_app;

// ─────────────────────────────────────────────────────────────
// Shared state between handle and the running loop task
// ─────────────────────────────────────────────────────────────

struct DetectorInner {
    is_running: bool,
    stop_tx: Option<oneshot::Sender<()>>,
    current_app: Option<String>,
    last_checked_at: u64,
}

// ─────────────────────────────────────────────────────────────
// Public handle — managed by Tauri, accessed by commands
// ─────────────────────────────────────────────────────────────

pub struct DetectorHandle {
    pub config: Arc<RwLock<UserDetectorConfig>>,
    inner: Arc<Mutex<DetectorInner>>,
}

impl DetectorHandle {
    pub fn new() -> Self {
        Self {
            config: Arc::new(RwLock::new(load_config())),
            inner: Arc::new(Mutex::new(DetectorInner {
                is_running: false,
                stop_tx: None,
                current_app: None,
                last_checked_at: 0,
            })),
        }
    }

    pub async fn start(&self, app: AppHandle) -> Result<(), String> {
        let mut inner = self.inner.lock().await;
        if inner.is_running {
            return Err("Detector is already running".into());
        }

        let (stop_tx, stop_rx) = oneshot::channel();
        inner.stop_tx = Some(stop_tx);
        inner.is_running = true;
        drop(inner); // release lock before spawning

        let config = self.config.clone();
        let shared = self.inner.clone();

        tokio::spawn(async move {
            let state = LoopState::new(config, app, shared);
            state.run(stop_rx).await;
        });

        info!("meeting_detector: started");
        Ok(())
    }

    pub async fn stop(&self) -> Result<(), String> {
        let mut inner = self.inner.lock().await;
        if !inner.is_running {
            return Ok(());
        }
        if let Some(tx) = inner.stop_tx.take() {
            let _ = tx.send(());
        }
        inner.is_running = false;
        inner.current_app = None;
        info!("meeting_detector: stop signal sent");
        Ok(())
    }

    pub async fn get_status(&self) -> DetectorStatusPayload {
        let inner = self.inner.lock().await;
        DetectorStatusPayload {
            running: inner.is_running,
            last_checked_at: inner.last_checked_at,
            current_app: inner.current_app.clone(),
        }
    }

    /// Runs one poll cycle (no side-effects on loop state). Used by the
    /// "Test detection" button in settings.
    pub async fn run_single_check(&self) -> Option<(String, bool)> {
        let cfg = self.config.read().await.clone();
        let detected = find_active_known_app(KNOWN_APPS, &cfg.custom_apps, &cfg.ignored_apps);
        match detected {
            None => None,
            Some(app) => {
                let audio = if app.check_audio {
                    is_process_using_microphone(&app.process_name).await
                } else {
                    true
                };
                Some((app.name, audio))
            }
        }
    }
}

// ─────────────────────────────────────────────────────────────
// Private polling loop (one tokio task per active detector)
// ─────────────────────────────────────────────────────────────

struct ActiveMeeting {
    app_name: String,
    process_name: String,
    started_at: u64,
    started_instant: Instant,
}

struct LoopState {
    config: Arc<RwLock<UserDetectorConfig>>,
    app: AppHandle,
    shared: Arc<Mutex<DetectorInner>>,
    current_meeting: Option<ActiveMeeting>,
    /// (when debounce started, for which app)
    debounce_start: Option<(Instant, String)>,
}

impl LoopState {
    fn new(
        config: Arc<RwLock<UserDetectorConfig>>,
        app: AppHandle,
        shared: Arc<Mutex<DetectorInner>>,
    ) -> Self {
        Self {
            config,
            app,
            shared,
            current_meeting: None,
            debounce_start: None,
        }
    }

    async fn run(mut self, mut stop_rx: oneshot::Receiver<()>) {
        loop {
            let poll_ms = self.config.read().await.poll_interval_ms;

            tokio::select! {
                biased;
                _ = &mut stop_rx => break,
                _ = tokio::time::sleep(Duration::from_millis(poll_ms)) => {}
            }

            self.tick().await;
        }

        // Clean up shared state when the task exits.
        let mut inner = self.shared.lock().await;
        inner.is_running = false;
        inner.current_app = None;
        info!("meeting_detector: polling loop exited");
    }

    async fn tick(&mut self) {
        let cfg = self.config.read().await.clone();
        let now_ms = unix_ms();

        let detected =
            find_active_known_app(KNOWN_APPS, &cfg.custom_apps, &cfg.ignored_apps);

        // Evaluate two-signal AND condition.
        let (signal, signal_app_name, signal_process_name) = match &detected {
            Some(app) => {
                let mic = if app.check_audio {
                    is_process_using_microphone(&app.process_name).await
                } else {
                    true
                };
                let name = app.name.clone();
                let proc = app.process_name.clone();
                (mic, Some(name), Some(proc))
            }
            None => (false, None, None),
        };

        // Update shared read-only status for the get_detector_status command.
        {
            let mut inner = self.shared.lock().await;
            inner.last_checked_at = now_ms;
            inner.current_app = if signal { signal_app_name.clone() } else { None };
        }

        let _ = self.app.emit(
            DETECTOR_STATUS,
            DetectorStatusPayload {
                running: true,
                last_checked_at: now_ms,
                current_app: if signal { signal_app_name.clone() } else { None },
            },
        );

        if signal {
            let app_name = signal_app_name.unwrap();
            let process_name = signal_process_name.unwrap();

            if self.current_meeting.is_none() {
                // Evaluate debounce — separate the read from the potential write
                // to avoid holding a borrow across mutation.
                let debounce_check = match &self.debounce_start {
                    Some((start, name)) if *name == app_name => {
                        // Same app still triggering — check elapsed time.
                        Some(start.elapsed() >= Duration::from_millis(cfg.debounce_ms))
                    }
                    _ => None, // No debounce running or different app.
                };

                match debounce_check {
                    None => {
                        // Start (or reset) the debounce window.
                        debug!("meeting_detector: debounce started for {}", app_name);
                        self.debounce_start = Some((Instant::now(), app_name));
                    }
                    Some(false) => {
                        debug!("meeting_detector: within debounce window for {}", app_name);
                        // Still waiting — nothing to do.
                    }
                    Some(true) => {
                        // Signal has been sustained long enough → meeting started.
                        self.debounce_start = None;
                        let started_at = unix_ms();
                        info!("meeting_detector: meeting started via {}", app_name);

                        let _ = self.app.emit(
                            MEETING_STARTED,
                            MeetingStartedPayload {
                                app_name: app_name.clone(),
                                started_at,
                                process_name: process_name.clone(),
                            },
                        );

                        self.current_meeting = Some(ActiveMeeting {
                            app_name,
                            process_name,
                            started_at,
                            started_instant: Instant::now(),
                        });
                    }
                }
            }
            // else: already in a meeting — no action needed.
        } else {
            // Signal dropped — reset debounce and end meeting if one was active.
            self.debounce_start = None;

            if let Some(meeting) = self.current_meeting.take() {
                let ended_at = unix_ms();
                let duration_ms = meeting.started_instant.elapsed().as_millis() as u64;
                info!(
                    "meeting_detector: meeting ended after {}ms ({})",
                    duration_ms, meeting.app_name
                );

                let _ = self.app.emit(
                    MEETING_ENDED,
                    MeetingEndedPayload {
                        app_name: meeting.app_name,
                        duration_ms,
                        ended_at,
                    },
                );
            }
        }
    }
}

fn unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}
