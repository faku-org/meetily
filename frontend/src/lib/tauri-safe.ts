// Wraps @tauri-apps/api/core's invoke so the app doesn't crash when opened
// in a plain browser (bun dev without the Tauri shell).
//
// Usage: replace
//   import { invoke } from '@tauri-apps/api/core'
// with
//   import { invoke } from '@/lib/tauri-safe'
//
// In Tauri context: delegates to the real invoke.
// In browser context: logs a warning and returns undefined.

export function isTauri(): boolean {
  return (
    typeof window !== 'undefined' &&
    // @ts-expect-error — __TAURI_INTERNALS__ is injected by the Tauri runtime
    typeof window.__TAURI_INTERNALS__ !== 'undefined'
  );
}

export async function invoke<T>(
  cmd: string,
  args?: Record<string, unknown>,
): Promise<T> {
  if (!isTauri()) {
    console.warn(
      `[tauri-safe] invoke('${cmd}') called outside Tauri shell — returning undefined`,
    );
    return undefined as unknown as T;
  }

  const { invoke: tauriInvoke } = await import('@tauri-apps/api/core');
  return tauriInvoke<T>(cmd, args);
}
