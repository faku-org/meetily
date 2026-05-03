'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { invoke } from '@tauri-apps/api/core'
import { toast } from 'sonner'
import { useMeetingDetector, type UserDetectorConfig } from '@/hooks/useMeetingDetector'

interface CheckResult {
  app_name: string
  audio_active: boolean
}

export function DetectorSettings() {
  const { state, startDetector, stopDetector, updateConfig, getConfig } =
    useMeetingDetector()

  const [config, setConfig] = useState<UserDetectorConfig>({
    enabled: false,
    poll_interval_ms: 2000,
    debounce_ms: 3000,
    custom_apps: [],
    ignored_apps: [],
  })
  const [loaded, setLoaded] = useState(false)
  const [checkResult, setCheckResult] = useState<CheckResult | null | 'none'>('none')
  const [isTesting, setIsTesting] = useState(false)
  const [newCustomName, setNewCustomName] = useState('')
  const [newCustomProcesses, setNewCustomProcesses] = useState('')
  const [newIgnored, setNewIgnored] = useState('')

  // Debounce timer for persisting config changes.
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  // ── Load config on mount ──────────────────────────────────

  useEffect(() => {
    getConfig()
      .then(cfg => {
        setConfig(cfg)
        setLoaded(true)
      })
      .catch(err => {
        console.error('DetectorSettings: failed to load config', err)
        setLoaded(true)
      })
  }, [getConfig])

  // ── Persist config with 500 ms debounce ──────────────────

  const persistConfig = useCallback(
    (next: UserDetectorConfig) => {
      if (saveTimer.current) clearTimeout(saveTimer.current)
      saveTimer.current = setTimeout(async () => {
        try {
          await updateConfig(next)
        } catch (err) {
          toast.error('Failed to save detector settings', { description: String(err) })
        }
      }, 500)
    },
    [updateConfig],
  )

  const patchConfig = useCallback(
    (patch: Partial<UserDetectorConfig>) => {
      setConfig(prev => {
        const next = { ...prev, ...patch }
        persistConfig(next)
        return next
      })
    },
    [persistConfig],
  )

  // ── Toggle enabled ────────────────────────────────────────

  const handleToggleEnabled = useCallback(async () => {
    const next = !config.enabled
    patchConfig({ enabled: next })
    if (next && !state.isRunning) {
      await startDetector()
    } else if (!next && state.isRunning) {
      await stopDetector()
    }
  }, [config.enabled, state.isRunning, patchConfig, startDetector, stopDetector])

  // ── Test detection ────────────────────────────────────────

  const handleTestDetection = useCallback(async () => {
    setIsTesting(true)
    setCheckResult('none')
    try {
      const result = await invoke<CheckResult | null>('run_detector_check')
      setCheckResult(result)
    } catch (err) {
      toast.error('Detection test failed', { description: String(err) })
    } finally {
      setIsTesting(false)
    }
  }, [])

  // ── Custom app list ───────────────────────────────────────

  const handleAddCustomApp = useCallback(() => {
    const name = newCustomName.trim()
    const processes = newCustomProcesses
      .split(',')
      .map(s => s.trim())
      .filter(Boolean)
    if (!name || processes.length === 0) return
    patchConfig({
      custom_apps: [...config.custom_apps, { name, process_names: processes }],
    })
    setNewCustomName('')
    setNewCustomProcesses('')
  }, [newCustomName, newCustomProcesses, config.custom_apps, patchConfig])

  const handleRemoveCustomApp = useCallback(
    (index: number) => {
      patchConfig({
        custom_apps: config.custom_apps.filter((_, i) => i !== index),
      })
    },
    [config.custom_apps, patchConfig],
  )

  // ── Ignored apps list ─────────────────────────────────────

  const handleAddIgnored = useCallback(() => {
    const val = newIgnored.trim()
    if (!val) return
    patchConfig({ ignored_apps: [...config.ignored_apps, val] })
    setNewIgnored('')
  }, [newIgnored, config.ignored_apps, patchConfig])

  const handleRemoveIgnored = useCallback(
    (index: number) => {
      patchConfig({ ignored_apps: config.ignored_apps.filter((_, i) => i !== index) })
    },
    [config.ignored_apps, patchConfig],
  )

  if (!loaded) {
    return (
      <div className="flex items-center justify-center py-12 text-sm text-gray-400">
        Loading…
      </div>
    )
  }

  return (
    <div className="space-y-6 py-4 text-sm">

      {/* ── Status badge ─────────────────────────────────── */}
      <div className="flex items-center gap-3 rounded-lg border border-gray-200 bg-gray-50 px-4 py-3 dark:border-gray-700 dark:bg-gray-800/50">
        <span
          className={`h-2.5 w-2.5 rounded-full ${
            state.isRunning
              ? state.currentApp
                ? 'bg-green-500'
                : 'bg-yellow-400'
              : 'bg-gray-400'
          }`}
        />
        <span className="text-gray-700 dark:text-gray-300">
          {state.isRunning
            ? state.currentApp
              ? `Active — ${state.currentApp} detected`
              : 'Running — no call detected'
            : 'Stopped'}
        </span>
        {state.lastCheckedAt && (
          <span className="ml-auto text-xs text-gray-400">
            Last checked {state.lastCheckedAt.toLocaleTimeString()}
          </span>
        )}
      </div>

      {/* ── Master toggle ────────────────────────────────── */}
      <div className="flex items-center justify-between">
        <div>
          <p className="font-medium text-gray-900 dark:text-gray-100">
            Auto-start recording
          </p>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Automatically begin recording when a call is detected
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={config.enabled}
          onClick={handleToggleEnabled}
          className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors focus:outline-none ${
            config.enabled ? 'bg-blue-600' : 'bg-gray-300 dark:bg-gray-600'
          }`}
        >
          <span
            className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${
              config.enabled ? 'translate-x-6' : 'translate-x-1'
            }`}
          />
        </button>
      </div>

      {/* ── Poll interval ─────────────────────────────────── */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex-1">
          <label
            htmlFor="poll-interval"
            className="font-medium text-gray-900 dark:text-gray-100"
          >
            Poll interval (ms)
          </label>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            How often to scan for active calls (1000 – 10000)
          </p>
        </div>
        <input
          id="poll-interval"
          type="number"
          min={1000}
          max={10000}
          step={500}
          value={config.poll_interval_ms}
          onChange={e =>
            patchConfig({ poll_interval_ms: Math.max(1000, Math.min(10000, Number(e.target.value))) })
          }
          className="w-24 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-right text-sm shadow-sm focus:border-blue-500 focus:outline-none dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100"
        />
      </div>

      {/* ── Debounce ─────────────────────────────────────── */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex-1">
          <label
            htmlFor="debounce"
            className="font-medium text-gray-900 dark:text-gray-100"
          >
            Debounce (ms)
          </label>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Signal must be sustained this long before recording starts (500 – 10000)
          </p>
        </div>
        <input
          id="debounce"
          type="number"
          min={500}
          max={10000}
          step={500}
          value={config.debounce_ms}
          onChange={e =>
            patchConfig({ debounce_ms: Math.max(500, Math.min(10000, Number(e.target.value))) })
          }
          className="w-24 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-right text-sm shadow-sm focus:border-blue-500 focus:outline-none dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100"
        />
      </div>

      {/* ── Test detection button ─────────────────────────── */}
      <div className="flex items-start gap-4">
        <button
          type="button"
          disabled={isTesting}
          onClick={handleTestDetection}
          className="rounded-md bg-gray-100 px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-200 disabled:opacity-50 dark:bg-gray-700 dark:text-gray-200 dark:hover:bg-gray-600"
        >
          {isTesting ? 'Testing…' : 'Test detection'}
        </button>
        {checkResult !== 'none' && (
          <div className="rounded-md border border-gray-200 bg-white px-3 py-2 text-xs dark:border-gray-700 dark:bg-gray-800">
            {checkResult === null ? (
              <span className="text-gray-500">No known app detected</span>
            ) : (
              <>
                <span className="font-medium text-gray-900 dark:text-gray-100">
                  {checkResult.app_name}
                </span>{' '}
                —{' '}
                {checkResult.audio_active ? (
                  <span className="text-green-600 dark:text-green-400">mic active</span>
                ) : (
                  <span className="text-yellow-600 dark:text-yellow-400">no mic activity</span>
                )}
              </>
            )}
          </div>
        )}
      </div>

      {/* ── Custom apps ──────────────────────────────────── */}
      <div className="space-y-2">
        <p className="font-medium text-gray-900 dark:text-gray-100">Custom apps</p>
        <p className="text-xs text-gray-500 dark:text-gray-400">
          Add process names that are not in the built-in list. Comma-separate multiple names.
        </p>

        {config.custom_apps.map((app, idx) => (
          <div
            key={idx}
            className="flex items-center justify-between rounded-md border border-gray-200 px-3 py-1.5 dark:border-gray-700"
          >
            <span className="text-gray-800 dark:text-gray-200">
              <strong>{app.name}</strong>{' '}
              <span className="text-xs text-gray-500">
                ({app.process_names.join(', ')})
              </span>
            </span>
            <button
              type="button"
              onClick={() => handleRemoveCustomApp(idx)}
              className="ml-2 text-xs text-red-500 hover:text-red-700"
            >
              Remove
            </button>
          </div>
        ))}

        <div className="flex gap-2">
          <input
            type="text"
            placeholder="Label (e.g. MyApp)"
            value={newCustomName}
            onChange={e => setNewCustomName(e.target.value)}
            className="flex-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100"
          />
          <input
            type="text"
            placeholder="process names, comma-separated"
            value={newCustomProcesses}
            onChange={e => setNewCustomProcesses(e.target.value)}
            className="flex-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100"
          />
          <button
            type="button"
            onClick={handleAddCustomApp}
            className="rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
          >
            Add
          </button>
        </div>
      </div>

      {/* ── Ignored apps ─────────────────────────────────── */}
      <div className="space-y-2">
        <p className="font-medium text-gray-900 dark:text-gray-100">Ignored apps</p>
        <p className="text-xs text-gray-500 dark:text-gray-400">
          Process names that should never trigger detection (no .exe needed).
        </p>

        {config.ignored_apps.map((name, idx) => (
          <div
            key={idx}
            className="flex items-center justify-between rounded-md border border-gray-200 px-3 py-1.5 dark:border-gray-700"
          >
            <span className="text-gray-800 dark:text-gray-200">{name}</span>
            <button
              type="button"
              onClick={() => handleRemoveIgnored(idx)}
              className="ml-2 text-xs text-red-500 hover:text-red-700"
            >
              Remove
            </button>
          </div>
        ))}

        <div className="flex gap-2">
          <input
            type="text"
            placeholder="e.g. slack"
            value={newIgnored}
            onChange={e => setNewIgnored(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleAddIgnored()}
            className="flex-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100"
          />
          <button
            type="button"
            onClick={handleAddIgnored}
            className="rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
          >
            Add
          </button>
        </div>
      </div>
    </div>
  )
}
