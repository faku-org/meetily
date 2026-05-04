import { useCallback, useEffect, useRef, useState } from 'react'
import { invoke } from '@tauri-apps/api/core'
import { listen, type UnlistenFn } from '@tauri-apps/api/event'
import { toast } from 'sonner'

// ─────────────────────────────────────────────────────────────
// Payload types (mirror the Rust structs)
// ─────────────────────────────────────────────────────────────

interface MeetingStartedPayload {
  app_name: string
  started_at: number
  process_name: string
}

interface MeetingEndedPayload {
  app_name: string
  duration_ms: number
  ended_at: number
}

interface DetectorStatusPayload {
  running: boolean
  last_checked_at: number
  current_app: string | null
}

// ─────────────────────────────────────────────────────────────
// Public types
// ─────────────────────────────────────────────────────────────

export interface UserDetectorConfig {
  enabled: boolean
  poll_interval_ms: number
  debounce_ms: number
  custom_apps: Array<{ name: string; process_names: string[] }>
  ignored_apps: string[]
}

export interface MeetingDetectorState {
  isRunning: boolean
  currentMeeting: { appName: string; startedAt: Date } | null
  lastEvent: 'started' | 'ended' | null
  lastCheckedAt: Date | null
  currentApp: string | null
}

export interface UseMeetingDetectorReturn {
  state: MeetingDetectorState
  startDetector: () => Promise<void>
  stopDetector: () => Promise<void>
  updateConfig: (config: UserDetectorConfig) => Promise<void>
  getConfig: () => Promise<UserDetectorConfig>
}

// ─────────────────────────────────────────────────────────────
// Hook
// ─────────────────────────────────────────────────────────────

export function useMeetingDetector(): UseMeetingDetectorReturn {
  const [state, setState] = useState<MeetingDetectorState>({
    isRunning: false,
    currentMeeting: null,
    lastEvent: null,
    lastCheckedAt: null,
    currentApp: null,
  })

  const unlistenRefs = useRef<UnlistenFn[]>([])

  // ── Commands ──────────────────────────────────────────────

  const startDetector = useCallback(async () => {
    try {
      await invoke('start_detector')
      setState(prev => ({ ...prev, isRunning: true }))
    } catch (e) {
      toast.error('Failed to start meeting detector', { description: String(e) })
    }
  }, [])

  const stopDetector = useCallback(async () => {
    try {
      await invoke('stop_detector')
      setState(prev => ({ ...prev, isRunning: false, currentApp: null }))
    } catch (e) {
      toast.error('Failed to stop meeting detector', { description: String(e) })
    }
  }, [])

  const updateConfig = useCallback(async (config: UserDetectorConfig) => {
    await invoke('update_detector_config', { config })
  }, [])

  const getConfig = useCallback(
    (): Promise<UserDetectorConfig> => invoke<UserDetectorConfig>('get_detector_config'),
    [],
  )

  // ── Lifecycle ─────────────────────────────────────────────

  useEffect(() => {
    // Sync initial running state from Rust.
    invoke<DetectorStatusPayload>('get_detector_status')
      .then(s => {
        setState(prev => ({
          ...prev,
          isRunning: s.running,
          currentApp: s.current_app,
          lastCheckedAt: s.last_checked_at ? new Date(s.last_checked_at) : null,
        }))
      })
      .catch(err => console.error('useMeetingDetector: get_detector_status failed', err))

    const setup = async () => {
      const unlistenStarted = await listen<MeetingStartedPayload>(
        'meeting:started',
        event => {
          const { app_name, started_at } = event.payload
          setState(prev => ({
            ...prev,
            currentMeeting: { appName: app_name, startedAt: new Date(started_at) },
            lastEvent: 'started',
          }))
        },
      )

      const unlistenEnded = await listen<MeetingEndedPayload>(
        'meeting:ended',
        () => {
          setState(prev => ({
            ...prev,
            currentMeeting: null,
            lastEvent: 'ended',
          }))
        },
      )

      const unlistenStatus = await listen<DetectorStatusPayload>(
        'meeting:detector_status',
        event => {
          const { running, last_checked_at, current_app } = event.payload
          setState(prev => ({
            ...prev,
            isRunning: running,
            lastCheckedAt: last_checked_at ? new Date(last_checked_at) : null,
            currentApp: current_app,
          }))
        },
      )

      unlistenRefs.current = [unlistenStarted, unlistenEnded, unlistenStatus]
    }

    setup().catch(console.error)

    return () => {
      unlistenRefs.current.forEach(fn => fn())
      unlistenRefs.current = []
    }
  }, [])

  return { state, startDetector, stopDetector, updateConfig, getConfig }
}
