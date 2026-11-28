// SPDX-License-Identifier: GPL-3.0-only
// Device header: name, connection phase, battery and wear status.

import { Field, PanelSection, PanelSectionRow } from "@decky/ui";
import type { BudsState } from "../types";
import { batteryText } from "../labels";

const PHASE_TEXT = {
  idle: "Not connected",
  connecting: "Connecting…",
  connected: "Connected",
} as const;

function BatteryField({ state }: { state: BudsState }) {
  const battery = state.battery;
  if (!state.profile.has_tws_battery) {
    return (
      <Field label="Battery" description={battery.overall_charging ? "Charging" : undefined}>
        {batteryText(battery.overall, battery.overall_charging)}
      </Field>
    );
  }
  const chargingNote =
    battery.left_charging || battery.right_charging || battery.case_charging
      ? "Charging"
      : undefined;
  return (
    <Field label="Battery" description={chargingNote}>
      {`L ${batteryText(battery.left, battery.left_charging)} · `}
      {`R ${batteryText(battery.right, battery.right_charging)} · `}
      {`Case ${batteryText(battery.case, battery.case_charging)}`}
    </Field>
  );
}

function WearField({ state }: { state: BudsState }) {
  const { left, right } = state.in_ear;
  let text = "Unknown";
  if (left !== null && right !== null) {
    text = left && right ? "Both" : left ? "Left" : right ? "Right" : "Not worn";
  }
  return <Field label="Wear status">{text}</Field>;
}

export function StatusSection({ state }: { state: BudsState }) {
  const name = state.device_name ?? state.address ?? "No device";
  const details = [
    state.profile.title !== state.device_name ? state.profile.title : null,
    state.model_code,
  ].filter(Boolean).join(" · ");

  return (
    <PanelSection title={name}>
      <PanelSectionRow>
        <Field label={PHASE_TEXT[state.phase]} description={details || undefined}>
          {state.address ?? ""}
        </Field>
      </PanelSectionRow>
      <PanelSectionRow>
        <BatteryField state={state} />
      </PanelSectionRow>
      {state.profile.has_in_ear && (
        <PanelSectionRow>
          <WearField state={state} />
        </PanelSectionRow>
      )}
      {state.error && (
        <PanelSectionRow>
          <Field label="Error">{state.error}</Field>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
