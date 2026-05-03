'use client';

// Dependencies:
// - react: useState, useCallback for local state coordination.
// - @radix-ui/react-dialog: Dialog primitive (already in project).
// - @radix-ui/react-tabs: Tabs primitive (already in project).
// - @radix-ui/react-select: Select primitive (already in project).
// - @radix-ui/react-switch: Switch primitive (already in project).
// - lucide-react: Icons (already in project).
// - hooks/useSettings: All API communication — no fetch() calls here.
// - components/ui/*: Existing Meetily UI primitives.

import { useState, useCallback, type ReactNode } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Eye, EyeOff, X, Mic, Brain, CheckCircle2, XCircle, Loader2,
} from 'lucide-react';
import {
  useSettings,
  type SpeechPipelineConfig,
  type LLMProviderConfig,
  type TestResult,
  type WhisperModelSize,
  type SttProvider,
  type LlmProvider,
} from '@/hooks/useSettings';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface SettingsModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

// ---------------------------------------------------------------------------
// Sub-component: Secret input field with show/hide toggle
// ---------------------------------------------------------------------------

function SecretInput({
  value,
  onChange,
  placeholder,
  id,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  id?: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <Input
        id={id}
        type={show ? 'text' : 'password'}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder ?? 'sk-...'}
        className="pr-10 bg-neutral-900 border-neutral-700 text-neutral-100 placeholder:text-neutral-500"
        autoComplete="off"
        spellCheck={false}
      />
      <button
        type="button"
        onClick={() => setShow((s) => !s)}
        className="absolute right-2 top-1/2 -translate-y-1/2 text-neutral-400 hover:text-neutral-200 transition-colors"
        aria-label={show ? 'Hide' : 'Show'}
      >
        {show ? <EyeOff size={16} /> : <Eye size={16} />}
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sub-component: Test result badge
// ---------------------------------------------------------------------------

function TestResultBadge({ result }: { result: TestResult | null }) {
  if (!result) return null;
  return (
    <div
      className={`flex items-center gap-2 text-sm px-3 py-2 rounded-md mt-2 ${
        result.ok
          ? 'bg-emerald-950 border border-emerald-700 text-emerald-300'
          : 'bg-red-950 border border-red-700 text-red-300'
      }`}
    >
      {result.ok ? (
        <CheckCircle2 size={14} className="shrink-0" />
      ) : (
        <XCircle size={14} className="shrink-0" />
      )}
      <span>
        {result.ok
          ? `Connected${result.model ? ` — ${result.model}` : ''}${result.response ? `: "${result.response}"` : ''}`
          : result.error ?? 'Connection failed'}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sub-component: Form row wrapper
// ---------------------------------------------------------------------------

function FieldRow({ label, htmlFor, children }: { label: string; htmlFor?: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={htmlFor} className="text-neutral-300 text-sm font-medium">
        {label}
      </Label>
      {children}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab 1: Speech Pipeline
// ---------------------------------------------------------------------------

const STT_PROVIDERS: { value: SttProvider; label: string }[] = [
  { value: 'whisper_local', label: 'Whisper (Local)' },
  { value: 'deepgram', label: 'Deepgram' },
  { value: 'assemblyai', label: 'AssemblyAI' },
  { value: 'openai_whisper', label: 'OpenAI Whisper' },
];

const WHISPER_SIZES: { value: WhisperModelSize; label: string }[] = [
  { value: 'tiny', label: 'Tiny (fastest)' },
  { value: 'base', label: 'Base' },
  { value: 'small', label: 'Small' },
  { value: 'medium', label: 'Medium' },
  { value: 'large-v2', label: 'Large v2' },
  { value: 'large-v3', label: 'Large v3 (best)' },
];

const LANGUAGES = [
  { value: '', label: 'Auto-detect' },
  { value: 'en', label: 'English' },
  { value: 'es', label: 'Spanish' },
  { value: 'fr', label: 'French' },
  { value: 'de', label: 'German' },
  { value: 'pt', label: 'Portuguese' },
  { value: 'zh', label: 'Chinese' },
  { value: 'ja', label: 'Japanese' },
  { value: 'ko', label: 'Korean' },
  { value: 'ru', label: 'Russian' },
];

function SpeechTab({
  config,
  onChange,
  onTest,
  testing,
  testResult,
}: {
  config: SpeechPipelineConfig;
  onChange: (patch: Partial<SpeechPipelineConfig>) => void;
  onTest: () => void;
  testing: boolean;
  testResult: TestResult | null;
}) {
  const isCloud = config.provider !== 'whisper_local';

  return (
    <div className="space-y-5 py-2">
      <FieldRow label="STT Provider" htmlFor="stt-provider">
        <Select
          value={config.provider}
          onValueChange={(v) => onChange({ provider: v as SttProvider })}
        >
          <SelectTrigger
            id="stt-provider"
            className="bg-neutral-900 border-neutral-700 text-neutral-100"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="bg-neutral-900 border-neutral-700">
            {STT_PROVIDERS.map((p) => (
              <SelectItem
                key={p.value}
                value={p.value}
                className="text-neutral-200 focus:bg-neutral-700"
              >
                {p.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </FieldRow>

      {config.provider === 'whisper_local' && (
        <FieldRow label="Model Size" htmlFor="whisper-size">
          <Select
            value={config.model_size ?? 'base'}
            onValueChange={(v) => onChange({ model_size: v as WhisperModelSize })}
          >
            <SelectTrigger
              id="whisper-size"
              className="bg-neutral-900 border-neutral-700 text-neutral-100"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent className="bg-neutral-900 border-neutral-700">
              {WHISPER_SIZES.map((s) => (
                <SelectItem
                  key={s.value}
                  value={s.value}
                  className="text-neutral-200 focus:bg-neutral-700"
                >
                  {s.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </FieldRow>
      )}

      {isCloud && (
        <>
          <FieldRow label="API Key" htmlFor="stt-api-key">
            <SecretInput
              id="stt-api-key"
              value={config.api_key ?? ''}
              onChange={(v) => onChange({ api_key: v || null })}
              placeholder="Paste your API key"
            />
          </FieldRow>

          <FieldRow label="Language" htmlFor="stt-language">
            <Select
              value={config.language ?? ''}
              onValueChange={(v) => onChange({ language: v || null })}
            >
              <SelectTrigger
                id="stt-language"
                className="bg-neutral-900 border-neutral-700 text-neutral-100"
              >
                <SelectValue placeholder="Auto-detect" />
              </SelectTrigger>
              <SelectContent className="bg-neutral-900 border-neutral-700">
                {LANGUAGES.map((l) => (
                  <SelectItem
                    key={l.value}
                    value={l.value}
                    className="text-neutral-200 focus:bg-neutral-700"
                  >
                    {l.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FieldRow>
        </>
      )}

      <div className="border-t border-neutral-800 pt-4 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm font-medium text-neutral-300">Voice Activity Detection</p>
            <p className="text-xs text-neutral-500 mt-0.5">
              Filter silence before sending audio to STT (requires silero-vad)
            </p>
          </div>
          <Switch
            checked={config.enable_vad}
            onCheckedChange={(v) =>
              onChange({ enable_vad: v, enable_diarization: v ? config.enable_diarization : false })
            }
          />
        </div>

        {config.enable_vad && (
          <div className="pl-4 border-l border-neutral-700 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-neutral-300">Speaker Diarization</p>
                <p className="text-xs text-neutral-500 mt-0.5">
                  Identify who spoke when (requires pyannote.audio + HF token)
                </p>
              </div>
              <Switch
                checked={config.enable_diarization}
                onCheckedChange={(v) => onChange({ enable_diarization: v })}
              />
            </div>

            {config.enable_diarization && (
              <FieldRow label="HuggingFace Token" htmlFor="hf-token">
                <SecretInput
                  id="hf-token"
                  value={config.hf_token ?? ''}
                  onChange={(v) => onChange({ hf_token: v || null })}
                  placeholder="hf_..."
                />
                <p className="text-xs text-neutral-500 mt-1">
                  Required to download the pyannote/speaker-diarization-3.1 model.
                </p>
              </FieldRow>
            )}
          </div>
        )}
      </div>

      <div className="pt-2">
        <Button
          variant="outline"
          size="sm"
          onClick={onTest}
          disabled={testing}
          className="border-neutral-600 text-neutral-300 hover:bg-neutral-800 hover:text-neutral-100"
        >
          {testing ? (
            <Loader2 size={14} className="mr-2 animate-spin" />
          ) : (
            <Mic size={14} className="mr-2" />
          )}
          Test Connection
        </Button>
        <TestResultBadge result={testResult} />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab 2: LLM Provider
// ---------------------------------------------------------------------------

const LLM_PROVIDERS: { value: LlmProvider; label: string }[] = [
  { value: 'openai_compat', label: 'OpenAI-compatible' },
  { value: 'anthropic', label: 'Anthropic' },
];

const OPENAI_COMPAT_PRESETS = [
  { label: 'OpenAI', url: 'https://api.openai.com/v1' },
  { label: 'Ollama (local)', url: 'http://localhost:11434/v1' },
  { label: 'Groq', url: 'https://api.groq.com/openai/v1' },
  { label: 'Together AI', url: 'https://api.together.xyz/v1' },
  { label: 'LM Studio (local)', url: 'http://localhost:1234/v1' },
  { label: 'OpenRouter', url: 'https://openrouter.ai/api/v1' },
];

const ANTHROPIC_MODELS = [
  'claude-opus-4-7-20251101',
  'claude-sonnet-4-6-20251001',
  'claude-haiku-4-5-20251001',
  'claude-3-5-sonnet-20241022',
  'claude-3-5-haiku-20241022',
];

function LLMTab({
  config,
  onChange,
  onTest,
  testing,
  testResult,
}: {
  config: LLMProviderConfig;
  onChange: (patch: Partial<LLMProviderConfig>) => void;
  onTest: () => void;
  testing: boolean;
  testResult: TestResult | null;
}) {
  return (
    <div className="space-y-5 py-2">
      <FieldRow label="Protocol" htmlFor="llm-provider">
        <Select
          value={config.provider}
          onValueChange={(v) => onChange({ provider: v as LlmProvider })}
        >
          <SelectTrigger
            id="llm-provider"
            className="bg-neutral-900 border-neutral-700 text-neutral-100"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="bg-neutral-900 border-neutral-700">
            {LLM_PROVIDERS.map((p) => (
              <SelectItem
                key={p.value}
                value={p.value}
                className="text-neutral-200 focus:bg-neutral-700"
              >
                {p.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </FieldRow>

      {config.provider === 'openai_compat' && (
        <FieldRow label="Base URL" htmlFor="llm-base-url">
          <div className="space-y-2">
            <Input
              id="llm-base-url"
              value={config.base_url ?? ''}
              onChange={(e) => onChange({ base_url: e.target.value || null })}
              placeholder="https://api.openai.com/v1"
              className="bg-neutral-900 border-neutral-700 text-neutral-100 placeholder:text-neutral-500"
            />
            <div className="flex flex-wrap gap-1.5">
              {OPENAI_COMPAT_PRESETS.map((p) => (
                <button
                  key={p.url}
                  type="button"
                  onClick={() => onChange({ base_url: p.url })}
                  className="text-xs px-2 py-0.5 rounded border border-neutral-700 text-neutral-400
                    hover:border-neutral-500 hover:text-neutral-200 transition-colors"
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
        </FieldRow>
      )}

      {config.provider === 'anthropic' ? (
        <FieldRow label="Model" htmlFor="llm-model-anthropic">
          <Select
            value={config.model}
            onValueChange={(v) => onChange({ model: v })}
          >
            <SelectTrigger
              id="llm-model-anthropic"
              className="bg-neutral-900 border-neutral-700 text-neutral-100"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent className="bg-neutral-900 border-neutral-700">
              {ANTHROPIC_MODELS.map((m) => (
                <SelectItem
                  key={m}
                  value={m}
                  className="text-neutral-200 focus:bg-neutral-700"
                >
                  {m}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </FieldRow>
      ) : (
        <FieldRow label="Model" htmlFor="llm-model-free">
          <Input
            id="llm-model-free"
            value={config.model}
            onChange={(e) => onChange({ model: e.target.value })}
            placeholder="gpt-4o-mini"
            className="bg-neutral-900 border-neutral-700 text-neutral-100 placeholder:text-neutral-500"
          />
        </FieldRow>
      )}

      <FieldRow label="API Key" htmlFor="llm-api-key">
        <SecretInput
          id="llm-api-key"
          value={config.api_key}
          onChange={(v) => onChange({ api_key: v })}
          placeholder="sk-..."
        />
      </FieldRow>

      <FieldRow label={`Temperature: ${config.temperature.toFixed(2)}`} htmlFor="llm-temperature">
        <input
          id="llm-temperature"
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={config.temperature}
          onChange={(e) => onChange({ temperature: parseFloat(e.target.value) })}
          className="w-full h-2 accent-violet-500 cursor-pointer"
        />
        <div className="flex justify-between text-xs text-neutral-500 mt-0.5">
          <span>Deterministic</span>
          <span>Creative</span>
        </div>
      </FieldRow>

      <FieldRow label="Max Tokens" htmlFor="llm-max-tokens">
        <Input
          id="llm-max-tokens"
          type="number"
          min={1}
          max={128000}
          value={config.max_tokens}
          onChange={(e) => onChange({ max_tokens: parseInt(e.target.value, 10) || 2048 })}
          className="bg-neutral-900 border-neutral-700 text-neutral-100"
        />
      </FieldRow>

      <div className="pt-2">
        <Button
          variant="outline"
          size="sm"
          onClick={onTest}
          disabled={testing}
          className="border-neutral-600 text-neutral-300 hover:bg-neutral-800 hover:text-neutral-100"
        >
          {testing ? (
            <Loader2 size={14} className="mr-2 animate-spin" />
          ) : (
            <Brain size={14} className="mr-2" />
          )}
          Test Connection
        </Button>
        <TestResultBadge result={testResult} />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function SettingsModal({ open, onOpenChange }: SettingsModalProps) {
  const {
    speech,
    llm,
    setSpeech,
    setLlm,
    loading,
    saving,
    testing,
    error,
    saveSpeech,
    saveLlm,
    testSpeech,
    testLlm,
  } = useSettings();

  const [localSpeech, setLocalSpeech] = useState<SpeechPipelineConfig | null>(null);
  const [localLlm, setLocalLlm] = useState<LLMProviderConfig | null>(null);
  const [speechTestResult, setSpeechTestResult] = useState<TestResult | null>(null);
  const [llmTestResult, setLlmTestResult] = useState<TestResult | null>(null);
  const [activeTab, setActiveTab] = useState('speech');

  // Sync local drafts when server data arrives
  const handleOpenChange = useCallback(
    (o: boolean) => {
      if (o) {
        setLocalSpeech(null);
        setLocalLlm(null);
        setSpeechTestResult(null);
        setLlmTestResult(null);
      }
      onOpenChange(o);
    },
    [onOpenChange],
  );

  // Use server values as the base, override with local drafts
  const speechDraft = localSpeech ?? speech;
  const llmDraft = localLlm ?? llm;

  const patchSpeech = useCallback(
    (patch: Partial<SpeechPipelineConfig>) => {
      setLocalSpeech((prev) => ({ ...(prev ?? speech), ...patch }));
      setSpeechTestResult(null);
    },
    [speech],
  );

  const patchLlm = useCallback(
    (patch: Partial<LLMProviderConfig>) => {
      setLocalLlm((prev) => ({ ...(prev ?? llm), ...patch }));
      setLlmTestResult(null);
    },
    [llm],
  );

  const handleSave = useCallback(async () => {
    let ok = true;
    if (localSpeech) {
      const saved = await saveSpeech(localSpeech);
      if (saved) setLocalSpeech(null);
      else ok = false;
    }
    if (localLlm) {
      const saved = await saveLlm(localLlm);
      if (saved) setLocalLlm(null);
      else ok = false;
    }
    if (ok) onOpenChange(false);
  }, [localSpeech, localLlm, saveSpeech, saveLlm, onOpenChange]);

  const handleTestSpeech = useCallback(async () => {
    if (localSpeech) await saveSpeech(localSpeech);
    const result = await testSpeech();
    setSpeechTestResult(result);
  }, [localSpeech, saveSpeech, testSpeech]);

  const handleTestLlm = useCallback(async () => {
    if (localLlm) await saveLlm(localLlm);
    const result = await testLlm();
    setLlmTestResult(result);
  }, [localLlm, saveLlm, testLlm]);

  const hasUnsavedChanges = localSpeech !== null || localLlm !== null;

  return (
    <Dialog.Root open={open} onOpenChange={handleOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 bg-black/60 backdrop-blur-sm z-40 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0" />
        <Dialog.Content
          className="fixed left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 z-50
            w-full max-w-lg max-h-[85vh] flex flex-col
            bg-neutral-950 border border-neutral-800 rounded-xl shadow-2xl
            data-[state=open]:animate-in data-[state=closed]:animate-out
            data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0
            data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95"
        >
          {/* Header */}
          <div className="flex items-center justify-between px-6 py-4 border-b border-neutral-800">
            <Dialog.Title className="text-lg font-semibold text-neutral-100">
              Pipeline Settings
            </Dialog.Title>
            <Dialog.Close asChild>
              <button
                className="text-neutral-400 hover:text-neutral-200 transition-colors rounded-sm"
                aria-label="Close"
              >
                <X size={18} />
              </button>
            </Dialog.Close>
          </div>

          {/* Body */}
          <div className="flex-1 overflow-y-auto px-6 py-4">
            {loading ? (
              <div className="flex items-center justify-center py-16 text-neutral-500">
                <Loader2 size={24} className="animate-spin" />
              </div>
            ) : (
              <Tabs value={activeTab} onValueChange={setActiveTab}>
                <TabsList className="w-full grid grid-cols-2 bg-neutral-900 mb-5">
                  <TabsTrigger
                    value="speech"
                    className="data-[state=active]:bg-neutral-800 data-[state=active]:text-neutral-100 text-neutral-400"
                  >
                    <Mic size={14} className="mr-1.5" />
                    Speech Pipeline
                  </TabsTrigger>
                  <TabsTrigger
                    value="llm"
                    className="data-[state=active]:bg-neutral-800 data-[state=active]:text-neutral-100 text-neutral-400"
                  >
                    <Brain size={14} className="mr-1.5" />
                    LLM Provider
                  </TabsTrigger>
                </TabsList>

                <TabsContent value="speech">
                  <SpeechTab
                    config={speechDraft}
                    onChange={patchSpeech}
                    onTest={handleTestSpeech}
                    testing={testing}
                    testResult={speechTestResult}
                  />
                </TabsContent>

                <TabsContent value="llm">
                  <LLMTab
                    config={llmDraft}
                    onChange={patchLlm}
                    onTest={handleTestLlm}
                    testing={testing}
                    testResult={llmTestResult}
                  />
                </TabsContent>
              </Tabs>
            )}

            {error && (
              <div className="mt-4 flex items-start gap-2 text-sm text-red-400 bg-red-950/50 border border-red-800 rounded-md px-3 py-2">
                <XCircle size={14} className="shrink-0 mt-0.5" />
                {error}
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="flex items-center justify-between px-6 py-4 border-t border-neutral-800">
            <p className="text-xs text-neutral-500">
              {hasUnsavedChanges ? 'Unsaved changes' : 'Settings auto-load on open'}
            </p>
            <div className="flex gap-2">
              <Dialog.Close asChild>
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800"
                >
                  Cancel
                </Button>
              </Dialog.Close>
              <Button
                size="sm"
                onClick={handleSave}
                disabled={saving || !hasUnsavedChanges}
                className="bg-violet-600 hover:bg-violet-500 text-white disabled:opacity-50"
              >
                {saving ? (
                  <Loader2 size={14} className="mr-2 animate-spin" />
                ) : null}
                Save
              </Button>
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
