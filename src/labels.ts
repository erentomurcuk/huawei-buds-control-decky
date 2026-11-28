// SPDX-License-Identifier: GPL-3.0-only
// Display labels. Mirrors GESTURE_TITLES / *_TITLES in
// py_modules/huawei_buds/profiles.py; keep the two in sync.

import type {
  AwarenessMode, CancellingLevel, GestureAction, NoiseMode, SoundPreference,
} from "./types";

export const GESTURE_LABELS: Record<GestureAction, string> = {
  none: "Do nothing",
  assistant: "Voice assistant",
  play_pause: "Play / Pause",
  next_track: "Next track",
  previous_track: "Previous track",
  noise_control: "Switch noise control",
  answer: "Answer call",
  change_volume: "Change volume",
  volume_up: "Increase volume",
  volume_down: "Decrease volume",
  switch_device: "Switch device",
  cycle_off_on: "Off ↔ Cancelling",
  cycle_all: "All three modes",
  cycle_on_awareness: "Cancelling ↔ Awareness",
  cycle_off_awareness: "Off ↔ Awareness",
  unsupported: "Unsupported",
};

export const NOISE_LABELS: Record<NoiseMode, string> = {
  off: "Off",
  cancellation: "Noise cancelling",
  awareness: "Awareness",
};

// Short labels for the segmented quick-switch buttons.
export const NOISE_SHORT_LABELS: Record<NoiseMode, string> = {
  off: "Off",
  cancellation: "Cancel",
  awareness: "Aware",
};

export const LEVEL_LABELS: Record<CancellingLevel, string> = {
  comfort: "Comfort",
  normal: "Normal",
  ultra: "Ultra",
  dynamic: "Dynamic",
};

export const AWARENESS_LABELS: Record<AwarenessMode, string> = {
  voice_boost: "Voice boost",
  standard: "Standard",
};

export const SOUND_PREF_LABELS: Record<SoundPreference, string> = {
  stability: "Connection stability",
  quality: "Sound quality",
};

export function batteryText(level: number | null, charging: boolean): string {
  if (level === null) return "--";
  return charging ? `${level}% (charging)` : `${level}%`;
}
