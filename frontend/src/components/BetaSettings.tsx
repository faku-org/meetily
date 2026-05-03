"use client"

import { useState } from "react"
import { Switch } from "./ui/switch"
import { Button } from "./ui/button"
import { FlaskConical, AlertCircle, Settings2 } from "lucide-react"
import { useConfig } from "@/contexts/ConfigContext"
import {
  BetaFeatureKey,
  BETA_FEATURE_NAMES,
  BETA_FEATURE_DESCRIPTIONS
} from "@/types/betaFeatures"
import { SettingsModal } from "./SettingsModal"
import { DetectorSettings } from "./DetectorSettings"

export function BetaSettings() {
  const { betaFeatures, toggleBetaFeature } = useConfig();
  const [pipelineOpen, setPipelineOpen] = useState(false);

  // Define feature order for display (allows custom ordering)
  const featureOrder: BetaFeatureKey[] = ['importAndRetranscribe'];

  return (
    <div className="space-y-6">
      {/* Yellow Warning Banner */}
      <div className="flex items-start gap-3 p-4 bg-yellow-50 border border-yellow-200 rounded-lg">
        <AlertCircle className="h-5 w-5 text-yellow-600 flex-shrink-0 mt-0.5" />
        <div className="text-sm text-yellow-800">
          <p className="font-medium">Beta Features</p>
          <p className="mt-1">
            These features are still being tested. You may encounter issues, and we appreciate your feedback.
          </p>
        </div>
      </div>

      {/* Dynamic Feature Toggles - Automatically renders all features */}
      {featureOrder.map((featureKey) => (
        <div
          key={featureKey}
          className="bg-white rounded-lg border border-gray-200 p-6 shadow-sm"
        >
          <div className="flex items-center justify-between">
            <div className="flex-1">
              <div className="flex items-center gap-2 mb-2">
                <FlaskConical className="h-5 w-5 text-gray-600" />
                <h3 className="text-lg font-semibold text-gray-900">
                  {BETA_FEATURE_NAMES[featureKey]}
                </h3>
                <span className="px-2 py-0.5 text-xs font-medium bg-yellow-100 text-yellow-800 rounded-full">
                  BETA
                </span>
              </div>
              <p className="text-sm text-gray-600">
                {BETA_FEATURE_DESCRIPTIONS[featureKey]}
              </p>
            </div>

            <div className="ml-6">
              <Switch
                checked={betaFeatures[featureKey]}
                onCheckedChange={(checked) => toggleBetaFeature(featureKey, checked)}
              />
            </div>
          </div>
        </div>
      ))}

      {/* Pipeline Settings */}
      <div className="bg-white rounded-lg border border-gray-200 p-6 shadow-sm">
        <div className="flex items-center justify-between">
          <div className="flex-1">
            <div className="flex items-center gap-2 mb-2">
              <FlaskConical className="h-5 w-5 text-gray-600" />
              <h3 className="text-lg font-semibold text-gray-900">Pipeline Settings</h3>
              <span className="px-2 py-0.5 text-xs font-medium bg-yellow-100 text-yellow-800 rounded-full">
                BETA
              </span>
            </div>
            <p className="text-sm text-gray-600">
              Configure pluggable STT providers (Whisper, Deepgram, AssemblyAI, OpenAI) and LLM backends (OpenAI-compatible, Anthropic). Includes optional VAD and speaker diarization.
            </p>
          </div>
          <div className="ml-6">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPipelineOpen(true)}
              className="gap-2"
            >
              <Settings2 className="h-4 w-4" />
              Configure
            </Button>
          </div>
        </div>
      </div>

      {/* Auto-start Recording */}
      <div className="bg-white rounded-lg border border-gray-200 p-6 shadow-sm">
        <div className="flex items-center gap-2 mb-1">
          <FlaskConical className="h-5 w-5 text-gray-600" />
          <h3 className="text-lg font-semibold text-gray-900">Auto-start Recording</h3>
          <span className="px-2 py-0.5 text-xs font-medium bg-yellow-100 text-yellow-800 rounded-full">
            BETA
          </span>
        </div>
        <p className="text-sm text-gray-600 mb-4">
          Automatically start recording when a known call app is detected using your microphone.
        </p>
        <DetectorSettings />
      </div>

      {/* Info Box */}
      <div className="p-4 bg-blue-50 border border-blue-200 rounded-lg">
        <p className="text-sm text-blue-800">
          <strong>Note:</strong> When disabled, beta features will be hidden. Your existing meetings remain unaffected.
        </p>
      </div>

      <SettingsModal open={pipelineOpen} onOpenChange={setPipelineOpen} />
    </div>
  );
}
