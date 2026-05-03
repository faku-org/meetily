// Dependencies:
// - react: useState, useEffect, useCallback for state management.
// - The hook talks directly to the Python FastAPI backend at localhost:5167.
//   No Tauri IPC needed for these new endpoints — they're pure HTTP.

import { useState, useEffect, useCallback } from 'react';

const API_BASE = 'http://localhost:5167';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type SttProvider = 'whisper_local' | 'deepgram' | 'assemblyai' | 'openai_whisper';
export type LlmProvider = 'openai_compat' | 'anthropic';
export type WhisperModelSize = 'tiny' | 'base' | 'small' | 'medium' | 'large-v2' | 'large-v3';

export interface SpeechPipelineConfig {
  provider: SttProvider;
  api_key: string | null;
  model_size: WhisperModelSize | null;
  enable_vad: boolean;
  enable_diarization: boolean;
  hf_token: string | null;
  language: string | null;
  custom_options: Record<string, unknown>;
}

export interface LLMProviderConfig {
  provider: LlmProvider;
  base_url: string | null;
  api_key: string;
  model: string;
  max_tokens: number;
  temperature: number;
  custom_headers: Record<string, string>;
}

export interface TestResult {
  ok: boolean;
  error?: string;
  model?: string;
  response?: string;
  provider?: string;
  sample_text?: string;
}

const DEFAULT_SPEECH: SpeechPipelineConfig = {
  provider: 'whisper_local',
  api_key: null,
  model_size: 'base',
  enable_vad: false,
  enable_diarization: false,
  hf_token: null,
  language: null,
  custom_options: {},
};

const DEFAULT_LLM: LLMProviderConfig = {
  provider: 'openai_compat',
  base_url: null,
  api_key: '',
  model: 'gpt-4o-mini',
  max_tokens: 2048,
  temperature: 0.3,
  custom_headers: {},
};

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useSettings() {
  const [speech, setSpeech] = useState<SpeechPipelineConfig>(DEFAULT_SPEECH);
  const [llm, setLlm] = useState<LLMProviderConfig>(DEFAULT_LLM);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // ------------------------------------------------------------------
  // Load
  // ------------------------------------------------------------------

  const fetchSettings = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [speechRes, llmRes] = await Promise.all([
        fetch(`${API_BASE}/settings/speech`),
        fetch(`${API_BASE}/settings/llm`),
      ]);

      if (!speechRes.ok || !llmRes.ok) {
        throw new Error('Failed to load settings from backend');
      }

      const speechData: SpeechPipelineConfig = await speechRes.json();
      const llmData: LLMProviderConfig = await llmRes.json();

      setSpeech(speechData);
      setLlm(llmData);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load settings');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchSettings();
  }, [fetchSettings]);

  // ------------------------------------------------------------------
  // Save
  // ------------------------------------------------------------------

  const saveSpeech = useCallback(
    async (config: SpeechPipelineConfig): Promise<boolean> => {
      setSaving(true);
      setError(null);
      try {
        const res = await fetch(`${API_BASE}/settings/speech`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(config),
        });

        if (!res.ok) {
          const detail = await res.json().catch(() => ({ detail: res.statusText }));
          throw new Error(
            Array.isArray(detail.detail)
              ? detail.detail.map((e: { msg: string }) => e.msg).join(', ')
              : String(detail.detail ?? res.statusText),
          );
        }

        const saved: SpeechPipelineConfig = await res.json();
        setSpeech(saved);
        return true;
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Save failed');
        return false;
      } finally {
        setSaving(false);
      }
    },
    [],
  );

  const saveLlm = useCallback(
    async (config: LLMProviderConfig): Promise<boolean> => {
      setSaving(true);
      setError(null);
      try {
        const res = await fetch(`${API_BASE}/settings/llm`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(config),
        });

        if (!res.ok) {
          const detail = await res.json().catch(() => ({ detail: res.statusText }));
          throw new Error(
            Array.isArray(detail.detail)
              ? detail.detail.map((e: { msg: string }) => e.msg).join(', ')
              : String(detail.detail ?? res.statusText),
          );
        }

        const saved: LLMProviderConfig = await res.json();
        setLlm(saved);
        return true;
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Save failed');
        return false;
      } finally {
        setSaving(false);
      }
    },
    [],
  );

  // ------------------------------------------------------------------
  // Test connections
  // ------------------------------------------------------------------

  const testSpeech = useCallback(async (): Promise<TestResult> => {
    setTesting(true);
    try {
      const res = await fetch(`${API_BASE}/settings/speech/test`, { method: 'POST' });
      return (await res.json()) as TestResult;
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : 'Network error' };
    } finally {
      setTesting(false);
    }
  }, []);

  const testLlm = useCallback(async (): Promise<TestResult> => {
    setTesting(true);
    try {
      const res = await fetch(`${API_BASE}/settings/llm/test`, { method: 'POST' });
      return (await res.json()) as TestResult;
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : 'Network error' };
    } finally {
      setTesting(false);
    }
  }, []);

  return {
    speech,
    llm,
    setSpeech,
    setLlm,
    loading,
    saving,
    testing,
    error,
    fetchSettings,
    saveSpeech,
    saveLlm,
    testSpeech,
    testLlm,
  };
}
