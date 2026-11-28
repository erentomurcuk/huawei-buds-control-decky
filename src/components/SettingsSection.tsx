// SPDX-License-Identifier: GPL-3.0-only
// Settings: device selection, model override, poll interval, session
// controls, and the device details read over the control channel.

import { useEffect, useState } from "react";
import {
  ButtonItem, Dropdown, Field, PanelSection, PanelSectionRow, SliderField,
} from "@decky/ui";
import type { BudsState, DeviceInfo, ProfileOption, ServiceSettings } from "../types";
import * as api from "../api";
import { runVoid } from "../store";

export function SettingsSection({ state }: { state: BudsState }) {
  const [devices, setDevices] = useState<DeviceInfo[]>([]);
  const [profiles, setProfiles] = useState<ProfileOption[]>([]);
  const [settings, setSettings] = useState<ServiceSettings | null>(null);

  const load = async () => {
    const [deviceList, profileList, serviceSettings] = await Promise.all([
      api.listDevices().catch(() => [] as DeviceInfo[]),
      api.getSupportedProfiles().catch(() => [] as ProfileOption[]),
      api.getSettings().catch(() => null),
    ]);
    setDevices(deviceList);
    setProfiles(profileList);
    setSettings(serviceSettings);
  };

  useEffect(() => { void load(); }, []);

  const deviceOptions = [
    { label: "Automatic (first found)", data: "" },
    ...devices.map((device) => ({
      label: `${device.name || device.address}${device.connected ? " · connected" : ""}`,
      data: device.address,
    })),
  ];

  return (
    <PanelSection title="Settings">
      {settings !== null && (
        <PanelSectionRow>
          <Dropdown
            menuLabel="Device"
            rgOptions={deviceOptions}
            selectedOption={settings.device_address ?? ""}
            onChange={(option) =>
              void runVoid(api.selectDevice(option.data || null)).then(load)
            }
          />
        </PanelSectionRow>
      )}
      {settings !== null && profiles.length > 0 && (
        <PanelSectionRow>
          <Dropdown
            menuLabel="Model profile"
            rgOptions={profiles.map((profile) => ({
              label: profile.title,
              data: profile.id,
            }))}
            selectedOption={settings.profile_override}
            onChange={(option) => void runVoid(api.setProfileOverride(option.data)).then(load)}
          />
        </PanelSectionRow>
      )}
      {settings !== null && (
        <PanelSectionRow>
          <SliderField
            label="Update every"
            description="Seconds between battery and state reads"
            value={settings.poll_interval}
            min={10}
            max={120}
            step={5}
            showValue={true}
            onChange={(value: number) => {
              void runVoid(api.setPollInterval(value));
              setSettings({ ...settings, poll_interval: value });
            }}
          />
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={() => void runVoid(api.refreshNow())}>
          Refresh readings now
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        {state.manual ? (
          <ButtonItem layout="below" onClick={() => void runVoid(api.controlConnect())}>
            Reconnect
          </ButtonItem>
        ) : (
          <ButtonItem
            layout="below"
            onClick={() => void runVoid(api.controlDisconnect())}
          >
            Disconnect control channel
          </ButtonItem>
        )}
      </PanelSectionRow>
      {(state.model_code || state.firmware || state.serial) && (
        <PanelSectionRow>
          <Field
            label="Device details"
            description={[
              state.model_code ? `Model ${state.model_code}` : null,
              state.firmware ? `Firmware ${state.firmware}` : null,
              state.serial ? `Serial ${state.serial}` : null,
              state.address ? `MAC ${state.address}` : null,
            ].filter(Boolean).join(" · ")}
            focusable={true}
          >
            {" "}
          </Field>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
