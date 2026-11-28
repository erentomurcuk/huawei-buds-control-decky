// SPDX-License-Identifier: GPL-3.0-only
// The plugin's Quick Access menu content.

import { useBudsState } from "../store";
import { DevicePicker } from "./DevicePicker";
import { GesturesSection } from "./GesturesSection";
import { NoiseSection } from "./NoiseSection";
import { SettingsSection } from "./SettingsSection";
import { SoundSection } from "./SoundSection";
import { StatusSection } from "./StatusSection";

export function BudsPanel() {
  const state = useBudsState();

  if (state === null) {
    // The first snapshot arrives within a moment; there is nothing honest
    // to show before it.
    return null;
  }

  // Nothing known yet (and not a manual disconnect): walk the user through
  // picking their earbuds, which is the only useful thing to do.
  if (state.phase === "idle" && state.address === null && !state.manual) {
    return <DevicePicker />;
  }

  // Controls are only interactive on a live session; while connecting the
  // panel shows status and settings, not controls that would just error.
  const connected = state.phase === "connected";

  return (
    <>
      <StatusSection state={state} />
      {connected && <NoiseSection state={state} />}
      {connected && <SoundSection state={state} />}
      {connected && <GesturesSection state={state} />}
      <SettingsSection state={state} />
    </>
  );
}
