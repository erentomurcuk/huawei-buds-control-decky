// SPDX-License-Identifier: GPL-3.0-only
// Types mirroring the backend snapshot (py_modules/huawei_buds/service.py).
// Keep in sync with the Python side; the shapes are the wire contract.

export type NoiseMode = "off" | "cancellation" | "awareness";
export type CancellingLevel = "comfort" | "normal" | "ultra" | "dynamic";
export type AwarenessMode = "voice_boost" | "standard";
export type SoundPreference = "stability" | "quality";

export type GestureAction =
  | "none" | "assistant" | "play_pause" | "next_track" | "previous_track"
  | "noise_control" | "answer" | "change_volume" | "volume_up" | "volume_down"
  | "switch_device" | "cycle_off_on" | "cycle_all" | "cycle_on_awareness"
  | "cycle_off_awareness" | "unsupported";

export interface BatteryState {
  overall: number | null;
  left: number | null;
  right: number | null;
  case: number | null;
  overall_charging: boolean;
  left_charging: boolean;
  right_charging: boolean;
  case_charging: boolean;
}

export interface NoiseState {
  mode: NoiseMode | null;
  cancelling_level: CancellingLevel | null;
  awareness_mode: AwarenessMode | null;
}

export interface EqPresetInfo {
  id: number;
  label: string;
  custom: boolean;
}

export interface EqState {
  active_id: number | null;
  presets: EqPresetInfo[];
}

export interface AncCapability {
  levels: CancellingLevel[];
  voice_boost: boolean;
}

export interface EqCapability {
  custom: boolean;
  reads_state: boolean;
}

export interface GestureSide {
  side: string; // "" when the control has a single value
  label: string;
  options: GestureAction[];
}

export interface GestureControlInfo {
  control: string;
  title: string;
  sides: GestureSide[];
}

export interface ProfileInfo {
  id: string;
  title: string;
  anc: AncCapability | null;
  eq: EqCapability | null;
  auto_pause: boolean;
  low_latency: boolean;
  sound_preference: boolean;
  has_tws_battery: boolean;
  has_in_ear: boolean;
  gestures: GestureControlInfo[];
}

export interface BudsState {
  phase: "idle" | "connecting" | "connected";
  manual: boolean;
  address: string | null;
  device_name: string | null;
  model_code: string | null;
  firmware: string | null;
  hardware: string | null;
  serial: string | null;
  battery: BatteryState;
  noise: NoiseState;
  eq: EqState;
  gestures: Record<string, GestureAction | null>;
  toggles: {
    auto_pause: boolean | null;
    low_latency: boolean | null;
    sound_preference: SoundPreference | null;
  };
  in_ear: { left: boolean | null; right: boolean | null };
  error: string | null;
  profile: ProfileInfo;
}

export interface DeviceInfo {
  address: string;
  name: string;
  paired: boolean;
  connected: boolean;
  looks_like_buds: boolean;
  selected: boolean;
}

export interface OpResult {
  ok: boolean;
  error: string | null;
}

export interface ProfileOption {
  id: string;
  title: string;
}

export interface ServiceSettings {
  device_address: string | null;
  profile_override: string;
  poll_interval: number;
}
