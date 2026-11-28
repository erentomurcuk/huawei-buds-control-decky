// SPDX-License-Identifier: GPL-3.0-only
// Equalizer preset and the sound-related toggles the model supports.

import { Dropdown, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import type { BudsState } from "../types";
import { SOUND_PREF_LABELS } from "../labels";
import * as api from "../api";
import { runOp } from "../store";

export function SoundSection({ state }: { state: BudsState }) {
  const profile = state.profile;
  if (profile.eq === null && !profile.low_latency && !profile.auto_pause && !profile.sound_preference) {
    return null;
  }

  return (
    <PanelSection title="Sound">
      {profile.eq !== null && (
        <PanelSectionRow>
          <Dropdown
            menuLabel="Equalizer preset"
            rgOptions={[
              ...(state.eq.active_id === null ? [{ label: "Unknown", data: 0 }] : []),
              ...state.eq.presets.map((preset) => ({
                label: preset.custom ? `${preset.label} (custom)` : preset.label,
                data: preset.id,
              })),
            ]}
            selectedOption={state.eq.active_id ?? 0}
            onChange={(option) => option.data && void runOp(api.selectPreset(option.data))}
          />
        </PanelSectionRow>
      )}
      {profile.low_latency && (
        <PanelSectionRow>
          <ToggleField
            label="Low latency"
            description="Prioritises response time over audio quality"
            checked={state.toggles.low_latency === true}
            onChange={(enabled) => void runOp(api.setLowLatency(enabled))}
          />
        </PanelSectionRow>
      )}
      {profile.auto_pause && (
        <PanelSectionRow>
          <ToggleField
            label="Auto-pause"
            description="Pause playback when an earbud is removed"
            checked={state.toggles.auto_pause === true}
            onChange={(enabled) => void runOp(api.setAutoPause(enabled))}
          />
        </PanelSectionRow>
      )}
      {profile.sound_preference && (
        <PanelSectionRow>
          <Dropdown
            menuLabel="Sound preference"
            rgOptions={[
              ...(state.toggles.sound_preference === null
                ? [{ label: "Unknown", data: "" }]
                : []),
              { label: SOUND_PREF_LABELS.stability, data: "stability" },
              { label: SOUND_PREF_LABELS.quality, data: "quality" },
            ]}
            selectedOption={state.toggles.sound_preference ?? ""}
            onChange={(option) => option.data && void runOp(api.setSoundPref(option.data))}
          />
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
