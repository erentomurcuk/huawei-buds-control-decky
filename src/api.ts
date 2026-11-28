// SPDX-License-Identifier: GPL-3.0-only
// Typed wrappers for the Python backend (main.py Plugin methods).

import { callable } from "@decky/api";
import type {
  BudsState, DeviceInfo, OpResult, ProfileOption, ServiceSettings,
} from "./types";

export const getState = callable<[], BudsState>("get_state");
export const refreshNow = callable<[], BudsState>("refresh");
export const listDevices = callable<[], DeviceInfo[]>("list_devices");
export const selectDevice = callable<[address: string | null], void>("select_device");
export const setNoise = callable<
  [mode: string, level: string | null], OpResult>("set_noise");
export const selectPreset = callable<[presetId: number], OpResult>("select_preset");
export const setGesture = callable<
  [control: string, side: string | null, action: string], OpResult>("set_gesture");
export const setAutoPause = callable<[enabled: boolean], OpResult>("set_auto_pause");
export const setLowLatency = callable<[enabled: boolean], OpResult>("set_low_latency");
export const setSoundPref = callable<[preference: string], OpResult>("set_sound_pref");
export const controlConnect = callable<[], void>("control_connect");
export const controlDisconnect = callable<[], void>("control_disconnect");
export const getSettings = callable<[], ServiceSettings>("get_settings");
export const setProfileOverride = callable<[profileId: string], void>("set_profile_override");
export const setPollInterval = callable<[seconds: number], void>("set_poll_interval");
export const getSupportedProfiles = callable<[], ProfileOption[]>("get_supported_profiles");
