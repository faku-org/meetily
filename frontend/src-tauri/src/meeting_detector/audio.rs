// Platform-specific microphone activity detection.
//
// The function is async on all platforms so the detection loop can await it
// uniformly without blocking the Tokio runtime.

// ─────────────────────────────────────────────────────────────
// macOS — shell out to lsof with a hard timeout
// ─────────────────────────────────────────────────────────────
#[cfg(target_os = "macos")]
pub async fn is_process_using_microphone(process_name: &str) -> bool {
    use std::time::Duration;
    use tokio::process::Command;
    use tokio::time::timeout;

    let result = timeout(
        Duration::from_millis(500),
        Command::new("lsof").arg("-c").arg(process_name).output(),
    )
    .await;

    match result {
        Ok(Ok(output)) => {
            let stdout = String::from_utf8_lossy(&output.stdout).to_lowercase();
            // CoreAudio device nodes and engine names that indicate an active
            // input session on macOS.
            stdout.contains("applehda")
                || stdout.contains("coreaudio")
                || stdout.contains("audioprocid")
                || stdout.contains("apple_ha")
        }
        _ => false,
    }
}

// ─────────────────────────────────────────────────────────────
// Windows — registry Privacy API (primary) + WASAPI COM (fallback)
//
// Discord and other Electron/WebRTC apps do not create standard
// WASAPI capture sessions, so the COM session enumerator misses them.
// The Windows Privacy CapabilityAccessManager registry key is what
// the OS mic-in-use indicator uses — it works for all apps.
// ─────────────────────────────────────────────────────────────
#[cfg(target_os = "windows")]
pub async fn is_process_using_microphone(process_name: &str) -> bool {
    let process_name = process_name.to_string();
    tokio::task::spawn_blocking(move || {
        // Registry check works for Electron/WebRTC apps (Discord, Teams web, etc.)
        if windows_registry_mic_active(&process_name) {
            return true;
        }
        // COM/WASAPI fallback for native apps that don't use Windows Privacy consent
        unsafe { windows_wasapi_mic_active(&process_name) }
    })
    .await
    .unwrap_or(false)
}

/// Check Windows Privacy registry for per-app microphone usage.
/// `HKCU\...\CapabilityAccessManager\ConsentStore\microphone\NonPackaged`
/// Each subkey encodes the exe path (backslashes → #). `LastUsedTimeStop == 0`
/// means the app is currently using the microphone.
#[cfg(target_os = "windows")]
fn windows_registry_mic_active(process_name: &str) -> bool {
    use winreg::{enums::HKEY_CURRENT_USER, RegKey};

    let target_norm = process_name.trim_end_matches(".exe").to_lowercase();
    let hkcu = RegKey::predef(HKEY_CURRENT_USER);
    let consent_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\NonPackaged";

    let Ok(non_packaged) = hkcu.open_subkey(consent_path) else {
        return false;
    };

    for subkey_name in non_packaged.enum_keys().flatten() {
        // Subkey names look like: "C:#Users#User#AppData#Local#Discord#app-1.0.9003#Discord.exe"
        if !subkey_name.to_lowercase().contains(&target_norm) {
            continue;
        }
        let Ok(subkey) = non_packaged.open_subkey(&subkey_name) else {
            continue;
        };
        // LastUsedTimeStop is a QWORD; value 0 means the session is still open.
        let stop_time: u64 = subkey.get_value("LastUsedTimeStop").unwrap_or(1);
        if stop_time == 0 {
            tracing::debug!(
                "meeting_detector: registry mic active for {process_name} via {subkey_name}"
            );
            return true;
        }
    }
    false
}

/// COM/WASAPI fallback: enumerate capture sessions on the default mic device.
/// Works for native Win32 apps; misses Electron/WebRTC apps.
#[cfg(target_os = "windows")]
unsafe fn windows_wasapi_mic_active(process_name: &str) -> bool {
    use windows::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_MULTITHREADED};

    let com_hr = CoInitializeEx(None, COINIT_MULTITHREADED);
    if !com_hr.is_ok() {
        tracing::warn!(
            "meeting_detector: CoInitializeEx failed ({:?}), skipping WASAPI check",
            com_hr
        );
        return false;
    }
    let result = windows_check_sessions(process_name);
    CoUninitialize();
    result
}

#[cfg(target_os = "windows")]
unsafe fn windows_check_sessions(process_name: &str) -> bool {
    use sysinfo::{ProcessesToUpdate, System};
    use windows::{
        core::{Interface, GUID},
        Win32::Media::Audio::{
            AudioSessionStateActive, IAudioSessionControl2, IAudioSessionManager2,
            IMMDeviceEnumerator, eCapture, eConsole,
        },
        Win32::System::Com::{CoCreateInstance, CLSCTX_ALL},
    };

    const CLSID_MM_DEVICE_ENUMERATOR: GUID = GUID {
        data1: 0xBCDE0395,
        data2: 0xE52F,
        data3: 0x467C,
        data4: [0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E],
    };

    let target_norm = process_name.trim_end_matches(".exe").to_lowercase();
    let mut sys = System::new();
    sys.refresh_processes(ProcessesToUpdate::All, false);
    let target_pids: Vec<u32> = sys
        .processes()
        .values()
        .filter(|p| {
            p.name()
                .to_string_lossy()
                .trim_end_matches(".exe")
                .to_lowercase()
                == target_norm
        })
        .map(|p| p.pid().as_u32())
        .collect();

    if target_pids.is_empty() {
        return false;
    }

    let enumerator: IMMDeviceEnumerator =
        match CoCreateInstance(&CLSID_MM_DEVICE_ENUMERATOR, None, CLSCTX_ALL) {
            Ok(e) => e,
            Err(e) => {
                tracing::warn!("meeting_detector: CoCreateInstance failed: {:?}", e);
                return false;
            }
        };

    let device = match enumerator.GetDefaultAudioEndpoint(eCapture, eConsole) {
        Ok(d) => d,
        Err(_) => return false,
    };

    let session_manager: IAudioSessionManager2 = match device.Activate(CLSCTX_ALL, None) {
        Ok(sm) => sm,
        Err(e) => {
            tracing::warn!(
                "meeting_detector: Activate IAudioSessionManager2 failed: {:?}",
                e
            );
            return false;
        }
    };

    let session_enum = match session_manager.GetSessionEnumerator() {
        Ok(se) => se,
        Err(_) => return false,
    };

    let count = match session_enum.GetCount() {
        Ok(c) => c,
        Err(_) => return false,
    };

    for i in 0..count {
        let session = match session_enum.GetSession(i) {
            Ok(s) => s,
            Err(_) => continue,
        };
        let session2 = match session.cast::<IAudioSessionControl2>() {
            Ok(s) => s,
            Err(_) => continue,
        };
        let pid = match session2.GetProcessId() {
            Ok(p) if p != 0 => p,
            _ => continue,
        };
        if target_pids.contains(&pid) {
            if let Ok(state) = session.GetState() {
                if state == AudioSessionStateActive {
                    return true;
                }
            }
        }
    }

    false
}

// ─────────────────────────────────────────────────────────────
// Linux / other — not supported at MVP
// ─────────────────────────────────────────────────────────────
#[cfg(not(any(target_os = "macos", target_os = "windows")))]
pub async fn is_process_using_microphone(_process_name: &str) -> bool {
    tracing::warn!("meeting_detector: microphone check is not supported on this platform");
    false
}
